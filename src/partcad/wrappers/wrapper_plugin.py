#
# OpenVMP, 2023-2024
#
# Author: Roman Kuzmenko
# Created: 2024-09-07
#
# Licensed under Apache License, Version 2.0.
#

# This script is executed within the python sandbox environment (python runtime)
# to invoke `build1213d` scripts.

import os
import re
import runpy
import sys
from typing import Any

sys.path.append(os.path.dirname(__file__))
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again.
CACHE_VERSION = 2


def not_opened(e):
    """What an exception 'open' raised comes to, where it is an answer rather than a failure; None where it is one.

    '{"login": ...}' for a script whose toolkit says that it needs credentials,
    which every other api of it raises as well: here it is what the client is
    to do before it asks again. And '{}' for one that has no 'open', which most
    predate: the examples end in 'raise Exception("Unknown API: ...")', with
    the name of what was asked, and what was written after them does too. Not
    for one that says "Unknown API key": that is a failure, to be told.
    """
    needs_credentials = getattr(sys.modules.get("plugin_models"), "NeedsCredentials", None)
    if needs_credentials is not None and isinstance(e, needs_credentials):
        return {"login": str(e)}
    if isinstance(e, NotImplementedError) or re.search(r"\bunknown api(?:\W*$|\W+open\b)", str(e), re.IGNORECASE):
        return {}
    return None


def process(path, request):
    init_globals = {"request": request}
    # What every api may ask about the user: which of its places is nearest
    # them (see plugin_callbacks.py). Answers PartCAD gave on an earlier run of
    # this request are replayed.
    import plugin_callbacks

    init_globals["partcad_user"] = plugin_callbacks.UserCallback(request.get("callbacks"))
    if request.get("api") == "login":
        # The one api that is given a callback: 'partcad_login.open_browser'
        # (see plugin_login.py). Imported here rather than at the top, so the
        # other apis - every key a repository is asked - pay nothing for it.
        import plugin_login

        init_globals["partcad_login"] = plugin_login.LoginCallback(request.get("login"))
    # The toolkit of a provider that is an inventory system, which costs
    # nothing until the plugin asks it for something.
    init_globals["partcad_inventory"] = plugin_callbacks.InventoryCallback(request, init_globals.get("partcad_login"))
    # What a model-site plugin's toolkit says went wrong ('plugin_models.serve'),
    # forgotten first: a process can answer more than one request.
    toolkit = sys.modules.get("plugin_models")
    if toolkit is not None:
        toolkit._refusal = None  # pyright: ignore[reportAttributeAccessIssue]
    try:
        result: dict[str, Any] = runpy.run_path(
            path,
            init_globals=init_globals,
            run_name=request["api"],
        )
    except Exception as e:
        if request["api"] == "open":
            answer = not_opened(e)
            if answer is not None:
                return answer
        result = {"exception": e}
    except BaseException as e:
        # The plugin asked for the browser. Not a failure: PartCAD opens it and
        # runs 'login' again with what it brought back - or, with nobody there
        # to use one, says what to do instead. Or it asked which of its places
        # is nearest the user: PartCAD chooses, and runs it again.
        if not hasattr(e, "spec"):
            raise
        if type(e).__name__ == "PlaceNeeded":
            return {"place": e.spec}  # pyright: ignore[reportAttributeAccessIssue]
        if type(e).__name__ == "BrowserNeeded":
            return {"browser": e.spec}  # pyright: ignore[reportAttributeAccessIssue]
        if type(e).__name__ == "InstructionsNeeded":
            return {"instructions": e.spec}  # pyright: ignore[reportAttributeAccessIssue]
        raise

    if "output" in result:
        output = result["output"]
    else:
        output = {}

    # Handed back beside an answer of nothing, so that what that nothing is
    # reported as can say why ('FileFactoryPlugin'): a site that refused, a
    # login it wants. Read now, since the plugin imports the toolkit itself.
    toolkit = sys.modules.get("plugin_models")
    refusal = getattr(toolkit, "refusal", None)
    if isinstance(output, dict) and output.get("result") is None and callable(refusal) and refusal():
        output["error"] = refusal()

    if "exception" in result:
        output["exception"] = wrapper_common.exception_to_str(result["exception"])
        wrapper_common.handle_exception(result["exception"], path)

    return output


path, request = wrapper_common.handle_input()

# Call the API endpoint
result = process(path, request)

wrapper_common.handle_output(result)
