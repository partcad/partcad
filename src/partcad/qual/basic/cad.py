#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-01-03
#
# Licensed under Apache License, Version 2.0.
#

import typing

from ..qualification import BasicQualification, Qualification

if typing.TYPE_CHECKING:
    from ...context import Context
    from ...shape import Shape


class CadTest(BasicQualification):
    def __init__(self) -> None:
        super().__init__("cad")

    async def test(
        self, tests_to_run: list[Qualification], ctx: "Context", shape: "Shape", test_ctx: dict = {}
    ) -> bool:
        try:
            wrapped = await shape.get_wrapped(ctx)
        except Exception as e:
            # A shape that will not build fails this check, and nothing more:
            # raised, it ended every other check of the run with it, which is
            # how one model site refusing one file failed 'pc qual test -r' over
            # every example. Not kept, since what refused may not refuse again.
            test_ctx[self.NOT_CACHEABLE] = True
            return self.failed(shape, "Failed to get the shape: %s" % e)
        if wrapped is None:
            return self.failed(shape, "Failed to get the shape")

        return self.passed(shape)
