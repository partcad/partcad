#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a remembered verdict is kept under, for the tests of what moves it.

Two hashes: the object's and the test's (see 'Qualification.identity_async').
Which of them something a check reads is in is not what these tests are about,
except where they say so: a verdict is asked again when either moves.
"""

import asyncio


def question(check, ctx, shape, test_ctx=None):
    """The hash of 'check' as it is asked of 'shape'. It has one: a check without is asked again every run."""
    found = asyncio.run(check.identity_async(ctx, shape, test_ctx))["hash"]
    assert found is not None, "'%s' has no hash for %s" % (check.name, shape.name)
    return found


def verdict_key(check, ctx, shape):
    """What a verdict of 'check' on 'shape' is a verdict on: '(the object's hash, the test's)'."""
    return asyncio.run(shape.get_hash_async()), question(check, ctx, shape)
