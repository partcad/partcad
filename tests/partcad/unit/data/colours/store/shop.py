# A manufacturer that knows its colours by the names its own package gives them.

if "request" not in globals():
    request = {"api": "caps", "plugin": "//store:shop"}

package = request["plugin"].rpartition(":")[0]

if __name__ == "caps":
    output = {
        "formats": ["step"],
        "methods": ["additive"],
        "materials": {
            package
            + ":pla": {
                "colors": [{"name": package + ":black"}, {"name": package + ":red"}],
                "finishes": [{"name": "none"}, {"name": package + ":satin"}],
            }
        },
    }
elif __name__ == "quote":
    said = [
        " ".join(str(part[key]) for key in ("material", "color", "finish"))
        for part in request["cart"]["parts"].values()
    ]
    output = {"price": 1.0, "currency": "USD", "cartId": "; ".join(said)}
else:
    raise Exception("Unknown API: {}".format(__name__))
