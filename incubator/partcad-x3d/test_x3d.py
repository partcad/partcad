#
# PartCAD print service packages, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""X3D's plugin against a made-up X3D: the shapes are the ones its documentation shows, and nothing reaches it."""

import copy
import os
import runpy

import printing
import pytest
import x3d
from printing import Refused

KEY = "x3d_live_abc"
PETG = "//pub/std/manufacturing/material/plastic:petg"
FFF = {
    "nozzle": 0.4,
    "layerHeight": 0.2,
    "lineWidth": 0.42,
    "walls": 2,
    "topLayers": 5,
    "bottomLayers": 3,
    "infill": 0.4,
    "infillPattern": "grid",
}
ADDRESS = {
    "firstName": "Ada",
    "lastName": "Lovelace",
    "line1": "1 Main St",
    "line2": None,
    "city": "Austin",
    "stateCode": "TX",
    "zipCode": "78701",
    "countryCode": "US",
    "email": "ada@example.com",
}


class X3d:
    """What X3D answers, as https://x3dstudios.com/docs/api has it."""

    def __init__(self, service):
        self.service = service
        self.cost = 17
        self.answer = {}
        self.taken = {}
        self.orders = {}
        service.routes["POST /api/print/quotes"] = self.quote
        service.routes["POST /api/print/orders"] = self.order
        service.routes["GET /api/print/orders"] = (200, {"orders": [], "nextCursor": None})

    def quote(self, asked):
        form = asked["body"]
        assert ("file" in form) != ("modelUrl" in form)
        applied = {
            "material": form["material"],
            "color": form["color"],
            "quality": "standard",
            "nozzleDiameter": float(form["nozzleDiameter"]),
            "layerHeight": float(form["layerHeight"]),
            "quantity": int(form["quantity"]),
            "infill": int(form["infill"]),
            "shippingSpeed": form["shippingSpeed"],
            "country": form["country"],
        }
        said = {
            "quoteId": "q7",
            "modelUrl": form.get("modelUrl") or "gs://models/%s" % form["file"][0],
            "estimatedCost": self.cost,
            "currency": "USD",
            "breakdown": {"print": 3, "shipping": 9, "smallCartFee": 5},
            "measurement": {"source": "slicer", "grams": 21, "printHours": 1.04, "layers": 126},
            "applied": applied,
            "arrives": {"from": "2027-01-06", "to": "2027-01-07"},
        }
        said.update(copy.deepcopy(self.answer))
        return 200, said

    def order(self, asked):
        key = asked["headers"]["Idempotency-Key"]
        if key not in self.orders:
            code = "X3D-%d" % (len(self.orders) + 1)
            said = {
                "code": code,
                "estimatedCost": self.cost,
                "currency": "USD",
                "breakdown": {"weighedBy": "slicer"},
                "statusUrl": "https://x3dstudios.com/print/order/" + code,
                "status": "RECEIVED",
                "paid": True,
                "charged": self.cost,
                "paymentUrl": None,
                "message": "Order received.",
            }
            said.update(copy.deepcopy(self.taken))
            self.orders[key] = said
            self.service.routes["GET /api/print/orders/" + code] = (200, {"code": code, "status": "RECEIVED"})

            def cancel(_asked):
                self.service.routes["GET /api/print/orders/" + code] = (200, {"code": code, "status": "CANCELLED"})
                return 200, {"code": code, "status": "CANCELLED"}

            self.service.routes["POST /api/print/orders/%s/cancel" % code] = cancel
        return 201, self.orders[key]


@pytest.fixture
def there(service):
    return X3d(service)


@pytest.fixture
def cart(service, step):
    def made(parts=("bracket",), count=1, fff=None, address=ADDRESS, **parameters):
        said = {"apiKey": KEY, "apiUrl": service.url}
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
                        "binary": step(),
                        "manufacturing": {"method": "additive", "machines": {"fff": dict(FFF, **(fff or {}))}},
                    }
                    for name in parts
                },
            },
            "plugin": "//:x3d",
            "parameters": said,
            "user": {"shippingAddress": dict(address or {})},
        }

    return made


def ordering(cart_request, quoted, **said):
    return dict({key: cart_request[key] for key in ("parameters", "user")}, cartId=quoted["cartId"], **said)


def test_what_it_prints_is_said_without_asking_anybody():
    said = x3d.caps({"plugin": "//:x3d"})
    assert said["formats"] == ["step"] and said["methods"] == ["additive"] and said["apis"] == ["test"]
    assert {"name": "//:black"} in said["materials"][PETG]["colors"]
    assert {"name": "//:silk-gold"} not in said["materials"][PETG]["colors"]


