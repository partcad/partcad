#
# PartCAD print service packages, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""3DAPI's plugin against a made-up 3DAPI: the shapes are the ones its documentation shows, and nothing reaches it."""

import io
import json
import os
import runpy
import zipfile

import printing
import project
import pytest
import threedapi
from printing import Refused

PETG = "//pub/std/manufacturing/material/plastic:petg"
FFF = {
    "nozzle": 0.4,
    "layerHeight": 0.2,
    "lineWidth": 0.42,
    "travel": 30000.0,
    "acceleration": 5000.0,
    "walls": 4,
    "topLayers": 5,
    "bottomLayers": 3,
    "infill": 0.4,
    "infillPattern": "gyroid",
    "feed": 12000.0,
    "nozzleTemperature": 255.0,
    "bedTemperature": 70.0,
}
ADDRESS = {
    "firstName": "Ada",
    "lastName": "Lovelace",
    "line1": "1 Main St",
    "city": "Berlin",
    "zipCode": "10115",
    "countryCode": "DE",
    "email": "ada@example.com",
}

# Enough of OrcaSlicer's presets for a project; the real ones are read over
# the network, in 'test_the_published_presets'.
PRESETS = {
    "machine/%s.json" % project.MACHINE: {"inherits": "common", "name": "m", "printer_model": "Bambu Lab P1S"},
    "machine/common.json": {"printer_model": "none", "machine_start_gcode": "G28"},
    "process/%s.json"
    % project.PROCESS: {
        "layer_height": "0.2",
        "initial_layer_print_height": "0.2",
        "wall_loops": "2",
        "top_shell_layers": "5",
        "bottom_shell_layers": "3",
        "sparse_infill_density": "15%",
        "sparse_infill_pattern": "grid",
        "outer_wall_line_width": "0.42",
        "inner_wall_line_width": "0.45",
        "sparse_infill_line_width": "0.45",
        "top_surface_line_width": "0.42",
        "outer_wall_speed": "200",
        "inner_wall_speed": "300",
        "sparse_infill_speed": "270",
        "internal_solid_infill_speed": "250",
        "travel_speed": "500",
        "default_acceleration": "10000",
        "outer_wall_acceleration": "5000",
        "top_surface_acceleration": "2000",
    },
    "filament/Generic PETG.json": {"filament_id": "GFG99", "filament_type": ["PETG"], "nozzle_temperature": ["255"]},
    "filament/Generic PLA.json": {"filament_id": "GFL99", "filament_type": ["PLA"], "nozzle_temperature": ["220"]},
}


@pytest.fixture(autouse=True)
def presets(monkeypatch, request):
    if "published" not in request.node.name:
        monkeypatch.setattr(project, "published", lambda name: dict(PRESETS[name]))


