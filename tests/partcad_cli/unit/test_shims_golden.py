#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'pc render' and 'pc export' write what devel wrote: a golden table recorded from devel f134a41 (review P11).

The two are shims (docs/design/export-and-render.md, specification 3): kept
for everybody who types them, and kept *as they were*. Every review of the
layering since stage 1 found a case where they had moved - a named script's
package bringing its extension (P1), a package that only tunes a type deciding
its verb (P2), a '<package>:<type>' applying that package's exclude (P3) - and
each was found by hand. This holds them to a table instead.

The table is what devel f134a41 did with each command over the workspace in
'tests/partcad_cli/golden_shims/workspace': its exit code, the files it wrote,
by their paths relative to the workspace - not their bytes, which a release
that draws better is free to change - and every warning and error it said,
normalised ('_said'; review Q16: a warning the branch says and devel did not,
like Q6's "is no parameter of", passed a table of files alone). What a sandbox
says as it installs is not among them: which command first needs a package is
a question of the order the table runs in, and the machine's pip, not of the
command (specification 3 lets a wait be said under a shim, too). The workspace has parts, a sketch
and an assembly; 'render:' and 'export:' with a prefix, an exclude, a size,
'reproducible' and a type of its own with its own script; and packages that
implement a type, tune one, name another package's script, and declare none.

To record it again, from a checkout of devel:

    python tests/partcad_cli/unit/test_shims_golden.py --record <devel>/src \\
        tests/partcad_cli/golden_shims/devel-f134a41.json

which writes what it was recorded from, the checkout's commit and version, into
the table itself ('recorded_from'), and a test holds the file's name to it.

Every command runs in the 'none' Python sandbox - the interpreter PartCAD runs
on - so that a fresh state directory does not build a CAD sandbox from nothing;
so the test needs the CAD stack in process ('cad'). There are no raster types
in the table: a PNG needs what that interpreter may not have ('pyparsing', on
the machine it was recorded on), and the table is to hold on any machine.

Where the branch writes a file devel did not, on purpose, the entry is in
'DIFFERENCES', with the review or decision that made it so.
"""

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.join(os.path.dirname(HERE), "golden_shims")
WORKSPACE = os.path.join(GOLDEN, "workspace")
TABLE = os.path.join(GOLDEN, "devel-f134a41.json")

# Each command, as typed in the workspace's root (the package '//own').
COMMANDS = [
    # P1: a layer naming another package's script brings nothing else of it.
    "render -t svg -P //own/named plate",
    "render -t sheet -P //own/named plate",
    "render -t drawing -P //own/named plate",
    "render -t sheet -s -P //own/named skxy",
    "render -P //own/named",
    "render -e //own/impl -t svg -P //own/named plate",
    "export -t svg -P //own/named plate",
    # Q6: a key of the layer's own, given to another package's script, is handed
    # over and said nothing of; nor is a camera given on the command line.
    "render -t svg -P //own/namedkey plate",
    "render -t sheet -P //own/namedkey plate",
    "render -P //own/namedkey",
    "render -e //own/impl -t svg --view top plate",
    "render -t //own/impl2:svg --view top plate",
    # P2: a package that only tunes a type decides nothing.
    "export -e //own/tune -t svg plate",
    "export -t svg plate",
    "render -e //own/tune -t svg plate",
    # P3: '<package>:<type>' takes none of that package's exclude.
    "render -t //own/impl2:sheet -s skxy",
    "render -t //own/impl2:sheet plate",
    "render -t //own/impl2:svg plate",
    "render -e //own/impl2 -t sheet plate",
    "render -e //own/impl2 -t svg plate",
    "render -e //own/impl2 -t sheet -s skxy",
    # The root package's own types: a prefix, a size, an exclude, 'reproducible', a script of its own.
    "render -t svg plate",
    "render -t svg -s skxy",
    "render -t dxf plate",
    "render -t dxf -s skxy",
    "render -t card plate",
    "render -t card -s skxy",
    "render -t svg box",
    "export -t svg box",
    "export -t dxf plate",
    "export -t stl plate",
    "export -t step plate",
    "export -t stl box",
    # Assemblies.
    "render -t svg -a pair",
    "render -t dxf -a pair",
    "export -t stl -a pair",
    "export -t step -a pair",
    # No type: every type the package declares for the verb.
    "render plate",
    "export plate",
    "render -s skxy",
    # Packages that declare nothing, or only tune.
    "render -e //own/none -t svg plate",
    "export -e //own/none -t stl plate",
    "render -t svg -P //own/none lone",
    "render -P //own/none",
    "export -P //own/none",
    "render -P //own/tune",
    # Where a file goes.
    "render -t svg -O out plate",
    "export -t stl -O out plate",
    "render -t card -O out plate",
    # What is refused.
    "render -t svg nosuch",
    "render -t nosuchtype plate",
    "export -t nosuchtype plate",
    "render -e //own/nosuch -t svg plate",
    "render -t //own/nosuch:svg plate",
]

# Where the branch writes on purpose what devel did not: command -> (what it writes instead, why).
DIFFERENCES = {}


def _pc(src, workspace, state, args, timeout=600):
    """Run 'pc --no-ansi <args>' with the PartCAD of 'src', in 'workspace': its exit code."""
    env = dict(os.environ)
    env.update(
        PYTHONPATH=src,
        PC_TELEMETRY_TYPE="none",
        PC_INTERNAL_STATE_DIR=state,
        PC_PYTHON_SANDBOX="none",
        PC_NO_ANSI="1",
    )
    script = "import sys; from partcad_cli.click.command import cli; sys.argv = ['pc'] + sys.argv[1:]; cli()"
    completed = subprocess.run(
        [sys.executable, "-c", script, "--no-ansi", *args],
        cwd=workspace,
        env=env,
        capture_output=True,
        # What 'pc' writes to a pipe is UTF-8 everywhere ('partcad_utils.stdio_encoding'):
        # read as the locale's (cp1252 on Windows) it killed the reader thread, and
        # left 'stdout' None.
        encoding="utf-8",
        timeout=timeout,
    )
    return completed.returncode, completed.stdout + completed.stderr


# A line of the log under '--no-ansi': the time it was said, its level, the logger.
_LOGGED = re.compile(r"^(?:\S+Z )?(WARNING|ERROR|CRITICAL):(?:partcad[\w.]*:)?(.*)$")

# What a sandbox announces as it installs, which the table leaves out (see the
# module's docstring): pip's standard error quoted as a warning, and an install
# into a sandbox's base. Only the announcements: an ERROR of an install that
# failed is kept, which matching any line naming 'pip install' dropped (review
# T15 of stage 8 part B1).
_ANNOUNCED = (
    re.compile(r"^WARNING: .*-m pip install.* wrote to its standard error"),
    re.compile(r"^WARNING: .*sandbox's own environment after it was provisioned"),
)

# Any line of the log under '--no-ansi', of whatever level: what ends the lines
# that continue a warning or an error.
_ANY_LOGGED = re.compile(r"^(?:\S+Z )?[A-Z]+:")

# What click begins the lines of a usage error with.
_CLICK = ("\u256d", "\u250c", "Error:", "Usage:", "Try '", "Aborted")

# A duration a run measured - '... took 1.25s' - which differs from run to run;
# not a duration the run was told ('after 300s'), which is what it says.
_MEASURED = re.compile(r"\btook \d+(?:\.\d+)?s\b")


# The corners of click's error box: rounded, and square where rich draws the
# box it can be sure of - on Windows, which is where the rounded ones were not
# found and the error went unsaid.
_BOX_STARTS = ("\u256d", "\u250c")
_BOX_ENDS = ("\u2570", "\u2514")


def _said(output, replacements):
    """The warnings and errors in what a command said, as the table holds them.

    A logged one by its level and text, without the time, and with the lines
    that continue it; a usage error, which click draws in a box as wide as the
    terminal, as one line; and every path of the run's own (the workspace, the
    state directory, the sources) and every duration it measured by a name, so
    that the line is the same on any machine and in any temporary directory.
    """
    said = []
    box = None
    continued = False
    for raw in output.splitlines():
        line = raw.strip()
        # What click writes of a usage error ends one too: its usage line, its box.
        if continued and line and not _ANY_LOGGED.match(line) and not line.startswith(_CLICK):
            # A warning or an error said over several lines: all of it.
            said[-1] += "\n" + line
            continue
        continued = False
        if box is not None:
            if line.startswith(_BOX_ENDS):
                said.append("Error: " + " ".join(" ".join(box).split()))
                box = None
            else:
                box.append(line.strip("\u2502 "))
            continue
        if line.startswith(_BOX_STARTS) and "Error" in line:
            box = []
            continue
        logged = _LOGGED.match(line)
        if logged:
            said.append("%s: %s" % (logged.group(1), logged.group(2).strip()))
            continued = True
        elif line.startswith("Error:"):
            said.append(" ".join(line.split()))
    normalised = []
    for text in said:
        if any(announced.match(text) for announced in _ANNOUNCED):
            continue
        for here, name in replacements:
            text = text.replace(here, name)
        normalised.append(_MEASURED.sub("took <seconds>", text))
    return normalised


def _recorded_from(src):
    """What a table is recorded from: the commit of the checkout 'src' is in, and the version in it."""
    commit = subprocess.run(
        ["git", "-C", src, "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    with open(os.path.join(src, "partcad", "__init__.py"), encoding="utf-8") as f:
        version = re.search(r'__version__[^=]*=\s*"([^"]+)"', f.read()).group(1)
    return "%s (%s)" % (commit, version)


def _files(root):
    found = set()
    for where, _dirs, names in os.walk(root):
        for name in names:
            found.add(os.path.relpath(os.path.join(where, name), root).replace(os.sep, "/"))
    return found


class Workspace:
    """A copy of the golden workspace and a state directory of its own, served by one daemon for all its commands."""

    def __init__(self, src, where):
        self.src = src
        self.root = os.path.join(where, "own")
        # Not under 'where', which pytest makes too deep on macOS for a daemon's
        # socket: every command then ran without a daemon, and said more.
        # Resolved: Windows' is given in its short form (RUNNER~1), which venv warns about.
        self.state = os.path.realpath(tempfile.mkdtemp(prefix="pcg", dir=None if os.name == "nt" else "/tmp"))
        try:
            shutil.copytree(WORKSPACE, self.root)
            self.template = _files(self.root)
            # Provisioned before anything is asked of it, as far as one command
            # does: what is installed, and said, as a sandbox is made is nobody's.
            _pc(self.src, self.root, self.state, ["render", "-t", "svg", "plate"])
            self.clean()
        except BaseException:
            # Nobody has it to close, and it is not in pytest's directory.
            with contextlib.suppress(Exception):
                self.close()
            raise

    def run(self, command):
        """'{"exit", "written", "said"}' of 'command', and what it wrote taken away again, so that the next starts clean."""
        code, said = _pc(self.src, self.root, self.state, command.split())
        written = self.clean()
        replacements = [
            (os.path.realpath(self.root), "<workspace>"),
            (self.root, "<workspace>"),
            (os.path.realpath(self.state), "<state>"),
            (self.state, "<state>"),
            (os.path.realpath(self.src), "<src>"),
            (self.src, "<src>"),
        ]
        return {"exit": code, "written": written, "said": _said(said, replacements)}, said

    def clean(self):
        """Take away what a command wrote: its paths, relative to the workspace."""
        written = sorted(_files(self.root) - self.template)
        for relative in written:
            os.remove(os.path.join(self.root, relative))
        for where, dirs, _names in sorted(os.walk(self.root), reverse=True):
            relative = os.path.relpath(where, self.root)
            if (
                relative != "."
                and not os.listdir(where)
                and not any(t.startswith(relative + "/") for t in self.template)
            ):
                os.rmdir(where)
        return written

    def close(self):
        try:
            _pc(self.src, self.root, self.state, ["daemon", "stop"], timeout=120)
        finally:
            shutil.rmtree(self.state, ignore_errors=True)


def record(src, out, where):
    """Run every command with the PartCAD of 'src' and write the table to 'out'."""
    workspace = Workspace(src, where)
    table = {}
    try:
        for command in COMMANDS:
            table[command], _said = workspace.run(command)
            print(command, table[command], flush=True)
    finally:
        workspace.close()
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"recorded_from": _recorded_from(src), "commands": table}, f, indent=2, sort_keys=True)
        f.write("\n")


@pytest.fixture(scope="module")
def workspace(tmp_path_factory):
    import partcad

    src = os.path.dirname(os.path.dirname(os.path.abspath(partcad.__file__)))
    made = Workspace(src, str(tmp_path_factory.mktemp("golden")))
    yield made
    made.close()


def _table():
    with open(TABLE, encoding="utf-8") as f:
        return json.load(f)["commands"]


def test_the_table_holds_every_command_and_at_least_forty():
    table = _table()
    assert len(COMMANDS) >= 40 and len(set(COMMANDS)) == len(COMMANDS)
    assert sorted(table) == sorted(COMMANDS)
    assert all(sorted(entry) == ["exit", "said", "written"] for entry in table.values())


def test_the_table_says_what_it_was_recorded_from_and_is_named_after_it():
    """Written by '--record' from the checkout itself (Q16), never by hand: a commit and a version."""
    with open(TABLE, encoding="utf-8") as f:
        recorded_from = json.load(f)["recorded_from"]
    commit, version = re.fullmatch(r"([0-9a-f]{7}) \((\d+\.\d+\.\d+)\)", recorded_from).groups()
    assert os.path.basename(TABLE) == "devel-%s.json" % commit


def test_what_is_said_is_normalised_to_hold_on_any_machine():
    output = "\n".join(
        [
            "2026-12-16T15:55:43.318Z WARNING:partcad:'/w/own/plate.svg' took 1.25s, in /w/state/x",
            "2026-12-16T15:55:43.318Z INFO:partcad:not a warning",
            "2026-12-16T15:55:43.400Z WARNING:partcad:'python -m pip install x' wrote to its standard error: root",
            "ERROR:partcad:no time on this one",
            # Review T15 of stage 8 B1: an install that failed is kept, a
            # warning over several lines is all of it, and a duration the run
            # was told is not one it measured.
            "ERROR:partcad:'python -m pip install x' failed: No matching distribution found for x",
            "WARNING:partcad:the first line",
            "  and the second",
            "INFO:partcad:which ends it",
            "WARNING:partcad:gave up after 300s",
            " Usage: pc render [OPTIONS] [OBJECT]",
            "\u256d\u2500 Error \u2500\u2500\u256e",
            "\u2502 Unknown output file type 'x'. Known     \u2502",
            "\u2502 types: svg                              \u2502",
            "\u2570\u2500\u2500\u256f",
        ]
    )
    assert _said(output, [("/w/own", "<workspace>"), ("/w/state", "<state>")]) == [
        "WARNING: '<workspace>/plate.svg' took <seconds>, in <state>/x",
        "ERROR: no time on this one",
        "ERROR: 'python -m pip install x' failed: No matching distribution found for x",
        "WARNING: the first line\nand the second",
        "WARNING: gave up after 300s",
        "Error: Unknown output file type 'x'. Known types: svg",
    ]


@pytest.mark.cad
@pytest.mark.parametrize("command", COMMANDS)
def test_a_shim_writes_what_devel_wrote(workspace, command):
    expected = _table()[command]
    if command in DIFFERENCES:
        expected = DIFFERENCES[command][0]
    got, said = workspace.run(command)
    assert got == expected, "pc %s\n%s" % (command, said[-3000:])


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "--record":
        raise SystemExit("usage: test_shims_golden.py --record <src> <table.json>")
    with tempfile.TemporaryDirectory() as scratch:
        record(os.path.abspath(sys.argv[2]), os.path.abspath(sys.argv[3]), scratch)
