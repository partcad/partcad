#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Measure the scripts PartCAD runs in its sandboxes, for the CI jobs that run them.

  `prepare`  Make the directory `PC_SANDBOX_COVERAGE` is to name: the hook from
             `dev-tools/coverage-sandbox`, a configuration, and coverage.py for
             every Python a sandbox may run. Put it under `/tmp`, which the
             `docker` sandbox mounts whatever `$HOME` a test has.

  `collect`  Combine what the sandboxes left there into one data file beside the
             job's own, where the `.coverage*` its upload step matches finds it.
             A file of its own rather than appended to the job's: pytest-cov
             writes none when a test fails, and this one is there regardless.

See `src/partcad/sandbox_coverage.py` for how the directory reaches a sandbox.
"""

import argparse
import configparser
import importlib.metadata
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "dev-tools" / "coverage-sandbox" / "sitecustomize.py"
RCFILE = ROOT / "dev-tools" / "coverage.rc"
DATA_FILE = ".coverage.sandbox"


def configuration():
    """`coverage.rc`, with the two things a wrapper needs different.

    Derived rather than written out: `branch` has to be the same in every data
    file `coverage combine` is given, and `include` is the report's scope.
    """
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(RCFILE, encoding="utf-8")
    # A bounded run ends in 'os._exit' (wrappers/process_tree.py), which skips
    # the exit handler that writes the data.
    parser["run"]["patch"] = "_exit"
    # Warnings go to stderr, which PartCAD reports as something the wrapper said.
    quiet = parser["run"]["disable_warnings"].split(",")
    quiet += ["module-not-measured", "no-ctracer", "no-data-collected", "no-sysmon"]
    parser["run"]["disable_warnings"] = ", ".join(name.strip() for name in quiet)
    return parser


def prepare(args):
    """Fill the directory."""
    directory = Path(args.directory).resolve()
    (directory / "data").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HOOK, directory / "sitecustomize.py")
    with open(directory / "coverage.rc", "w", encoding="utf-8") as handle:
        configuration().write(handle)

    # The job's own version, so that one coverage.py wrote all of its data.
    requirement = "coverage==" + importlib.metadata.version("coverage")
    installed = 0
    for version in json.loads(args.pythons):
        target = directory / "lib" / ("cpython-" + version.replace(".", ""))
        command = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-deps"]
        command += ["--only-binary=:all:", "--python-version", version, "--target", str(target), requirement]
        if subprocess.run(command, check=False).returncode == 0:
            installed += 1
        else:
            shutil.rmtree(target, ignore_errors=True)
            print(f"::warning title=Sandbox coverage::no {requirement} for Python {version}; not measured there")
    if not installed:
        print("::error title=Sandbox coverage::coverage.py could not be installed for any sandbox")
        return 1
    print(f"{directory}: {requirement} for {installed} version(s) of Python")
    return 0


def collect(args):
    """Combine what is there. Nothing at all is said out loud, and is not a failure of the tests."""
    data = Path(args.directory) / "data"
    parts = list(data.glob(DATA_FILE + ".*"))
    print(f"{len(parts)} sandbox process(es) left coverage data in {data}")
    if not parts:
        print("::warning title=Sandbox coverage::no sandbox left any coverage data in this job")
        return 0
    # Given a directory, 'combine' takes the files named after its '--data-file'.
    command = [sys.executable, "-m", "coverage", "combine", "--quiet", "--data-file=" + DATA_FILE, str(data)]
    return subprocess.run(command, check=False).returncode


def main(argv=None):
    assert __doc__ is not None
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    prepare_parser = sub.add_parser("prepare", help="make the directory PC_SANDBOX_COVERAGE names")
    prepare_parser.add_argument("directory")
    prepare_parser.add_argument("--pythons", required=True, help="the sandboxes' Python versions, as a JSON list")
    prepare_parser.set_defaults(func=prepare)
    collect_parser = sub.add_parser("collect", help="combine the data into ./" + DATA_FILE)
    collect_parser.add_argument("directory")
    collect_parser.set_defaults(func=collect)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
