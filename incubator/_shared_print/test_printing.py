#
# PartCAD print service packages, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The part every print service package shares: the model, the requests, the money and the quote."""

import hashlib
import json
import math
import os
import struct
import time

import printing
import pytest
from printing import Refused

HERE = os.path.dirname(os.path.abspath(__file__))


def test_this_copy_is_the_shared_one():
    """'printing.sha256' is what 'copy.sh' wrote; a copy edited here rather than there is caught."""
    recorded = os.path.join(HERE, "printing.sha256")
    if not os.path.exists(recorded):
        pytest.skip("the shared copy itself: there is no digest to hold it to")
    with open(recorded) as stream:
        digest = stream.read().split()[0]
    with open(os.path.join(HERE, "printing.py"), "rb") as stream:
        assert hashlib.sha256(stream.read()).hexdigest() == digest, "edit incubator/_shared_print and run copy.sh"


def test_the_model_is_a_closed_mesh_standing_on_the_bed(step):
    mesh = printing.mesh_of(step())
    assert mesh.size == pytest.approx((60, 40, 6))
    assert mesh.closed
    hole = math.pi * 2.2**2
    assert mesh.volume == pytest.approx((60 * 40 - hole) * 6, rel=1e-3)
    assert mesh.footprint == pytest.approx(60 * 40 - hole, rel=1e-3)


@pytest.mark.parametrize(
    "axis, size",
    [("-Z", (60, 40, 6)), ("+z", (60, 40, 6)), ("+X", (6, 40, 60)), ("-x", (6, 40, 60)), ("Y", (60, 6, 40))],
)
def test_the_model_is_turned_the_way_it_is_printed(step, axis, size):
    mesh = printing.mesh_of(step(), axis)
    assert mesh.size == pytest.approx(size)
    assert mesh.closed and mesh.volume > 0


def test_a_nozzle_along_an_axis_ends_up_pointing_down():
    for name, axis in printing.AXES.items():
        turn = printing.rotation(name)
        if turn is None:
            assert axis == (0.0, 0.0, -1.0)
            continue
        (ux, uy, uz), degrees = turn
        s, c = math.sin(math.radians(degrees)), math.cos(math.radians(degrees))
        x, y, z = axis
        dot = ux * x + uy * y + uz * z
        turned = [
            a * c + b * s + u * dot * (1 - c)
            for a, b, u in zip(axis, (uy * z - uz * y, uz * x - ux * z, ux * y - uy * x), (ux, uy, uz))
        ]
        assert turned == pytest.approx([0, 0, -1]), name
    with pytest.raises(Refused, match="no way for a nozzle"):
        printing.rotation("up")


def test_an_open_surface_is_not_closed():
    tetrahedron = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
    faces = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
    assert printing.Mesh(tetrahedron, faces).closed
    assert printing.Mesh(tetrahedron, faces).volume == pytest.approx(1 / 6)
    assert not printing.Mesh(tetrahedron, faces[:3]).closed
    assert not printing.Mesh(tetrahedron, faces[:3] + [(1, 3, 2)]).closed


def test_the_stl_is_the_mesh_and_its_normals_point_out(step):
    mesh = printing.mesh_of(step())
    data = mesh.stl()
    assert data == printing.mesh_of(step()).stl()
    (count,) = struct.unpack("<I", data[80:84])
    assert count == len(mesh.triangles) and len(data) == 84 + 50 * count
    down = 0
    for i in range(count):
        values = struct.unpack("<12f", data[84 + 50 * i : 84 + 50 * i + 48])
        assert math.hypot(*values[:3]) == pytest.approx(1, abs=1e-5)
        if max(values[5], values[8], values[11]) < 1e-3:
            assert values[2] == pytest.approx(-1)
            down += 1
    assert down


