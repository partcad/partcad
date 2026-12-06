#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import asyncio
import json
from typing import List

import rich_click as click

import partcad as pc
from partcad_utils import garage

from ...cli_context import CliContext


@click.command(
    help=(
        "Find suppliers of what an object is procured as. What is built is looked for as what it is made of "
        "rather than as itself, as chosen in the IDE's Build vs Buy tab and saved on this machine"
    )
)
@click.option(
    "--json",
    "-j",
    "api",
    help="Produce JSON output",
    is_flag=True,
    show_envvar=True,
)
@click.option(
    "--qos",
    help="Requested quality of service",
    show_envvar=True,
)
@click.option(
    "--provider",
    help="Provider to use",
    show_envvar=True,
)
@click.option(
    "--recursive",
    "-r",
    help="Break every assembly down to its parts, instead of stopping at the assemblies that can be supplied assembled",
    is_flag=True,
    show_envvar=True,
)
@click.option(
    "--ignore-missing",
    "ignore_missing",
    help="Say what nobody supplies instead of failing. What a scene holds is always looked for this way",
    is_flag=True,
    show_envvar=True,
)
@click.argument(
    "specs",
    metavar="object[[,material],count]",
    nargs=-1,
)  # help="Part (default) or assembly to quote, with options"
@click.pass_obj
def cli(
    cli_ctx: CliContext, api: bool, qos: str, provider: str, recursive: bool, ignore_missing: bool, specs: List[str]
) -> None:
    with pc.telemetry.set_context(cli_ctx.otel_context):
        ctx: pc.Context = cli_ctx.get_partcad_context()

        with pc.logging.Process("SupplyFind", "this"):
            cart = pc.ProviderCart(qos=qos, ignore_missing=ignore_missing)
            # The Build vs Buy choices saved on this machine (see
            # 'partcad_utils.garage'): what the user builds is not bought.
            asyncio.run(cart.add_objects(ctx, specs, recursive=recursive, bvb=garage.load_all_bvb()))

            suppliers = {}
            if provider:
                provider = ctx.get_provider(provider)
                if not provider:
                    pc.logging.error(f"Provider {provider} not found.")
                    return
                if not provider.is_qos_available(qos):
                    pc.logging.error(f"Provider {provider.name} cannot provide qos: {qos}.")
                asyncio.run(provider.load(cart))
                for part_spec in cart.parts.values():
                    suppliers[str(part_spec)] = []
                    if not asyncio.run(provider.is_part_available(part_spec)):
                        if part_spec.optional:
                            pc.logging.info(f"Provider {provider.name} cannot provide {part_spec.name}: left out.")
                            continue
                        pc.logging.error(f"Provider {provider.name} cannot provide {part_spec.name}.")
                        return
                    suppliers[str(part_spec)].append(provider.name)
            else:
                suppliers = asyncio.run(ctx.find_suppliers(cart))
                pc.logging.debug(f"Suppliers: {suppliers}")

            if api:
                print(json.dumps(suppliers))
            else:
                pc.logging.info("The requested parts are available through the following suppliers:")
                for spec_str, supplier_list in suppliers.items():
                    suppliers_str = ""
                    for supplier in supplier_list:
                        suppliers_str += "\n\t\t" + str(supplier)
                    pc.logging.info(f"{spec_str}:{suppliers_str}")
