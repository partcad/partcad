#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The Terraform modules: read by Terraform, planned against clouds that are mocked, and what each machine would run.

Nothing here reaches a cloud: `terraform init` fetches the providers, and every module's `tests/` mocks them. What a
module promises is asserted there, in Terraform's own language; what cannot be said in it -- that the script a machine
starts with is one, that the server starts with the configuration in it -- is asserted here, over every machine those
tests made. `docs/design/server.md`, section 14.4, says what this leaves unproven.
"""

import base64
import contextlib
import functools
import json
import os
import re
import shutil
import subprocess

import pytest
import yaml
from deployment_harness import REPO_ROOT, SERVER, kubernetes_takes, program

TERRAFORM = SERVER / "terraform"
# The rest are what these share, and nobody's to use: their variables have no defaults.
MODULES = sorted(path.parents[1].name for path in (TERRAFORM / "modules").glob("*/tests/exposure.tftest.hcl"))
SHARED = sorted(
    path.parents[1].name for path in (TERRAFORM / "modules").glob("*/tests/*.hcl") if path.stem != "exposure.tftest"
)
CHART = SERVER / "helm" / "partcad-server"
# One of them, or several that are the same.
FLEETS = sorted(name for name in MODULES if name.endswith("-fleet"))
MACHINES = sorted([name for name in MODULES if name.endswith("-vm")] + FLEETS)
CLUSTERS = sorted(path.parent.name for path in (TERRAFORM / "modules").glob("*/cluster.tf"))
EXAMPLES = sorted(path.parent.name for path in (TERRAFORM / "examples").glob("*/main.tf"))
# The oldest that `required_version` of the modules admits, and the newest.
RELEASES = ["newest", "oldest"]
# What EC2 takes; Azure takes 64 KB and Google 256.
USER_DATA = 16384


def _terraform(release):
    if release == "opentofu":
        return program("tofu")
    if release == "oldest":
        # There is none to find on a PATH: it is the other one there.
        path = os.environ.get("PC_TEST_TERRAFORM_OLDEST")
        if not path:
            return program("terraform-oldest", "PC_TEST_TERRAFORM_OLDEST")
        return path
    return program("terraform")


@contextlib.contextmanager
def _alone(directory):
    """One at a time: Terraform's cache of providers is not for two of it at once."""
    import fcntl

    with open(directory / "lock", "w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


@pytest.fixture(scope="session")
def terraform(tmp_path_factory):
    """Run Terraform in a directory of a copy, which its working files are left in instead of the checkout."""
    plugins = REPO_ROOT / ".terraform-plugins"
    if os.environ.get("TF_PLUGIN_CACHE_DIR"):
        plugins = type(plugins)(os.environ["TF_PLUGIN_CACHE_DIR"])
    env = {key: value for key, value in os.environ.items() if not key.startswith(("TF_", "GOOGLE_", "AWS_", "ARM_"))}
    env.update(TF_PLUGIN_CACHE_DIR=str(plugins), TF_IN_AUTOMATION="1", CHECKPOINT_DISABLE="1")
    # A copy has no lock file, and without one the cache is written over instead of read -- under a provider
    # that another test is running.
    env["TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE"] = "1"

    @functools.lru_cache(maxsize=None)
    def ready(directory, release):
        """A copy of everything, with the providers of one directory of it."""
        binary = _terraform(release)
        plugins.mkdir(exist_ok=True)
        copy = tmp_path_factory.mktemp("terraform") / "terraform"
        shutil.copytree(TERRAFORM, copy, ignore=shutil.ignore_patterns(".terraform*"))
        with _alone(plugins):
            _done([binary, "init", "-backend=false", "-input=false", "-no-color"], copy / directory)
        return binary, copy / directory

    def _done(command, cwd):
        done = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, check=False, timeout=600)
        assert done.returncode == 0, "%s\n%s" % (done.stdout[-20000:], done.stderr[-20000:])
        return done.stdout

    def run(release, directory, *arguments):
        binary, cwd = ready(directory, release)
        return _done([binary, *arguments], cwd)

    return run


