#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The Helm chart: rendered by Helm, held to Kubernetes' own schemas, and to specification 36 of `docs/design/server.md`."""

import importlib.util
import json
import subprocess

import pytest
import yaml
from deployment_harness import KUBERNETES, SERVER, kubernetes_takes, program

CHART = SERVER / "helm" / "partcad-server"
VALUES = sorted((CHART / "ci").glob("*-values.yaml"))


def _helm(*arguments):
    return subprocess.run(
        [program("helm"), *map(str, arguments)], capture_output=True, text=True, check=False, timeout=120
    )


def _rendered(*arguments, release="farm", **values):
    """What the chart makes, by kind, and what Helm said where it makes nothing."""
    if not arguments:
        # What the chart asks for by itself, and is not what most of this is about.
        values.setdefault("existingSecret", {"name": "partcad", "tokensKey": "tokens"})
    given = ["--set-json=%s=%s" % (key.replace("__", "."), json.dumps(value)) for key, value in values.items()]
    done = _helm("template", release, CHART, "--namespace=cad", *arguments, *given)
    if done.returncode != 0:
        return None, done.stderr
    found = {}
    for document in yaml.safe_load_all(done.stdout):
        if document:
            assert document["kind"] not in found, "two of one kind"
            found[document["kind"]] = document
    return found, done.stdout


def _pod(found):
    return found["StatefulSet"]["spec"]["template"]["spec"]


def _config(found):
    return yaml.safe_load(found["ConfigMap"]["data"]["server.yaml"])


def test_helm_finds_nothing_to_say():
    for values in (None, *VALUES):
        done = _helm("lint", "--strict", CHART, *(["--values", values] if values else []))
        assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("version", KUBERNETES)
@pytest.mark.parametrize("values", VALUES, ids=lambda path: path.stem)
def test_kubernetes_would_take_what_it_renders(values, version, tmp_path):
    _, text = _rendered("--values", values)
    kubernetes_takes(text, tmp_path, version)


# ---- specification 36


@pytest.mark.parametrize("values", [None, *VALUES], ids=lambda path: path.stem if path else "nothing")
def test_one_server_with_its_state_on_a_volume_and_no_root(values):
    found, _ = _rendered(*(["--values", values] if values else []))
    assert found["StatefulSet"]["spec"]["replicas"] == 1
    [claim] = found["StatefulSet"]["spec"]["volumeClaimTemplates"]
    pod = _pod(found)
    [server] = pod["containers"]
    mounts = {mount["name"]: mount["mountPath"] for mount in server["volumeMounts"]}
    environment = {one["name"]: one.get("value") for one in server["env"]}
    assert environment["PC_INTERNAL_STATE_DIR"].startswith(mounts[claim["metadata"]["name"]] + "/")
    assert pod["securityContext"]["runAsNonRoot"] is True and pod["securityContext"]["runAsUser"] > 0
    # 'Always' would open the server's own directory to the group, and it refuses such a one.
    assert pod["securityContext"]["fsGroupChangePolicy"] == "OnRootMismatch"
    own = server["securityContext"]
    assert own["capabilities"] == {"drop": ["ALL"]} and own["allowPrivilegeEscalation"] is False
    assert own["readOnlyRootFilesystem"] is True and "privileged" not in own
    # Nothing of the cluster's in a pod that runs CAD scripts.
    assert pod["automountServiceAccountToken"] is False
    assert not [volume for volume in pod["volumes"] if "hostPath" in volume]
    assert server["livenessProbe"]["httpGet"]["path"] == "/healthz"
    assert server["readinessProbe"]["httpGet"]["path"] == "/readyz"
    config = _config(found)
    assert pod["terminationGracePeriodSeconds"] == config["shutdown"]["grace"] + 30


def test_what_would_let_somebody_in_is_asked_for():
    found, _ = _rendered()
    assert set(found) == {"ServiceAccount", "ConfigMap", "Service", "StatefulSet"}
    assert found["Service"]["spec"]["type"] == "ClusterIP"
    for more, kind in (
        ({"ingress__enabled": True}, "Ingress"),
        ({"httpRoute__enabled": True, "httpRoute__parentRefs": [{"name": "g"}]}, "HTTPRoute"),
        ({"networkPolicy__enabled": True}, "NetworkPolicy"),
    ):
        found, said = _rendered(hostnames=["partcad.example.com"], **more)
        assert found is not None and kind in found, said
    # A network policy that names nobody lets nobody in.
    assert found["NetworkPolicy"]["spec"]["ingress"] == []
    # And there is no value for a second replica.
    found, said = _rendered(replicaCount=2)
    assert found is None and "replicaCount" in said


# ---- the configuration


@pytest.mark.parametrize("values", [None, *VALUES], ids=lambda path: path.stem if path else "nothing")
def test_a_server_starts_with_what_is_in_the_config_map(values, accepted):
    found, _ = _rendered(*(["--values", values] if values else []))
    text = found["ConfigMap"]["data"]["server.yaml"].replace("/etc/partcad/tls/", "/etc/partcad/")
    accepted(text)
    config = yaml.safe_load(text)
    names = config["serverNames"]
    assert found["Service"]["metadata"]["name"] + ".cad.svc" in names and "localhost" in names


