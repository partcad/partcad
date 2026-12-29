#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import json
import typing

import rich_click as click

from partcad_utils import bvb, shops
from partcad_utils.utils import canonical_instance_name

from ...parameters import param_option, param_params
from ...service import run
from ...workshop import named, shop_option

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext

_CHOSEN = {shops.BUILD: "built", shops.BUY: "bought"}


def _find(found: dict, own_package: str, asked: str) -> str:
    """The line 'asked' names: its full name, or the name alone, which the object's own package is asked for first."""
    # A line is keyed by the name the tree gives it, whatever order the values
    # of a parameterized one were typed in.
    by_name = {canonical_instance_name(name): name for name in found}
    if asked.startswith("//"):
        name = by_name.get(canonical_instance_name(asked))
        if name is not None:
            return name
        candidates = []
    else:
        short = canonical_instance_name(asked.lstrip(":"))
        name = by_name.get("%s:%s" % (own_package, short))
        if name is not None:
            return name
        candidates = [name for full, name in by_name.items() if full.partition(":")[2] == short]
        if len(candidates) == 1:
            return candidates[0]
    if candidates:
        raise click.ClickException("'%s' is ambiguous: name one of %s" % (asked, ", ".join(candidates)))
    raise click.ClickException("'%s' is none of its lines, which are %s" % (asked, ", ".join(found)))


def _changed(tree: dict, own_package: str, choices: dict, build, buy, reset) -> tuple:
    """'choices' with what was asked for, and those it made pointless: '(choices, {line: choice})'.

    Or an error naming what of what was asked for would not be followed.
    """
    everything = bvb.lines(tree)
    asked: dict = {}
    for names, choice in ((build, shops.BUILD), (buy, shops.BUY), (reset, None)):
        for name in names:
            line = _find(everything, own_package, name)
            if asked.get(line, choice) != choice:
                raise click.UsageError("'%s' is asked for twice, differently" % line)
            asked[line] = choice

    before, choices = choices, dict(choices)
    for name, choice in asked.items():
        if choice is None:
            choices.pop(name, None)
        else:
            choices[name] = choice

    # Checked with all of them made: '--build bracket --build plate' is about a
    # plate that is needed only because the bracket is built.
    lines = bvb.lines(tree, choices)
    for name, choice in asked.items():
        if choice is None:
            continue
        node = lines[name].node
        reason = bvb.lock_reason(node)
        # What a line is anyway may be asked for: it is so, and is kept for
        # when the line can be either.
        if reason is not None and (bvb.is_missing(node) or bvb.effective_choice(node) != choice):
            raise click.ClickException("Nothing can be chosen for '%s': %s" % (name, reason))
        if not lines[name].count:
            raise click.ClickException("Nothing can be chosen for '%s': it is only used in what is bought whole" % name)
    return choices, {name: choices.pop(name) for name in bvb.no_longer_needed(tree, before, choices)}


def _described(line: bvb.Line, choices: dict) -> dict:
    node = line.node
    reason = bvb.lock_reason(node)
    return {
        "name": line.name,
        "kind": node.get("kind"),
        "count": line.count,
        # Neither: nobody can have it as it is declared.
        "choice": None if bvb.is_missing(node) else bvb.effective_choice(node, choices),
        "fixed": reason is not None,
        "reason": reason,
        "vendor": node.get("vendor"),
        "sku": node.get("sku"),
    }


def _is_listed(line: bvb.Line, tree: dict) -> bool:
    """Whether a line is one to show: it is needed, and there is something to say of it.

    There is nothing to say of the assembly asked about where all it can be is
    put together from the others.
    """
    if not line.count:
        return False
    if line.name != tree["name"] or tree.get("kind") != "assembly":
        return True
    return bool(line.node.get("buy")) or bvb.is_missing(line.node)