def test_every_colour_it_has_is_declared_and_no_other():
    yaml = pytest.importorskip("yaml", reason="PyYAML reads the package")
    with open(os.path.join(os.path.dirname(os.path.abspath(x3d.__file__)), "partcad.yaml")) as stream:
        declared = yaml.safe_load(stream)["colors"]
    assert set(declared) == {printing.color_slug(name) for names in x3d.COLORS.values() for name in names}


def test_a_part_is_quoted_in_the_colour_it_names(service, there, cart):
    request = cart()
    request["cart"]["parts"]["//here:bracket"]["color"] = "//:uv-reactive-orange"
    x3d.quote(request)
    assert service.requests("POST", "/api/print/quotes")[0]["body"]["color"] == "UV Reactive Orange"


def test_a_part_as_its_profile_prints_it_passes_and_sends_nothing(service, cart):
    assert x3d.test(cart()) == {"passed": True, "findings": []}
    assert not service.asked


def test_what_it_would_not_follow_is_a_warning(cart):
    said = x3d.test(cart(fff={"walls": 4, "infillPattern": "gyroid"}))
    assert said["passed"]
    (one,) = said["findings"]
    assert one["severity"] == "warning"
    assert "walls (4 here, 2 in its profile)" in one["message"] and "gyroid here" in one["message"]


@pytest.mark.parametrize(
    "said, why",
    [
        ({"fff": {"infill": 0.05}}, "infill of 10% to 100%"),
        ({"fff": {"nozzle": 0.5}}, "no 0.5 mm nozzle"),
        ({"count": 51}, "at most 50"),
        ({"defaultColor": "Mauve"}, "Mauve is not a colour"),
    ],
)
def test_what_it_does_not_print_fails(cart, said, why):
    found = x3d.test(cart(**said))
    assert not found["passed"]
    assert any(why in one["message"] for one in found["findings"] if one["severity"] == "error")


def test_a_material_it_does_not_print_fails(cart):
    request = cart()
    request["cart"]["parts"]["//here:bracket"]["material"] = "//pub/std/manufacturing/material/plastic:peek"
    assert "peek is not a material X3D prints" in x3d.test(request)["findings"][0]["message"]


def test_a_quote_is_x3ds_own_price_of_what_was_sent(service, there, cart):
    said = x3d.quote(cart(count=2, fff={"layerHeight": 0.16}))
    assert (said["price"], said["currency"], said["qos"]) == (17.0, "USD", "standard")
    assert "print $3.00, postage $9.00, small order fee $5.00" in said["message"]
    (asked,) = service.requests("POST", "/api/print/quotes")
    assert asked["headers"]["Authorization"] == "Bearer " + KEY
    form = asked["body"]
    name, model = form.pop("file")
    assert name == "bracket.stl" and model.startswith(b"PartCAD")
    assert form == {
        "material": "petg",
        "color": "Black",
        "quantity": "2",
        "supportRemoval": "false",
        "shippingSpeed": "standard",
        "nozzleDiameter": "0.4",
        "layerHeight": "0.16",
        "infill": "40",
        "country": "US",
    }


def test_the_model_is_sent_the_way_up_it_was_analysed(service, there, cart):
    x3d.quote(cart(fff={"toolAxis": "+X"}))
    _, model = service.requests("POST", "/api/print/quotes")[0]["body"]["file"]
    assert model == printing.mesh_of(cart()["cart"]["parts"]["//here:bracket"]["binary"], "+X").stl()


def test_several_parts_are_several_orders_and_the_quote_says_so(there, cart):
    said = x3d.quote(cart(parts=("a", "b")))
    assert said["price"] == 34.0
    assert "these are 2 orders" in said["message"]


def test_without_an_address_it_is_priced_to_the_united_states_and_says_so(there, cart):
    assert "United States" in x3d.quote(cart(address=None))["message"]
    with pytest.raises(Refused, match="does not ship to BR"):
        x3d.quote(cart(address={"countryCode": "BR"}))


@pytest.mark.parametrize(
    "answer, why",
    [
        ({"applied": {"material": "petg", "color": "Black", "infill": 20}}, "would print it at infill 20, not 40"),
        ({"measurement": {"source": "estimate"}}, "only estimated"),
        ({"estimatedCost": None}, "no amount"),
        ({"modelUrl": None}, "modelUrl"),
    ],
)
def test_a_quote_it_could_not_stand_by_is_refused(there, cart, answer, why):
    there.answer = answer
    with pytest.raises(Refused, match=why):
        x3d.quote(cart())


