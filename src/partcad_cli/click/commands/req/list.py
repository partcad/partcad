#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc req list OBJECT` -- what an object is required to be, printed as YAML (or JSON).

    pc req list bracket
    pc req list bracket --kind physics --kind has
    pc req list bracket --verify --json

What is printed is the object's `requirements:` section as PartCAD reads it --
an alias's being its source's, which `from:` then names -- in the shape it is
written in, so it can be read back: `pc req add <kind> --stdin` takes any part
of it. `--verify` adds `checks:`, each requirement with whether the model meets
it, as `pc req test` checks it, and `--no-run` with it checks what takes no
run of a scenario alone. Daemon work (`requirements.check`).
"""

import json
import typing

import rich_click as click
import yaml

from partcad_utils.parameters import is_prose

from ... import object_kind
from ...parameters import param_option, param_params
from ...requirement_args import object_options, object_params
from ...service import run

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext

# The kinds of requirement, as '--kind' names them, and the key of the section each is under.
KINDS = {
    "feature": "features",
    "param": "parameters",
    "port": "ports",
    "interface": "interfaces",
    "physics": "physics",
    "match": "match",
    "price": "price",
    # The yes-or-no requirements, each a key of the section itself.
    "has": "has_",
}


class _Dumper(yaml.SafeDumper):
    """YAML as a requirement is written by hand: a vector on one line ('[0, 0, -1]'), everything else in blocks."""


def _represent_list(dumper, data):
    flow = all(not isinstance(item, (dict, list)) for item in data)
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=flow)


_Dumper.add_representer(list, _represent_list)


def _only(section, kinds):
    """The parts of 'section' the kinds asked for name, in the order it holds them.

    A sentence under 'parameters:' is the feature 'parameters', as it was before
    that section named parameters (see 'partcad_utils.parameters.is_prose'): a
    feature, and not a parameter. So is a sentence under 'price:', which is
    said under a currency when it is a price.
    """
    if not kinds or not isinstance(section, dict):
        return section
    keys = [KINDS[kind] for kind in kinds]

    def wanted(key, item) -> bool:
        if (key == "parameters" and is_prose(item)) or (key == "price" and isinstance(item, str)):
            return "features" in keys
        return key in keys or ("has_" in keys and str(key).startswith("has_"))

    return {key: item for key, item in section.items() if wanted(key, item)}


def listing(result: dict, kinds=(), verify: bool = False) -> dict:
    """What 'pc req list' prints, out of what 'requirements.check' answered."""
    document = {"object": result.get("object"), "kind": result.get("kind")}
    declared = result.get("declared")
    if result.get("source") and declared != result.get("section"):
        # Read off what it points at: an alias's requirements are its source's.
        document["from"] = result["source"]
    document["requirements"] = _only(declared, kinds) or {}
    if verify:
        counts = result.get("feature_counts")
        if counts and any(counts.values()) and (not kinds or "feature" in kinds):
            # Which features PartCAD has a verdict on, and how many are left to a reader.
            document["features"] = dict(counts)
        sections = set()
        for kind in kinds:
            sections.add("has" if kind == "has" else KINDS[kind])
        document["checks"] = [
            {key: check.get(key) for key in ("section", "name", "requirement", "passed", "detail")}
            for check in result.get("requirements") or []
            if not sections or check.get("section") in sections
        ]
        if result.get("warnings") and not kinds:
            document["warnings"] = list(result["warnings"])
    return document


@click.command(
    help=(
        "List what OBJECT is required to be: its 'requirements:' section as PartCAD reads it, as YAML (the "
        "default) or JSON. " + object_kind.LOOKED_UP
    )
)
@object_options
@click.option(
    "--kind",
    "kinds",
    multiple=True,
    type=click.Choice(list(KINDS)),
    help="Only requirements of this kind (may be repeated)",
)
@click.option("--yaml", "output", flag_value="yaml", default=True, help="Print YAML (the default)")
@click.option("--json", "output", flag_value="json", help="Print JSON")
@click.option(
    "--verify",
    is_flag=True,
    help="Also check the model against each requirement, as 'pc req test' does, and print the verdicts",
)
@click.option(
    "--no-run",
    is_flag=True,
    help="With '--verify', run no scenario to check a feature that states conditions: one that nothing is known of "
    "yet is listed with no verdict",
)
@param_option
@click.argument("object", type=str)
@click.pass_obj
def cli(cli_ctx: "CliContext", package, assembly, scene, sketch, kinds, output, verify, no_run, params, object):
    if no_run and not verify:
        raise click.UsageError("'--no-run' says how to '--verify', and nothing is run without it")
    # '-p' says which instance is checked with '--verify'; what is required is
    # the declaration's, which every instance of the object shares.
    request = {**object_params(package, assembly, scene, sketch, object), "verify": verify, **param_params(params)}
    if no_run:
        request["run"] = False
    result = run(cli_ctx, "requirements.check", request, needs_context=True)
    if result is None:
        # The package did not load; the daemon has already said so.
        raise click.ClickException("Nothing was listed")
    document = listing(result, kinds, verify)
    if output == "json":
        click.echo(json.dumps(document, indent=2))
    else:
        click.echo(yaml.dump(document, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=4096), nl=False)