def test_no_shape_is_refused():
    pytest.importorskip("OCP.STEPControl", reason="PartCAD's CAD kernel is not installed here")
    with pytest.raises(Refused, match="STEP model"):
        printing.mesh_of(b"nothing of the kind")


def test_what_the_service_refuses_is_said_in_its_words(service):
    api = printing.Api("Acme", service.url, {"X-Key": "secret"})
    service.routes["POST /a"] = (422, {"code": "too_big", "message": "The file is too big."})
    with pytest.raises(printing.ApiError, match=r"Acme refused: The file is too big\. \(too_big\)") as e:
        api.call("POST", "/a", body={"b": 1})
    assert (e.value.status, e.value.code) == (422, "too_big")
    assert service.asked[0]["headers"]["X-Key"] == "secret" and service.asked[0]["body"] == {"b": 1}
    service.routes["GET /k"] = (401, {"error": "This key is not one we know."})
    with pytest.raises(printing.NotLoggedIn, match="not one we know"):
        api.call("GET", "/k")
    service.routes["GET /page"] = (200, b"<html>")
    with pytest.raises(printing.Unanswered, match="not JSON"):
        api.call("GET", "/page")


def test_a_service_that_is_not_there_did_not_answer(service):
    service.close()
    with pytest.raises(printing.Unanswered, match="did not answer"):
        printing.Api("Acme", service.url, {}).call("GET", "/")


def test_asked_to_wait_it_waits_and_asks_again(service):
    waited = []
    answers = iter([(429, {"error": "Slow down."}, {"Retry-After": "7"}), (200, {"ok": True})])
    service.routes["GET /busy"] = lambda _asked: next(answers)
    assert printing.Api("Acme", service.url, {}, sleep=waited.append).call("GET", "/busy") == {"ok": True}
    assert waited == [7.0]
    service.routes["GET /later"] = (429, {"error": "Come back in an hour."}, {"Retry-After": "3600"})
    with pytest.raises(printing.ApiError, match="Come back in an hour"):
        printing.Api("Acme", service.url, {}, sleep=waited.append).call("GET", "/later")
    assert waited == [7.0]


def test_nothing_it_asks_outlasts_the_script(service, monkeypatch):
    asked = []
    monkeypatch.setattr(printing, "LASTS", 20.0)
    api = printing.Api("Acme", service.url, {}, sleep=asked.append)
    assert 0 < api.left() <= 20
    service.routes["GET /busy"] = (429, {"error": "Slow down."}, {"Retry-After": "25"})
    with pytest.raises(printing.ApiError, match="Slow down"):
        api.call("GET", "/busy")
    assert not asked


def test_the_key_goes_nowhere_but_to_the_service(service):
    with pytest.raises(Refused, match="not an https address"):
        printing.Api("Acme", "http://acme.example", {"X-Key": "secret"})
    api = printing.Api("Acme", service.url, {"X-Key": "secret"})
    service.routes["GET /moved"] = (302, {}, {"Location": service.url + "/elsewhere"})
    with pytest.raises(printing.ApiError):
        api.call("GET", "/moved")
    service.routes["PUT /store"] = (200, {})
    service.routes["GET /store"] = (200, b"12345")
    api.put(service.url + "/store", b"data", {"X-Signed": "1"})
    assert api.fetch(service.url + "/store", 5) == b"12345"
    with pytest.raises(Refused, match="over"):
        api.fetch(service.url + "/store", 4)
    assert [one["path"] for one in service.asked] == ["/moved", "/store", "/store", "/store"]
    assert all("X-Key" not in one["headers"] for one in service.asked[1:])
    for address in ("ftp://acme.example/a", "file:///etc/passwd", "http://acme.example/a"):
        with pytest.raises(Refused, match="no https address"):
            api.fetch(address, 10)