def test_every_file_is_as_terraform_writes_one():
    done = subprocess.run(
        [program("terraform"), "fmt", "-check", "-diff", "-recursive", str(TERRAFORM)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stdout


def test_every_module_has_its_example_and_its_tests():
    assert EXAMPLES == MODULES
    assert [name for name in MODULES if name not in MACHINES + CLUSTERS] == ["aws-ecs"]
    assert FLEETS == ["aws-fleet", "azure-fleet", "gcp-fleet"]
    for name in MODULES:
        assert list((TERRAFORM / "modules" / name / "tests").glob("*.tftest.hcl")), name
        assert (SERVER / "tests" / "live" / (name + ".sh")).stat().st_mode & 0o111, name


def test_a_module_runs_the_release_it_is_of():
    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.10, where the whole repository's run reaches this too
        import tomli as tomllib

    bumped = tomllib.loads((REPO_ROOT / "dev-tools" / "bumpversion.toml").read_text(encoding="utf-8"))["tool"][
        "bumpversion"
    ]
    files = {entry["filename"]: entry for entry in bumped["files"] if "filename" in entry}
    commons = {}
    for name in MODULES:
        path = TERRAFORM / "modules" / name / "common.tf"
        entry = files[str(path.relative_to(REPO_ROOT))]
        commons[name] = path.read_text(encoding="utf-8")
        assert commons[name].count(entry["search"].format(current_version=bumped["current_version"])) == 1, name
    # The same variables, by the same names: `docs/design/server.md`, section 13.
    assert len(set(commons.values())) == 1
    for shared, names in (("cluster.tf", CLUSTERS), ("fleet.tf", FLEETS)):
        assert len({(TERRAFORM / "modules" / name / shared).read_text(encoding="utf-8") for name in names}) == 1


@pytest.mark.parametrize("release", RELEASES)
@pytest.mark.parametrize("name", EXAMPLES)
def test_an_example_is_one(name, release, terraform):
    """The module with it, as whoever uses it has it: given its variables, and nothing else."""
    terraform(release, "examples/%s" % name, "validate", "-no-color")


@pytest.mark.parametrize("name", sorted([*MODULES, *SHARED]))
def test_opentofu_takes_it_too(name, terraform):
    """With the tests of the module in it. What is made of them is asked of Terraform's own above."""
    terraform("opentofu", "modules/%s" % name, "validate", "-no-color")
    said = terraform("opentofu", "modules/%s" % name, "test", "-no-color")
    assert "Success!" in said and " 0 failed" in said


def _run(terraform, release, name):
    said = terraform(release, "modules/%s" % name, "test", "-json", "-verbose")
    lines = [json.loads(line) for line in said.splitlines() if line.startswith("{")]
    summary = [line["test_summary"] for line in lines if line["type"] == "test_summary"][0]
    assert summary["status"] == "pass" and summary["passed"] > 0 and not summary["failed"] and not summary["skipped"]
    return {line["@testrun"]: line["test_state"] for line in lines if line["type"] == "test_state"}


def _resources(module):
    yield from module.get("resources", ())
    for child in module.get("child_modules", ()):
        yield from _resources(child)


def _script(state):
    """What the machine of a state is told to run."""
    for resource in _resources(state["root_module"]):
        values = resource["values"]
        if resource["type"] == "aws_instance":
            return values["user_data"]
        if resource["type"] == "aws_launch_template":
            return base64.b64decode(values["user_data"]).decode("utf-8")
        if resource["type"] == "azurerm_orchestrated_virtual_machine_scale_set":
            return base64.b64decode(values["os_profile"][0]["custom_data"]).decode("utf-8")
        if resource["type"] == "azurerm_linux_virtual_machine":
            return base64.b64decode(values["custom_data"]).decode("utf-8")
        if resource["type"] == "google_compute_instance_template":
            return values["metadata"]["startup-script"]
    raise AssertionError("there is no machine")


def _written(script, path):
    """What a script writes to a file, which it has as base64."""
    found = re.search(r"^echo '([A-Za-z0-9+/=]*)' \| base64 -d >\"?%s\"?$" % re.escape(path), script, re.MULTILINE)
    assert found, path
    return base64.b64decode(found.group(1)).decode("utf-8")


def _inbound(state):
    """Every way in to the machine of a state, whatever resource says it: the port, and from where."""
    for resource in _resources(state["root_module"]):
        kind, values = resource["type"], resource["values"]
        if kind == "google_compute_firewall" and values.get("direction") != "EGRESS":
            for allowed in values["allow"]:
                for port in allowed["ports"] or ["*"]:
                    yield port, ",".join(sorted(values["source_ranges"] or ["*"]))
        elif kind == "azurerm_network_security_rule" and (values["access"], values["direction"]) == (
            "Allow",
            "Inbound",
        ):
            yield values["destination_port_range"], values["source_address_prefix"]
        elif kind in ("aws_vpc_security_group_ingress_rule", "aws_security_group_rule"):
            yield str(values.get("from_port")), str(values.get("cidr_ipv4"))
        elif kind == "aws_security_group":
            assert not values.get("ingress"), "a rule of the group's own"


# What `exposure = "none"` lets in, whole: specification 37.
NONE = {
    "aws-vm": [],
    "azure-vm": [("22", "10.80.1.0/26")],
    "gcp-vm": [("22", "35.235.240.0/20")],
}


# A resource or an attribute that would put a credential of the server's into Terraform's state.
SECRETS = re.compile(
    r"\b(random_password|random_bytes|random_id|tls_private_key|azuread_application_password"
    r"|google_secret_manager_secret_version|aws_secretsmanager_secret_version|azurerm_key_vault_secret"
    r"|kubernetes_secret\w*|google_iap_client|admin_password|secret_string|secret_data"
    # What a cloud says of a cluster has a key to it, or is one.
    r"|google_client_config|google_container_cluster|aws_eks_cluster_auth|azurerm_kubernetes_cluster\w*|access_token)\b"
)


def test_no_module_makes_or_reads_a_credential():
    """Specification 38, of the modules' own text: neither made in one, nor looked up into the state from a store."""
    for path in (TERRAFORM).rglob("*.tf"):
        text = "\n".join(line.split("#")[0] for line in path.read_text(encoding="utf-8").splitlines())
        assert not SECRETS.search(text), path


# What anybody may be granted by these modules, whole: specification 62. An action and what it is granted on, as
# Amazon's policies say it; a role, and what it is granted on or under, as the other two do.
GRANTS = [
    r"attached arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore",
    # Of its own group: that it is ready, and that it has finished.
    r"autoscaling:CompleteLifecycleAction arn:aws:autoscaling:[\w-]+:\d+:autoScalingGroup:\*:autoScalingGroupName/cad",
    # The secret of the first token, which a machine writes, and the task's tokens, which whoever starts it reads.
    r"secretsmanager:(PutSecretValue|GetSecretValue) arn:aws:secretsmanager:[\w:/-]+",
    r"roles/secretmanager.secretVersionAdder partcad-token",
    r"roles/secretmanager.secretAccessor cad-(tokens|config)",
    r"Key Vault Secrets (Officer|User) \S+/vaults/partcad-1",
    # One secret each, and never the vault: the tokens, the machines' configuration, the gateway's certificate.
    r"Key Vault Secrets User \S+/vaults/cad-vault/secrets/cad-(tokens|config|example-com)",
    r"Virtual Machine Administrator Login \S+/virtualMachines/partcad",
    r"logs:(CreateLogStream|PutLogEvents) \S+:\*",
    r"roles/logging.logWriter the project",
    r"projects/example/roles/(partcad|cad)_server_backend the project",
    r"roles/iam.workloadIdentityUser \S+/partcad-server@example.iam.gserviceaccount.com",
    r"roles/iap.httpsResourceAccessor \S+",
    # The cache, under its prefix; a listing names its bucket.
    r"s3:(GetObject|PutObject) arn:aws:s3:::[\w-]+/(partcad|cad)/\*",
    r"s3:ListBucket arn:aws:s3:::[\w-]+",
    r"roles/storage.object(User|Viewer) .+/buckets/[\w-]+/objects/(partcad|cad)/\"\)",
    r"Storage Blob Data (Contributor|Reader) \S+/containers/cache .+ StringStartsWith '(partcad|cad)/'\)\)",
]


def _grants(state):
    """What the resources of a state let anybody do."""
    for resource in _resources(state["root_module"]):
        kind, values = resource["type"], resource["values"]
        if kind == "aws_iam_role_policy":
            for statement in json.loads(values["policy"])["Statement"]:
                assert statement["Effect"] == "Allow" and set(statement) <= {
                    "Effect",
                    "Action",
                    "Resource",
                    "Condition",
                }
                for action in statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]]:
                    named = statement["Resource"]
                    for on in named if isinstance(named, list) else [named]:
                        yield "%s %s" % (action, on)
        elif kind == "aws_iam_role_policy_attachment":
            yield "attached " + values["policy_arn"]
        elif kind.startswith("google_") and "_iam_" in kind and "role" in values:
            on = values.get("secret_id") or values.get("service_account_id") or values.get("web_backend_service")
            under = " ".join(one["expression"] for one in values.get("condition") or ())
            yield "%s %s" % (values["role"], under or on or "the project")
        elif kind == "azurerm_role_assignment":
            yield " ".join(filter(None, (values["role_definition_name"], values["scope"], values.get("condition"))))
        else:
            assert not re.search(r"_iam_(user|group|policy$|binding$)|_role_policy|_access_policy", kind) or kind in (
                "google_iap_web_backend_service_iam_binding",
            ), kind


