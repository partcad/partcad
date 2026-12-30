#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The Compose files: merged by `docker compose` itself, which needs no daemon for it, and held to what the design says."""

import ipaddress
import json
import os
import subprocess

import pytest
import yaml
from deployment_harness import SERVER, program

COMPOSE = SERVER / "compose"
SET = {
    "PARTCAD_DOMAIN": "partcad.example.com",
    "OIDC_ISSUER_URL": "https://id.example.com",
    "OIDC_CLIENT_ID": "partcad",
    "OIDC_CLIENT_SECRET": "x",
    "COOKIE_SECRET": "y",
}


def _merged(*names, **environ):
    """What Compose makes of the files that are named, or in their directory of those it reads by itself."""
    docker = program("docker")
    if subprocess.run([docker, "compose", "version"], capture_output=True, check=False).returncode != 0:
        program("docker-compose-plugin")
    env = {key: value for key, value in os.environ.items() if not key.startswith("PARTCAD_")}
    done = subprocess.run(
        [
            docker,
            "compose",
            *(part for name in names for part in ("-f", str(COMPOSE / name))),
            "config",
            "--format=json",
        ],
        cwd=COMPOSE,
        env={**env, **environ},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    return done, json.loads(done.stdout) if done.returncode == 0 else None


def _served(name):
    return yaml.safe_load((COMPOSE / name).read_text(encoding="utf-8"))


def _ports(service):
    return [(port.get("host_ip"), port["published"]) for port in service.get("ports") or []]


@pytest.mark.parametrize("variant", [None, "caddy", "oauth2-proxy"])
def test_the_server_of_every_variant(variant):
    names = ["compose.yaml", "compose.%s.yaml" % variant] if variant else []
    done, merged = _merged(*names, **SET)
    assert done.returncode == 0, done.stderr
    server = merged["services"]["server"]
    from partcad_service_json_rpc import __version__

    assert server["image"] == "ghcr.io/partcad/partcad:" + __version__
    mounted = {volume["target"]: volume for volume in server["volumes"]}
    # The state is on a volume of its own, where the image keeps it.
    assert mounted["/home/pc/.partcad"]["type"] == "volume"
    config = mounted["/etc/partcad/server.yaml"]
    expected = "server.yaml" if variant is None else "server.%s.yaml" % variant
    assert os.path.basename(config["source"]) == expected and config["read_only"]
    assert server["command"][-1] == "/etc/partcad/server.yaml"
    # Asked for its health where it listens, and given time to finish.
    assert server["healthcheck"]["test"][-1].endswith(":8017/readyz")
    assert server["stop_grace_period"] in ("1m0s", "60s")
    # Whoever is on the machine reaches it, or a proxy does, and nobody past them.
    assert _ports(server) == ([("127.0.0.1", "8017")] if variant is None else [])


@pytest.mark.parametrize("variant, proxy", [("caddy", "caddy"), ("oauth2-proxy", "oauth2-proxy")])
def test_the_proxy_is_who_is_trusted(variant, proxy):
    """What the server believes a proxy to be is the network Compose makes, on which there are the two of them."""
    done, merged = _merged("compose.yaml", "compose.%s.yaml" % variant, **SET)
    assert done.returncode == 0, done.stderr
    [listener] = _served("server.%s.yaml" % variant)["listen"]
    [trusted] = listener["trustedProxies"]
    [made] = [config["subnet"] for config in merged["networks"]["front"]["ipam"]["config"]]
    assert ipaddress.ip_network(trusted) == ipaddress.ip_network(made)
    on_it = [name for name, service in merged["services"].items() if "front" in service["networks"]]
    assert sorted(on_it) == sorted(["server", proxy])
    assert list(merged["services"]["server"]["networks"]) == ["front"]
    environment = merged["services"]["server"]["environment"]
    assert json.loads(environment["PC_SERVER_SERVER_NAMES"]) == ["partcad.example.com"]


def test_a_name_that_was_not_said_is_asked_for():
    done, _ = _merged("compose.yaml", "compose.caddy.yaml")
    assert done.returncode != 0 and "the name this server is known by" in done.stderr
