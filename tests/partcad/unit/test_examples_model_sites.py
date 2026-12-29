#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the CI sweeps of 'examples/' build is fetched from nobody's website.

'pc qual test -r --fast-only' and 'pc render -r --fast-only' over 'examples/'
are required checks of every pull request. A part whose 'source:' is a model in
a '//pub/collection/' package is fetched, when it is built, from somebody
else's site - Printables, NVIDIA's bucket, ... - which can change what it hands
out from one day to the next. On 2026-12-08 Printables began asking anybody not
signed in for a human check before a download; the two estates' landscapes
declared the tree's look as an alias of a Printables model, the sweep built it,
and every pull request failed on a site PartCAD does not run.

So an object the sweeps build may not reach into '//pub/collection/'. One that
does says it is not built by a run over its package - 'finalized: false', which
is what a landscape's look says, or, for an assembly or a scene, a 'timeout:',
which '--fast-only' passes over - and a canary in the plugin's own repository is
what watches the site. A 'visual:' is not looked at: it is drawn only in a
picture, and drawn as the part itself when it cannot be had ('partcad.visual').

Read from the files and nothing else: no package is loaded and nothing fetched.
"""

import re
from pathlib import Path

import pytest
import yaml

EXAMPLES = Path(__file__).resolve().parents[3] / "examples"

MODEL_SITES = "//pub/collection/"
KINDS = {"parts": "part", "assemblies": "assembly", "sketches": "sketch", "interfaces": "interface", "scenes": "scene"}
# What a link of an ASSY file names another object or package with ('visual' is not among them).
LINK = re.compile(
    r"""^\s*-?\s*(part|assembly|scene|package|source|sketch|interface)\s*:\s*["']?(//pub/collection/\S*)"""
)


def _packages():
    return sorted(EXAMPLES.glob("**/partcad.yaml"))


def _left_out(kind, config):
    """Whether a sweep with '--fast-only' passes over this declaration without building it."""
    if config.get("finalized") is False:
        return True
    return kind in ("assemblies", "scenes") and config.get("timeout") is not None


def _reached(package_dir, kind, name, config):
    """The '//pub/collection/' references building this declaration fetches, as 'file:line: reference'."""
    found = []
    source = config.get("source")
    if isinstance(source, str) and source.startswith(MODEL_SITES):
        found.append("%s: source %s" % (package_dir / "partcad.yaml", source))
    if kind in ("assemblies", "scenes") and config.get("type", "assy") == "assy":
        path = package_dir / (config.get("path") or "%s.assy" % name)
        if path.is_file():
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                match = LINK.match(line)
                if match:
                    found.append("%s:%d: %s %s" % (path, number, match.group(1), match.group(2)))
    return found


def test_the_examples_are_there():
    assert len(_packages()) > 20


@pytest.mark.parametrize("package", _packages(), ids=lambda p: str(p.parent.relative_to(EXAMPLES)) or ".")
def test_nothing_a_sweep_builds_is_fetched_from_a_model_site(package):
    declared = yaml.safe_load(package.read_text(encoding="utf-8")) or {}
    offending = []
    for kind, one in KINDS.items():
        for name, config in (declared.get(kind) or {}).items():
            if not isinstance(config, dict) or _left_out(kind, config):
                continue
            offending += ["%s '%s': %s" % (one, name, where) for where in _reached(package.parent, kind, name, config)]
    assert not offending, (
        "These are built by the examples' CI sweeps and fetched from a model site, which can refuse them and fail "
        "every pull request. Say 'finalized: false' on what only a picture needs (a landscape's look), or a "
        "'timeout:' on a slow assembly or scene, or use a model of the example's own:\n  " + "\n  ".join(offending)
    )


def test_the_rule_finds_what_failed_ci_on_2026_12_08(tmp_path):
    """The landscapes as they were declared then, and as the helper writes them now."""
    then = {"type": "alias", "source": "//pub/collection/printables/models:556482", "private": True}
    assert _reached(tmp_path, "parts", "tree-look", then)
    assert not _left_out("parts", then)
    now = dict(then, finalized=False)
    assert _left_out("parts", now)
    (tmp_path / "landscape.assy").write_text("links:\n  - part: //pub/collection/openusd/nvidia/assets/x:y\n")
    assert _reached(tmp_path, "scenes", "landscape", {"type": "assy"})
    assert _left_out("scenes", {"type": "assy", "timeout": 1800})