@pytest.mark.parametrize("name", MODULES)
def test_nobody_is_granted_more_than_this(name, terraform):
    """Specification 62: who the server is, and who reads its cache, may do what is listed here and nothing else."""
    seen = 0
    for run, state in _run(terraform, "newest", name).items():
        for grant in _grants(state):
            seen += 1
            assert any(re.fullmatch(one, grant) for one in GRANTS), "%s: %s" % (run, grant)
    assert seen


@pytest.mark.parametrize("release", RELEASES)
@pytest.mark.parametrize("name", MACHINES)
def test_what_a_module_promises_and_what_its_machine_runs(name, release, terraform, accepted, tmp_path):
    """Specifications 37 to 39, in the module's `tests/`, and over every machine they make: the script and the server."""
    states = _run(terraform, release, name)
    if name in NONE:
        (nobody,) = [state for run, state in states.items() if run.startswith("nobody_reaches_it")]
        assert list(_inbound(nobody)) == NONE[name]
    shellcheck = program("shellcheck")
    for run, state in states.items():
        script = _script(state)
        path = tmp_path / (run + ".sh")
        path.write_text(script, encoding="utf-8")
        done = subprocess.run([shellcheck, str(path)], capture_output=True, text=True, check=False, timeout=60)
        assert done.returncode == 0, "%s: %s" % (run, done.stdout)
        assert len(script.encode("utf-8")) <= USER_DATA

        config = _written(script, "$CONFIG")
        accepted(config.replace("@IAP_AUDIENCE@", "/projects/1/global/backendServices/1"))
        # A caller is asked who they are whatever stands in front.
        config = yaml.safe_load(config)
        for listener in config["listen"]:
            assert listener["auth"], run
        # Specification 70: one of several is told nothing by anybody that the others are not.
        spaces = config["workspaces"]
        fleet = name in FLEETS
        assert bool(spaces.get("fixed")) == fleet and all(one.get("readOnly", False) == fleet for one in spaces["list"])
        assert ("pc server token add" in script) == (
            not fleet and any("token" in listener["auth"] for listener in config["listen"])
        ), run

        # Specification 62: the server is on the machine's network, where it can ask who it is, for its cache and for
        # nothing else, and what a container may ask is refused unless the module was told otherwise.
        served = re.search(r"^ExecStart=.* --name partcad-server .*$", script, re.MULTILINE).group(0)
        cached = "PC_CACHE_BUCKET=" in _written(script, "/etc/partcad/environment")
        assert ("--network host" in served) == cached and ("--publish" in served) != cached, run
        assert "\nExecStartPre=/usr/local/sbin/partcad-no-identity\n" in script, run
        assert script.count("--network host") == cached + ("partcad-caddy" in script), run

        # The machine's network is the server's then, and it listens where it was published at and nowhere wider: on the
        # machine itself, but where a load balancer comes to it. Nothing else of it listens at all.
        [listener] = config["listen"]
        reached = "0.0.0.0" if fleet or "partcad-caddy" not in script and "trustedProxies" in listener else "127.0.0.1"
        assert (listener["address"] if cached else served.split("--publish ")[1].split()[0]).startswith(
            reached + ":8017"
        ), run
        assert cached or listener["address"] == "0.0.0.0:8017"
        assert config["diagnostics"]["listen"] is None

        # Specification 38: the token is made on the machine, and what is known here is where it goes.
        assert not re.search(r"\bpc_[0-9a-f]{12}_", json.dumps(state)), run
        assert "set -x" not in script


