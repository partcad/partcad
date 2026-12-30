#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Whether a part's geometry is what its source file says it measured.

A STEP file may state what its writer measured of each product - the
'geometric validation property' of the CAx-IF practice, "Geometric and Assembly
Validation Properties": the volume, the surface area and the centroid - so that
whoever reads it back can tell whether what they read is what was written. A
part a 'type: step' assembly makes of such a product carries them as its
'validation:' (see 'AssemblyFactoryStep._part_config'), and any part may declare
them itself: a statement of what its geometry has to measure.

This compares them with what PartCAD measured as it built the part, by the
practice's own thresholds (its section 4.13): a volume within 1% of the stated
one is the same body, one between 1% and 10% off is reported, and one more than
10% off is not the body the file describes. A centroid is compared over the
length of the part's bounding box diagonal - within 0.1%, between 0.1% and 1%,
beyond - and, for a part under 20 mm across, where that ratio is lost in the
model's accuracy, as a distance: 1 mm and 5 mm.

A value whose unit the source did not state was read in the units of its
representation ('<key>UnitStated: false'), and a unit misread is a power of a
thousand: such a value is reported when it disagrees, and fails nothing.
"""

import json
import math
import typing

from ...assembly import Assembly
from ...sketch import Sketch
from ..qualification import BasicQualification, Qualification

if typing.TYPE_CHECKING:
    from ...context import Context
    from ...shape import Shape

# The CAx-IF thresholds (section 4.13.1): reported beyond the first, failed beyond the second.
VOLUME_THRESHOLDS = (0.01, 0.10)
CENTROID_RATIO_THRESHOLDS = (0.001, 0.01)
CENTROID_DISTANCE_THRESHOLDS_MM = (1.0, 5.0)
# Below this diagonal a centroid is compared as a distance (section 4.13.1).
SMALL_PART_MM = 20.0

VALIDATION_KEY = "validation"


def stated(shape: "Shape") -> dict:
    """What 'shape' says its geometry measures: its 'validation:', or nothing."""
    value = (getattr(shape, "config", None) or {}).get(VALIDATION_KEY)
    return value if isinstance(value, dict) else {}


def _diagonal(bbox) -> float:
    if not bbox or len(bbox) != 6:
        return 0.0
    return math.sqrt(sum((bbox[i + 3] - bbox[i]) ** 2 for i in range(3)))


class ValidationTest(BasicQualification):
    """Fail a part whose geometry is not what its 'validation:' says it measures (see the module)."""

    def __init__(self) -> None:
        super().__init__("validation")

    async def cache_key_suffix(self, ctx: "Context", shape: "Shape") -> str:
        """What the part states it measures: 'validation:' is no part of the shape's key, and is all of this question."""
        return json.dumps(stated(shape), sort_keys=True, default=str)

    def inapplicable(self, shape: "Shape"):
        if isinstance(shape, (Sketch, Assembly)):
            return "only a part states what its geometry measures"
        if not stated(shape):
            return "the part states no 'validation:'"
        return None

    async def test(self, tests_to_run: list[Qualification], ctx: "Context", shape, test_ctx: dict = {}) -> bool:
        reason = self.inapplicable(shape)
        if reason is not None:
            return self.not_applicable(shape, reason)
        expected = stated(shape)
        measured = await shape.get_measurements_async(ctx)
        if not measured:
            test_ctx[self.NOT_CACHEABLE] = True
            self.debug(shape, "The shape did not build; that is the 'cad' test's to report")
            return self.TEST_PASSED

        failures, reports = [], []
        # What it states and measures none of: no solid, or one inside out
        # ('shell' and 'solidity' say which). Not compared, and not passed over
        # in silence either.
        for key, what in (("volume", "a volume"), ("centroid", "a centroid")):
            if expected.get(key) and measured.get(key) is None:
                reports.append("its source states %s, and it measures none to compare it with" % what)
        volume = measured.get("volume")
        if expected.get("volume") and volume is not None:
            deviation = abs(volume - expected["volume"]) / abs(expected["volume"])
            line = "its volume is %.6g mm^3 where its source states %.6g mm^3 (%.2f%% off)" % (
                volume,
                expected["volume"],
                deviation * 100.0,
            )
            self._judge(deviation, VOLUME_THRESHOLDS, line, expected.get("volumeUnitStated", True), failures, reports)

        centroid = measured.get("centroid")
        if expected.get("centroid") and centroid is not None and len(centroid) == 3:
            distance = math.dist([float(v) for v in centroid], [float(v) for v in expected["centroid"]])
            diagonal = _diagonal(measured.get("bbox"))
            if diagonal >= SMALL_PART_MM:
                deviation, thresholds = distance / diagonal, CENTROID_RATIO_THRESHOLDS
                what = "%.3f%% of its %.4g mm diagonal" % (deviation * 100.0, diagonal)
            else:
                deviation, thresholds = distance, CENTROID_DISTANCE_THRESHOLDS_MM
                what = "on a part %.4g mm across" % diagonal
            line = "its centroid is %.4g mm from where its source states it (%s)" % (distance, what)
            self._judge(deviation, thresholds, line, expected.get("centroidUnitStated", True), failures, reports)

        for line in reports:
            self.warned(shape, line)
        if failures:
            return self.failed(shape, "%s: it is not the geometry its source describes" % "; ".join(failures))
        return self.passed(shape)

    @staticmethod
    def _judge(deviation, thresholds, line, unit_stated, failures, reports) -> None:
        if deviation <= thresholds[0]:
            return
        if deviation > thresholds[1] and unit_stated:
            failures.append(line)
            return
        if not unit_stated:
            line += ", in units its source did not state and that were assumed"
        reports.append(line)
