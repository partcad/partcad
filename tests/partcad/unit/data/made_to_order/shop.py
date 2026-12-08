# A manufacturer that answers out of its parameters, for the tests of buying
# made to order: what it makes ('methods'), what it is sent ('formats'), which
# optional apis it answers ('apis'), and whether it turns down odd parts
# ('picky'). Its 'test' answers by the name of the part it is sent.

if "request" not in globals():
    request = {"api": "caps"}

parameters = request.get("parameters") or {}


def _listed(value):
    return [found.strip() for found in str(value or "").split(",") if found.strip()]


if __name__ == "caps":
    output = {
        "materials": {},
        "formats": _listed(parameters.get("formats", "step")),
        "methods": _listed(parameters.get("methods", "additive")),
        "apis": _listed(parameters.get("apis", "test")),
    }

elif __name__ == "test":
    names = [name.rsplit(":", 1)[-1] for name in request["cart"]["parts"]]
    sent = all(part.get("format") == "step" and part.get("binary") for part in request["cart"]["parts"].values())
    if not sent:
        output = {"passed": False, "findings": [{"severity": "error", "message": "no STEP file was sent"}]}
    elif "needs_login" in names:
        output = {"login": "sign in at the shop first"}
    elif "unreachable" in names:
        raise Exception("the shop does not answer")
    elif "rejected" in names:
        output = {
            "findings": [
                {"severity": "error", "message": "its walls are too thin"},
                {"severity": "warning", "message": "made twice as thick, it could be"},
                {"severity": "info", "message": "looked at in PLA"},
            ]
        }
    elif "odd" in names and parameters.get("picky") == "yes":
        output = {
            "passed": False,
            "findings": [
                {"severity": "error", "message": "odd parts are not made here"},
                {"severity": "warning", "message": "the farm makes odd parts"},
            ],
        }
    elif "warned" in names:
        output = {"passed": True, "findings": [{"severity": "warning", "message": "its walls are thin"}]}
    elif "noted" in names:
        output = {"findings": [{"severity": "info", "message": "printed in PLA"}]}
    else:
        output = {"passed": True}

elif __name__ == "quote":
    output = {"qos": request["cart"]["qos"], "price": 1.0, "cartId": "made-to-order", "currency": "USD"}

else:
    raise Exception("Unknown API: {}".format(__name__))
