# A store that carries one SKU, acme's DISC-3, for the tests of a part bought by
# its SKU: it names no stock, and is not built here to need one.

if "request" not in globals():
    request = {"api": "caps"}

if __name__ == "caps":
    output = {}

elif __name__ == "avail":
    output = {"available": request.get("vendor") == "acme" and request.get("sku") == "DISC-3"}

else:
    raise Exception("Unknown API: {}".format(__name__))