def _bought_whole(tree: dict, choices: dict) -> str | None:
    """What to say of an assembly that is bought as it is, while its lines are listed; None for any other object."""
    if tree.get("kind") != "assembly" or not bvb.is_bought(tree, choices):
        return None
    said = "'pc supply' buys %s whole, whatever is chosen for what it is made of." % tree["name"]
    if bvb.is_choosable(tree):
        said += " '--build %s' has it buy what it is made of instead." % tree["name"]
    return said


def _table(lines: list) -> str:
    rows = [
        (
            line["name"],
            str(line["count"]),
            line["choice"] or "incomplete",
            line["reason"] or "can be either",
        )
        for line in lines
    ]
    widths = [max(len(row[column]) for row in rows) for column in range(3)] if rows else [0, 0, 0]
    return "\n".join(
        "  %-*s  %*s  %-*s  %s" % (widths[0], name, widths[1], count, widths[2], choice, reason)
        for name, count, choice, reason in rows
    )


@click.command(
    help=(
        "Show what of a part or an assembly is built and what is bought, and choose. "
        "The choices are the ones the IDE's Build vs Buy tab makes: kept on this machine, in a shop, for this object, and "
        "followed by 'pc bom', 'pc supply', 'pc instructions' and 'pc qual test'. "
        "LINE is a part, a stock or a sub-assembly the object is made of, by its full name or by its name alone. "
        "What can be either is bought until it is chosen to be built"
    )
)
@shop_option
@click.option("-P", "--package", type=str, help="Package to retrieve the object from", show_envvar=True)
@click.option("--build", multiple=True, metavar="LINE", help="Build this line; may be repeated", show_envvar=True)
@click.option("--buy", multiple=True, metavar="LINE", help="Buy this line; may be repeated", show_envvar=True)
@click.option(
    "--reset",
    multiple=True,
    metavar="LINE",
    help="Forget what was chosen for this line; may be repeated",
    show_envvar=True,
)
@click.option("--reset-all", is_flag=True, help="Forget everything chosen for the object first", show_envvar=True)
@click.option("-j", "--json", "as_json", is_flag=True, help="Produce JSON output", show_envvar=True)
@param_option
@click.argument("object", type=str)
@click.pass_obj
def cli(cli_ctx: "CliContext", shop, package, build, buy, reset, reset_all, as_json, params, object):
    """`manufacturing.tree` says what the lines are; the choices are this machine's, and the daemon keeps none."""
    into = named(shop)
    result = run(
        cli_ctx,
        "manufacturing.tree",
        {"package": package, "object": object, **param_params(params)},
        needs_context=True,
    )
    if result is None:
        raise click.ClickException("No object was found")

    # The full name, as the IDE keeps them under: what was typed is only ever
    # resolved by the daemon. In the one spelling of an instance, which a daemon
    # from before an upgrade does not answer with.
    name, tree = canonical_instance_name(result["object"]), result["tree"]
    forgotten: dict = {}
    if build or buy or reset or reset_all:
        try:
            with shops.changing_bvb(into):
                choices = {} if reset_all else shops.load_bvb(name, into)
                choices, forgotten = _changed(tree, name.partition(":")[0], choices, build, buy, reset)
                shops.save_bvb(name, choices, into)
        except TimeoutError as e:
            raise click.ClickException("The choices are being changed by another command: try again") from e
        except OSError as e:
            raise click.ClickException(
                "The choices cannot be kept in '%s': %s" % (shops.bvb_path(name, into), e.strerror or e)
            ) from e
    else:
        choices = shops.load_bvb(name, into)

    lines = [_described(line, choices) for line in bvb.lines(tree, choices).values() if _is_listed(line, tree)]
    if as_json:
        click.echo(json.dumps({"object": name, "lines": lines, "forgotten": forgotten}, indent=4))
        return
    click.echo("Build vs Buy of %s:" % name)
    click.echo(_table(lines))
    whole = _bought_whole(tree, choices)
    if whole:
        click.echo(whole)
    for line, choice in forgotten.items():
        click.echo(
            "Forgotten, as what it is used in is bought now: '%s' was chosen to be %s." % (line, _CHOSEN[choice])
        )
