#
# PartCAD print service packages, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""X3D Studios (https://x3dstudios.com) as a PartCAD manufacturer of printed parts.

X3D slices every model itself: it takes a mesh, a material, a colour, a layer
height and an infill, and no program, no walls and no pattern of the infill. So
'test' says what of a part's settings X3D will not follow, and 'quote' refuses
to go on when X3D answers that it would print at other settings than it was
sent.

An X3D order is of one model. A cart of several parts is several orders, each
with postage of its own, and the quote says so.

The API is X3D's public one (https://x3dstudios.com/docs/api).
"""

import os
import sys
import time

# PartCAD runs this script by its path, not as a module of a package, and does
# not put its directory on 'sys.path': what is beside it is found by putting
# it there.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import printing  # noqa: E402
from printing import ERROR, WARNING, NotLoggedIn, Refused, finding  # noqa: E402

URL = "https://x3dstudios.com"
KEYS_PAGE = "/profile#api"
QUOTE_PREFIX = "x3d1"
# X3D gives its quotes a day.
QUOTE_HOURS = 24

PLASTIC = "//pub/std/manufacturing/material/plastic:"

# What X3D stocks in each material (https://x3dstudios.com/docs/materials, 29
# December 2026). A colour it does not stock is $20 more, for the spool, and is
# not offered here.
COLORS = {
    "pla": (
        "White, Black, Matte Black, Gray, Matte Dark Gray, Silver, Silk Silver, Red, Sunny Orange, Yellow, "
        "Lemon Yellow, Sakura Pink, Lavender, Blue, Cyan, Green, Mint Green, Teal Green, Olive Green, Beige, Oak, "
        "Wood, Coffee Brown, Chocolate Brown, Silk Gold, Silk Brass, Translucent Clear, Translucent Blue"
    ).split(", "),
    "petg": (
        "White, Black, Black Carbon Fiber, Gray, Red, Orange, Translucent Orange, UV Reactive Orange, Lavender, "
        "Cyan, Translucent Neon Green, Beige"
    ).split(", "),
    "abs": ["White", "Black", "Red", "Desert Sand CF"],
    "asa": ["White", "Black", "Silver", "Red", "Yellow", "Teal Green"],
    "tpu": (
        "White, Black, Gray, Silver, Red, Orange, Pink, Clear Yellow, Clear Purple, Blue, Cyan, Green, Olive Green"
    ).split(", "),
}

COUNTRIES = "US AE AT AU BE CA CH DE DK ES FI FR GB IE IN IT JP MX NL NO NZ PT SE SG".split()
# Where an address has a state X3D will not go without.
STATES = ("US", "AU", "CA", "ES", "IN", "IT", "JP", "MX")
NOZZLES = (0.2, 0.4, 0.6, 0.8)
MOST = {"CA": 20}
MOST_ANYWHERE = 50
LARGEST_FILE = 30 * 1000 * 1000

# What X3D has no field for, and what the profile it slices with has in its
# place (OrcaSlicer's "0.20mm Standard @BBL H2S").
ITS_OWN = {
    "walls": ("walls", 2),
    "topLayers": ("solid layers at the top", 5),
    "bottomLayers": ("solid layers at the bottom", 3),
    "infillPattern": ("the infill's pattern", "grid"),
}

NOTE = "Print it the way up it is in the file."

# An order is not begun with less of the script's time left than this, in seconds.
ENOUGH = 45.0


def caps(request: dict) -> dict:
    """What X3D prints: said out of this file, since it is asked of every part that might come here."""
    return {
        "materials": {
            PLASTIC
            + name: {
                "colors": printing.color_names(colors, printing.package_of(request)),
                "finishes": [{"name": "none"}],
            }
            for name, colors in COLORS.items()
        },
        "formats": ["step"],
        "methods": ["additive"],
        "apis": ["test"],
    }


def material_of(part: dict) -> str:
    """X3D's name of what the part is made of."""
    wanted = printing.material_of(part)
    name = wanted[len(PLASTIC) :].split(";")[0] if wanted.startswith(PLASTIC) else ""
    if name not in COLORS:
        raise Refused("%s is not a material X3D prints" % (wanted or "no material"))
    return name


