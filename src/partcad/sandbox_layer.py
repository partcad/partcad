#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How a layer of a Python sandbox is provisioned, whoever runs the commands.

A layer is a virtual environment inside a sandbox that holds what a run needs and
the sandbox's own environment does not (see 'runtime_python.VENV_PREFIX'). It
comes in two shapes:

  * *linked*: it sees the sandbox's packages after its own, and holds only what
    differs from them. This is what the default CAD stack is shared through.
  * *of its own*: it sees none of them. This is where a version of the stack
    goes that somebody asked for and the sandbox does not hold: half of one
    generation of it on top of the other half of another loads neither.

What is asked for is installed by one 'pip install', and never one package at a
time. pip resolves what one command names and nothing else, so a later package
used to be free to replace what an earlier one had installed: a requirement was
exchanged for another version without anybody being told. In one command all of
them are met, or pip says which of them cannot be met together, and that is an
error here.

A layer that was linked and turns out not to resolve is made one of its own. The
sandbox's stack is PartCAD's choice and what is laid over it is somebody's
request, so when the two do not go together -- a library that needs a newer
build123d, 'numpy<2' beside CadQuery 2.8 -- it is the default that gives way.

It is written as the steps it takes, each of them a command to run, so that the
runtime that runs them here, its asynchronous twin and the service that runs
them in a container far away ('remote_sandbox') do one thing and not three.
"""

import json
import typing

from . import sandbox_versions

# The name of the file in a layer that holds the pip constraints it is resolved under.
CONSTRAINTS_FILE = "partcad-constraints.txt"

# The file in a layer's site-packages that puts the sandbox's site-packages on
# sys.path after the layer's own.
LAYER_PTH = "_partcad_base.pth"

# What the sandbox's own interpreter is asked for the directories its packages
# are in: the ones a linked layer has to see.
BASE_SITE_DIRS_COMMAND = (
    "-c",
    "import sysconfig; print(sysconfig.get_path('purelib')); print(sysconfig.get_path('platlib'))",
)

# Run by a layer's interpreter, with the sandbox's directories as its arguments:
# writes LAYER_PTH where that interpreter keeps its own packages. Run there
# rather than written from here because only the layer's interpreter knows where
# that is -- in the 'docker' sandbox it is a path inside the container.
LINK_LAYER_COMMAND = (
    "-c",
    "import pathlib, sys, sysconfig; "
    "pathlib.Path(sysconfig.get_path('purelib'), %r).write_text('\\n'.join(sys.argv[1:]) + '\\n')" % LAYER_PTH,
)

# The same interpreter, undoing it: the layer sees its own packages alone.
UNLINK_LAYER_COMMAND = (
    "-c",
    "import pathlib, sysconfig; pathlib.Path(sysconfig.get_path('purelib'), %r).unlink(missing_ok=True)" % LAYER_PTH,
)

# Whose interpreter runs a step.
SANDBOX = "sandbox"
LAYER = "layer"

# Run by a layer's interpreter: writes its constraints, each an argument, where
# 'constraints_path' says. By the interpreter and not from here because a layer
# may be in a container on another machine.
WRITE_CONSTRAINTS_COMMAND = (
    "-c",
    "import pathlib, sys; pathlib.Path(sys.prefix, %r).write_text('\\n'.join(sys.argv[1:]) + '\\n')" % CONSTRAINTS_FILE,
)

# Run by the interpreter of a layer of its own: prints what is installed in it, as
# JSON, each distribution's version by its normalized name.
INSTALLED_COMMAND = (
    "-c",
    "import importlib.metadata as m, json, re; "
    "print(json.dumps({re.sub('[-_.]+', '-', d.metadata['Name'] or '').lower(): d.version for d in m.distributions()}))",
)

# What pip says when what one command names cannot be installed together, as
# opposed to not being found, not being downloaded or not being built.
_CONFLICT_SAID = ("ResolutionImpossible", "conflicting dependencies", "resolution-too-deep")


class Step(typing.NamedTuple):
    """One command of provisioning a layer, for whoever runs it to answer with '(exitcode, stdout, stderr)'."""

    # Whose interpreter runs it: SANDBOX or LAYER.
    by: str
    # Its arguments, the interpreter left out.
    command: list
    # What it installs, for a step that runs 'pip install'; None for any other.
    installs: typing.Optional[list] = None
    # Whether its failure is dealt with here, and is no error to report.
    may_fail: bool = False


class LayerError(RuntimeError):
    """A layer could not be provisioned: what was asked for cannot be had, or a command of it failed."""


def read_site_dirs(exitcode, stdout, stderr) -> list:
    """The sandbox's package directories, from what BASE_SITE_DIRS_COMMAND printed, each once."""
    site_dirs = []
    for line in (stdout or "").splitlines():
        line = line.strip()
        if line and line not in site_dirs:
            site_dirs.append(line)
    if exitcode != 0 or not site_dirs:
        raise LayerError(
            "Failed to find where the sandbox keeps its packages: %s"
            % ((stderr or "").strip() or "exit code %s" % exitcode)
        )
    return site_dirs