class ThreeDapi:
    """What 3DAPI answers, as https://public-api.dapi.digital/docs has it."""

    def __init__(self, service):
        self.service = service
        self.files = {}
        self.quotes = {}
        self.orders = {}
        self.slicing = 1
        self.rewrite = None
        self.quoted = {}
        self.shipping = 450
        self.charged = None
        self.onboarding = {"status": "approved", "order_blockers": [], "approved_files": 10, "required_files": 10}
        routes = service.routes
        routes["GET /v2/materials"] = (
            200,
            {
                "data": [
                    material("mat_1", "PETG", "Black", "#000000"),
                    material("mat_2", "PETG", "Clear", "#FFFFFF"),
                    material("mat_3", "PLA", "Black", "#000000"),
                ],
                "has_more": False,
                "next_cursor": None,
            },
        )
        routes["POST /v2/uploads"] = self.upload
        routes["POST /v2/quotes"] = self.quote
        routes["GET /v2/integrator/onboarding"] = lambda _asked: (200, self.onboarding)
        routes["POST /v2/integrator/orders/shipping-estimate"] = lambda _asked: (200, {"total": usd(self.shipping)})
        routes["POST /v2/integrator/orders"] = self.order

    def upload(self, asked):
        upload_id = "upl_%s" % asked["headers"]["Idempotency-Key"][-6:]

        def put(sent):
            self.files[upload_id] = sent["body"]
            return 200, {}

        self.service.routes["PUT /storage/" + upload_id] = put
        return 201, {
            "id": upload_id,
            "upload_url": "%s/storage/%s" % (self.service.url, upload_id),
            "headers": {"Content-Type": "model/3mf"},
        }

    def quote(self, asked):
        key = asked["headers"]["Idempotency-Key"]
        if key not in self.quotes:
            quote_id = "quo_%d" % (len(self.quotes) + 1)
            self.quotes[key] = quote_id
            data = self.files[asked["body"]["file"]["upload"]]
            looks = iter([{"id": quote_id, "status": "processing"}] * self.slicing)

            def look(_asked):
                return 200, next(looks, None) or self.ready(quote_id, data)

            self.service.routes["GET /v2/quotes/" + quote_id] = look
        return 201, {"id": self.quotes[key], "status": "processing"}

    def ready(self, quote_id, data):
        production = None
        if self.rewrite:
            self.service.routes["GET /production/" + quote_id] = (200, rewritten(data, self.rewrite))
            production = {"download_url": "%s/production/%s" % (self.service.url, quote_id)}
        said = {
            "id": quote_id,
            "status": "ready",
            "price": usd(740),
            "file": {"production_version": production},
            "suggested_materials": [{"slot": 1, "material": "mat_1"}],
            "approval": {"status": "approved"},
        }
        said.update(self.quoted)
        return said

    def order(self, asked):
        key = asked["headers"]["Idempotency-Key"]
        if key not in self.orders:
            charged = self.charged
            if charged is None:
                charged = sum(740 * item["quantity"] for item in asked["body"]["items"]) + self.shipping
            self.orders[key] = {
                "id": "ord_1",
                "number": "INT-0001",
                "status": "paid",
                "charges": {"total": usd(charged)},
            }
            self.service.routes["GET /v2/integrator/orders/ord_1"] = (200, {"id": "ord_1", "status": "paid"})

            def cancel(_asked):
                self.service.routes["GET /v2/integrator/orders/ord_1"] = (200, {"id": "ord_1", "status": "cancelled"})
                return 200, {"id": "ord_1", "status": "cancelled"}

            self.service.routes["POST /v2/integrator/orders/ord_1/cancel"] = cancel
        return 201, self.orders[key]


def usd(cents):
    return {"amount": cents, "currency": "usd"}


def material(identity, plastic, color, code):
    return {
        "id": identity,
        "name": "%s %s" % (plastic, color),
        "filament_type": plastic.lower(),
        "custom": False,
        "color": color,
        "color_hex": code,
    }


