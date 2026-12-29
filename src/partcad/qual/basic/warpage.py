#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc qual test`'s warpage check: the print comes off the bed within its design's tolerance."""

import hashlib
import json
import typing

from ... import cae as pc_cae
from ... import warpage
from ..topology import printability
from .cae import CaeTest
from .print_time import router_key

if typing.TYPE_CHECKING:
    from ...context import Context
    from ...shape import Shape


class WarpageTest(CaeTest):
    """The `warpage` check of a part printed on a filament printer.

    Applicable to such a part only when it *has* a `warpage:` section, though
    `pc cae warpage` needs none: a print solved bead by bead takes from minutes
    to hours, and `pc qual test -r` over a package must not start that for every
    print in it.

    Every face and edge has to be within the general tolerance of the design the
    part is a print of (`partcad.warpage`). A design that states none is a
    failure said before anything is solved, since no answer could pass.
    """

    def __init__(self) -> None:
        """Named "warpage", which is what `pc qual test -f warpage` filters on."""
        super().__init__(pc_cae.WARPAGE)

    def _scenarios(self, shape: "Shape") -> list:
        return [scenario for scenario in super()._scenarios(shape) if not scenario.implied]

    async def cache_key_suffix(self, ctx: "Context", shape: "Shape") -> str:
        """What every analysis reads, and what this one is judged by and follows.

        The design and its tolerance, what the print is printed at, and the
        program: what the part's print takes ('printability.declaration_key') and
        who writes it, by its code, its options and the files it reads
        ('print_time.router_key'), as the check of a print's time is kept.
        """
        suffix = await super().cache_key_suffix(ctx, shape)
        if not suffix or suffix.startswith(".malformed="):
            return suffix
        try:
            design = await warpage.design_async(ctx, shape)
            stated = warpage.inputs(ctx, shape)
            parts = [
                await design.get_artifact_key_async(),
                warpage.tolerance_of(design),
                [stated.process, stated.material, stated.missing],
                await printability.declaration_key(ctx, shape),
                router_key(ctx, shape),
            ]
        except Exception as e:  # pylint: disable=broad-except
            parts = ["unresolved", str(e)]
        text = json.dumps(parts, sort_keys=True, default=str)
        return suffix + ".print=" + hashlib.md5(text.encode()).hexdigest()

    async def _scenario(self, ctx: "Context", shape: "Shape", scenario, test_ctx: dict) -> bool:
        try:
            design = await warpage.design_async(ctx, shape)
        except pc_cae.CaeConfigError as e:
            return self.failed(shape, "%s", e)
        if warpage.tolerance_of(design) is None:
            return self.failed(shape, "%s", warpage.not_judged(design))
        return await super()._scenario(ctx, shape, scenario, test_ctx)