def fields_of(part: dict, parameters: dict, package: str) -> dict:
    """What a quote and an order of the part say, by X3D's names."""
    settings = printing.settings_of(part)
    material = material_of(part)
    fields = {
        "material": material,
        "color": printing.color_of(part, COLORS[material], str(parameters.get("defaultColor") or "Black"), package),
        "quantity": printing.count_of(part),
        "supportRemoval": printing.flag(parameters.get("supportRemoval")),
        "shippingSpeed": str(parameters.get("shippingSpeed") or "standard"),
        "nozzleDiameter": round(float(settings.get("nozzle") or 0.4), 3),
        "layerHeight": round(float(settings.get("layerHeight") or 0.2), 3),
        "infill": int(round(float(settings["infill"] if settings.get("infill") is not None else 0.2) * 100)),
    }
    return fields


def review(part: dict, parameters: dict, mesh, package: str) -> list:
    """What X3D would refuse of the part, and what it would do otherwise than the part says."""
    found = []
    settings = printing.settings_of(part)
    try:
        fields = fields_of(part, parameters, package)
    except Refused as e:
        return [finding(ERROR, str(e))]
    if fields["nozzleDiameter"] not in NOZZLES:
        sizes = ", ".join("%g" % size for size in NOZZLES)
        found.append(finding(ERROR, "X3D has no %g mm nozzle: it has %s" % (fields["nozzleDiameter"], sizes)))
    if not 10 <= fields["infill"] <= 100:
        found.append(finding(ERROR, "X3D prints at an infill of 10%% to 100%%, not at %d%%" % fields["infill"]))
    if fields["quantity"] > MOST_ANYWHERE:
        found.append(finding(ERROR, "X3D prints at most %d of a part in one order" % MOST_ANYWHERE))
    if not mesh.closed:
        found.append(finding(ERROR, "its surface is not closed, so there is no inside to print"))
    elif not mesh.footprint:
        found.append(finding(WARNING, "nothing of it lies flat on the bed the way up it is printed"))
    if len(mesh.triangles) * 50 + 84 > LARGEST_FILE:
        found.append(finding(ERROR, "it takes too many triangles for the 30 MB X3D accepts"))
    otherwise = [
        "%s (%s here, %s in its profile)" % (name, settings[key], its)
        for key, (name, its) in ITS_OWN.items()
        if settings.get(key) is not None and settings[key] != its
    ]
    if otherwise:
        found.append(
            finding(
                WARNING,
                "X3D slices it with settings of its own and is not told %s: what was worked out of the print is what "
                "to expect, not what is promised" % ", ".join(otherwise),
            )
        )
    return found


def test(request: dict) -> dict:
    """Whether X3D would print the parts: checked here, against what it publishes. Nothing is sent to it."""
    found = []
    for label, part in printing.parts_of(request):
        mesh = printing.mesh_of(printing.step_of(label, part), printing.settings_of(part).get("toolAxis"))
        for one in review(part, request.get("parameters") or {}, mesh, printing.package_of(request)):
            found.append(finding(one["severity"], "%s: %s" % (label, one["message"])))
    return {"passed": not any(one["severity"] == ERROR for one in found), "findings": found}


#
# X3D
#


def connect(parameters: dict) -> printing.Api:
    key = str(parameters.get("apiKey") or "").strip()
    if not key:
        raise NotLoggedIn("there is no API key of your X3D account here: 'pc login' takes one")
    api = printing.Api("X3D", str(parameters.get("apiUrl") or URL), {"Authorization": "Bearer " + key})
    api.key = key
    return api


def price(api, fields: dict, file=None) -> dict:
    """X3D's price of one part: what it charges for an order of the same fields, from its own slice of the model.

    Raises Refused where X3D would print at other settings than it was sent:
    it moves what it does not take to the nearest it does, and says so only in
    what it answers.
    """
    while True:
        try:
            quoted = api.call("POST", "/api/print/quotes", fields=fields, files={"file": file} if file else None)
            break
        except printing.ApiError as e:
            wait = min(max(e.retry_after or 10.0, 2.0), 30.0)
            if e.code != "still_weighing":
                raise
            if wait + 5.0 > api.left():
                raise Refused("X3D is still working out what it takes to print: ask again in a few minutes")
            api.sleep(wait)
    where = "X3D's quote"
    applied = printing.need(quoted, "applied", dict, where)
    changed = [
        "%s %s, not %s" % (name, applied[name], fields[name])
        for name in ("material", "color", "quantity", "infill", "nozzleDiameter", "layerHeight", "shippingSpeed")
        if name in applied and not same(applied[name], fields[name])
    ]
    if changed:
        raise Refused("X3D would print it at %s" % "; ".join(changed))
    if printing.need(quoted, "measurement.source", str, where) != "slicer":
        raise Refused("X3D has only estimated what it takes to print, and would charge the difference later")
    return {
        "cents": printing.cents(quoted.get("estimatedCost"), where),
        "currency": printing.need(quoted, "currency", str, where).upper(),
        "modelUrl": printing.need(quoted, "modelUrl", str, where),
        "breakdown": quoted.get("breakdown") if isinstance(quoted.get("breakdown"), dict) else {},
        "grams": quoted["measurement"].get("grams"),
        "hours": quoted["measurement"].get("printHours"),
        "shipsBy": quoted.get("shipsBy"),
        "arrives": quoted.get("arrives") if isinstance(quoted.get("arrives"), dict) else {},
    }


