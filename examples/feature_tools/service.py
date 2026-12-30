"""A print service that runs the program it is sent, made up for this example: it prints nothing and charges nobody."""

import base64

if __name__ == "caps":
    output = {
        "materials": {
            "//pub/std/manufacturing/material/plastic:petg": {
                "finishes": [{"name": "none"}],
            },
        },
        # It runs programs, and slices no model.
        "formats": ["gcode"],
        "methods": ["additive"],
    }

elif __name__ == "quote":
    # What each part takes to print is read off its program, which is what
    # would be run: 'program' is there because the provider's printer says
    # 'takes: program'.
    price = 0.0
    for name, part in request["cart"]["parts"].items():
        program = part["program"]["binary"]
        if isinstance(program, str):
            program = base64.b64decode(program)
        moves = sum(1 for line in program.decode("utf-8").splitlines() if line.startswith("G1"))
        price += part["count"] * (2.0 + moves * 0.001)
    output = {"qos": request["cart"]["qos"], "price": round(price, 2), "currency": "USD", "cartId": "example"}

else:
    raise Exception("Unknown API: {}".format(__name__))