def test_what_is_said_of_the_server_wins_and_a_misspelt_key_is_refused(accepted):
    said = {
        "serverNames": ["other.example.com"],
        "limits": {"contexts": 2},
        "roles": {"viewer": ["*"]},
        "shutdown": {"grace": 5},
    }
    found, _ = _rendered(config=said, trustedProxies=["10.0.0.0/8"])
    config = _config(found)
    assert {key: config[key] for key in said} == said
    [listener] = config["listen"]
    assert listener["trustedProxies"] == ["10.0.0.0/8"]
    accepted(config)
    for wrong in ({"rolse": {}}, {"workspaces": {"list": [{"name": "x"}]}}, {"limits": {"contexts": "two"}}):
        found, said = _rendered(config=wrong)
        assert found is None and "config" in said, wrong


def test_a_configuration_that_changed_is_another_pod():
    def checksum(**values):
        found, _ = _rendered(**values)
        return found["StatefulSet"]["spec"]["template"]["metadata"]["annotations"]["checksum/config"]

    assert checksum() == checksum(env={"PC_OFFLINE": "true"})
    assert checksum() != checksum(config={"roles": {"viewer": ["*"]}})


def test_no_credential_goes_through_the_values():
    """What a Secret holds is named, never held: and there is no value to put one in."""
    found, text = _rendered("--values", CHART / "ci" / "eks-values.yaml")
    assert "Secret" not in found
    [server] = _pod(found)["containers"]
    [token] = [one for one in server["env"] if one["name"] == "PC_REMOTE_SANDBOX_TOKEN"]
    assert token["valueFrom"]["secretKeyRef"] == {"name": "partcad", "key": "sandbox-token"}
    mounts = {mount["mountPath"]: mount for mount in server["volumeMounts"]}
    assert mounts["/home/pc/.partcad/config.yaml"]["readOnly"] is True
    found, _ = _rendered("--values", CHART / "ci" / "aks-values.yaml")
    assert _config(found)["auth"]["token"] == {"file": "/etc/partcad/secret/tokens"}


def test_an_ingress_asks_for_the_name_the_server_is_known_by():
    found, said = _rendered(ingress__enabled=True)
    assert found is None and "'hostnames'" in said


def test_the_values_schema_is_what_its_script_writes():
    spec = importlib.util.spec_from_file_location("values_schema", SERVER / "helm" / "values_schema.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert (CHART / "values.schema.json").read_text(encoding="utf-8") == script.rendered()
    # Every value has its default, and its comment, in 'values.yaml'.
    values = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))
    assert set(script.values_schema()["properties"]) == {*values, "global"}


def test_the_chart_is_the_release():
    from partcad_service_json_rpc import __version__

    chart = yaml.safe_load((CHART / "Chart.yaml").read_text(encoding="utf-8"))
    assert chart["version"] == chart["appVersion"] == __version__
    found, _ = _rendered()
    [server] = _pod(found)["containers"]
    assert server["image"] == "ghcr.io/partcad/partcad:" + __version__


def test_a_long_release_s_name_is_one_kubernetes_takes():
    found, _ = _rendered(release="r" + "x" * 52)
    assert len(found["StatefulSet"]["metadata"]["name"]) <= 52


def test_a_load_balancer_of_the_service_s_own_is_for_who_is_named():
    found, _ = _rendered(
        service={
            "type": "LoadBalancer",
            "port": 443,
            "loadBalancerSourceRanges": ["10.0.0.0/8"],
            "externalTrafficPolicy": "Local",
        }
    )
    assert found["Service"]["spec"]["loadBalancerSourceRanges"] == ["10.0.0.0/8"]
    assert found["Service"]["spec"]["externalTrafficPolicy"] == "Local"


def test_what_goes_with_a_release_is_no_secret():
    storage = {
        "apiVersion": "storage.k8s.io/v1",
        "kind": "StorageClass",
        "metadata": {"name": "kept"},
        "provisioner": "example.com",
        "reclaimPolicy": "Retain",
    }
    found, _ = _rendered(extraObjects=[storage])
    assert found["StorageClass"] == storage
    secret = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "mine"}, "stringData": {"a": "b"}}
    found, said = _rendered(extraObjects=[secret])
    assert found is None and "Secret" in said


REFUSED = "pc server token add default --file tokens"


def test_a_token_is_not_said_in_a_log_unless_it_is_asked_for(accepted):
    """The server says its first token once where it has no file of them: in a cluster, in a log others read."""
    found, said = _rendered(existingSecret={})
    assert found is None and REFUSED in said and "--from-file=tokens" in said
    # Whoever says the listener themselves takes tokens no less.
    listen = [{"address": "0.0.0.0:8017", "tlsTerminatedUpstream": True, "auth": ["oidc", "token"]}]
    found, said = _rendered(existingSecret={}, auth=["oidc"], config={"listen": listen})
    assert found is None and REFUSED in said
    # A Secret that is named, without which of its keys the file is.
    found, said = _rendered(existingSecret={"name": "partcad"})
    assert found is None and REFUSED in said

    found, _ = _rendered()
    assert _config(found)["auth"]["token"] == {"file": "/etc/partcad/secret/tokens"}
    found, _ = _rendered(existingSecret={}, firstToken={"acceptInLog": True})
    assert "auth" not in _config(found)
    accepted(_config(found))
    # A server that takes none is asked for none.
    issuer = {"alias": "corp", "issuer": "https://id.example.com", "audiences": ["partcad"]}
    found, said = _rendered(existingSecret={}, auth=["oidc"], config={"auth": {"oidc": [issuer]}})
    assert found is not None, said


def test_nothing_of_ours_accepts_a_token_in_a_log():
    assert yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))["firstToken"] == {"acceptInLog": False}
    for path in [*VALUES, *(SERVER / "terraform").rglob("*.tf"), *(SERVER / "terraform").rglob("*.hcl")]:
        assert "acceptInLog" not in path.read_text(encoding="utf-8"), path