def rewritten(data, changes):
    """The project with settings of its own, as 3DAPI may write them."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            content = source.read(name)
            if name == project.SETTINGS_FILE:
                content = json.dumps(dict(json.loads(content), **changes))
            target.writestr(name, content)
    return out.getvalue()


@pytest.fixture
def there(service, monkeypatch):
    monkeypatch.setattr(printing.Api.__init__, "__defaults__", (60.0, lambda _seconds: None))
    return ThreeDapi(service)


@pytest.fixture
def cart(service, step):
    def made(parts=("bracket",), count=1, fff=None, size=(60.0, 40.0, 6.0), address=ADDRESS, **parameters):
        said = {"apiKey": "secret-key", "apiUrl": service.url}
        said.update(parameters)
        return {
            "cart": {
                "qos": "standard",
                "parts": {
                    "//here:%s"
                    % name: {
                        "name": "//here:%s" % name,
                        "count": count,
                        "material": PETG,
                        "color": None,
                        "format": "step",
                        "binary": step(*size),
                        "manufacturing": {"method": "additive", "machines": {"fff": dict(FFF, **(fff or {}))}},
                    }
                    for name in parts
                },
            },
            "plugin": "//:3dapi",
            "parameters": said,
            "user": {"shippingAddress": dict(address or {})},
        }

    return made


def ordering(cart_request, quoted, **said):
    return dict({key: cart_request[key] for key in ("parameters", "user")}, cartId=quoted["cartId"], **said)


#
# The project
#


def test_the_project_has_the_settings_the_part_was_analysed_with():
    whole = project.settings(FFF, "petg", "#000000")
    assert whole["printer_model"] == "Bambu Lab P1S" and whole["machine_start_gcode"] == "G28"
    assert (whole["wall_loops"], whole["sparse_infill_density"], whole["sparse_infill_pattern"]) == (
        "4",
        "40%",
        "gyroid",
    )
    assert (whole["enable_support"], whole["support_on_build_plate_only"]) == ("1", "1")
    assert whole["curr_bed_type"] == "Textured PEI Plate" and whole["nozzle_temperature"] == ["255"]
    assert "inherits" not in whole and whole["from"] == "project"
    changed = whole["different_settings_to_system"][0].split(";")
    assert "wall_loops" in changed and "layer_height" not in changed


def test_the_printers_own_widths_and_speeds_stay_the_presets():
    whole = project.settings(FFF, "petg", "#000000")
    assert (whole["outer_wall_line_width"], whole["inner_wall_line_width"]) == ("0.42", "0.45")
    assert (whole["inner_wall_speed"], whole["default_acceleration"]) == ("300", "10000")
    whole = project.settings(
        dict(FFF, lineWidth=0.5, feed=3000.0, travel=18000.0, acceleration=2500.0), "petg", "#000000"
    )
    assert (whole["outer_wall_line_width"], whole["inner_wall_line_width"]) == ("0.5", "0.5")
    assert (whole["outer_wall_speed"], whole["inner_wall_speed"], whole["travel_speed"]) == ("50", "50", "300")
    assert (whole["default_acceleration"], whole["outer_wall_acceleration"]) == ("2500", "2500")


def test_the_project_holds_the_model_in_the_middle_of_the_plate(step):
    mesh = printing.mesh_of(step())
    data = project.write('a "b" & c', mesh, project.settings(FFF, "petg", "#000000"))
    assert data == project.write('a "b" & c', mesh, project.settings(FFF, "petg", "#000000"))
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        model = archive.read("3D/3dmodel.model").decode()
        part = archive.read("3D/Objects/part_1.model").decode()
        named = archive.read(project.MODEL_SETTINGS_FILE).decode()
    assert 'transform="1 0 0 0 1 0 0 0 1 98 108 0"' in model
    assert part.count("<vertex ") == len(mesh.vertices) and part.count("<triangle ") == len(mesh.triangles)
    import xml.etree.ElementTree as ElementTree

    found = ElementTree.fromstring(named).findall("object/metadata")
    assert {one.get("key"): one.get("value") for one in found}["name"] == 'a "b" & c'


def test_what_a_project_prints_is_read_back(step):
    asked = project.settings(FFF, "petg", "#000000")
    data = project.write("a", printing.mesh_of(step()), asked)
    assert project.differences(asked, project.settings_in(data)) == []
    assert project.differences(asked, project.settings_in(rewritten(data, {"layer_height": "0.20"}))) == []
    found = project.differences(
        asked, project.settings_in(rewritten(data, {"wall_loops": "2", "layer_height": "0.16"}))
    )
    assert found == ["layer height 0.16, not 0.2", "wall loops 2, not 4"]


def test_what_a_project_says_of_its_object_goes_over_the_rest(step):
    asked = project.settings(FFF, "petg", "#000000")
    data = project.write("a", printing.mesh_of(step()), asked)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            content = source.read(name).decode()
            if name == project.MODEL_SETTINGS_FILE:
                content = content.replace("<part ", '<metadata key="wall_loops" value="1"/>\n<part ')
            target.writestr(name, content)
    assert project.differences(asked, project.settings_in(out.getvalue())) == ["wall loops 1, not 4"]


@pytest.mark.parametrize("data", [b"", b"nothing of the kind"])
def test_what_is_no_project_is_said_to_be_none(data):
    with pytest.raises(project.NotAProject):
        project.settings_in(data)
    empty = io.BytesIO()
    with zipfile.ZipFile(empty, "w") as archive:
        archive.writestr("3D/3dmodel.model", "")
    with pytest.raises(project.NotAProject):
        project.settings_in(empty.getvalue())


@pytest.mark.skipif(not os.environ.get("PC_TEST_NETWORK"), reason="PC_TEST_NETWORK=1 reads OrcaSlicer's presets")
def test_the_published_presets_are_what_the_package_states(tmp_path, monkeypatch):
    """The printer in 'partcad.yaml' is what the presets make of a P1S, and every file is the one named."""
    monkeypatch.setattr(project, "cache", lambda: str(tmp_path))
    for plastic, temperature in (("pla", "220"), ("petg", "255")):
        whole = project.settings({}, plastic, "#000000")
        assert whole["printer_model"] == "Bambu Lab P1S"
        assert (whole["wall_loops"], whole["top_shell_layers"], whole["bottom_shell_layers"]) == ("2", "5", "3")
        # The pattern is the one thing the package's printer has otherwise: see 'partcad.yaml'.
        assert (whole["sparse_infill_density"], whole["sparse_infill_pattern"]) == ("15%", "crosshatch")
        assert (whole["layer_height"], whole["outer_wall_line_width"]) == ("0.2", "0.42")
        assert (whole["outer_wall_speed"], whole["travel_speed"]) == ("200", "500")
        assert (whole["outer_wall_acceleration"], whole["machine_max_jerk_x"][0]) == ("5000", "9")
        assert whole["nozzle_temperature"] == [temperature]
    monkeypatch.setattr(project.urllib.request, "urlopen", None)
    project.settings({}, "pla", "#000000")


def test_a_published_file_that_is_another_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(project, "cache", lambda: str(tmp_path))
    monkeypatch.setattr(project.urllib.request, "urlopen", lambda *_args, **_said: io.BytesIO(b"{}"))
    with pytest.raises(Refused, match="another file"):
        project.published("process/fdm_process_common.json")
    assert not os.listdir(tmp_path)


#
# What it would print
#


def test_what_it_prints_is_said_without_asking_anybody():
    said = threedapi.caps({"plugin": "//:threedapi"})
    assert said["formats"] == ["step"] and said["methods"] == ["additive"] and said["apis"] == ["test"]
    assert {"name": "//:black"} in said["materials"][PETG]["colors"]


def test_every_colour_it_has_is_declared_and_no_other():
    yaml = pytest.importorskip("yaml", reason="PyYAML reads the package")
    with open(os.path.join(os.path.dirname(os.path.abspath(threedapi.__file__)), "partcad.yaml")) as stream:
        declared = yaml.safe_load(stream)["colors"]
    assert set(declared) == {printing.color_slug(name) for names in threedapi.COLORS.values() for name in names}


def test_a_part_it_prints_passes_and_sends_nothing(service, cart):
    assert threedapi.test(cart()) == {"passed": True, "findings": []}
    assert not service.asked


@pytest.mark.parametrize(
    "said, why",
    [
        ({"fff": {"nozzle": 0.6}}, "0.4 mm nozzle"),
        ({"defaultColor": "Silk Gold"}, "Silk Gold is not a colour"),
        ({"count": 10001}, "at most 10000"),
        ({"size": (230.0, 210.0, 4.0)}, "corner of the printer's plate"),
    ],
)
def test_what_it_does_not_print_fails(cart, said, why):
    found = threedapi.test(cart(**said))
    assert not found["passed"]
    assert any(why in one["message"] for one in found["findings"] if one["severity"] == "error")


def test_a_long_part_that_misses_the_corner_passes(cart):
    assert threedapi.test(cart(size=(240.0, 150.0, 4.0)))["passed"]


def test_layers_it_does_not_ask_for_are_a_warning(cart):
    found = threedapi.test(cart(fff={"layerHeight": 0.16}))
    assert found["passed"] and "0.16 mm" in found["findings"][0]["message"]


#
# Quoting
#


def test_a_quote_is_of_a_project_with_the_parts_settings(service, there, cart):
    said = threedapi.quote(cart(count=2))
    assert (said["price"], said["currency"], said["qos"]) == (19.3, "USD", "standard")
    assert "bracket: $7.40 each, in PETG Black" in said["message"] and "$4.50 postage to DE" in said["message"]
    (data,) = there.files.values()
    prints = project.settings_in(data)
    assert (prints["wall_loops"], prints["sparse_infill_density"], prints["filament_colour"]) == (
        "4",
        "40%",
        ["#000000"],
    )
    (opened,) = service.requests("POST", "/v2/uploads")
    assert opened["headers"]["X-Api-Key"] == "secret-key"
    assert opened["body"] == {
        "purpose": "quote_file",
        "file_name": "bracket.3mf",
        "content_type": "model/3mf",
        "size_bytes": len(data),
    }
    stored = [one for one in service.asked if one["method"] == "PUT"]
    assert len(stored) == 1 and "X-Api-Key" not in stored[0]["headers"]


def test_the_same_part_again_is_the_same_quote(there, cart):
    threedapi.quote(cart())
    threedapi.quote(cart())
    assert len(there.quotes) == 1
    threedapi.quote(cart(fff={"walls": 5}))
    assert len(there.quotes) == 2


def test_an_address_that_closed_since_does_not_matter_for_a_file_already_there(service, there, cart):
    threedapi.quote(cart())
    opened = there.upload

    def closed(asked):
        answer = opened(asked)
        service.routes["PUT /storage/" + answer[1]["id"]] = (403, b"expired")
        return answer

    service.routes["POST /v2/uploads"] = closed
    assert threedapi.quote(cart())["price"] == 11.9
    service.routes["POST /v2/quotes"] = (422, {"code": "upload_not_received", "message": "There is no file."})
    with pytest.raises(Refused, match="did not take the file"):
        threedapi.quote(cart())


def test_a_copy_that_prints_what_was_analysed_is_taken(service, there, cart):
    there.rewrite = {"machine_start_gcode": "G28 ; ours", "layer_height": "0.20"}
    assert threedapi.quote(cart())["price"] == 11.9
    (read,) = service.requests("GET", "/production/quo_1")
    assert "X-Api-Key" not in read["headers"]


def test_a_copy_that_prints_otherwise_is_refused_unless_asked_for(there, cart):
    there.rewrite = {"wall_loops": "2", "sparse_infill_density": "15%"}
    with pytest.raises(Refused, match="wall loops 2, not 4; sparse infill density 15%, not 40%.*acceptChanges"):
        threedapi.quote(cart())
    said = threedapi.quote(cart(acceptChanges=True))
    assert "with what 3DAPI changed (wall loops 2, not 4" in said["message"]


def test_a_copy_that_cannot_be_read_is_not_vouched_for(service, there, cart):
    there.rewrite = {"wall_loops": "4"}
    ready = there.ready

    def unreadable(quote_id, data):
        said = ready(quote_id, data)
        service.routes["GET /production/" + quote_id] = (200, b"; G-code")
        return said

    there.ready = unreadable
    with pytest.raises(Refused, match="cannot be checked"):
        threedapi.quote(cart(acceptChanges=True))


def test_what_it_could_not_slice_is_said_in_its_words(there, cart):
    there.quoted = {"status": "failed", "failure_reason": "floating regions"}
    with pytest.raises(Refused, match="bracket: 3DAPI could not slice it: floating regions"):
        threedapi.quote(cart())


def test_a_slow_slice_is_asked_for_again_later(there, cart, monkeypatch):
    monkeypatch.setattr(printing, "LASTS", 20.0)
    with pytest.raises(Refused, match="still slicing it: quote again"):
        threedapi.quote(cart())


def test_a_print_in_other_filaments_is_refused(there, cart):
    there.quoted = {"suggested_materials": [{"slot": 1}, {"slot": 2}]}
    with pytest.raises(Refused, match=r"filaments \[1, 2\]"):
        threedapi.quote(cart())


def test_a_colour_gone_from_the_catalog_is_said(there, cart):
    with pytest.raises(Refused, match="no longer has PETG in Red"):
        threedapi.quote(cart(defaultColor="Red"))


def test_without_an_address_there_is_no_postage_and_it_says_so(there, cart):
    said = threedapi.quote(cart(address=None))
    assert said["price"] == 7.4 and "without postage" in said["message"]
    with pytest.raises(Refused, match="does not deliver to RU"):
        threedapi.quote(cart(address={"countryCode": "RU"}))


#
# Ordering
#


def test_a_dry_run_says_what_the_wallet_pays(service, there, cart):
    request = cart(count=2)
    quoted = threedapi.quote(request)
    said = threedapi.order(ordering(request, quoted, dryRun=True))
    assert (said["dryRun"], said["total"], said["currency"]) == (True, 19.3, "USD")
    assert "$14.80 of prints and $4.50 postage" in said["message"] and "wallet" in said["message"]
    assert not service.requests("POST", "/v2/integrator/orders")


def test_an_order_is_paid_from_the_wallet(service, there, cart):
    request = cart(count=2)
    quoted = threedapi.quote(request)
    said = threedapi.order(ordering(request, quoted, maxTotal=19.3, currency="USD"))
    assert (said["orderId"], said["total"], said["currency"]) == ("INT-0001", 19.3, "USD")
    (asked,) = service.requests("POST", "/v2/integrator/orders")
    reference = asked["body"].pop("reference")
    assert reference == asked["headers"]["Idempotency-Key"] and len(reference) <= 100
    assert asked["body"] == {
        "mode": "wallet",
        "items": [{"quote": "quo_1", "quantity": 2, "materials": [{"slot": 1, "material": "mat_1"}]}],
        "shipping_address": {
            "line1": "1 Main St",
            "city": "Berlin",
            "postal_code": "10115",
            "country_code": "DE",
        },
        "customer": {"name": "Ada Lovelace", "email": "ada@example.com"},
    }
    threedapi.order(ordering(request, quoted, maxTotal=19.3, currency="USD"))
    assert len(there.orders) == 1


@pytest.mark.parametrize(
    "said, why",
    [
        ({}, "maxTotal"),
        ({"maxTotal": 11.89, "currency": "USD"}, r"\$11.90 now, more than the \$11.89 agreed to"),
        ({"maxTotal": 11.9, "currency": "EUR"}, "agreed in EUR"),
    ],
)
def test_nothing_is_ordered_that_was_not_agreed_to(service, there, cart, said, why):
    request = cart()
    quoted = threedapi.quote(request)
    with pytest.raises(Refused, match=why):
        threedapi.order(ordering(request, quoted, **said))
    assert not service.requests("POST", "/v2/integrator/orders")


def test_an_account_not_approved_yet_is_told_what_is_missing(there, cart):
    request = cart()
    quoted = threedapi.quote(request)
    there.onboarding = {"status": "pending", "approved_files": 3, "required_files": 10, "order_blockers": ["x"]}
    with pytest.raises(
        Refused, match="has not approved your account yet .*10 files of yours, of which it has approved 3"
    ):
        threedapi.order(ordering(request, quoted, dryRun=True))
    there.onboarding = {"status": "approved", "order_blockers": ["billing_details_missing"]}
    with pytest.raises(Refused, match="no billing details"):
        threedapi.order(ordering(request, quoted, dryRun=True))


def test_a_price_that_moved_is_quoted_again(there, cart):
    request = cart()
    quoted = threedapi.quote(request)
    there.quoted = {"price": usd(900)}
    with pytest.raises(Refused, match="prices it otherwise now"):
        threedapi.order(ordering(request, quoted, dryRun=True))


def test_an_order_taken_for_more_is_cancelled(service, there, cart):
    there.charged = 5000
    request = cart()
    with pytest.raises(Refused, match=r"at \$50.00, more than the \$11.90 agreed to. It was cancelled"):
        threedapi.order(ordering(request, threedapi.quote(request), maxTotal=11.9, currency="USD"))
    assert service.requests("POST", "/v2/integrator/orders/ord_1/cancel")


def test_a_cancelled_order_is_not_reported_as_placed(service, there, cart):
    request = cart()
    quoted = threedapi.quote(request)
    agreed = ordering(request, quoted, maxTotal=11.9, currency="USD")
    assert threedapi.order(agreed)["orderId"] == "INT-0001"
    service.routes["GET /v2/integrator/orders/ord_1"] = (200, {"id": "ord_1", "status": "cancelled"})
    with pytest.raises(Refused, match="ordered already, as INT-0001, which was cancelled since: quote again"):
        threedapi.order(agreed)


def test_a_quote_older_than_3dapi_remembers_orders_is_not_ordered(there, cart, monkeypatch):
    request = cart()
    quoted = threedapi.quote(request)
    later = printing.time.time() + 21.5 * 3600
    monkeypatch.setattr(printing.time, "time", lambda: later)
    with pytest.raises(Refused, match="21 hours old"):
        threedapi.order(ordering(request, quoted, dryRun=True))


def test_an_order_nobody_answered_for_may_have_been_placed(service, there, cart):
    request = cart()
    quoted = threedapi.quote(request)
    service.routes["POST /v2/integrator/orders"] = (500, {"code": "internal_error", "message": "Ours."})
    with pytest.raises(Refused, match="may or may not have been placed"):
        threedapi.order(ordering(request, quoted, maxTotal=11.9, currency="USD"))


#
# Logging in
#


class Browser:
    """What 'partcad_login' gives a script, answering with a key as a person would."""

    def __init__(self, key="secret-key"):
        self.key = key
        self.asked = None

    def open_browser(self, **asked):
        self.asked = asked
        return {"apiKey": self.key}


def test_logging_in_takes_an_integrators_key(service):
    parameters = {"apiUrl": service.url}
    me = {"kind": "integrator", "effective_scopes": list(threedapi.SCOPES)}
    service.routes["GET /v2/me"] = lambda _asked: (200, me)
    browser = Browser()
    assert threedapi.login({"parameters": parameters}, browser)["parameters"] == {"apiKey": "secret-key"}
    assert browser.asked["url"] == threedapi.KEYS_PAGE
    me["kind"] = "designer"
    with pytest.raises(Refused, match="designer's key"):
        threedapi.login({"parameters": parameters}, browser)
    me.update(kind="integrator", effective_scopes=["quotes:read"])
    with pytest.raises(Refused, match="quotes:read, quotes:write, orders:read, orders:write"):
        threedapi.login({"parameters": parameters}, browser)


def test_without_a_key_it_says_to_log_in(cart):
    with pytest.raises(printing.NotLoggedIn, match="pc login"):
        threedapi.quote(cart(apiKey=""))


def test_the_script_answers_the_api_it_is_run_as():
    """As PartCAD runs it: by its path, under the name of the api, with nothing of the package on the path."""
    said = runpy.run_path(threedapi.__file__, init_globals={"request": {}}, run_name="caps")
    assert said["output"] == threedapi.caps({})
    with pytest.raises(Exception, match="Unknown API: open"):
        runpy.run_path(threedapi.__file__, init_globals={"request": {}}, run_name="open")
