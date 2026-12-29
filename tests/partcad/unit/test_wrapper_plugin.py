#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a repository plugin's wrapper hands back when the plugin answers with nothing.

A model site that refuses a file says why, through PartCAD's toolkit for such
plugins ('plugin_models.serve'), and the wrapper hands that back beside the
answer as 'error'. Without it the reason reached the user only as a warning,
and the error that ended the command said only "the plugin did not provide the
file" -- which is how Printables' human check for anonymous downloads read in
CI. Run as a real subprocess, the way a sandbox runs it, with a plugin script
that imports the toolkit the way every model-site plugin does.
"""

import json
import os
import subprocess
import sys
import textwrap

import pytest

from partcad import wrapper as pc_wrapper

WRAPPERS = os.path.dirname(pc_wrapper.get("plugin.py"))

PLUGIN = textwrap.dedent("""
    import plugin_models as rm


    class Site(rm.Site):
        NAME = "test"
        TITLE = "Test"
        URL = "https://example.com"
        DESC = "A stand-in"

        def get(self, key):
            if key == "files/1/clip.stl":
                raise rm.NeedsCredentials("test: clip.stl of model 1 takes a login: run 'pc login'")
            if key == "files/1/missing.stl":
                return None
            return "Y2xpcA=="


    if __name__ == "get":
        output = {"result": rm.serve(Site(request), request["key"])}  # noqa: F821
    else:
        output = {}
    """)


def _ask(tmp_path, key):
    return _run(tmp_path, PLUGIN, {"api": "get", "key": key})


def _run(tmp_path, script, request):
    sys.path.insert(0, WRAPPERS)
    try:
        import ocp_serialize
    finally:
        sys.path.remove(WRAPPERS)
    plugin = tmp_path / "test_repo.py"
    plugin.write_text(script)
    finished = subprocess.run(
        [sys.executable, os.path.join(WRAPPERS, "wrapper_plugin.py"), str(plugin), str(tmp_path)],
        input=ocp_serialize.dumps(request).encode("utf-8"),
        capture_output=True,
    )
    assert finished.returncode == 0, finished.stderr
    return json.loads(finished.stdout), finished.stderr.decode()


def test_what_the_site_said_is_handed_back_with_the_nothing(tmp_path):
    answer, stderr = _ask(tmp_path, "files/1/clip.stl")
    assert answer["result"] is None
    assert answer["error"] == {
        "kind": "NeedsCredentials",
        "message": "test: clip.stl of model 1 takes a login: run 'pc login'",
    }
    # Still said as it was, for a PartCAD that does not read 'error'.
    assert "takes a login" in stderr


@pytest.mark.parametrize("key", ["files/1/other.stl", "files/1/missing.stl"])
def test_an_answer_or_a_plain_nothing_carries_no_error(tmp_path, key):
    answer, _ = _ask(tmp_path, key)
    assert "error" not in answer


@pytest.mark.parametrize(
    "script",
    [
        'raise Exception("Unknown API: {}".format(__name__))',
        "raise RuntimeError(\"shelves: unknown api '%s'\" % __name__)",
        'raise Exception("Unknown API")',
        "raise NotImplementedError()",
        'if __name__ == "avail":\n    output = {"available": True}\n',
    ],
)
def test_a_provider_with_no_open_has_nothing_to_open_and_did_not_fail(tmp_path, script):
    """'open' is optional, and every provider written before it is one that lacks it."""
    answer, stderr = _run(tmp_path, script, {"api": "open"})
    assert not answer.get("url") and not answer.get("message") and "exception" not in answer
    assert "nknown" not in stderr


def test_open_that_needs_credentials_asks_for_a_login(tmp_path):
    script = "import plugin_models as rm\nraise rm.NeedsCredentials('no key: pc login')\n"
    assert _run(tmp_path, script, {"api": "open"})[0] == {"login": "no key: pc login"}


def test_a_login_is_asked_for_whatever_words_it_is_asked_in(tmp_path):
    script = "import plugin_models as rm\nraise rm.NeedsCredentials('unknown api: open one first')\n"
    assert _run(tmp_path, script, {"api": "open"})[0] == {"login": "unknown api: open one first"}


@pytest.mark.parametrize("why", ["the server is down", "Unknown API key"])
def test_open_that_failed_is_a_failure(tmp_path, why):
    answer, stderr = _run(tmp_path, "raise RuntimeError(%r)\n" % why, {"api": "open"})
    assert why in stderr and "exception" in answer
    assert "login" not in answer and "url" not in answer
