#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A shop that gives so many prices each time it is asked, and takes as many orders.

Every request but 'avail' is written to 'asked.jsonl' beside it, for a test to count.
What it answers in place of a quote it has not finished is 'partcad_utils.ask_again's.
"""

import json
import os

EACH = {"BOLT": 1.0, "PLATE": 4.0, "KNOB": 6.0}

said = request["parameters"]
api = __name__
if api != "avail":
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "asked.jsonl"), "a", encoding="utf-8") as f:
        asked = {"provider": request["plugin"], "api": api, "nonBlocking": request.get("nonBlocking", False)}
        if api == "quote":
            asked["parts"] = {name: part["count"] for name, part in sorted(request["cart"]["parts"].items())}
        else:
            asked["dryRun"] = request.get("dryRun")
        asked["knew"] = sorted((request.get("state") or {}).get("done", {}))
        f.write(json.dumps(asked) + "\n")


def in_rations(work):
    """'work' done as far as the ration goes: '(what is done, whether that is all)'."""
    done = dict((request.get("state") or {}).get("done", {}))
    for name in [name for name in work if name not in done][: int(said["ration"])]:
        done[name] = work[name]
    return done, len(done) == len(work)


def later(done, work, what):
    if not request.get("nonBlocking"):
        raise Exception("only %d can be %s at a time" % (int(said["ration"]), what))
    return {
        "status": "pending",
        "retryAfter": 0.01,
        "message": "%d of %d are %s" % (len(done), len(work), what),
        "state": {"done": done},
    }


if api == "avail":
    output = {"available": request["sku"] in said["sells"].split()}
elif api == "quote":
    parts = request["cart"]["parts"]
    work = {name: EACH[part["sku"]] * part["count"] for name, part in parts.items()}
    done, all_of_it = in_rations(work)
    if all_of_it:
        output = {
            "status": "completed",
            "price": sum(work.values()) + said["fee"],
            "currency": "USD",
            "cartId": " ".join("%s=%d" % (part["sku"], part["count"]) for _name, part in sorted(parts.items())),
        }
        if said["each"]:
            output["prices"] = work
    else:
        output = later(done, work, "priced")
elif api == "order":
    work = {line: "order-%s" % line.partition("=")[0].lower() for line in request["cartId"].split()}
    total = sum(EACH[line.partition("=")[0]] * int(line.partition("=")[2]) for line in work) + said["fee"]
    if request.get("dryRun"):
        output = {"dryRun": True, "total": total, "currency": "USD"}
    else:
        done, all_of_it = in_rations(work)
        if all_of_it:
            output = {"orderId": ", ".join(done.values()), "total": total, "currency": "USD"}
        else:
            output = later(done, work, "ordered")