def same(theirs, ours) -> bool:
    if isinstance(ours, str) or isinstance(theirs, str):
        return str(theirs).lower() == str(ours).lower()
    try:
        return abs(float(theirs) - float(ours)) < 1e-6
    except (TypeError, ValueError):
        return False


def destination(request: dict) -> tuple:
    """Where the parts go, as '(country, whether PartCAD was told)'."""
    country = printing.country_of(request)
    if country and country not in COUNTRIES:
        raise Refused("X3D does not ship to %s" % country)
    return country or "US", bool(country)


def quote(request: dict) -> dict:
    """The price of the cart, postage included, and the id to order it by."""
    parameters = request.get("parameters") or {}
    api = connect(parameters)
    country, told = destination(request)
    most = MOST.get(country, MOST_ANYWHERE)
    package = printing.package_of(request)
    ready = []
    for label, part in printing.parts_of(request):
        mesh = printing.mesh_of(printing.step_of(label, part), printing.settings_of(part).get("toolAxis"))
        errors = [one["message"] for one in review(part, parameters, mesh, package) if one["severity"] == ERROR]
        if printing.count_of(part) > most:
            errors.append("X3D prints at most %d of a part in one order there" % most)
        if errors:
            raise Refused("%s: X3D would not print it: %s" % (label, "; ".join(errors)))
        fields = dict(fields_of(part, parameters, package), country=country)
        ready.append((label, fields, (printing.file_name(label, "stl"), mesh.stl(), "model/stl")))

    lines, said, total, currency = [], [], 0, None
    for label, fields, file in ready:
        try:
            priced = price(api, fields, file)
        except NotLoggedIn:
            raise
        except Refused as e:
            raise Refused("%s: %s" % (label, e))
        if currency not in (None, priced["currency"]):
            raise printing.Unanswered("X3D priced one part in %s and another in %s" % (currency, priced["currency"]))
        currency = priced["currency"]
        total += priced["cents"]
        lines.append({"n": label, "u": priced["modelUrl"], "f": fields, "p": priced["cents"]})
        said.append("%s: %s" % (label, describe(priced)))
    message = "; ".join(said)
    if len(lines) > 1:
        message += ". X3D takes one model in an order, so these are %d orders, each with its own postage" % len(lines)
    if not told:
        message += (
            ". Priced to an address in the United States, since PartCAD was not told where it goes ('countryCode' in "
            "the 'user:' section of its configuration)"
        )
    if api.key.startswith("x3d_test_"):
        message += ". With a test key: an order of it prints nothing and charges nothing"
    record = {"t": round(time.time()), "k": printing.fingerprint(api.key), "c": country, "m": currency, "l": lines}
    return {
        "qos": (request.get("cart") or {}).get("qos"),
        "price": total / 100.0,
        "currency": currency,
        "cartId": printing.encode_quote(QUOTE_PREFIX, record),
        "message": message,
    }


def describe(priced: dict) -> str:
    """What a price is made of, and when it would come."""
    names = {
        "print": "print",
        "shipping": "postage",
        "smallCartFee": "small order fee",
        "newColourFee": "new colour fee",
        "priorityPrintFee": "priority",
        "supportRemovalFee": "supports taken off",
    }
    parts = []
    for key, name in names.items():
        amount = priced["breakdown"].get(key)
        if isinstance(amount, (int, float)) and not isinstance(amount, bool) and amount:
            parts.append("%s %s" % (name, printing.dollars(printing.cents(amount), priced["currency"])))
    text = printing.dollars(priced["cents"], priced["currency"])
    if parts:
        text += " (%s)" % ", ".join(parts)
    if priced["arrives"].get("from") and priced["arrives"].get("to"):
        text += ", there between %s and %s" % (priced["arrives"]["from"], priced["arrives"]["to"])
    return text


