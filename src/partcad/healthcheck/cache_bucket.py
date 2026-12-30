#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import asyncio
import uuid

from partcad_utils import cache_place
from partcad_utils.user_config import user_config

from .tests import HealthCheckReport, HealthCheckTest

# What a check is given: one request of a store, and whoever gives a token for it.
SECONDS = 60


class CacheBucketCheck(HealthCheckTest):
    """Whether the cache's bucket can be read, by whoever this user is to its cloud.

    A cache that cannot be reached is silent: it is an optimization, and a build goes on
    without it. So one that never answers -- nobody is logged in, a role that may not
    list -- shows only as builds that are no faster than they were.
    """

    def __init__(self):
        super().__init__(
            name="CacheBucket",
            tags=["cache", "bucket", "network"],
            description="check that the bucket of the cache can be read as this user",
        )

    def auto_fixable(self) -> bool:
        return False

    def is_applicable(self) -> bool:
        return cache_place.configured(user_config) and not user_config.offline

    def test(self) -> HealthCheckReport:
        said = asyncio.run(self._ask())
        if said is not None:
            self.findings.append(said)
        return HealthCheckReport(self.name, self.findings)

    async def _ask(self):
        """What is wrong, or None: the bucket is asked for an entry nobody has stored."""
        from ..cache_backend import build_bucket

        try:
            place = cache_place.place(user_config)
            backend = build_bucket(user_config, "healthcheck")
        except (ImportError, ValueError) as e:
            return "The cache's bucket is not used: %s" % e
        heard = []
        # What it would say once and for all in the log is what is found here.
        backend.refused = lambda where, verb, code: heard.append("it does not let you %s (%s)" % (verb, code))
        backend.unanswered = lambda where, error: heard.append(str(error))
        try:
            answer = await asyncio.wait_for(backend.ask_async(uuid.uuid4().hex), SECONDS)
        except asyncio.TimeoutError:
            answer = None
            heard.append("it does not answer")
        if answer is False:
            return None
        return "The cache's bucket %s cannot be read, and everything in it is built instead: %s" % (
            place.url if place else "",
            "; ".join(dict.fromkeys(heard)) or "it does not answer as a store does",
        )

    def fix(self) -> bool:
        return False
