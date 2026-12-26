#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The server's own judgement of a configuration, for the tests of whatever writes one."""

import os
import sys

import pytest
from deployment_harness import REPO_ROOT


@pytest.fixture
def accepted(tmp_path):
    """Whether a server starts with a configuration: `partcad-json-rpc --http --check`, with the files it names there.

    A deployment's `/etc/partcad` is made here, with certificates in it, since a certificate that cannot be read is one
    of the things a server does not start with.
    """
    import subprocess

    import yaml

    # As the server's own tests make them.
    from issuer_harness import certificate

    etc = tmp_path / "etc"
    etc.mkdir()
    authority = certificate(str(etc), "clients-ca", ca=True)
    certificate(str(etc), "tls", authority)

    def check(config, environ=None):
        text = config if isinstance(config, str) else yaml.safe_dump(config)
        path = etc / "server.yaml"
        path.write_text(text.replace("/etc/partcad/", str(etc) + "/"), encoding="utf-8")
        env = {key: value for key, value in os.environ.items() if not key.startswith("PC_")}
        env.update(environ or {}, PYTHONPATH=str(REPO_ROOT / "src"), HOME=str(tmp_path))
        done = subprocess.run(
            [sys.executable, "-m", "partcad_service_json_rpc", "--http", "--check", "--config", str(path)]
            + ["--internal-state-dir", str(tmp_path / "state")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        assert done.returncode == 0, "%s\n%s" % (done.stderr, text)
        assert "a server starts with this" in done.stdout

    return check