def order(request: dict) -> dict:
    """Order a quote: one X3D order for each different part, for no more than was agreed to altogether.

    Each is asked for under a name made of the quote and its line, so that the
    same quote ordered twice is one order. An order X3D takes for more than it
    had just quoted is cancelled, and so are those before it.
    """
    allowed = printing.agreed(request)
    parameters = request.get("parameters") or {}
    record = printing.decode_quote(QUOTE_PREFIX, request.get("cartId"), QUOTE_HOURS)
    api = connect(parameters)
    if record["k"] != printing.fingerprint(api.key):
        raise Refused("this quote was made with another X3D key: quote again")
    required = ["name", "line1", "city", "zip", "country"]
    if record["c"] in STATES:
        required.append("state")
    if record["c"] == "CA":
        required.append("phone")
    address = printing.ship_to(request, required)
    if address["country"] != record["c"]:
        raise Refused(
            "this quote is for %s, and the parts now go to %s: quote again" % (record["c"], address["country"])
        )

    currency = record["m"]
    priced = []
    for line in record["l"]:
        now = price(api, dict(line["f"], modelUrl=line["u"]))
        if now["currency"] != currency:
            raise Refused("X3D now prices it in %s, not in %s: quote again" % (now["currency"], currency))
        priced.append(now)
    total = sum(now["cents"] for now in priced)
    summary = "%s to %s" % (
        "; ".join("%s: %s" % (line["n"], describe(now)) for line, now in zip(record["l"], priced)),
        printing.place(address),
    )
    if allowed is None:
        return {"dryRun": True, "total": total / 100.0, "currency": currency, "message": summary}
    cap, agreed_in = allowed
    if agreed_in != currency:
        raise Refused("X3D charges in %s, and the total was agreed in %s: nothing was ordered" % (currency, agreed_in))
    if total > cap:
        raise Refused(
            "it comes to %s now, more than the %s agreed to: nothing was ordered"
            % (printing.dollars(total, currency), printing.dollars(cap, currency))
        )
    placed = []
    for number, (line, now) in enumerate(zip(record["l"], priced)):
        try:
            taken = place_one(api, line, now, address, printing.order_key(request["cartId"], number))
        except Refused as e:
            raise Refused("%s: %s%s" % (line["n"], e, undo(api, placed)))
        placed.append(taken)
        if taken["cents"] > now["cents"] or taken["currency"] != currency or taken["estimated"]:
            raise Refused(
                "%s: X3D took the order at %s%s, not at the %s it had quoted%s"
                % (
                    line["n"],
                    printing.dollars(taken["cents"], taken["currency"]),
                    ", as an estimate it may still raise" if taken["estimated"] else "",
                    printing.dollars(now["cents"], currency),
                    undo(api, placed),
                )
            )
    unpaid = [one for one in placed if not one["paid"]]
    message = " ".join(one["message"] for one in placed if one["message"]) or summary
    if unpaid:
        message = "Ordered and NOT paid for, and X3D prints nothing until it is: %s. %s" % (
            ", ".join("%s at %s" % (one["code"], one["url"]) for one in unpaid),
            message,
        )
    return {
        "orderId": ", ".join(one["code"] for one in placed),
        "total": sum(one["cents"] for one in placed) / 100.0,
        "currency": currency,
        "url": (unpaid or placed)[0]["url"],
        "message": message,
    }