@pytest.mark.parametrize("release", RELEASES)
@pytest.mark.parametrize("name", SHARED)
def test_what_modules_share_holds_by_itself(name, release, terraform):
    assert _run(terraform, release, name)


@pytest.mark.parametrize("release", RELEASES)
@pytest.mark.parametrize("name", CLUSTERS)
def test_what_a_module_promises_and_what_its_cluster_is_given(name, release, terraform, accepted, tmp_path):
    """Specification 39, in the module's `tests/`, and over every installation: the chart takes its values, Kubernetes takes
    what the chart makes of them, and a server starts with the configuration in it."""
    states = _run(terraform, release, name)
    assert states
    for run, state in states.items():
        (installed,) = [one["values"] for one in _resources(state["root_module"]) if one["type"] == "helm_release"]
        files = []
        for index, values in enumerate(installed["values"]):
            files.append(tmp_path / ("%s-%d.yaml" % (run, index)))
            files[-1].write_text(values, encoding="utf-8")
        done = subprocess.run(
            [program("helm"), "template", installed["name"], str(CHART), "--namespace", installed["namespace"]]
            + ["--values=%s" % path for path in files],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        assert done.returncode == 0, "%s: %s" % (run, done.stderr)
        kubernetes_takes(done.stdout, tmp_path)
        found = [document for document in yaml.safe_load_all(done.stdout) if document]
        kinds = [document["kind"] for document in found]
        assert "Secret" not in kinds and kinds.count("StatefulSet") == 1, run
        (config,) = [document["data"]["server.yaml"] for document in found if document["kind"] == "ConfigMap"]
        # The certificate is a Secret's, mounted beside the configuration.
        accepted(config.replace("/etc/partcad/tls/", "/etc/partcad/"))
        # A route or an ingress leads to the server by its name, and a policy to its Service.
        (service,) = [document["metadata"]["name"] for document in found if document["kind"] == "Service"]
        for document in found:
            target = document.get("spec", {}).get("targetRef", {})
            if target.get("kind") == "Service":
                assert target["name"] == service, run
        assert not re.search(r"\bpc_[0-9a-f]{12}_", json.dumps(state)), run


@pytest.mark.parametrize("release", RELEASES)
def test_what_fargate_is_told_to_run(release, terraform, accepted, tmp_path):
    """Specifications 38 and 39, in the module's `tests/`; and the task, whose files are made of its environment."""
    states = _run(terraform, release, "aws-ecs")
    for run, state in states.items():
        (task,) = [
            one["values"] for one in _resources(state["root_module"]) if one["type"] == "aws_ecs_task_definition"
        ]
        (container,) = json.loads(task["container_definitions"])
        environment = {one["name"]: one["value"] for one in container["environment"]}
        accepted(
            base64.b64decode(environment["PARTCAD_SERVER_YAML"]).decode("utf-8").replace("/tmp/partcad", str(tmp_path))
        )
        assert container["user"] == "1000:1000", run

        # The script, with a server that says what it was given.
        shell, option, script = container["command"]
        path = tmp_path / (run + ".sh")
        path.write_text(script, encoding="utf-8")
        done = subprocess.run(
            [program("shellcheck"), "--shell=sh", str(path)], capture_output=True, text=True, check=False
        )
        assert done.returncode == 0, "%s: %s" % (run, done.stdout)
        programs = tmp_path / "bin"
        programs.mkdir(exist_ok=True)
        server = programs / "partcad-json-rpc"
        server.write_text(
            '#!/bin/sh\n[ "$1 $2" = "--http --config" ] || exit 9\n'
            'env; cat "$3"; echo; cat "${3%/*}/tokens" 2>/dev/null || echo none\n',
            encoding="utf-8",
        )
        server.chmod(0o755)
        tokens = "# id, hash\n0123456789ab feed"
        done = subprocess.run(
            [shell, option, script.replace("/tmp/partcad", str(tmp_path / run))],
            env={**environment, "PATH": "%s:%s" % (programs, os.environ["PATH"])}
            | ({"PARTCAD_TOKENS": tokens} if container["secrets"] else {}),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        assert done.returncode == 0, done.stderr
        assert "tlsTerminatedUpstream" in done.stdout and "PARTCAD_" not in done.stdout, run
        assert done.stdout.endswith(tokens + "\n" if container["secrets"] else "none\n"), run
        assert (tmp_path / run).stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("name", ["azure-vm", "gcp-vm"])
def test_caddy_answers_in_the_clear_with_the_way_to_443_alone(name, terraform):
    """Port 80 of `azure-vm` is open to everybody for the proof of a certificate. A site of Caddy's that is a name, and
    no more, is served on 443, with its proof and a redirect on 80 made by Caddy itself: so there is that one site, and
    nothing in the file has the server behind another address."""
    seen = 0
    for run, state in _run(terraform, "newest", name).items():
        script = _script(state)
        if "partcad-caddy" not in script:
            continue
        seen += 1
        lines = _written(script, "/etc/caddy/Caddyfile").splitlines()
        sites = [line for line in lines if line and not line[0].isspace() and line != "}"]
        assert len(sites) == 1 and re.fullmatch(r"partcad\.(corp\.)?example\.com \{", sites[0]), run
        inside = [line.strip() for line in lines if line.startswith("\t")]
        assert inside in (["reverse_proxy 127.0.0.1:8017"], ["tls internal", "reverse_proxy 127.0.0.1:8017"]), run
        assert "auto_https" not in script, run
    assert seen


# What answers for `curl`, `aws` and `sleep`: it writes down what it was asked, and what it was handed.
PROGRAM = """#!/bin/bash
printf '%s\\n' "${0##*/} $*" >>"$ASKED"
case "$*" in
  *instance/service-accounts*|*metadata/identity*) echo '{"access_token": "the-machine-s", "expires_in": 3599}'; exit 0 ;;
esac
[ "${0##*/}" = sleep ] && exit 0
# The right to write is not known yet, the first time.
[ -e "$ASKED.again" ] || { touch "$ASKED.again"; [ -n "$RETRIES" ] || exit 1; }
for one in "$@"; do
  case "$one" in
    @/*) cat "${one#@}" ;;
    /dev/fd/*) cat "$one" ;;
    file:///dev/stdin) cat ;;
  esac
done >>"$HANDED"
"""


@pytest.mark.parametrize("name", [name for name in MACHINES if name not in FLEETS])
def test_the_token_goes_to_the_store_and_is_nobody_s_to_see(name, terraform, tmp_path):
    """Specification 38, on the machine: it is in no argument of a program, and it arrives, once the machine may."""
    script = next(iter(_run(terraform, "newest", name).values()))
    found = re.search(r"^publish_token\(\) \{\n.*?^\}$", _script(script), re.MULTILINE | re.DOTALL)
    assert found
    programs = tmp_path / "bin"
    programs.mkdir()
    for one in ("curl", "aws", "sleep"):
        (programs / one).write_text(PROGRAM, encoding="utf-8")
        (programs / one).chmod(0o755)
    asked, handed = tmp_path / "asked", tmp_path / "handed"
    token = "pc_0123456789ab_Not-a_token"
    done = subprocess.run(
        ["bash", "-c", "set -euo pipefail\n%s\nif publish_token; then exit 0; fi; exit 7" % found.group(0)],
        input=token + "\n",
        # `curl` tries again by itself where the script leaves that to it.
        env={
            "PATH": "%s:%s" % (programs, os.environ["PATH"]),
            "ASKED": str(asked),
            "HANDED": str(handed),
            "RETRIES": "itself" if "--retry" in found.group(0) else "",
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0 and not done.stdout and not done.stderr, done.stdout + done.stderr
    said = asked.read_text(encoding="utf-8")
    assert token not in said and "the-machine-s" not in said, said
    arrived = handed.read_text(encoding="utf-8")
    payload = re.search(r'"data":"([^"]+)"', arrived)
    assert token in (base64.b64decode(payload.group(1)).decode("utf-8") if payload else arrived)


def _program_of(script, name):
    """A script that a machine writes for itself, out of the one it starts with."""
    found = re.search(r"^cat >/usr/local/sbin/%s <<'(\w+)'\n(.*?)^\1$" % name, script, re.MULTILINE | re.DOTALL)
    return found and found.group(2)


# What answers for every program such a script runs. `systemctl` takes its time, as a server that finishes does.
MEMBER = """#!/bin/bash
name="${0##*/}"
[ "$name" = systemctl ] && /bin/sleep 0.5
printf '%s %s\\n' "$name" "$*" >>"$ASKED"
case "$name $*" in
  "curl "*target-lifecycle-state*) [ -e "$ASKED.told" ] && printf Terminated || { touch "$ASKED.told"; printf InService; } ;;
  "curl "*scheduledevents*)
    if [ -e "$ASKED.told" ]; then
      printf '{"Events":[{"EventId":"E-1","EventType":"Terminate","EventStatus":"Scheduled","Resources":["%s"]}]}' "$NAME"
    else touch "$ASKED.told"; printf '{"Events":[]}'; fi ;;
  "curl "*compute/name*) printf '%s' "$NAME" ;;
  "curl "*) printf 'i-0123' ;;
  # It is not waiting for the machine yet, the first time.
  "aws "*) [ -e "$ASKED.waits" ] || { touch "$ASKED.waits"; exit 1; } ;;
esac
"""


def _as_a_member(script, tmp_path, *arguments, **more):
    programs, asked = tmp_path / "bin", tmp_path / "asked"
    programs.mkdir()
    for one in ("curl", "aws", "sleep", "systemctl", "chown"):
        (programs / one).write_text(MEMBER, encoding="utf-8")
        (programs / one).chmod(0o755)
    path = tmp_path / "program.sh"
    path.write_text(script, encoding="utf-8")
    env = {"PATH": "%s:%s" % (programs, os.environ["PATH"]), "ASKED": str(asked), "NAME": "cad_1", **more}
    done = subprocess.run(["bash", str(path), *arguments], env=env, capture_output=True, text=True, timeout=60)
    said = asked.read_text(encoding="utf-8").splitlines() if asked.exists() else []
    return done, [line for line in said if not line.startswith("sleep")]


@pytest.mark.parametrize("name", FLEETS)
def test_a_machine_that_is_to_go_stops_its_server_and_then_says_so(name, terraform, tmp_path):
    """Specification 71, with stand-ins for the machine's programs."""
    states = _run(terraform, "newest", name)
    script = _script(next(iter(states.values())))
    leaving = _program_of(script, "partcad-leaving")
    if name == "gcp-fleet":
        # Nobody tells a machine there: the load balancer lets go of it first, and then it is shut down,
        # which stops the server as any shutdown does.
        assert leaving is None and "partcad-leaving" not in script
        return
    done, asked = _as_a_member(leaving, tmp_path)
    assert done.returncode == 0, done.stderr
    [stopped] = [index for index, line in enumerate(asked) if line == "systemctl stop partcad-server"]
    # Not before it was told, and nobody is told before the server has stopped.
    before, after = asked[:stopped], asked[stopped + 1 :]
    assert len([line for line in before if "lifecycle-state" in line or "scheduledevents" in line]) == 2
    told = [line for line in asked if "complete-lifecycle-action" in line or "StartRequests" in line]
    assert told and all(line in after for line in told)
    # And until it is heard.
    assert len(told) == (2 if name == "aws-fleet" else 1)


@pytest.mark.parametrize("name", FLEETS)
def test_a_machine_keeps_the_secrets_it_had_where_it_cannot_have_new_ones(name, terraform, tmp_path):
    states = _run(terraform, "newest", name)
    scripts = []
    for state in states.values():
        try:
            scripts.append(_script(state))
        except AssertionError:
            # A run that was to be refused has no machine.
            continue
    # Whichever of the two secrets there is, it is looked at again.
    fetching = [script for script in scripts if "partcad-secrets" in script]
    assert any("\nconfig() {" in script and "\ntokens() {" not in script for script in fetching) or name == "aws-fleet"
    assert fetching and all("systemctl enable --now partcad-secrets.timer" in script for script in fetching)
    fetch = _program_of(scripts[0], "partcad-secrets")
    kept = tmp_path / "tokens"
    fetch = fetch.replace("/var/lib/partcad/state/server/tokens", str(kept))
    body = re.search(r"^tokens\(\) \{\n.*?^\}$", fetch, re.MULTILINE | re.DOTALL).group(0)

    def run(number, said):
        directory = tmp_path / str(number)
        directory.mkdir()
        return _as_a_member(fetch.replace(body, "tokens() { %s; }" % said), directory)

    done, asked = run(1, "echo one; echo two")
    assert done.returncode == 0 and kept.read_text(encoding="utf-8") == "one\ntwo\n", done.stderr
    assert kept.stat().st_mode & 0o777 == 0o400 and asked == ["chown 1000:1000 %s.new" % kept]
    # The same is not written again, and what is not there is not taken for no tokens.
    assert run(2, "echo one; echo two")[1] == []
    for number, said in ((3, "return 1"), (4, "true")):
        done, _ = run(number, said)
        assert done.returncode == 1 and "tokens could not be fetched" in done.stderr
        assert kept.read_text(encoding="utf-8") == "one\ntwo\n"
    assert run(5, "echo three")[0].returncode == 0 and kept.read_text(encoding="utf-8") == "three\n"


@pytest.mark.parametrize("path", sorted((SERVER / "tests" / "live").glob("*.sh")), ids=lambda path: path.name)
def test_a_script_for_a_real_account_asks_first(path):
    """They are read here and never run: each makes things for money, and says so before it does."""
    done = subprocess.run(
        [program("shellcheck"), "--external-sources", str(path)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stdout
    if path.name in ("common.sh", "cluster.sh"):
        return
    env = {key: value for key, value in os.environ.items() if key != "PC_TEST_SERVER_LIVE"}
    done = subprocess.run(["bash", str(path)], env=env, capture_output=True, text=True, check=False, timeout=60)
    assert done.returncode == 2 and "in-my-own-account" in done.stderr