def test_a_model_still_being_weighed_is_asked_about_again(service, there, cart, monkeypatch):
    waited = []
    connect = x3d.connect

    def patient(parameters):
        api = connect(parameters)
        api.sleep = waited.append
        return api

    monkeypatch.setattr(x3d, "connect", patient)
    answers = iter([(409, {"code": "still_weighing", "error": "Still weighing."}, {"Retry-After": "4"})])
    service.routes["POST /api/print/quotes"] = lambda asked: next(answers, None) or there.quote(asked)
    assert x3d.quote(cart())["price"] == 17.0
    assert waited == [4.0]
    monkeypatch.setattr(printing, "LASTS", 10.0)
    service.routes["POST /api/print/quotes"] = (409, {"code": "still_weighing"}, {"Retry-After": "9"})
    with pytest.raises(Refused, match="still working out"):
        x3d.quote(cart())


def test_a_dry_run_prices_it_again_and_orders_nothing(service, there, cart):
    request = cart()
    quoted = x3d.quote(request)
    there.cost = 19
    said = x3d.order(ordering(request, quoted, dryRun=True))
    assert (said["total"], said["currency"], said["dryRun"]) == (19.0, "USD", True)
    assert "Austin, TX, 78701, US" in said["message"]
    assert service.requests("POST", "/api/print/quotes")[1]["body"]["modelUrl"] == "gs://models/bracket.stl"
    assert not service.requests("POST", "/api/print/orders")


def test_an_order_goes_to_the_address_for_the_total_agreed(service, there, cart):
    request = cart()
    quoted = x3d.quote(request)
    said = x3d.order(ordering(request, quoted, maxTotal=17.0, currency="USD"))
    assert (said["orderId"], said["total"], said["currency"]) == ("X3D-1", 17.0, "USD")
    assert said["url"].endswith("/X3D-1")
    (asked,) = service.requests("POST", "/api/print/orders")
    form = asked["body"]
    assert form["modelUrl"] == "gs://models/bracket.stl" and form["note"] == x3d.NOTE
    assert form["recipientName"] == "Ada Lovelace" and form["street1"] == "1 Main St" and "street2" not in form
    assert (form["city"], form["state"], form["zip"], form["country"]) == ("Austin", "TX", "78701", "US")
    # The same quote again is the same order.
    assert x3d.order(ordering(request, quoted, maxTotal=17.0, currency="USD"))["orderId"] == "X3D-1"
    assert len(there.orders) == 1


@pytest.mark.parametrize(
    "said, why",
    [
        ({}, "maxTotal"),
        ({"maxTotal": 16.99, "currency": "USD"}, r"\$17.00 now, more than the \$16.99 agreed to"),
        ({"maxTotal": 17.0, "currency": "EUR"}, "agreed in EUR"),
    ],
)
def test_nothing_is_ordered_that_was_not_agreed_to(service, there, cart, said, why):
    request = cart()
    quoted = x3d.quote(request)
    with pytest.raises(Refused, match=why):
        x3d.order(ordering(request, quoted, **said))
    assert not service.requests("POST", "/api/print/orders")


def test_nothing_is_ordered_without_an_address_or_for_another(service, there, cart):
    request = cart()
    quoted = x3d.quote(request)
    without = ordering(request, quoted, dryRun=True)
    without["user"] = {"shippingAddress": dict(ADDRESS, stateCode=None)}
    with pytest.raises(Refused, match="'stateCode'"):
        x3d.order(without)
    abroad = ordering(request, quoted, dryRun=True)
    abroad["user"] = {"shippingAddress": dict(ADDRESS, countryCode="DE")}
    with pytest.raises(Refused, match="now go to DE"):
        x3d.order(abroad)
    other = ordering(request, quoted, dryRun=True)
    other["parameters"] = dict(other["parameters"], apiKey="x3d_live_other")
    with pytest.raises(Refused, match="another X3D key"):
        x3d.order(other)


def test_an_order_not_paid_for_says_where_to_pay(there, cart):
    there.taken = {"paid": False, "status": "PENDING_PAYMENT", "paymentUrl": "https://x3dstudios.com/pay/1"}
    request = cart()
    said = x3d.order(ordering(request, x3d.quote(request), maxTotal=17.0, currency="USD"))
    assert said["url"] == "https://x3dstudios.com/pay/1"
    assert said["message"].startswith("Ordered and NOT paid for")


@pytest.mark.parametrize("taken", [{"estimatedCost": 25}, {"breakdown": {"weighedBy": "estimate"}}])
def test_an_order_taken_for_more_is_cancelled(service, there, cart, taken):
    there.taken = taken
    request = cart()
    with pytest.raises(Refused, match="X3D-1 was cancelled and its money sent back"):
        x3d.order(ordering(request, x3d.quote(request), maxTotal=17.0, currency="USD"))
    assert service.requests("POST", "/api/print/orders/X3D-1/cancel")