def layer_created(path, exitcode, stderr) -> None:
    """Fail with what went wrong when '-m venv' did not build a layer."""
    if exitcode != 0:
        raise LayerError(
            "Failed to create the layer %s: %s" % (path, (stderr or "").strip() or "exit code %s" % exitcode)
        )


def layer_linked(path, exitcode, stderr) -> None:
    """Fail with why a layer does not see its sandbox's packages, or still does."""
    if exitcode != 0:
        raise LayerError(
            "Failed to link the layer %s to its sandbox: %s"
            % (path, (stderr or "").strip() or "exit code %s" % exitcode)
        )


def gave_way_said(own: typing.Iterable[str], departed: typing.Iterable[tuple]) -> str:
    """What is said where a default gave way: 'departed' are '(default, version held)', and 'own' what it was for."""
    held = [
        "%s %s and not '%s'" % (sandbox_versions.distribution_name(each), version, each) for each, version in departed
    ]
    own = ["'%s'" % each for each in own]
    return "%s %s %s" % (", ".join(own), "takes" if len(own) == 1 else "take", ", ".join(held))


# What runs a step's answer back into 'Layer.steps', and what it yields.
Steps = typing.Generator[Step, tuple, None]


class Layer:
    """One layer: where it is, and what it is to hold.

    'linked' is what is installed over the sandbox's own packages, or None for a
    layer that is one of its own from the start; 'own' is what is installed where
    they are not in sight. The constraints of each go with it. 'said' makes what
    a failed command wrote short enough to quote, 'conflicts' is told what
    'pip check' answered in a layer that was just made, and 'gave_way' which
    defaults a layer of its own holds at another version, and which version.
    'advice' is said besides where what was asked for could not be installed.
    """

    def __init__(
        self,
        path: str,
        linked: typing.Optional[list],
        own: list,
        linked_constraints: typing.Sequence[str] = (),
        own_constraints: typing.Sequence[str] = (),
        index_urls: typing.Sequence[str] = (),
        pip_flags: typing.Sequence[str] = (),
        install_flags: typing.Sequence[str] = (),
        said: typing.Callable[[typing.Any], str] = str,
        conflicts: typing.Optional[typing.Callable[..., None]] = None,
        gave_way: typing.Optional[typing.Callable[[list], None]] = None,
        constraints_path: typing.Optional[str] = None,
        advice: str = "",
    ):
        self.path = path
        self.linked = linked
        self.own = own
        self.linked_constraints = list(linked_constraints)
        self.own_constraints = list(own_constraints)
        self.index_urls = list(index_urls)
        self.pip_flags = list(pip_flags)
        self.install_flags = list(install_flags)
        self.said = said
        self.conflicts = conflicts
        self.gave_way = gave_way
        self.advice = advice
        self.constraints_path = constraints_path or path.rstrip("/\\") + "/" + CONSTRAINTS_FILE

    # ------------------------------------------------- said to another machine --

    # What of it is the caller's to say. Where it is, and how pip is run there,
    # is for whoever provisions it.
    _SAID = ("linked", "own", "linked_constraints", "own_constraints", "index_urls")

    def described(self) -> dict:
        """What it is to hold, for a request to a service that provisions it ('from_description')."""
        described: typing.Dict[str, typing.Any] = {}
        for name in self._SAID:
            value = getattr(self, name)
            described[name] = None if value is None else [str(each) for each in value]
        described["advice"] = self.advice
        return described

    @classmethod
    def from_description(cls, path: str, described: dict, **how) -> "Layer":
        """The layer another machine described, provisioned here at 'path'. Refused where it is not one."""
        what: typing.Dict[str, typing.Any] = {}
        for name in cls._SAID:
            value = described.get(name)
            if value is None and name == "linked":
                what[name] = None
                continue
            if not isinstance(value, list) or not all(isinstance(each, str) for each in value):
                raise ValueError("'%s' of a layer must be a list of strings" % name)
            what[name] = value
        return cls(path, **what, advice=str(described.get("advice") or ""), **how)

    # ------------------------------------------------------------------ steps --

    def steps(self, exists: bool, site_dirs: list) -> Steps:
        """What provisions the layer, in order. 'exists' is whether its environment has been made.

        'site_dirs' are the directories the sandbox keeps its packages in. Where it
        is empty they are asked for, and it is filled in for the next layer.
        """
        if not exists:
            exitcode, _, stderr = yield Step(SANDBOX, ["-m", "venv", "--upgrade-deps", self.path])
            layer_created(self.path, exitcode, stderr)

        if self.linked is not None:
            if not site_dirs:
                site_dirs[:] = read_site_dirs(*(yield Step(SANDBOX, list(BASE_SITE_DIRS_COMMAND))))
            exitcode, _, stderr = yield Step(LAYER, [*LINK_LAYER_COMMAND, *site_dirs])
            layer_linked(self.path, exitcode, stderr)
            if (yield from self._installed(self.linked, self.linked_constraints, gives_way=True)):
                yield from self._checked(exists)
                return
            # The default stack does not go with what was asked for, so it is
            # not what this is laid over.
            exitcode, _, stderr = yield Step(LAYER, list(UNLINK_LAYER_COMMAND))
            layer_linked(self.path, exitcode, stderr)

        yield from self._installed(self.own, self.own_constraints)
        yield from self._one_generation()
        yield from self._checked(exists)

    def _installed(self, requirements: list, constraints: list, gives_way: bool = False):
        """Install 'requirements' together; whether they were. Raises, except for a conflict of what 'gives_way'."""
        if not requirements:
            return True
        exitcode, _, stderr = yield Step(LAYER, [*WRITE_CONSTRAINTS_COMMAND, *constraints])
        if exitcode != 0:
            raise LayerError("Failed to write the pip constraints of %s: %s" % (self.path, self.said(stderr)))
        exitcode, _, stderr = yield Step(
            LAYER, self._install_command(requirements), installs=requirements, may_fail=gives_way
        )
        if exitcode == 0:
            return True
        conflict = any(said in str(stderr) for said in _CONFLICT_SAID)
        if conflict and gives_way:
            return False
        raise LayerError(
            "%s into %s failed (pip exited with %s), so it is not taken for installed and the next run installs it"
            " again: %s%s"
            % (
                (
                    "Installing %s, which are asked for together and cannot be had together,"
                    % self._named(requirements)
                    if conflict
                    else "Installing %s" % self._named(requirements)
                ),
                self.path,
                exitcode,
                self.said(stderr) or "it said nothing",
                "\n" + self.advice if self.advice else "",
            )
        )

    def _install_command(self, requirements: list, *flags: str) -> list:
        return [
            "-m",
            "pip",
            *self.pip_flags,
            "install",
            *self.install_flags,
            *flags,
            "--constraint",
            self.constraints_path,
            # Besides PyPI, never instead of it: see 'PythonRuntime.use_index_urls'.
            *(flag for url in self.index_urls for flag in ("--extra-index-url", url)),
            *requirements,
        ]

    @staticmethod
    def _named(requirements: list) -> str:
        return ", ".join("'%s'" % requirement for requirement in requirements)

    def _one_generation(self) -> Steps:
        """Make what a layer of its own was given one generation of the CAD stack, or fail where it cannot be.

        What is compiled against OCP has to be of the generation of the OCP it is
        loaded with, and pip is only told so by the newer releases: it lays an
        'ocpsvg' for OCP 8 beside the OCP 7.8 of an older build123d, and calls it
        resolved (see 'sandbox_versions.OCP_COMPANIONS'). So what came out is
        looked at, and resolved again with what was missing said, until there is
        nothing to say: another OCP has other companions. Each time from nothing,
        since pip leaves what it no longer needs where it is, and a nanocct left
        beside an OCP is what 'ocp-tessellate' would take from then on.

        And it has to be one build of OCP. CadQuery depends on one and build123d
        on the other: two packages to pip and one native module on disk,
        whichever was written last, and "import cadquery" needs the one with VTK.
        """
        installed = yield from self._installed_versions()
        bounds: list = []
        while True:
            unsaid = [bound for bound in sandbox_versions.companions_out_of_step(installed) if bound not in bounds]
            if not unsaid:
                break
            bounds += unsaid
            yield from self._emptied(installed)
            yield from self._installed(self.own, self.own_constraints + bounds)
            installed = yield from self._installed_versions()
        builds = [installed.get(name) for name in ("cadquery-ocp", "cadquery-ocp-novtk")]
        if all(builds) and builds[0] != builds[1]:
            raise LayerError(
                "%s are asked for together and cannot be had together: they bring cadquery-ocp %s and"
                " cadquery-ocp-novtk %s, which are one native module and have to be one version of it"
                % (self._named(self.own), *builds)
            )
        departed = sandbox_versions.defaults_given_way(self.own, installed)
        if departed and self.gave_way is not None:
            self.gave_way(departed)
        if all(builds):
            # Without its dependencies: the VTK it is linked against came with
            # it the first time.
            requirement = "cadquery-ocp==%s" % builds[0]
            command = self._install_command([requirement], "--force-reinstall", "--no-deps")
            exitcode, _, stderr = yield Step(LAYER, command, installs=[requirement])
            if exitcode != 0:
                raise LayerError("Failed to put the VTK build of OCP back in %s: %s" % (self.path, self.said(stderr)))

    def _emptied(self, installed: dict) -> Steps:
        """Take out of the layer what is 'installed' in it, all but pip itself."""
        names = sorted(name for name in installed if name and name != "pip")
        exitcode, _, stderr = yield Step(LAYER, ["-m", "pip", *self.pip_flags, "uninstall", "--yes", *names])
        if exitcode != 0:
            raise LayerError("Failed to empty %s: %s" % (self.path, self.said(stderr)))

    def _installed_versions(self):
        """What is installed in the layer: '{distribution: version}'."""
        exitcode, stdout, stderr = yield Step(LAYER, list(INSTALLED_COMMAND))
        try:
            if exitcode == 0:
                return json.loads(stdout)
        except ValueError:
            stderr = stdout
        raise LayerError("Failed to read what is installed in %s: %s" % (self.path, self.said(stderr)))

    def _checked(self, existed: bool) -> Steps:
        """Have pip say what does not fit together in a layer that was just made, and hand it on to 'conflicts'."""
        if not existed and self.conflicts is not None:
            self.conflicts(*(yield Step(LAYER, ["-m", "pip", "check"], may_fail=True)))