def test_a_file_is_where_the_storage_says_it_took_it(service):
    api = printing.Api("Acme", service.url, {"X-Key": "secret"})
    for code in (301, 302, 303, 307, 308):
        service.routes["PUT /store"] = (code, {}, {"Location": service.url + "/elsewhere"})
        with pytest.raises(printing.ApiError, match="did not take the file"):
            api.put(service.url + "/store", b"data", {})
    # A file to read is where it was moved to, if that is as safe.
    service.routes["GET /store"] = (302, {}, {"Location": service.url + "/elsewhere"})
    service.routes["GET /elsewhere"] = (200, b"12345")
    assert api.fetch(service.url + "/store", 5) == b"12345"
    service.routes["GET /store"] = (302, {}, {"Location": "http://acme.example/a"})
    with pytest.raises(Refused, match="an address that is not https"):
        api.fetch(service.url + "/store", 5)


@pytest.mark.parametrize("status", [200, 500])
def test_an_answer_that_breaks_off_may_have_been_acted_on(service, status):
    service.routes["POST /order"] = (status, {"id": "a-number"}, {"X-Breaks-Off": "1"})
    with pytest.raises(printing.Unanswered, match="did not answer in full"):
        printing.Api("Acme", service.url, {}).call("POST", "/order", body={})
    assert len(service.asked) == 1


def test_a_form_carries_its_fields_and_its_file(service):
    service.routes["POST /form"] = (200, {})
    printing.Api("Acme", service.url, {}).call(
        "POST", "/form", fields={"a": "é", "b": True, "n": 2}, files={"file": ("p.stl", b"\r\n--x\x00", "model/stl")}
    )
    assert service.asked[0]["body"] == {"a": "é", "b": "true", "n": "2", "file": ("p.stl", b"\r\n--x\x00")}


@pytest.mark.parametrize("amount, count", [(17, 1700), (12.45, 1245), ("0.1", 10), (0, 0), (1.005, 100)])
def test_money_is_whole_cents(amount, count):
    assert printing.cents(amount) == count


@pytest.mark.parametrize("amount", [None, "", True, -1, float("nan"), float("inf"), "free", {}])
def test_what_is_no_amount_is_not_relied_on(amount):
    with pytest.raises(Refused, match="no amount"):
        printing.cents(amount)


def test_an_order_takes_a_total_somebody_agreed_to():
    assert printing.agreed({"dryRun": True}) is None
    assert printing.agreed({"maxTotal": 12.5, "currency": "usd"}) == (1250, "USD")
    with pytest.raises(Refused, match="maxTotal"):
        printing.agreed({})
    with pytest.raises(Refused, match="no currency"):
        printing.agreed({"maxTotal": 12.5})


def test_a_quote_is_its_own_record():
    record = {"t": time.time(), "l": [{"n": "a", "p": 100}]}
    quote_id = printing.encode_quote("acme1", record)
    assert printing.decode_quote("acme1", quote_id, 24) == json.loads(json.dumps(record))
    for broken in (None, "", "other1.abc", quote_id[:-5], "acme1.!!!", "acme1."):
        with pytest.raises(Refused, match="quote"):
            printing.decode_quote("acme1", broken, 24)
    old = printing.encode_quote("acme1", {"t": time.time() - 25 * 3600})
    with pytest.raises(Refused, match="25 hours old"):
        printing.decode_quote("acme1", old, 24)


def test_an_order_has_one_name_however_often_it_is_tried():
    assert printing.order_key("a", 0) == printing.order_key("a", 0)
    assert len({printing.order_key("a", 0), printing.order_key("a", 1), printing.order_key("b", 0)}) == 3
    assert "secret" not in printing.fingerprint("secret") and printing.fingerprint("a") != printing.fingerprint("b")


