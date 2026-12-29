from datetime import datetime, timedelta, timezone

NOW = datetime.now(timezone.utc)
CYLINDER = "//pub/examples/partcad/provider_manufacturer:cylinder"

if not "request" in globals():
    request = {
        "api": "capabilities",
    }


if __name__ == "caps":
    # This is a capabilities request
    output = {
        "materials": {
            "//pub/std/manufacturing/material/plastic:pla": {
                "colors": [{"name": "red"}],
                "finishes": [{"name": "none"}],
            },
        },
        "formats": ["step"],
        # How it makes what it makes: a part that says it is made another way
        # is never sent here.
        "methods": ["additive"],
        # The optional apis it answers: 'test' says whether it would print a
        # part, which 'pc qual test -f manufacturability' asks of every part
        # bought from it.
        "apis": ["test"],
    }

elif __name__ == "test":
    # Whether it would print what it is sent: handed exactly what a quote is,
    # and checked against what it can do - here, that each part fits the build
    # volume its parameters declare. Read off the STEP file it would print
    # from, which is what PartCAD sends it.
    import base64
    import os
    import tempfile

    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader

    parameters = request.get("parameters", {})
    limits = (
        ("width", "X", float(parameters.get("maxWidth", 200.0))),
        ("length", "Y", float(parameters.get("maxLength", 200.0))),
        ("height", "Z", float(parameters.get("maxHeight", 200.0))),
    )
    findings = []
    for name, part in request["cart"]["parts"].items():
        binary = part.get("binary")
        if isinstance(binary, str):
            binary = base64.b64decode(binary)
        if not binary or part.get("format") != "step":
            findings.append({"severity": "error", "message": "%s: no STEP file was sent to print from" % name})
            continue
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "part.step")
            with open(path, "wb") as stream:
                stream.write(binary)
            reader = STEPControl_Reader()
            if reader.ReadFile(path) != IFSelect_RetDone:
                findings.append({"severity": "error", "message": "%s: the STEP file cannot be read" % name})
                continue
            reader.TransferRoots()
            box = Bnd_Box()
            BRepBndLib.AddOptimal_s(reader.OneShape(), box, False, False)
        if box.IsVoid():
            findings.append({"severity": "error", "message": "%s: there is nothing in it to print" % name})
            continue
        xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
        sizes = {"X": xmax - xmin, "Y": ymax - ymin, "Z": zmax - zmin}
        for what, axis, limit in limits:
            if sizes[axis] > limit:
                findings.append(
                    {
                        "severity": "error",
                        "message": "%s: %.1fmm along %s is more than the %.1fmm of %s it prints"
                        % (name, sizes[axis], axis, limit, what),
                    }
                )

    output = {
        "passed": not findings,
        "findings": findings,
    }

elif __name__ == "quote":
    # Get a quote for the given parts and quantities,
    # taking the material and other parameters into account
    parts = request["cart"]["parts"]
    qos = request["cart"]["qos"]

    if CYLINDER not in parts:
        raise Exception("Only ':cylinder' is supported")
    if len(parts.keys()) != 1:
        raise Exception("Only ':cylinder' is supported")
    if parts[CYLINDER]["count"] != 1:
        raise Exception("Only one item is supported")

    output = {
        "qos": qos,
        "price": 100.0,
        "expire": (NOW + timedelta(hours=1)).timestamp(),
        "cartId": "cartId",
        "etaMin": (NOW + timedelta(hours=1)).timestamp(),
        "etaMax": (NOW + timedelta(hours=2)).timestamp(),
    }

elif __name__ == "order":
    # Order the quote 'cartId' names. 'pc supply order' asks twice: first with
    # 'dryRun', for what it comes to now, ordering nothing; then, once the
    # person has agreed to that, with 'maxTotal', to order it for no more.
    if not "cartId" in request or request["cartId"] != "cartId":
        raise Exception("Invalid cartId")
    total = 100.0
    currency = str(request["parameters"].get("currency") or "USD").strip().upper()

    if request.get("dryRun"):
        output = {"dryRun": True, "total": total, "currency": currency, "message": "1 cylinder, printed in red PLA"}
    elif request.get("maxTotal") is None or total > float(request["maxTotal"]):
        raise Exception("Nothing is ordered for more than was agreed to ('maxTotal')")
    elif request.get("currency") != currency:
        raise Exception("Nothing is ordered in another currency than the one agreed to ('currency')")
    else:
        output = {
            "orderId": "print-%s" % NOW.strftime("%Y%m%d%H%M%S"),
            "total": total,
            "currency": currency,
            "message": "1 cylinder, in the printer's queue",
            "etas": {CYLINDER: (NOW + timedelta(hours=1)).timestamp()},
        }

else:
    raise Exception("Unknown API: {}".format(__name__))