def test_a_cancelled_order_is_not_reported_as_placed(there, cart):
    there.taken = {"estimatedCost": 25}
    request = cart()
    quoted = x3d.quote(request)
    for why in ("X3D-1 was cancelled", "ordered already, as X3D-1, which was cancelled since: quote again"):
        with pytest.raises(Refused, match=why):
            x3d.order(ordering(request, quoted, maxTotal=17.0, currency="USD"))
        there.taken = {}
    assert len(there.orders) == 1


def test_an_order_is_not_begun_without_the_time_for_it(service, there, cart, monkeypatch):
    request = cart()
    quoted = x3d.quote(request)
    monkeypatch.setattr(printing, "LASTS", 30.0)
    with pytest.raises(Refused, match="no time left.*Nothing was ordered"):
        x3d.order(ordering(request, quoted, maxTotal=17.0, currency="USD"))
    assert not service.requests("POST", "/api/print/orders")


def test_orders_before_one_that_failed_are_cancelled(service, there, cart):
    request = cart(parts=("a", "b"))
    quoted = x3d.quote(request)

    def second_fails(asked):
        if there.orders:
            return 402, {"code": "over_limit", "error": "Over the month's limit."}
        return there.order(asked)

    service.routes["POST /api/print/orders"] = second_fails
    with pytest.raises(Refused, match="b: X3D refused: Over the month's limit.*X3D-1 was cancelled"):
        x3d.order(ordering(request, quoted, maxTotal=34.0, currency="USD"))


def test_an_order_that_could_not_be_cancelled_is_said_to_stand(service, there, cart):
    there.taken = {"estimatedCost": 25}
    request = cart()
    quoted = x3d.quote(request)

    def taken(asked):
        answer = there.order(asked)
        service.routes["POST /api/print/orders/X3D-1/cancel"] = (409, {"code": "printing_started", "error": "Started."})
        return answer

    service.routes["POST /api/print/orders"] = taken
    with pytest.raises(Refused, match="X3D-1 STANDS and could not be cancelled"):
        x3d.order(ordering(request, quoted, maxTotal=17.0, currency="USD"))


def test_an_order_nobody_answered_for_may_have_been_placed(service, there, cart, monkeypatch):
    monkeypatch.setattr(printing.Api.__init__, "__defaults__", (60.0, lambda _seconds: None))
    request = cart()
    quoted = x3d.quote(request)
    service.routes["POST /api/print/orders"] = (500, {"code": "server_error", "error": "Ours."})
    with pytest.raises(Refused, match="may or may not have been placed"):
        x3d.order(ordering(request, quoted, maxTotal=17.0, currency="USD"))
    keys = {one["headers"]["Idempotency-Key"] for one in service.requests("POST", "/api/print/orders")}
    assert len(service.requests("POST", "/api/print/orders")) == 2 and len(keys) == 1


class Browser:
    """What 'partcad_login' gives a script, answering with a key as a person would."""

    def __init__(self, key):
        self.key = key
        self.asked = None

    def open_browser(self, **asked):
        self.asked = asked
        return {"apiKey": self.key}


def test_logging_in_takes_a_key_x3d_takes(service, there):
    parameters = {"apiUrl": service.url}
    browser = Browser("x3d_test_1")
    said = x3d.login({"parameters": parameters}, browser)
    assert said["parameters"] == {"apiKey": "x3d_test_1"} and "test key" in said["message"]
    assert browser.asked["url"].endswith("/profile#api")
    kept = Browser("never asked")
    assert x3d.login({"parameters": dict(parameters, apiKey=KEY)}, kept)["parameters"] == {"apiKey": KEY}
    assert kept.asked is None
    service.routes["GET /api/print/orders"] = (401, {"code": "invalid_api_key", "error": "Not one we know."})
    with pytest.raises(printing.NotLoggedIn, match="Not one we know"):
        x3d.login({"parameters": parameters}, Browser("x3d_live_no"))


def test_without_a_key_it_says_to_log_in(cart):
    with pytest.raises(printing.NotLoggedIn, match="pc login"):
        x3d.quote(cart(apiKey=""))


def test_the_script_answers_the_api_it_is_run_as():
    """As PartCAD runs it: by its path, under the name of the api, with nothing of the package on the path."""
    said = runpy.run_path(x3d.__file__, init_globals={"request": {}}, run_name="caps")
    assert said["output"] == x3d.caps({})
    with pytest.raises(Exception, match="Unknown API: open"):
        runpy.run_path(x3d.__file__, init_globals={"request": {}}, run_name="open")