def test_who_it_goes_to_is_the_shipping_address():
    said = {
        "firstName": "Ada",
        "lastName": "Lovelace",
        "line1": "1 Main St",
        "city": "Austin",
        "stateCode": "TX",
        "zipCode": 78701,
        "countryCode": "us",
    }
    request = {"user": {"shippingAddress": said}}
    address = printing.ship_to(request)
    assert (address["name"], address["zip"], address["country"]) == ("Ada Lovelace", "78701", "US")
    assert printing.place(address) == "Austin, TX, 78701, US"
    assert printing.country_of(request) == "US"
    assert printing.country_of({"userInfo": {"country": "de"}}) == "DE"
    assert printing.country_of({}) == ""
    with pytest.raises(Refused, match="'zipCode', 'countryCode' to 'shippingAddress:' in the 'user:' section"):
        printing.ship_to({})


def test_colours_are_the_services_own():
    package = printing.package_of({"plugin": "//shop/acme:acme"})
    assert package == "//shop/acme" and printing.package_of({"plugin": "//:acme"}) == "//"
    stock = ["Black", "Silk Gold"]
    assert [one["name"] for one in printing.color_names(stock, package)] == [
        "//shop/acme:black",
        "//builtin/color:rgba;color=000000FF",
        "//shop/acme:silk-gold",
    ]
    for one in printing.color_names(stock, package):
        printing.color_of({"color": one["name"]}, stock, "", package)
    assert printing.color_of({"color": "//shop/acme:silk-gold"}, stock, "Black", package) == "Silk Gold"
    assert printing.color_of({"color": "//builtin/color:rgba;color=000000FF"}, stock, "Silk Gold", package) == "Black"
    assert printing.color_of({"color": None}, stock, "silk gold", package) == "Silk Gold"
    for said in ("//other:black", "//shop/acme:mauve", "//builtin/color:rgba;color=00000080"):
        with pytest.raises(Refused, match="is not a colour it has"):
            printing.color_of({"color": said}, stock, "Black", package)


def test_a_part_is_read_as_partcad_hands_it_over():
    assert printing.label_of("//pub/a/b:part;size=3") == "part;size=3"
    assert printing.file_name("part;size=3/é", "stl") == "part-size-3.stl"
    assert printing.count_of({"count": 3.0}) == 3
    for count in (0, -1, 1.5, True):
        with pytest.raises(Refused, match="no number of parts"):
            printing.count_of({"count": count})
    assert printing.bytes_of("AAE=") == b"\x00\x01" and printing.bytes_of(bytearray(b"a")) == b"a"
    with pytest.raises(Refused, match="nothing in the cart"):
        printing.parts_of({"cart": {"parts": {}}})


#
# Answering at once
#


@pytest.mark.parametrize(
    "e, after",
    [
        (printing.ApiError("Shop", 429, "", "Slow down.", 740.0), 740.0),
        # One that does not say when.
        (printing.ApiError("Shop", 429, "", "Slow down."), 60.0),
        (printing.Later("Still slicing it", 20.0), 20.0),
        # One that is not there now.
        (printing.ApiError("Shop", 503, "", "Down.", 90.0), 90.0),
        (printing.Unreachable("shop.example.com did not answer"), 30.0),
        # And one that is, and says no, or nothing that can be used.
        (printing.ApiError("Shop", 500, "", "Broken.", 30.0), None),
        (printing.Unanswered("Shop answered without a usable 'price'"), None),
        (printing.NotLoggedIn("No key."), None),
        (Refused("No."), None),
    ],
)
def test_only_what_waiting_helps_is_waited_for(e, after):
    assert printing.wait_after(e) == after


def test_a_refusal_says_when_to_ask_again_where_the_service_did_not():
    said = [
        str(printing.ApiError("Shop", status, "", message, printing.seconds(after)))
        for status, message, after in (
            (429, "Slow down.", "740"),
            (429, "Try again in 13 minutes.", "740"),
            (429, "Slow down.", "inf"),
            (503, "Down.", "740"),
        )
    ]
    assert said[0] == "Shop refused: Slow down. (429), ask again in 13 min"
    assert not any("ask again" in one for one in said[1:])


