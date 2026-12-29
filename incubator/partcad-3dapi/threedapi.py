#
# PartCAD print service packages, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""3DAPI (https://dapi.digital) as a PartCAD manufacturer of printed parts.

3DAPI takes a slicer's project - a '.3mf' holding the model and the settings to
slice it with - so the walls, the layers and the infill a part was analysed
with go along with its model. It may write settings of its own printers into a
copy of it ("the production version"), which is what it prints; 'quote' reads
that copy back, and refuses to go on where what was analysed did not survive.

The project is for the printer 3DAPI prints on, a Bambu Lab P1S, over the
settings OrcaSlicer publishes for it (see `project.py`).

The API is 3DAPI's public one for integrators
(https://public-api.dapi.digital/docs). An order is paid out of the wallet of
the user's 3DAPI account.
"""

import hashlib
import os
import re
import sys
import time

# PartCAD runs this script by its path, not as a module of a package, and does
# not put its directory on 'sys.path': what is beside it is found by putting
# it there.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import printing  # noqa: E402
import project  # noqa: E402
from printing import ERROR, WARNING, NotLoggedIn, Refused, finding  # noqa: E402

URL = "https://public-api.dapi.digital"
KEYS_PAGE = "https://dapi.digital/integrator/api-keys"
QUOTE_PREFIX = "dapi1"
# 3DAPI gives its quotes no end, but remembers for a day what an order was asked
# for under: older than that, a quote ordered twice would be two orders.
QUOTE_HOURS = 20
CURRENCY = "USD"

PLASTIC = "//pub/std/manufacturing/material/plastic:"

# 3DAPI's catalog ('GET /v2/materials', 29 December 2026). What 'caps' offers;
# the material itself is looked up in the catalog as it is when it is quoted.
COLORS = {
    "pla": "Black Blue Brown Clear Gray Green Orange Pink Purple Red White Yellow".split(),
    "petg": "Black Blue Clear Gray Green Orange Pink Purple Red White Yellow".split(),
}

NOT_SERVED = ("RU", "BY", "IR", "SY")
MOST = 10000
LARGEST_FILE = 250 * 1024 * 1024
# The part of the P1S's plate nothing is printed on, at its front left.
PLATE = (256.0, 256.0)
EXCLUDED = (18.0, 28.0)

SCOPES = ("quotes:read", "quotes:write", "orders:read", "orders:write")

# How long a quote waits between looks at whether 3DAPI has sliced it ("one to
# a few minutes"), and what it leaves to read and compare the result, in seconds.
LOOK = 5.0
AFTER = 25.0


def caps(request: dict) -> dict:
    """What 3DAPI prints: said out of this file, since it is asked of every part that might come here."""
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
    """The plastic the part is made of, by 3DAPI's name of it."""
    wanted = printing.material_of(part)
    name = wanted[len(PLASTIC) :].split(";")[0] if wanted.startswith(PLASTIC) else ""
    if name not in COLORS:
        raise Refused("%s is not a material 3DAPI prints" % (wanted or "no material"))
    return name


def color_of(part: dict, parameters: dict, package: str) -> str:
    return printing.color_of(part, COLORS[material_of(part)], str(parameters.get("defaultColor") or "Black"), package)


def review(part: dict, parameters: dict, mesh, package: str) -> list:
    """What 3DAPI would refuse of the part, by the requirements it publishes for its files."""
    found = []
    settings = printing.settings_of(part)
    try:
        color_of(part, parameters, package)
        if printing.count_of(part) > MOST:
            found.append(finding(ERROR, "3DAPI prints at most %d of a part in one line of an order" % MOST))
    except Refused as e:
        found.append(finding(ERROR, str(e)))
    if abs(float(settings.get("nozzle") or 0.4) - 0.4) > 1e-6:
        found.append(finding(ERROR, "3DAPI prints with a 0.4 mm nozzle, not with one of %g mm" % settings["nozzle"]))
    if not mesh.closed:
        found.append(finding(ERROR, "its surface is not closed, which 3DAPI's slicer fails on"))
    elif not mesh.footprint:
        found.append(finding(ERROR, "it has no flat bottom to sit on the build plate, the way up it is printed"))
    # In the middle of the plate, where the project puts it.
    if all((PLATE[i] - mesh.size[i]) / 2.0 < EXCLUDED[i] for i in (0, 1)):
        found.append(finding(ERROR, "it reaches the corner of the printer's plate that nothing is printed on"))
    if settings.get("layerHeight") and abs(settings["layerHeight"] - 0.2) > 1e-6:
        found.append(
            finding(
                WARNING,
                "3DAPI asks for layers of 0.2 mm, and this has them at %g mm: its quote says whether it keeps them"
                % settings["layerHeight"],
            )
        )
    return found


def test(request: dict) -> dict:
    """Whether 3DAPI would print the parts: checked here, against what it publishes. Nothing is sent to it."""
    found = []
    for label, part in printing.parts_of(request):
        mesh = printing.mesh_of(printing.step_of(label, part), printing.settings_of(part).get("toolAxis"))
        for one in review(part, request.get("parameters") or {}, mesh, printing.package_of(request)):
            found.append(finding(one["severity"], "%s: %s" % (label, one["message"])))
    return {"passed": not any(one["severity"] == ERROR for one in found), "findings": found}


#
# 3DAPI
#


def connect(parameters: dict) -> printing.Api:
    key = str(parameters.get("apiKey") or "").strip()
    if not key:
        raise NotLoggedIn("there is no API key of your 3DAPI account here: 'pc login' takes one")
    api = printing.Api("3DAPI", str(parameters.get("apiUrl") or URL), {"x-api-key": key})
    api.key = key
    return api


def catalog(api) -> dict:
    """3DAPI's materials as they are now, by the plastic and the colour."""
    found, cursor = {}, None
    while True:
        query = {"limit": 100}
        if cursor:
            query["cursor"] = cursor
        page = api.call("GET", "/v2/materials", query=query)
        for one in printing.need(page, "data", list, "3DAPI's catalog"):
            if one.get("id") and one.get("filament_type") and one.get("color") and not one.get("custom"):
                found[(str(one["filament_type"]).lower(), str(one["color"]).lower())] = one
        cursor = page.get("next_cursor") if page.get("has_more") else None
        if not cursor:
            return found


def money(value, where: str) -> int:
    """An amount of 3DAPI's: '{"amount": <cents>, "currency": "usd"}'."""
    amount = printing.need(value, "amount", int, where)
    if amount < 0 or printing.need(value, "currency", str, where).upper() != CURRENCY:
        raise printing.Unanswered("%s is %r, which is no price in %s" % (where, value, CURRENCY))
    return amount


def upload(api, label: str, data: bytes) -> dict:
    """Have the project quoted, and the quote as 3DAPI first answers it: 'processing'.

    Under names made of the file, so that asking again within a day, after a
    slow or an interrupted quote, goes on with the one there is: an account
    3DAPI has not approved yet has 25 of them.
    """
    digest = hashlib.sha256(data).hexdigest()[:32]
    name = printing.file_name(label, "3mf")
    slot = api.call(
        "POST",
        "/v2/uploads",
        body={"purpose": "quote_file", "file_name": name, "content_type": "model/3mf", "size_bytes": len(data)},
        headers={"Idempotency-Key": "partcad-upload-%s" % digest},
    )
    where = "3DAPI's upload"
    trouble = None
    try:
        api.put(printing.need(slot, "upload_url", str, where), data, slot.get("headers"))
    except Refused as e:
        # The answer to a name used before is of an address that may have closed since: its file is there already.
        trouble = e
    try:
        return api.call(
            "POST",
            "/v2/quotes",
            body={"file": {"upload": printing.need(slot, "id", str, where)}, "name": label[:200]},
            headers={"Idempotency-Key": "partcad-quote-%s" % digest},
        )
    except printing.ApiError as e:
        raise trouble if trouble is not None and e.status == 422 else e


def sliced(api, quote_id: str) -> dict:
    """The quote once 3DAPI has sliced the file and priced it."""
    while True:
        found = api.call("GET", "/v2/quotes/" + quote_id)
        status = printing.need(found, "status", str, "3DAPI's quote")
        if status == "ready":
            return found
        if status == "failed":
            raise Refused("3DAPI could not slice it: %s" % (found.get("failure_reason") or "it did not say why"))
        if api.left() < LOOK + AFTER:
            raise Refused("3DAPI is still slicing it: quote again in a minute, which goes on with the same quote")
        api.sleep(LOOK)


def kept(api, found: dict, asked: dict) -> list:
    """How the file 3DAPI prints differs from the one it was sent, in what the part was analysed with; '[]' for not at all."""
    production = (found.get("file") or {}).get("production_version")
    if not production:
        # "Null when your upload is printed as it is".
        return []
    address = printing.need(production, "download_url", str, "3DAPI's quote")
    try:
        prints = project.settings_in(api.fetch(address, LARGEST_FILE))
    except project.NotAProject as e:
        raise Refused("what 3DAPI would print cannot be checked against what was analysed: %s" % e)
    return project.differences(asked, prints)


def ready_for_orders(api) -> str:
    """Why the account cannot order yet, or '' when it can."""
    account = api.call("GET", "/v2/integrator/onboarding")
    blockers = [str(one) for one in account.get("order_blockers") or []]
    if account.get("status") != "approved":
        return (
            "3DAPI has not approved your account yet (%s): it does after reviewing %s files of yours, of which it has "
            "approved %s. A quote of each comes from here; they are sent for review on 3DAPI's site"
            % (
                account.get("status") or "it did not say why",
                account.get("required_files") or 10,
                account.get("approved_files") or 0,
            )
        )
    if "billing_details_missing" in blockers:
        return "your 3DAPI account has no billing details yet: add them in its dashboard, under Finance > Wallet"
    return "3DAPI says your account cannot order yet: %s" % ", ".join(blockers) if blockers else ""


def postage(api, country: str, lines: list) -> int:
    where = "3DAPI's shipping estimate"
    estimate = api.call(
        "POST",
        "/v2/integrator/orders/shipping-estimate",
        body={"country": country, "items": [{"quote": line["q"], "quantity": line["n"]} for line in lines]},
    )
    return money(printing.need(estimate, "total", dict, where), where)


def quote(request: dict) -> dict:
    """The price of the cart, delivered where PartCAD knows it goes, and the id to order it by."""
    parameters = request.get("parameters") or {}
    api = connect(parameters)
    country = printing.country_of(request)
    if country in NOT_SERVED:
        raise Refused("3DAPI does not deliver to %s" % country)
    package = printing.package_of(request)
    ready = []
    for label, part in printing.parts_of(request):
        settings = printing.settings_of(part)
        mesh = printing.mesh_of(printing.step_of(label, part), settings.get("toolAxis"))
        errors = [one["message"] for one in review(part, parameters, mesh, package) if one["severity"] == ERROR]
        if errors:
            raise Refused("%s: 3DAPI would not print it: %s" % (label, "; ".join(errors)))
        ready.append((label, part, settings, mesh))

    materials = catalog(api)
    sent = []
    for label, part, settings, mesh in ready:
        plastic, color = material_of(part), color_of(part, parameters, package)
        material = materials.get((plastic, color.lower()))
        if material is None:
            raise Refused("%s: 3DAPI no longer has %s in %s" % (label, plastic.upper(), color))
        asked = project.settings(settings, plastic, material.get("color_hex") or "#000000")
        data = project.write(label, mesh, asked)
        if len(data) > LARGEST_FILE:
            raise Refused("%s: its project is over the 250 MB 3DAPI takes" % label)
        started = upload(api, label, data)
        sent.append((label, part, asked, material, printing.need(started, "id", str, "3DAPI's quote")))

    lines, said, total = [], [], 0
    for label, part, asked, material, quote_id in sent:
        try:
            found = sliced(api, quote_id)
            changed = kept(api, found, asked)
        except NotLoggedIn:
            raise
        except Refused as e:
            raise Refused("%s: %s" % (label, e))
        if changed and not printing.flag(parameters.get("acceptChanges")):
            raise Refused(
                "%s: 3DAPI would print it otherwise than it was analysed: %s. Set 'acceptChanges' to have it printed "
                "like that" % (label, "; ".join(changed))
            )
        slots = [one.get("slot") for one in found.get("suggested_materials") or []]
        if slots != [1]:
            raise Refused("%s: 3DAPI would print it with the filaments %s, not with its one" % (label, slots))
        each, count = money(printing.need(found, "price", dict, "3DAPI's quote"), "3DAPI's quote"), printing.count_of(
            part
        )
        total += each * count
        lines.append({"l": label, "q": quote_id, "n": count, "m": material["id"], "p": each})
        text = "%s: %s each, in %s" % (label, printing.dollars(each), material.get("name") or material["id"])
        if changed:
            text += ", with what 3DAPI changed (%s)" % "; ".join(changed)
        said.append(text)
    message = "; ".join(said)
    if country:
        shipping = postage(api, country, lines)
        total += shipping
        message += "; %s postage to %s" % (printing.dollars(shipping), country)
    else:
        message += (
            "; without postage, since PartCAD was not told where it goes ('countryCode' in the 'user:' section of its "
            "configuration)"
        )
    record = {"t": round(time.time()), "k": printing.fingerprint(api.key), "l": lines}
    return {
        "qos": (request.get("cart") or {}).get("qos"),
        "price": total / 100.0,
        "currency": CURRENCY,
        "cartId": printing.encode_quote(QUOTE_PREFIX, record),
        "message": message,
    }


def order(request: dict) -> dict:
    """Order a quote, paid from the account's 3DAPI wallet, for no more than was agreed to.

    It is ordered under a name made of the quote, so that the same quote
    ordered twice within a day is one order. One 3DAPI takes for more than it
    had said is cancelled, which it does for the whole amount until it is
    being made.
    """
    allowed = printing.agreed(request)
    record = printing.decode_quote(QUOTE_PREFIX, request.get("cartId"), QUOTE_HOURS)
    api = connect(request.get("parameters") or {})
    if record["k"] != printing.fingerprint(api.key):
        raise Refused("this quote was made with another 3DAPI key: quote again")
    # Postal codes and states are not something every country has.
    address = printing.ship_to(request, ("name", "line1", "city", "country", "email"))
    if address["country"] in NOT_SERVED:
        raise Refused("3DAPI does not deliver to %s" % address["country"])
    why = ready_for_orders(api)
    if why:
        raise Refused(why)
    lines = record["l"]
    for line in lines:
        found = api.call("GET", "/v2/quotes/" + line["q"])
        if found.get("status") != "ready" or (found.get("approval") or {}).get("status") == "rejected":
            raise Refused("%s: 3DAPI no longer takes this quote: quote again" % line["l"])
        if money(found.get("price"), "3DAPI's quote") != line["p"]:
            raise Refused("%s: 3DAPI prices it otherwise now: quote again" % line["l"])
    parts = sum(line["p"] * line["n"] for line in lines)
    shipping = postage(api, address["country"], lines)
    total = parts + shipping
    summary = "%s: %s of prints and %s postage, to %s, paid from your 3DAPI wallet" % (
        printing.dollars(total),
        printing.dollars(parts),
        printing.dollars(shipping),
        printing.place(address),
    )
    if allowed is None:
        summary += (
            ". What the wallet is short of is charged to the card saved there, as a top-up, with the VAT your billing "
            "country has on that"
        )
        return {"dryRun": True, "total": total / 100.0, "currency": CURRENCY, "message": summary}
    cap, agreed_in = allowed
    if agreed_in != CURRENCY:
        raise Refused(
            "3DAPI charges in %s, and the total was agreed in %s: nothing was ordered" % (CURRENCY, agreed_in)
        )
    if total > cap:
        raise Refused(
            "it comes to %s now, more than the %s agreed to: nothing was ordered"
            % (printing.dollars(total), printing.dollars(cap))
        )

    key = printing.order_key(request["cartId"])
    body = {
        "mode": "wallet",
        "items": [
            {"quote": line["q"], "quantity": line["n"], "materials": [{"slot": 1, "material": line["m"]}]}
            for line in lines
        ],
        "shipping_address": {"line1": address["line1"], "city": address["city"], "country_code": address["country"]},
        "customer": {"name": address["name"], "email": address["email"]},
        "reference": key,
    }
    for name, value in (("line2", "line2"), ("state", "state"), ("postal_code", "zip")):
        if address[value]:
            body["shipping_address"][name] = address[value]
    if address["phone"]:
        body["customer"]["phone"] = address["phone"]
    taken = place(api, body, key)
    where = "3DAPI's order"
    order_id = printing.need(taken, "id", str, where)
    number = str(taken.get("number") or order_id)
    if gone(api, order_id):
        raise Refused(
            "this quote was ordered already, as %s, which was cancelled since: quote again to order it" % number
        )
    charged = money(printing.need(taken, "charges.total", dict, where), where)
    if charged > cap:
        raise Refused(
            "3DAPI took the order at %s, more than the %s agreed to. %s"
            % (printing.dollars(charged), printing.dollars(cap), undo(api, order_id, number))
        )
    message = "Order %s: %s" % (number, summary)
    if taken.get("status") == "on_hold":
        message += ". 3DAPI holds it back for now, and says why in its dashboard"
    return {
        "orderId": number,
        "total": charged / 100.0,
        "currency": CURRENCY,
        "url": "https://dapi.digital/integrator",
        "message": message,
    }


def place(api, body: dict, key: str) -> dict:
    """Place the order, or find that it was placed: 3DAPI gives the same answer to the same key for a day."""
    for again in (True, False):
        try:
            return api.call("POST", "/v2/integrator/orders", body=body, headers={"Idempotency-Key": key})
        except printing.ApiError as e:
            if e.code == "idempotency_key_reused":
                raise Refused("this quote was ordered already, to another address: quote again to order it once more")
            if e.status >= 500 and e.code != "card_payments_unavailable":
                # 3DAPI keeps the failure under the key, so asking again tells nothing more.
                raise unknown(e)
            if not again or e.code != "idempotency_request_in_progress":
                raise
        except printing.Unanswered as e:
            if not again:
                raise unknown(e)
        api.sleep(5.0)
    raise AssertionError("not reached")


def gone(api, order_id: str) -> bool:
    """Whether an order is one no longer: a key used before gets the answer of then, whatever happened to its order since."""
    try:
        status = api.call("GET", "/v2/integrator/orders/" + order_id).get("status")
    except Refused:
        return False  # It was placed. What cannot be read now is not a reason to say otherwise.
    return status in ("cancelled", "rejected")


def unknown(e) -> Refused:
    return Refused(
        "the order may or may not have been placed (%s): see https://dapi.digital/integrator before ordering again" % e
    )


def undo(api, order_id: str, number: str) -> str:
    try:
        api.call(
            "POST",
            "/v2/integrator/orders/%s/cancel" % order_id,
            headers={"Idempotency-Key": "partcad-cancel-%s" % order_id},
        )
        return "It was cancelled, and its money is back in your wallet. Quote again before ordering again"
    except Refused as e:
        return "Order %s STANDS and could not be cancelled (%s): see https://dapi.digital/integrator" % (number, e)


def login(request: dict, partcad_login) -> dict:
    """Take an API key of the user's account, which they make in its dashboard and copy."""
    parameters = request.get("parameters") or {}

    def try_key(key: str) -> str:
        """Ask who the key belongs to, which reads and changes nothing."""
        me = connect(dict(parameters, apiKey=key)).call("GET", "/v2/me")
        if me.get("kind") != "integrator":
            raise Refused(
                "this is a designer's key: 3DAPI quotes files to integrators only, whose keys are at " + KEYS_PAGE
            )
        scopes = me.get("effective_scopes") or me.get("scopes") or []
        missing = [scope for scope in SCOPES if scope not in scopes]
        if missing:
            raise Refused("the key may not do what this needs: make one with the scopes %s" % ", ".join(SCOPES))
        return "Logged in to 3DAPI"

    key = str(parameters.get("apiKey") or "").strip()
    if key:
        try:
            return {"parameters": {"apiKey": key}, "message": try_key(key)}
        except NotLoggedIn:
            pass
    got = partcad_login.open_browser(
        url=KEYS_PAGE,
        title="3DAPI",
        capture=[
            {
                "name": "apiKey",
                "ask": {"label": "The API key, made with the scopes %s" % ", ".join(SCOPES), "secret": True},
                "match": r"^\S{8,}$",
            }
        ],
        instructions=(
            "Sign in to 3DAPI's API dashboard as an integrator, and make an API key with the scopes %s at %s."
            % (", ".join(SCOPES), KEYS_PAGE)
        ),
    )
    key = re.sub(r"\s", "", str(got["apiKey"]))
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
