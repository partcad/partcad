#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What an implementation is, said in one place for every command that says it.

'pc cae info' and 'pc sim info' describe the engine a question is put to: an
analysis's solver (a file type of a package's 'analysis:' section) or a simulation
engine (one of its 'simulation:' section). Both are implementations declared in
the same form, so one description serves both -- which package supplies it and
what that package says of itself, what the file type says of itself, the
script, what it runs in, and every parameter it declares (see
'partcad.implementation_parameters'). Plain data, so that the daemon can answer
an agent's question with it and log a person's.
"""

from __future__ import annotations

import typing
from typing import Optional

from . import implementation_parameters
from . import logging as pc_logging
from . import output, records

if typing.TYPE_CHECKING:
    from .project import Project


def _desc(value) -> Optional[str]:
    text = str(value).strip() if value else ""
    return text or None


def describe(
    project: Project, format_name: str, section: str, config: Optional[dict] = None, given: Optional[dict] = None
) -> dict:
    """The implementation 'format_name' of 'project', as plain data.

    ``config`` is the file type's configuration as the run would resolve it --
    the implementing package's, re-tuned by the package asking -- when the caller
    has it; without it, the implementing package's own. Each parameter's
    ``value`` is what that configuration hands the script where it differs from
    the declared default. ``given`` is what is handed over that configuration:
    the user's own values ('implementation_parameters.user_values'). A
    credential is said to be set, and not what it is.
    """
    own = implementation_parameters._own_declaration(project, format_name, section)
    impl = output.Implementation(section, format_name, config if config is not None else own, project=project)
    declared = implementation_parameters.declarations(project, format_name, section)
    rows = implementation_parameters.rows(declared)
    if config is not None or given:
        handed = {**impl.parameters, **(given or {})}
        for row in rows:
            name = row["name"]
            if name in handed and handed[name] != declared[name].get("default"):
                row["value"] = implementation_parameters.reported(name, handed[name])

    result = {
        "implementation": "%s:%s" % (project.name, format_name),
        "section": section,
        "package": project.name,
        "package_desc": _desc((getattr(project, "config_obj", None) or {}).get("desc")),
        "desc": _desc(own.get("desc")),
        "url": own.get("url") or None,
        "path": own.get("path") or None,
    }
    if own.get(output.PROXY_KEY):
        # Whose program it is, for a script that hands its requests on.
        result["proxy"] = own[output.PROXY_KEY]
    if section in output.ANALYSIS_SECTIONS:
        result["extension"] = own.get("extension") or None
        result["reads"] = sorted(impl.reads)
        # None where it does not say, and is asked only by running it.
        measures = impl.measures
        result["measures"] = (
            None
            if measures is None
            else {name: {"unit": unit, "desc": desc} for name, (unit, desc) in measures.items()}
        )
    if section == output.SIMULATE:
        result["format"] = own.get("format") or None
        result["format_options"] = own.get("formatOptions") or None
    if section in output.ANALYSIS_SECTIONS or section == output.SIMULATE:
        # What a run of it keeps for 'pc cae export' / 'pc qual sim export', by
        # type, as the package declares it - and what is wrong with a
        # declaration that keeps less than it says.
        result["keeps"] = [
            {"type": kind, "desc": _desc(spec.get("desc")), "directory": spec.get("directory")}
            for kind, spec in records.kept_declared(own).items()
        ]
        result["keeps_problem"] = records.keeps_problem(own)
    # What it runs in. Each is asked separately and a broken declaration is
    # reported as what it is rather than failing the whole description: that
    # is exactly the package somebody runs 'info' on.
    for key, ask in (
        # As plain text: this is written out as JSON and YAML.
        ("python_version", lambda: str(impl.python_version())),
        # The package's own requirements, which its sandbox installs too
        # ('RuntimePython.prepare_for_package()'), and the file type's on top.
        (
            "python_requirements",
            lambda: list((getattr(project, "config_obj", None) or {}).get("pythonRequirements") or [])
            + [each for each in impl.python_requirements],
        ),
        ("docker_image", lambda: impl.docker_image_declared),
        ("container", lambda: impl.container),
    ):
        try:
            result[key] = ask()
        except Exception as e:  # pylint: disable=broad-except
            result[key] = None
            pc_logging.warning("%s: '%s' cannot be read: %s" % (result["implementation"], key, e))
    result["parameters"] = rows
    return result


# How 'describe()' is said in a log: each field under the label 'pc info' would
# give it, in this order, and only where it says something.
_LABELS = (
    ("implementation", "Implementation"),
    ("desc", "Desc"),
    ("package_desc", "Package"),
    ("url", "Url"),
    ("path", "Path"),
    ("proxy", "Proxy"),
    ("extension", "Extension"),
    ("reads", "Reads"),
    ("measures", "Measures"),
    ("keeps", "Keeps"),
    ("keeps_problem", "KeepsProblem"),
    ("format", "Format"),
    ("format_options", "FormatOptions"),
    ("python_version", "PythonVersion"),
    ("python_requirements", "PythonRequirements"),
    ("docker_image", "DockerImage"),
    ("container", "Container"),
)


def lines(described: dict) -> list:
    """'describe()' as 'pc cae info' and 'pc sim info' log it: 'INFO: <Label>: <value>' lines, then the parameters."""
    result = []
    for key, label in _LABELS:
        value = described.get(key)
        if value in (None, "", [], {}):
            continue
        if key == "package_desc":
            value = "%s: %s" % (described["package"], value)
        elif key == "keeps":
            value = [_kept(each) for each in value]
        if key == "measures":
            value = sorted(value)
        if isinstance(value, (list, tuple)):
            value = ", ".join(str(each) for each in value)
        result.append("INFO: %s: %s" % (label, value))
    result.append(
        "INFO: Parameters: "
        + implementation_parameters.table(described["implementation"], described.get("parameters") or [])
    )
    return result


def _kept(kept: dict) -> str:
    """One kept type as 'pc cae info' says it: 'case (a directory: the OpenFOAM case)'."""
    said = [each for each in ("a directory" if kept.get("directory") else None, kept.get("desc")) if each]
    return "%s (%s)" % (kept["type"], ": ".join(said)) if said else kept["type"]