def test_a_script_says_how_far_it_is_and_goes_on_from_there():
    e = printing.ApiError("Shop", 429, "", "Slow down.", 740.0)
    said = printing.later({"nonBlocking": True}, e, "1 of 2 are priced", "me", priced={"a": 1})
    assert said == {
        "status": "pending",
        "retryAfter": 740.0,
        "message": "1 of 2 are priced",
        "state": {"k": "me", "priced": {"a": 1}},
    }
    assert printing.resumed({"state": said["state"]}, "me")["priced"] == {"a": 1}
    # Not what another account was told, nor anything that is not ours.
    for known in (said["state"], None, "what", {}):
        assert printing.resumed({"state": known}, "you") == {}
    down = printing.later({"nonBlocking": True}, printing.Unreachable("it is down"), "1 of 2 are priced", "me")
    assert (down["status"], down["message"]) == ("connecting", "1 of 2 are priced: it is down")


@pytest.mark.parametrize("asked", [{}, {"nonBlocking": False}, {"nonBlocking": "no"}])
def test_who_waits_for_a_script_is_told_what_went_wrong(asked):
    e = printing.ApiError("Shop", 429, "", "Slow down.", 740.0)
    with pytest.raises(printing.ApiError, match="Slow down"):
        printing.later(asked, e, "1 of 2 are priced", "me")

    def refuse():
        raise e

    with pytest.raises(printing.ApiError, match="Slow down"):
        printing.answered(asked, refuse)
    assert printing.answered(asked, lambda: {"price": 1.0}) == {"price": 1.0}


def test_every_answer_has_a_status():
    request = {"nonBlocking": True, "state": {"k": "me"}}

    def answered(e):
        def ask():
            raise e

        return printing.answered(request, ask)

    assert printing.answered(request, lambda: {"price": 1.0}) == {"status": "completed", "price": 1.0}
    assert printing.answered(request, lambda: {"status": "pending"}) == {"status": "pending"}
    assert answered(Refused("No.")) == {"status": "failed", "error": "No.", "state": {"k": "me"}}
    assert answered(printing.NotLoggedIn("No key."))["status"] == "failed"
    down = {"status": "connecting", "retryAfter": 30.0, "message": "it is down", "state": {"k": "me"}}
    assert answered(printing.Unreachable("it is down")) == down
    assert answered(printing.ApiError("Shop", 429, "", "Slow down.", 5.0))["status"] == "pending"
    # What nobody foresaw is a fault of the script, and is raised as one.
    with pytest.raises(KeyError):
        answered(KeyError("price"))


def test_what_was_found_out_before_it_went_wrong_is_there_for_the_next_try():
    said = printing.gave_up({"nonBlocking": True}, Refused("No."), "me", priced={"a": 1})
    assert said == {"status": "failed", "error": "No.", "state": {"k": "me", "priced": {"a": 1}}}
    with pytest.raises(Refused, match="No."):
        printing.gave_up({}, Refused("No."), "me", priced={"a": 1})


def test_a_script_that_answers_at_once_starts_nothing_more_after_a_while(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(printing.time, "time", lambda: now[0])
    at_once = printing.Api("Shop", "https://shop.example.com", {}, waits=False)
    waits = printing.Api("Shop", "https://shop.example.com", {})
    # However long it took to get there, there is time for one.
    now[0] += 60
    assert at_once.time_for(40)
    now[0] += 29
    assert at_once.time_for(40)
    now[0] += 2
    assert not at_once.time_for(40) and waits.time_for(40)
    now[0] += 60
    assert not waits.time_for(40)


def test_requests_are_told_apart_by_their_fields_and_their_file():
    one = printing.digest({"a": 1, "b": 2}, b"model")
    assert one == printing.digest({"b": 2, "a": 1}, b"model")
    assert len({one, printing.digest({"a": 1}, b"model"), printing.digest({"a": 1, "b": 2}, b"other")}) == 3