def place_one(api, line: dict, now: dict, address: dict, key: str) -> dict:
    """Place one order, or find that it was placed: X3D gives the same answer to the same key."""
    if api.left() < ENOUGH:
        raise Refused(
            "there was no time left to order it in: PC_PLUGIN_QUERY_TIMEOUT gives a plugin more than its 180 seconds"
        )
    fields = dict(
        line["f"],
        modelUrl=line["u"],
        note=NOTE,
        recipientName=address["name"],
        street1=address["line1"],
        city=address["city"],
        zip=address["zip"],
        country=address["country"],
    )
    for name, value in (
        ("street2", address["line2"]),
        ("state", address["state"]),
        ("email", address["email"]),
        ("phone", address["phone"]),
    ):
        if value:
            fields[name] = value
    for again in (True, False):
        try:
            taken = api.call("POST", "/api/print/orders", fields=fields, headers={"Idempotency-Key": key})
            break
        except printing.ApiError as e:
            if e.code == "idempotency_key_reused":
                raise Refused("this quote was ordered already, to another address: quote again to order it once more")
            if e.code == "request_outcome_unknown" or (e.status >= 500 and not again):
                raise unknown(api, e)
            if e.status < 500 and not (again and e.code == "request_in_progress"):
                raise
        except printing.Unanswered as e:
            if not again:
                raise unknown(api, e)
        api.sleep(5.0)
    where = "X3D's order"
    code = printing.need(taken, "code", str, where)
    if gone(api, code):
        raise Refused(
            "this quote was ordered already, as %s, which was cancelled since: quote again to order it" % code
        )
    breakdown = taken.get("breakdown") if isinstance(taken.get("breakdown"), dict) else {}
    paid = taken.get("paid") is True
    url = taken.get("statusUrl") if paid else (taken.get("paymentUrl") or taken.get("statusUrl"))
    return {
        "code": code,
        "cents": printing.cents(taken.get("estimatedCost"), where),
        "currency": str(taken.get("currency") or now["currency"]).upper(),
        "estimated": breakdown.get("weighedBy") == "estimate",
        "paid": paid,
        "url": url or api.base + "/profile",
        "message": str(taken.get("message") or ""),
    }


def gone(api, code: str) -> bool:
    """Whether an order is one no longer: a key used before gets the answer of then, whatever happened to its order since."""
    try:
        return str(api.call("GET", "/api/print/orders/" + code).get("status")).upper() in ("CANCELLED", "REJECTED")
    except Refused:
        return False  # It was placed. What cannot be read now is not a reason to say otherwise.


def unknown(api, e) -> Refused:
    return Refused(
        "the order may or may not have been placed (%s): see %s/profile. Ordering the same quote again places it once"
        % (e, api.base)
    )


def undo(api, placed: list) -> str:
    """Cancel what was ordered before something went wrong, and say how that went, as the end of a sentence."""
    said = []
    for one in placed:
        if not one["paid"]:
            said.append("%s was not paid for, so it is not printed" % one["code"])
            continue
        try:
            api.call("POST", "/api/print/orders/%s/cancel" % one["code"])
            said.append("%s was cancelled and its money sent back" % one["code"])
        except Refused as e:
            said.append("%s STANDS and could not be cancelled (%s): see %s" % (one["code"], e, one["url"]))
    return ". %s. Quote again before ordering again" % ". ".join(said) if said else ". Nothing was ordered"


def login(request: dict, partcad_login) -> dict:
    """Take an API key of the user's account, which they make on X3D's page and copy."""
    parameters = request.get("parameters") or {}

    def try_key(key: str) -> str:
        """Ask for one of the account's orders, which reads and changes nothing."""
        connect(dict(parameters, apiKey=key)).call("GET", "/api/print/orders", query={"limit": 1})
        kind = "a test key: it prints nothing and charges nothing" if key.startswith("x3d_test_") else "a live key"
        return "Logged in to X3D with %s" % kind

    key = str(parameters.get("apiKey") or "").strip()
    if key:
        try:
            return {"parameters": {"apiKey": key}, "message": try_key(key)}
        except NotLoggedIn:
            pass
    page = str(parameters.get("apiUrl") or URL).rstrip("/") + KEYS_PAGE
    got = partcad_login.open_browser(
        url=page,
        title="X3D Studios",
        capture=[
            {
                "name": "apiKey",
                "ask": {"label": "The API key X3D shows once, when it is made", "secret": True},
                "match": "^x3d_(live|test)_[A-Za-z0-9_-]+$",
            }
        ],
        instructions=(
            "Sign in to X3D Studios and make an API key at %s. A test key prints nothing and charges nothing. A live "
            "key only makes payment links until you turn card payments on for it there. An account has one live key: "
            "making a new one ends the one before it, wherever that is used." % page
        ),
    )
    key = str(got["apiKey"]).strip()
    return {"parameters": {"apiKey": key}, "message": try_key(key)}


if "request" in globals():
    if __name__ == "caps":
        output = caps(request)  # noqa: F821
    elif __name__ == "test":
        output = test(request)  # noqa: F821
    elif __name__ == "quote":
        output = quote(request)  # noqa: F821
    elif __name__ == "order":
        output = order(request)  # noqa: F821
    elif __name__ == "login":
        output = {"result": login(request, partcad_login)}  # noqa: F821
    else:
        raise Exception("Unknown API: {}".format(__name__))
