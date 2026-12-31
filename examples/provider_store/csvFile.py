import csv
from datetime import datetime, timedelta, timezone
import sys
import urllib.parse

NOW = datetime.now(timezone.utc)

stock = {}


def load():
    global stock, request

    with open(request["parameters"]["file"], newline="\n") as csvfile:
        reader = csv.DictReader(csvfile, lineterminator="\n")
        for row in reader:
            stock[(row["vendor"], row["sku"])] = (
                int(row["count"]),
                float(row["price"]),
                # The line of the file it is on, for 'open'.
                reader.line_num,
            )


def cart_id(lines):
    """The id of a quote: every line of it, as 'vendor:sku:count;...'."""
    return ";".join(
        "%s:%s:%d" % (urllib.parse.quote(vendor, safe=""), urllib.parse.quote(sku, safe=""), count)
        for vendor, sku, count in lines
    )


def read_cart_id(text):
    lines = []
    for line in (text or "").split(";"):
        fields = line.split(":")
        if len(fields) != 3 or not fields[2].isdigit():
            raise Exception("%s is not the id of a quote from this store" % text)
        lines.append((urllib.parse.unquote(fields[0]), urllib.parse.unquote(fields[1]), int(fields[2])))
    return lines


if not "request" in globals():
    request = {
        "api": "caps",
    }


if __name__ == "caps":
    raise Exception("Not supported by stores")

elif __name__ == "avail":
    load()

    vendor = request["vendor"]
    sku = request["sku"]
    count_per_sku = request["count_per_sku"]
    count = request["count"]

    if (vendor, sku) in stock:
        output = {
            "available": stock[(vendor, sku)][0] * count_per_sku >= count,
            # How many parts there are, enough or not: when they are too few,
            # PartCAD can take these and buy the rest from the next supplier.
            "pieces": stock[(vendor, sku)][0] * count_per_sku,
            "count": stock[(vendor, sku)][0],
            "price": stock[(vendor, sku)][1],
        }
    else:
        output = {
            "available": False,
            "pieces": 0,
        }

elif __name__ == "quote":
    load()

    # One line per SKU, with how many of it to order already worked out: a SKU
    # that is a set of several parts is ordered once for all of them.
    price = 0
    # What each part comes to of that, all of it: PartCAD asks once for everything
    # an assembly needs, and shows this beside each. A SKU that several parts are
    # ordered as is no one part's price, and is left out.
    prices = {}
    for line in request["cart"]["skus"]:
        vendor = line["vendor"]
        sku = line["sku"]
        items = line["count"]

        if (vendor, sku) not in stock or stock[(vendor, sku)][0] < items:
            raise Exception("Not enough stock")

        price += stock[(vendor, sku)][1] * float(items)
        if len(line["parts"]) == 1:
            prices[line["parts"][0]] = stock[(vendor, sku)][1] * float(items)

    output = {
        "qos": request["cart"]["qos"],
        "price": price,
        "prices": prices,
        "expire": (NOW + timedelta(hours=1)).timestamp(),
        # What to order, so that 'order' needs nothing else: a real store
        # would answer the id of a cart it keeps.
        "cartId": cart_id([(line["vendor"], line["sku"], line["count"]) for line in request["cart"]["skus"]]),
        "etaMin": (NOW + timedelta(hours=1)).timestamp(),
        "etaMax": (NOW + timedelta(hours=2)).timestamp(),
    }

elif __name__ == "open":
    # Asked by 'pc supply open': the page this inventory is at, and the item on
    # it when one is named. PartCAD opens it; nothing opens from in here. Where
    # the parameters name no page, what is said is all there is to show.
    load()

    page = request["parameters"].get("page")
    item = (request.get("vendor"), request.get("sku"))
    if not item[1]:
        output = {"url": page, "message": "%d kinds of parts on the shelf" % len(stock)}
    elif item in stock:
        output = {
            # A line of a file, as GitHub shows one.
            "url": page and "%s#L%d" % (page, stock[item][2]),
            "message": "%s %s: %d on the shelf" % (item[0], item[1], stock[item][0]),
        }
    else:
        # Not a failure: the inventory is still worth opening.
        output = {"url": page, "message": "%s %s is not on this shelf" % item}

elif __name__ == "order":
    # Asked twice by 'pc supply order': first with 'dryRun', for what the
    # order comes to now, ordering nothing; then, once the person has agreed to
    # that, with 'maxTotal', to order it for no more than that. This shelf
    # takes nothing off the shelf: it is an example.
    load()

    # As 'pc supply order' spells it back: 'usd' configured is USD agreed.
    currency = str(request["parameters"]["currency"]).strip().upper()
    if request.get("maxTotal") is not None and request.get("currency") != currency:
        # The total was agreed in one currency; a cap in another is no cap.
        raise Exception(
            "The total was agreed in %s, and this shelf sells in %s: nothing was ordered"
            % (request.get("currency"), currency)
        )

    # The same SKU on two lines is one pile on the shelf, taken from twice.
    wanted = {}
    lines = read_cart_id(request["cartId"])
    for vendor, sku, items in lines:
        wanted[(vendor, sku)] = wanted.get((vendor, sku), 0) + items
    total = 0.0
    for (vendor, sku), items in wanted.items():
        if (vendor, sku) not in stock or stock[(vendor, sku)][0] < items:
            raise Exception("Not enough stock of %s %s now: nothing was ordered" % (vendor, sku))
        total += stock[(vendor, sku)][1] * float(items)
    total = round(total, 2)
    what = ", ".join("%d of %s %s" % (items, vendor, sku) for vendor, sku, items in lines)

    if request.get("dryRun"):
        output = {
            "dryRun": True,
            "total": total,
            "currency": currency,
            "message": "%s, picked up from the garage" % what,
        }
    elif request.get("maxTotal") is None:
        raise Exception("Nothing is ordered without a total somebody agreed to pay ('maxTotal')")
    elif total > float(request["maxTotal"]):
        raise Exception("It comes to %.2f now, more than the %.2f agreed to: nothing was ordered" % (total, request["maxTotal"]))
    else:
        output = {
            "orderId": "garage-%s" % NOW.strftime("%Y%m%d%H%M%S"),
            "total": total,
            "currency": currency,
            "message": "%s: to be picked up from the garage" % what,
        }

else:
    raise Exception("Unknown API: {}".format(__name__))
