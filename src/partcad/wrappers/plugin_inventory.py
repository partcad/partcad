#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The toolkit PartCAD gives a provider plugin for an inventory system: the 'partcad_inventory' callback.

A plugin says how its system is asked - an ``Inventory`` that finds items, lists
what is free of them and who sells them, takes stock and drafts purchase orders
- and this says what PartCAD is answered, to every api of a ``store`` provider
and to ``pc login``. It is in the globals of every plugin PartCAD runs, beside
``partcad_login`` and ``partcad_user`` (see ``plugin_callbacks``), and is loaded
by the first plugin that asks it for something:

    class Shelves(partcad_inventory.Inventory):
        NAME = "shelves"
        ...

    output = partcad_inventory.serve(Shelves)

An inventory system is two suppliers to PartCAD, and one script serves both.
The provider's ``role`` parameter says which it is:

* **stock** - what is on the shelf already, and free: not reserved for something
  else. Where that is not enough it says how many there are, so that PartCAD
  takes those and buys the rest from the next supplier. It costs nothing, or,
  with ``useCost``, what the system says was paid for it. An order takes it off
  the shelf.

* **purchasing** - the vendors the system knows, at the prices it has for them.
  It has a part when one of those vendors sells it. An order is a purchase order
  in the system, one per vendor: a draft for somebody to review and send, or,
  with ``placeOrders``, one that is placed.

A part is looked up by the ``vendor`` and the ``sku`` it declares: as a vendor's
own part number, as a manufacturer's, or - with the system's own name as the
vendor - as the system's internal part number.

**Nothing is done twice.** A quote's ``cartId`` says all there is to order and
is unlike any other quote's. What an order makes in the system carries a marker
made of it ('PartCAD-3fa9c01b77de'), which is looked for first: a quote that was
ordered is refused the second time. Orders one user makes at once on one machine
wait for one another, so that the second finds the first one's marker: they share
a lock in the site's cache directory. Those of two users, two machines or two
cache directories in the same moment do not, nor do any where that directory
cannot be written, which is warned about: the marker goes where an order can be
looked up by it, which is nowhere a system holds to be unique. And a request that
changes anything is sent once, never retried and never redirected, since a
server that did not answer may have done it all the same.
"""

import base64
import concurrent.futures
import contextlib
import hashlib
import json
import os
import re
import shutil
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation

import plugin_models as pm

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

SiteError = pm.SiteError
NotFound = pm.NotFound
NeedsCredentials = pm.NeedsCredentials
warn = pm.warn

STOCK = "stock"
PURCHASING = "purchasing"

# What a quote's price is good for: stock moves, and an order asks again anyway.
QUOTE_TTL = timedelta(hours=1)

# How long an order waits for another one on this machine to be done, in seconds.
ORDER_WAIT = 60

# How many lines of a cart are looked up at once.
WORKERS = 4


# --- names and numbers -------------------------------------------------------------
#
# 'fold' and 'same_maker' are what PartCAD's distributor plugins (DigiKey, Mouser)
# tell companies apart by, in a toolkit of their own - and stricter here: there, a
# shared first word is enough, and here it would take another company's part off a
# shelf.

# How long a name written run together has to be to match the start of another
# ('onsemi', 'ON Semiconductor'): longer than an initialism.
RUN_TOGETHER = 6

# How a company is incorporated, which is not what it is called: 'Bolt Depot Inc.' is 'Bolt Depot LLC'.
LEGAL_FORMS = frozenset("inc incorporated corp corporation co company ltd limited llc gmbh ag sa bv plc srl".split())


def fold(text):
    """Lower case letters and digits only: what company names are compared as."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    return re.sub(r"[^0-9a-z]+", "", "".join(c for c in text if not unicodedata.combining(c)).lower())


def words_of(company):
    """The words of a company's name, folded, without the legal form it ends with."""
    words = [w for w in (fold(w) for w in re.split(r"[\s,./-]+", str(company or ""))) if w]
    while len(words) > 1 and words[-1] in LEGAL_FORMS:
        words.pop()
    return words


def same_maker(vendor, company):
    """Whether a part's 'vendor' names the company the system lists: 'mcmaster' is 'McMaster-Carr'.

    Compared word by word, not as one string: 'TE' is in 'texasinstruments' as
    letters, and is TE Connectivity, not Texas Instruments. All of the shorter
    name has to be there: 'Acme Electronics' is not 'Acme Fasteners'.
    """
    a, b = fold(vendor), fold(company)
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = sorted((words_of(vendor), words_of(company)), key=len)
    if shorter and longer[: len(shorter)] == shorter:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= RUN_TOGETHER and long_.startswith(short)


def same_number(a, b):
    """Whether two part numbers are one: whatever their case, and nothing else.

    Stricter than a distributor's search, which drops punctuation: 'A-12' and
    'A1-2' are two parts, and here one of them would be taken off a shelf.
    """
    a, b = str(a or "").strip().casefold(), str(b or "").strip().casefold()
    return bool(a) and a == b


def decimal(value):
    """A number an API gave, as a Decimal: 0.45, '0.450000'; None when it is none."""
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def ceiling(value):
    return int(Decimal(value).to_integral_value(rounding=ROUND_CEILING))


def rounded(value, digits):
    """A price to so many digits, the way systems round one: a half goes up."""
    return Decimal(value).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def plain(number):
    """A quantity as a person writes it: 12, not 12.000000."""
    number = Decimal(number).normalize()
    return format(number, "f")


def number(value):
    """A Decimal as JSON carries it: a whole one as an int."""
    value = Decimal(value)
    return int(value) if value == value.to_integral_value() else float(value)


def truth(value):
    """A flag, as a parameter holds it: a bool, or what somebody typed for one."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def like(text, escape="\\"):
    """'text' as the literal it is inside an SQL LIKE pattern: 'A_1' must not match 'AB1'."""
    return re.sub(r"([\\%_])", lambda m: escape + m.group(1), str(text))


# --- what a system stocks and buys -----------------------------------------------------


class Item:
    """One thing the system stocks: 'id' is the system's, 'number' the internal part number people know."""

    def __init__(self, id, number, name=None, url=None, **extra):
        self.id = id
        self.number = str(number or name or id)
        self.name = name
        self.url = url
        # Why none of it can be taken, where that is not for want of it: "it has serial numbers".
        self.why_not = None
        self.extra = extra

    def __repr__(self):
        return "Item(%r)" % self.number


class Lot:
    """Some of an item in one place: how many are free, and what one of them cost (None when unknown)."""

    def __init__(self, id, quantity, cost=None, currency=None, place=None, **extra):
        self.id = id
        self.quantity = max(decimal(quantity) or Decimal(0), Decimal(0))
        self.cost = decimal(cost)
        self.currency = (currency or "").upper() or None
        self.place = place
        self.extra = extra


class Offer:
    """How one vendor sells an item.

    'pack' is how many of the item one unit of a purchase order holds, 1 when
    the system buys them singly. 'breaks' are [(quantity, unit price)], both
    counted in those units, 'minimum' too. 'preferred' is the system's own say
    on which vendor to use. 'decimals' is what the system rounds a line of a
    purchase order to, None when it does not.
    """

    def __init__(self, id, item, vendor_id, vendor, sku, **fields):
        self.id = id
        self.item = item
        self.vendor_id = vendor_id
        self.vendor = vendor
        self.sku = sku
        pack = decimal(fields.pop("pack", None))
        self.pack = pack if pack and pack > 0 else Decimal(1)
        breaks = []
        for quantity, price in fields.pop("breaks", None) or []:
            price = decimal(price)
            if price is not None:
                breaks.append((decimal(quantity) or Decimal(0), price))
        self.breaks = sorted(breaks)
        self.currency = (fields.pop("currency", None) or "").upper() or None
        self.minimum = decimal(fields.pop("minimum", None)) or Decimal(0)
        self.preferred = bool(fields.pop("preferred", False))
        self.decimals = fields.pop("decimals", None)
        self.extra = fields

    def quantity_for(self, line):
        """How many units to order for a line of the cart, by the pack size the system states.

        Where it states none, it counts and prices single parts: then as many as
        fill whole SKUs, by the 'count_per_sku' the part declares, since the
        vendor sells no less. One unit would be one screw of the box of a hundred.
        """
        if line.is_set:
            wanted = line.count
        elif self.pack == 1:
            wanted = line.count * line.per_sku
        else:
            wanted = line.pieces
        return max(ceiling(Decimal(wanted) / self.pack), ceiling(self.minimum), 1)

    def break_at(self, quantity):
        """The (quantity, unit price) that holds for so many; None without prices.

        Below the first break it is the first one's, which is how InvenTree prices
        such a quantity itself. A vendor that sells no fewer says so with 'minimum'.
        """
        held = self.breaks[0] if self.breaks else None
        for one in self.breaks:
            if one[0] <= quantity:
                held = one
        return held

    def unit_price(self, quantity):
        """What one unit costs when 'quantity' are bought; None when the system has no price."""
        held = self.break_at(quantity)
        return held[1] if held else None


class Line:
    """One line of the cart: 'pieces' parts, which is 'count' SKUs of 'per_sku' each.

    'is_set' when the SKU is a set of several kinds of parts ('item_in_sku'):
    what is stocked, bought and counted then is the set.
    """

    def __init__(self, vendor, sku, count, pieces, per_sku=1, is_set=False):
        self.vendor = vendor
        self.sku = str(sku)
        self.count = int(count)
        self.pieces = int(pieces)
        self.per_sku = max(int(per_sku or 1), 1)
        self.is_set = bool(is_set)

    @property
    def needed(self):
        """How many to take from a shelf, where parts lie singly rather than in the vendor's packs."""
        return self.count if self.is_set else self.pieces

    def pieces_in(self, free):
        """How many parts so many of what lies on the shelf are: each itself, or as many as a set holds of them."""
        return int(free) * (self.per_sku if self.is_set else 1)

    def __str__(self):
        return "%s %s" % (self.vendor, self.sku)


class Pick:
    """What a line takes from the shelf: [(Lot, how many)] of one Item, of the 'free' there were."""

    def __init__(self, line, item, taken, free=None):
        self.line = line
        self.item = item
        self.taken = taken
        self.free = self.quantity if free is None else free

    @property
    def quantity(self):
        return sum((quantity for _, quantity in self.taken), Decimal(0))

    @property
    def cost(self):
        """What was paid for them, None when the system does not say for all of them."""
        if any(lot.cost is None for lot, _ in self.taken):
            return None
        return sum((lot.cost * quantity for lot, quantity in self.taken), Decimal(0))

    @property
    def currencies(self):
        return {lot.currency for lot, _ in self.taken if lot.currency}


class Buy:
    """What a line buys: 'quantity' units of an Offer, at 'unit' each."""

    def __init__(self, line, offer):
        self.line = line
        self.offer = offer
        self.quantity = offer.quantity_for(line)
        self.unit = offer.unit_price(self.quantity)

    @property
    def total(self):
        if self.unit is None:
            return None
        total = self.unit * self.quantity
        if self.offer.decimals is not None:
            total = rounded(total, self.offer.decimals)
        return total


class Placed:
    """What an order made in the system: its reference, where to see it, and what the system says it comes to."""

    def __init__(self, reference, id=None, url=None, total=None, currency=None):
        self.reference = str(reference)
        self.id = id
        self.url = url
        self.total = decimal(total)
        self.currency = (currency or "").upper() or None
        # What else there is to say of it, once it is placed: "waiting for approval".
        self.note = None


# --- the cart ------------------------------------------------------------------------------


def lines_of(cart):
    """The Lines of a cart, one per SKU, as PartCAD worked them out."""
    parts = cart.get("parts") or {}
    for name, part in parts.items():
        if not part.get("vendor") or not part.get("sku"):
            raise SiteError("'%s' has no vendor and SKU to look it up by" % name)
    lines = []
    for sku in cart.get("skus") or []:
        of = [parts[name] for name in sku.get("parts") or [] if name in parts]
        lines.append(
            Line(
                sku["vendor"],
                sku["sku"],
                sku["count"],
                sum(int(part.get("count") or 0) for part in of) or sku["count"],
                max([int(part.get("count_per_sku") or 1) for part in of] or [1]),
                any(part.get("item_in_sku") for part in of),
            )
        )
    return lines


def prices_of(cart, each):
    """What each part of a cart comes to, '{its name: price}', of what each SKU does: '{(vendor, SKU): price}'.

    PartCAD asks once for all the parts of an assembly, and says of each what this says.
    A SKU that several parts are ordered as is one thing to buy, and no one of them is its price.
    """
    prices = {}
    for sku in cart.get("skus") or []:
        names, what = sku.get("parts") or [], (sku["vendor"], str(sku["sku"]))
        if len(names) == 1 and what in each:
            prices[names[0]] = None if each[what] is None else float(each[what])
    return prices


def line_of(request):
    """The Line of an 'avail' request, which is about one part."""
    pieces = max(int(request.get("count") or 1), 1)
    size = max(int(request.get("count_per_sku") or 1), 1)
    return Line(request["vendor"], request["sku"], -(-pieces // size), pieces, size, request.get("item_in_sku"))


def cart_id(name, role, lines):
    """The id of a quote: all there is to order, and unlike any other quote's.

    'inventree-stock.<base64url>', which no shell reads anything into.
    """
    said = {
        "at": int(time.time()),
        "n": os.urandom(6).hex(),
        "l": [[ln.vendor, ln.sku, ln.count, ln.pieces, ln.per_sku, int(ln.is_set)] for ln in lines],
    }
    packed = zlib.compress(json.dumps(said, separators=(",", ":")).encode("utf-8"), 9)
    return "%s-%s.%s" % (name, role, base64.urlsafe_b64encode(packed).decode("ascii").rstrip("="))


def read_cart_id(name, role, text):
    """(the Lines a quote of this provider is of, when it was made)."""
    text = str(text or "").strip()
    prefix, _, packed = text.partition(".")
    if prefix != "%s-%s" % (name, role):
        raise SiteError("'%s' is not the id of a quote from the '%s' provider of %s" % (text[:60], role, name))
    try:
        said = json.loads(zlib.decompress(base64.urlsafe_b64decode(packed + "=" * (-len(packed) % 4))))
        lines = [Line(*line) for line in said["l"]]
        quoted = datetime.fromtimestamp(int(said["at"]), timezone.utc)
    except (ValueError, KeyError, TypeError, OverflowError, OSError, zlib.error):
        lines, quoted = [], None
    if not lines or any(line.count < 1 or line.pieces < 1 for line in lines):
        raise SiteError("'%s...' is not a whole quote id: copy all of it" % text[:60])
    return lines, quoted


def marker_of(text):
    """What an order leaves on what it makes, to be found by: the quote, digested."""
    return "PartCAD-" + hashlib.sha256(str(text).strip().encode("utf-8")).hexdigest()[:12]


# --- requests that change something ----------------------------------------------------------


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Follow none: urllib turns a redirected POST into a GET, whose 200 would pass for the order's."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_ONCE = urllib.request.build_opener(_NoRedirects())


def _lock(descriptor):
    """Lock an open file, or raise the OSError that says somebody else has. It is let go with the file, or the process."""
    if sys.platform == "win32":
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


class NotEnough(SiteError):
    """The system has the part, and not as many of it free as are wanted: 'free' of 'item', a Decimal."""

    def __init__(self, message, item=None, free=Decimal(0)):
        super().__init__(message)
        self.item = item
        self.free = free


class Unanswered(SiteError):
    """A request that changes something was sent, and whether it did is not known."""


# --- the plugin ----------------------------------------------------------------------------


class Inventory(pm.Site):
    """An inventory system. Each package's script makes one, and both of its providers are answered by it."""

    # 'https://github.com/partcad/svc-inventory-<NAME>' unless said.
    HOMEPAGE = None
    # Where it is published: '//pub/svc/inventory/<NAME>' unless said.
    PACKAGE = None
    # What a part may say as 'vendor' to name the system's own part numbers, besides NAME.
    VENDOR_ALIASES = ()
    # The provider parameters that say where the system is and who asks, each
    # with the environment variable that may say it instead. 'url' is among
    # them for a system people run themselves: 'pc login' asks for it too.
    CREDENTIALS = {}
    # Those of them it can do without.
    OPTIONAL = ()
    # What the paths of its pages and of its API start with. The address is what comes before.
    PAGES = ("api",)
    # Where the login sends the browser before the system's address is known.
    LOGIN_PAGE = None
    # What an order from stock is going to do, and has done.
    TAKE = ("to take out of stock", "taken out of stock")
    # How many seconds what was read is good for while quoting: for a system
    # that counts requests. Never used by an order.
    READ_TTL = 0

    def __init__(self, request=None):
        if not self.HOMEPAGE:
            self.HOMEPAGE = "https://github.com/partcad/svc-inventory-" + self.NAME
        if not self.PACKAGE:
            self.PACKAGE = "//pub/svc/inventory/" + self.NAME
        super().__init__(request)
        self.said = self.credentials()
        self.base = self.address(self.said.get("url"))
        self.fresh = False
        self.quoted = None
        self._read = {}

    # -- what the user set --

    def parameter(self, name, default=""):
        value = (self.request.get("parameters") or {}).get(name)
        return default if value is None else value

    @property
    def plugin(self):
        """What 'pc login' is told to log in to: this provider, by the name its user has for it."""
        return self.request.get("plugin") or "%s:%s" % (self.PACKAGE, self.role)

    @property
    def role(self):
        return str(self.parameter("role", STOCK))

    @property
    def use_cost(self):
        return truth(self.parameter("useCost"))

    @property
    def location(self):
        return str(self.parameter("location")).strip()

    @property
    def user_currency(self):
        """What to say nothing in: a price of 0.00 is still in a currency."""
        said = self.parameter("currency") or (self.request.get("userInfo") or {}).get("currency")
        return str(said or "USD").strip().upper()

    def address(self, url):
        """The system's address in what the user gave, which is as likely what their browser shows: see PAGES."""
        url = str(url or "").strip()
        if not url:
            return url
        if not re.match(r"https?://", url, re.IGNORECASE):
            url = "https://" + url
        split = urllib.parse.urlsplit(url)
        kept = []
        for name in split.path.split("/"):
            if name in self.PAGES:
                break
            kept.append(name)
        return "%s://%s%s" % (split.scheme.lower(), split.netloc, "/".join(kept).rstrip("/"))

    # -- what a system implements --

    def find_items(self, line):
        """The Items the line's vendor and SKU name, in the order to look for stock in; [] for none."""
        raise NotImplementedError

    def lots(self, item):
        """The Lots of an item that are free to take, in the order to take them in.

        None of an item where every one is a particular one - it has a serial
        number, it is of a batch - and which to take is for a person to say:
        'item.why_not' says so then.
        """
        raise NotImplementedError

    def offers(self, line):
        """The Offers of the line's vendor and SKU."""
        raise NotImplementedError

    def take(self, picks, marker):
        """Take the Picks out of stock, leaving 'marker' on it. [Placed]."""
        raise NotImplementedError

    def draft(self, vendor_id, buys, marker):
        """A draft purchase order of the Buys to one vendor, with 'marker' on it. A Placed, with its total."""
        raise NotImplementedError

    def place(self, placed):
        """Place a draft purchase order: tell the system it was sent to the vendor."""
        raise NotImplementedError

    def ordered(self, marker):
        """The references of what an order with this 'marker' made already; [] for nothing.

        'self.quoted' is when the quote was made: nothing with its marker is older.
        """
        raise NotImplementedError

    # -- the wire --

    def headers(self):
        """What signs a request."""
        return {}

    def explain(self, body):
        """What an error's JSON says went wrong, for a person; '' when it says nothing."""
        if isinstance(body, str):
            return body
        if isinstance(body, list):
            return "; ".join(filter(None, (self.explain(item) for item in body)))
        if isinstance(body, dict):
            for key in ("message", "detail", "error", "non_field_errors"):
                if body.get(key):
                    return self.explain(body[key])
            return "; ".join("%s: %s" % (k, self.explain(v)) for k, v in body.items() if self.explain(v))
        return ""

    def answer(self, response, what):
        """The JSON of a response, or the SiteError that says why there is none."""
        if 300 <= response.status < 400:
            raise SiteError(
                "%s: %s: the server sent the request elsewhere (%s): set 'url' to the address it really answers at"
                % (self.NAME, what, response.headers.get("location") or "HTTP %d" % response.status)
            )
        try:
            body = response.json() if response.body else None
        except ValueError:
            if 200 <= response.status < 300:
                raise SiteError(
                    "%s: %s: %s did not answer with JSON. Is 'url' the address of %s?"
                    % (self.NAME, what, self.base or "the server", self.TITLE)
                ) from None
            body = None
        if 200 <= response.status < 300:
            return body
        why = re.sub(r"<[^>]+>", " ", self.explain(body))
        why = re.sub(r"\s+", " ", why).strip()[:300]
        if response.status == 0:
            raise SiteError("%s: %s: %s could not be reached: %s" % (self.NAME, what, self.base, response.text()[:200]))
        if response.status == 401:
            raise self.needs_credentials(what, why)
        if response.status == 403:
            raise NeedsCredentials(
                "%s: %s: this account may not do that%s" % (self.NAME, what, ": " + why if why else "")
            )
        error = NotFound if response.status == 404 else SiteError
        raise error("%s: %s: HTTP %d%s" % (self.NAME, what, response.status, ": " + why if why else ""))

    def read(self, path, what, query=None, data=None):
        """The JSON at 'path', asked once per run. 'data' makes it a POST that only reads."""
        url = self.base + path
        if query:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
        key = url + "\n" + json.dumps(data, sort_keys=True)
        if key in self._read:
            return self._read[key]
        kept = None
        if self.READ_TTL and not self.fresh:
            who = json.dumps(self.said, sort_keys=True)
            digest = hashlib.sha256((who + "\n" + key).encode("utf-8")).hexdigest()
            kept = os.path.join(self.http.root, "reads", digest)
            value = self.kept(kept, self.READ_TTL)
            if value is not None:
                self._read[key] = value
                return value
        value = self.answer(self.http.request(url, headers=self.headers(), data=data), what)
        self._read[key] = value
        if kept:
            self.keep(kept, value)
        return value

    def write(self, method, path, what, data=None):
        """Change something: one request, sent once. Raises Unanswered when it may have been done."""
        self.require(what)
        headers = {"User-Agent": self.http.user_agent, "Accept": "application/json", **self.headers()}
        body = None
        if data is not None:
            body = json.dumps(data).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=body, headers=headers, method=method)
        try:
            with _ONCE.open(request, timeout=120) as said:
                response = pm.Response(said.status, dict(said.headers), said.read(), said.geturl())
        except urllib.error.HTTPError as e:
            response = pm.Response(e.code, dict(e.headers or {}), e.read() if e.fp else b"", self.base + path)
        except Exception as e:  # a timeout, a reset: sent or not, nobody can say
            raise Unanswered("%s: %s: no answer (%s)" % (self.NAME, what, e)) from None
        finally:
            self.forget()
        if response.status >= 500:
            try:
                self.answer(response, what)
            except SiteError as e:
                raise Unanswered(str(e)) from None
        return self.answer(response, what)

    def require(self, what):
        """Raise NeedsCredentials unless there is a server to ask and somebody to ask as."""
        if self.unset(self.said):
            raise self.needs_credentials(what)

    def unset(self, credentials):
        """The names of the credentials there is no asking without, and which are not there."""
        return [name for name, value in credentials.items() if not value and name not in self.OPTIONAL]

    # -- what is kept on disk: reads for READ_TTL, and access tokens --

    @staticmethod
    def kept(path, ttl):
        """The JSON kept at 'path' less than 'ttl' seconds ago, or None."""
        try:
            if time.time() - os.path.getmtime(path) < ttl:
                with open(path, encoding="utf-8") as f:
                    return json.load(f)
        except (OSError, ValueError):
            pass
        return None

    @staticmethod
    def keep(path, value):
        """Keep 'value' at 'path', for this user alone. A disk that cannot costs a request, not the answer."""
        temporary = "%s.%s.tmp" % (path, os.urandom(4).hex())
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as f:
                json.dump(value, f)
            os.replace(temporary, path)
        except OSError:
            pass

    def forget(self):
        """Drop what was read: something has just been changed."""
        self._read = {}
        shutil.rmtree(os.path.join(self.http.root, "reads"), ignore_errors=True)

    # -- who names what --

    def is_own(self, vendor):
        """Whether 'vendor' is the system itself, so that the SKU is its internal part number."""
        return fold(vendor) in {fold(name) for name in (self.NAME, self.TITLE) + tuple(self.VENDOR_ALIASES)}

    def missing(self, line):
        """What to say of a line nothing was found for."""
        if self.is_own(line.vendor):
            return "%s has no part %s" % (self.TITLE, line.sku)
        return "%s knows no part %s of '%s'" % (self.TITLE, line.sku, line.vendor)

    # -- stock --

    def picks(self, lines):
        """The Pick of every line. Raises SiteError when one of them is not all there.

        Two lines can be one item - bought from two vendors, one shelf - so what
        one takes is gone for the next.
        """
        with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
            found = list(pool.map(self.find_items, lines))
        left, picks = {}, []
        for line, items in zip(lines, found):
            if not items:
                raise NotFound(self.missing(line))
            needed, most, fullest, pick = Decimal(line.needed), Decimal(0), items[0], None
            for item in items:
                if item.id not in left:
                    left[item.id] = [[lot, lot.quantity] for lot in self.lots(item)]
                free = sum((quantity for _, quantity in left[item.id]), Decimal(0))
                if free > most:
                    most, fullest = free, item
                if free < needed:
                    continue
                taken = []
                for entry in left[item.id]:
                    quantity = min(entry[1], needed)
                    if quantity > 0:
                        taken.append((entry[0], quantity))
                        entry[1] -= quantity
                        needed -= quantity
                pick = Pick(line, item, taken, free)
                break
            if pick is None and not most and items[0].why_not:
                raise NotEnough(
                    "%s will not say which %s to take: %s" % (self.TITLE, items[0].number, items[0].why_not)
                )
            if pick is None:
                raise NotEnough(
                    "%s has %s of %s free%s, not %d"
                    % (
                        self.TITLE,
                        plain(most),
                        fullest.number,
                        " in '%s'" % self.location if self.location else "",
                        line.needed,
                    ),
                    fullest,
                    most,
                )
            picks.append(pick)
        return picks

    def worth(self, picks):
        """(what the picks count as, its currency, a word on it): the price is None when it is not known."""
        if not self.use_cost:
            return Decimal(0), self.user_currency, "in stock already, so counted as free ('useCost' counts its cost)"
        # Said where there is no price of all of it as well: it is the one the others' costs are in.
        currency = self.one_currency(set().union(*(pick.currencies for pick in picks if pick.cost is not None)))
        unknown = sorted({pick.item.number for pick in picks if pick.cost is None})
        if unknown:
            known = any(pick.cost is not None for pick in picks)
            return None, currency if known else None, "%s has no cost for %s" % (self.TITLE, ", ".join(unknown))
        total = sum((pick.cost for pick in picks), Decimal(0))
        return total, currency, "in stock already, at the cost %s has for it" % self.TITLE

    def one_currency(self, currencies):
        if len(currencies) > 1:
            raise SiteError(
                "%s has prices of this in %s: quote what is in one currency at a time"
                % (self.TITLE, " and ".join(sorted(currencies)))
            )
        return next(iter(currencies), None) or self.user_currency

    # -- purchasing --

    def buys(self, lines):
        """The Buy of every line: from the vendor the system prefers, else the cheapest that has a price."""
        with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
            found = list(pool.map(self.offers, lines))
        buys = []
        for line, offers in zip(lines, found):
            if not offers:
                raise NotFound(
                    "%s has no vendor to buy %s of '%s' from" % (self.TITLE, line.sku, line.vendor)
                    if not self.is_own(line.vendor)
                    else "%s has no vendor to buy %s from" % (self.TITLE, line.sku)
                )
            candidates = [Buy(line, offer) for offer in offers]
            buys.append(
                min(
                    candidates,
                    key=lambda buy: (buy.total is None, not buy.offer.preferred, buy.total or 0, str(buy.offer.vendor)),
                )
            )
        return buys

    def bill(self, buys):
        """(what the buys come to before tax and shipping, its currency, a word on it): None when a price is missing."""
        vendors = sorted({str(buy.offer.vendor) for buy in buys})
        priced = [buy for buy in buys if buy.total is not None]
        # Said where there is no price of all of it as well: it is the one the others' prices are in.
        currency = self.one_currency({buy.offer.currency for buy in priced if buy.offer.currency})
        unpriced = sorted({buy.offer.sku for buy in buys if buy.total is None})
        if unpriced:
            return (
                None,
                currency if priced else None,
                "%s has no price for %s of %s" % (self.TITLE, ", ".join(unpriced), ", ".join(vendors)),
            )
        total = sum((buy.total for buy in buys), Decimal(0))
        return total, currency, "from %s, before tax and shipping" % " and ".join(vendors)

    # -- what PartCAD asks --

    def avail(self, request):
        """Whether this supplier has a part, and how many of it are on the shelf; or a vendor that sells it."""
        if not request.get("vendor") or not request.get("sku"):
            return {"available": False, "reason": "no vendor and SKU to look it up by"}
        line = line_of(request)
        self.require("whether %s is there" % line)
        # Anything else that goes wrong is raised, not taken for "not there":
        # what is on the shelf would be bought again.
        try:
            if self.role == PURCHASING:
                buy = self.buys([line])[0]
                return {"available": True, "supplier": buy.offer.vendor, "part": buy.offer.item.number}
            pick = self.picks([line])[0]
        except NotFound as e:
            return {"available": False, "pieces": 0, "reason": str(e)}
        except NotEnough as e:
            # What there is of it can still be had, and the rest bought.
            answer = {"available": False, "pieces": line.pieces_in(e.free), "reason": str(e)}
            if answer["pieces"] and e.item:
                answer["part"] = e.item.number
            return answer
        return {
            "available": True,
            "part": pick.item.number,
            "count": number(pick.quantity),
            "pieces": line.pieces_in(pick.free),
        }

    def open(self, request):
        """The page of the system the user opens: an item's own, or the system itself where none is named.

        An item it does not have is not a failure: the person who asked is
        better off in the system, told so, than with nothing opened.
        """
        if not request.get("vendor") or not request.get("sku"):
            if not self.home() and "url" in self.CREDENTIALS:
                raise self.needs_credentials("where it is")
            return {"url": self.home()}
        line = line_of(request)
        self.require("the page of %s" % line)
        try:
            items = self.find_items(line)
        except NotFound:
            items = []
        page = next((item for item in items if item.url), None)
        if page is not None:
            return {"url": page.url, "message": "%s is %s in %s" % (line, page.number, self.TITLE)}
        if items:
            return {"url": self.home(), "message": "%s is %s in %s" % (line, items[0].number, self.TITLE)}
        return {"url": self.home(), "message": self.missing(line)}

    def home(self):
        """The page of the system there is no item to open: where it is, unless its script says another."""
        return self.base

    def quote(self, request):
        cart = request.get("cart") or {}
        lines = lines_of(cart)
        if not lines:
            raise SiteError("%s: nothing to quote" % self.NAME)
        self.require("a quote")
        if self.role == PURCHASING:
            buys = self.buys(lines)
            price, currency, message = self.bill(buys)
            each = {(buy.line.vendor, buy.line.sku): buy.total for buy in buys}
            said = [self.describe_buy(buy) for buy in buys]
        else:
            picks = self.picks(lines)
            price, currency, message = self.worth(picks)
            each = {(pick.line.vendor, pick.line.sku): pick.cost if self.use_cost else Decimal(0) for pick in picks}
            said = [self.describe_pick(pick) for pick in picks]
        answer = {
            "qos": cart.get("qos"),
            # None is "no price", which PartCAD ranks last; 0 would be "free", and win.
            "price": None if price is None else float(price),
            "prices": prices_of(cart, each),
            "message": message,
            "expire": (datetime.now(timezone.utc) + QUOTE_TTL).timestamp(),
            "cartId": cart_id(self.NAME, self.role, lines),
            "lines": said,
        }
        if currency:
            answer["currency"] = currency
        return answer

    @staticmethod
    def describe_pick(pick):
        line = {
            "vendor": pick.line.vendor,
            "sku": pick.line.sku,
            "count": pick.line.count,
            "part": pick.item.number,
            "quantity": number(pick.quantity),
            "from": [{"place": lot.place, "quantity": number(quantity)} for lot, quantity in pick.taken],
        }
        if pick.item.url:
            line["url"] = pick.item.url
        if pick.cost is not None:
            line["cost"] = float(pick.cost)
        return line

    @staticmethod
    def describe_buy(buy):
        line = {
            "vendor": buy.line.vendor,
            "sku": buy.line.sku,
            "count": buy.line.count,
            "part": buy.offer.item.number,
            "supplier": buy.offer.vendor,
            "supplierSku": buy.offer.sku,
            "quantity": buy.quantity,
            "pack": number(buy.offer.pack),
        }
        if buy.unit is not None:
            line.update(unitPrice=float(buy.unit), price=float(buy.total))
        return line

    @contextlib.contextmanager
    def alone(self):
        """No other order of this user's on this machine meanwhile: each looks for the marker the last one left."""
        path = os.path.join(self.http.root, "order.lock")
        try:
            os.makedirs(self.http.root, mode=0o700, exist_ok=True)
            descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError as e:
            # Two orders in one moment are rare, and no reason to refuse every one of them.
            warn("%s: other orders made right now are not waited for: %s cannot be written (%s)" % (self.NAME, path, e))
            yield
            return
        try:
            until = time.monotonic() + ORDER_WAIT
            while True:
                try:
                    _lock(descriptor)
                    break
                except OSError:
                    if time.monotonic() > until:
                        raise SiteError(
                            "%s: another order is still being made: nothing was ordered, try again" % self.NAME
                        ) from None
                    time.sleep(0.1)
            yield
        finally:
            os.close(descriptor)

    def order(self, request):
        """Order a quote: say what it comes to now ('dryRun'), or do it for no more than was agreed ('maxTotal')."""
        with contextlib.nullcontext() if request.get("dryRun") else self.alone():
            return self._order(request)

    def _order(self, request):
        self.fresh = True
        text = request.get("cartId")
        lines, self.quoted = read_cart_id(self.NAME, self.role, text)
        self.require("an order")
        marker = marker_of(text)
        already = self.ordered(marker)
        if already:
            raise SiteError(
                "%s: this quote was ordered already, as %s: quote again to order it once more"
                % (self.NAME, ", ".join(already))
            )
        if self.role == PURCHASING:
            planned = self.buys(lines)
            total, currency, message = self.bill(planned)
        else:
            planned = self.picks(lines)
            total, currency, message = self.worth(planned)
        if total is None:
            hint = "" if self.role == PURCHASING else ", or turn 'useCost' off"
            raise SiteError("%s: %s: enter it there%s, and order again" % (self.NAME, message, hint))
        # A sum is agreed to in cents. Up, so that what is ordered is never more than was agreed to.
        total = total.quantize(Decimal("0.01"), rounding=ROUND_CEILING)

        if request.get("dryRun"):
            return {
                "dryRun": True,
                "total": float(total),
                "currency": currency,
                "message": "%s; %s" % (self.intent(planned), message),
            }
        if request.get("maxTotal") is None:
            raise SiteError("%s: nothing is ordered without a total somebody agreed to ('maxTotal')" % self.NAME)
        if str(request.get("currency") or "").strip().upper() != currency:
            raise SiteError(
                "%s: the total was agreed in %s and this is in %s: nothing was ordered"
                % (self.NAME, request.get("currency"), currency)
            )
        agreed = decimal(request["maxTotal"])
        if agreed is None or total > agreed:
            raise SiteError(
                "%s: it comes to %s %s now, more than the %s agreed to: nothing was ordered"
                % (self.NAME, total, currency, agreed)
            )
        try:
            if self.role == PURCHASING:
                placed, message = self.purchase(planned, marker, agreed, currency)
                if all(one.total is not None for one in placed):
                    # What the system has it at: less than was agreed to, when a price has just dropped.
                    total = sum((one.total for one in placed), Decimal(0))
            else:
                placed = self.take(planned, marker)
                notes = ["%s is %s" % (one.reference, one.note) for one in placed if one.note]
                message = "; ".join(["%s: %s" % (self.TAKE[1], self.taking(planned))] + notes)
        except Unanswered as e:
            raise SiteError(
                "%s. It may have been done all the same: look for %s in %s before ordering again"
                % (e, marker, self.TITLE)
            ) from None
        answer = {
            "orderId": ", ".join(one.reference for one in placed),
            "total": float(total),
            "currency": currency,
            "message": message,
        }
        url = next((one.url for one in placed if one.url), None)
        if url:
            answer["url"] = url
        return answer

    def intent(self, planned):
        """What ordering does, for whoever is asked to agree to it."""
        if self.role != PURCHASING:
            return "%s: %s" % (self.TAKE[0], self.taking(planned))
        vendors = sorted({str(buy.offer.vendor) for buy in planned})
        state = "to be placed" if self.places else "to be left a draft, for you to review and send"
        return "a purchase order in %s, %s, to %s: %s" % (
            self.TITLE,
            state,
            " and another to ".join(vendors),
            ", ".join("%d of %s" % (buy.quantity, buy.offer.sku) for buy in planned),
        )

    @staticmethod
    def taking(picks):
        """What is taken from where, in words: each place once, however many lots of it there are."""
        taken = {}
        for pick in picks:
            for lot, quantity in pick.taken:
                key = (pick.item.number, lot.place or "stock")
                taken[key] = taken.get(key, Decimal(0)) + quantity
        return ", ".join("%s of %s from %s" % (plain(n), item, place) for (item, place), n in taken.items())

    @staticmethod
    def names(text, reference):
        """Whether 'text' says 'reference', and not one it is the beginning of: 'PO-1' is not in 'PO-10 is closed'."""
        return re.search(r"(?<![\w/-])%s(?![\w/-])" % re.escape(reference), text) is not None

    @property
    def places(self):
        """Whether an order is placed rather than left as a draft."""
        return truth(self.parameter("placeOrders"))

    def purchase(self, buys, marker, agreed, currency):
        """One purchase order per vendor: all of them drafted, held to what was agreed, and only then placed."""
        vendors = {}
        for buy in buys:
            vendors.setdefault(buy.offer.vendor_id, []).append(buy)
        placed, sent, notes = [], [], []
        try:
            for vendor_id, bought in vendors.items():
                placed.append(self.draft(vendor_id, bought, marker))
            made = " and ".join(one.reference for one in placed)
            for one in placed:
                if one.currency and one.currency != currency:
                    raise SiteError(
                        "%s: %s came out in %s, not %s: it was left a draft"
                        % (self.NAME, one.reference, one.currency, currency)
                    )
            total = sum((one.total for one in placed if one.total is not None), Decimal(0))
            if total > agreed:
                raise SiteError(
                    "%s: %s came to %s %s in %s, more than the %s agreed to: left as a draft"
                    % (self.NAME, made, plain(total), currency, self.TITLE, plain(agreed))
                )
            if self.places:
                unknown = [one.reference for one in placed if one.total is None or not one.currency]
                if unknown:
                    raise SiteError(
                        "%s: %s does not say what %s came to, so nothing was placed: %s left as a draft"
                        % (self.NAME, self.TITLE, " and ".join(unknown), made)
                    )
                for one in placed:
                    self.place(one)
                    sent.append(one)
                    if one.note:
                        notes.append("%s is %s" % (one.reference, one.note))
        except SiteError as e:
            rest = [one for one in placed if not self.names(str(e), one.reference)]
            said = [
                "%s was %s before that" % (" and ".join(one.reference for one in these), what)
                for what, these in (
                    ("placed", [one for one in rest if one in sent]),
                    ("made, as a draft,", [one for one in rest if one not in sent]),
                )
                if these
            ]
            if said:
                raise type(e)(". ".join([str(e)] + said)) from None
            raise
        state = "placed" if self.places else "to review and send: left as a draft"
        return placed, "; ".join(["%s in %s, %s" % (made, self.TITLE, state)] + notes)

    # -- logging in --

    def needs_credentials(self, what, why=""):
        unset = self.unset(self.said)
        problem = "%s did not take the credentials it was given" % self.TITLE
        if unset:
            said = ["'%s'" % name for name in unset]
            problem = "%s %s not set" % (
                " and ".join(filter(None, (", ".join(said[:-1]), said[-1]))),
                "is" if len(said) == 1 else "are",
            )
        return NeedsCredentials(
            "%s: %s: %s%s: 'pc login %s', or set %s"
            % (
                self.NAME,
                what,
                problem,
                " (%s)" % why if why else "",
                self.plugin,
                " and ".join(env for name, env in self.CREDENTIALS.items() if name not in self.OPTIONAL),
            )
        )

    def credentials(self):
        return {} if self.anew else super().credentials()

    # Whether to log in even though what there is still does.
    anew = False
    # 'partcad_login', while it is a login.
    callback = None

    @property
    def handed(self):
        """What was handed over with 'pc login --set', by name."""
        return getattr(self.callback, "values", None) or {}

    def login(self, partcad_login):
        self.callback = partcad_login
        # Another server, a new token: what was good before is not what is wanted.
        said = dict(self.said, url=self.base)
        given = {name: self.address(value) if name == "url" else value for name, value in self.handed.items()}
        self.anew = any(value != said.get(name) for name, value in given.items())
        answer = super().login(partcad_login)
        # An empty one would be saved as what the user set it to.
        answer["parameters"] = {name: value for name, value in answer["parameters"].items() if value}
        return answer

    def asks(self):
        """The captures of the login, by parameter: ('Your API token', is it a secret). 'url' is asked first, alone."""
        raise NotImplementedError

    def token_page(self, base):
        """Where the system at 'base' hands out what the login asks for."""
        return base

    def login_spec(self):
        """Where the system is, asked before anything else, and then the browser on the page of it that has the rest.

        Two questions, because the second depends on the first: it is asked with
        the user's own system open where it makes a key.
        """
        if "url" in self.CREDENTIALS and self.callback:
            if self.handed.get("url") or not self.base:
                spec = {"url": self.LOGIN_PAGE, "title": self.TITLE, "capture": self.captures("url")}
                if hasattr(self.callback, "non_interactive"):
                    spec["instructions"] = self.login_instructions()
                self.base = self.address(self.callback.open_browser(**spec)["url"])
        names = [name for name in self.asks() if name != "url"]
        return {"url": self.token_page(self.base), "title": self.TITLE, "capture": self.captures(*names)}

    def captures(self, *names):
        asks = self.asks()
        return [{"name": name, "ask": {"label": asks[name][0], "secret": asks[name][1]}} for name in names]

    def credentials_from(self, captured):
        """What was captured, and what was known already: the address, and what there was no need to ask for."""
        fresh = {name: str(captured.get(name) or "").strip() for name in self.CREDENTIALS}
        for name in self.OPTIONAL:
            fresh[name] = fresh[name] or self.said.get(name) or ""
        if "url" in fresh:
            fresh["url"] = self.base
        return fresh

    def whoami(self, credentials):
        """Whom the credentials are, or None when the system does not take them."""
        if self.unset(credentials):
            return None
        self.said = dict(credentials)
        self.base = self.address(credentials.get("url")) or self.base
        self._read, self.fresh = {}, True
        try:
            return self.account()
        except NeedsCredentials:
            return None

    def account(self):
        """Who is asking, as the system names them. Raises NeedsCredentials when it does not take them."""
        raise NotImplementedError


# --- what a script's apis are ------------------------------------------------------------------


def answer(inventory_class, api, request, partcad_login=None):
    """The 'output' of one api of a store provider. What went wrong is raised, with its reason."""
    try:
        inventory = inventory_class(request)
    except SiteError as e:  # an address that is none
        raise RuntimeError(str(e)) from None
    if api == "login":
        return {"result": pm.login(inventory, partcad_login)}
    if api == "caps":
        return {}
    if api == "open":
        # Whatever the role, and before it is held to be one: looking is neither taking nor buying.
        try:
            return inventory.open(request)
        except NeedsCredentials as e:
            return {"login": str(e)}
        except SiteError as e:
            raise RuntimeError(str(e)) from None
    if api not in ("avail", "quote", "order"):
        raise RuntimeError("%s: unknown api '%s'" % (inventory.NAME, api))
    if inventory.role not in (STOCK, PURCHASING):
        raise RuntimeError("%s: 'role' is '%s', neither stock nor purchasing" % (inventory.NAME, inventory.role))
    try:
        return getattr(inventory, api)(request)
    except SiteError as e:
        raise RuntimeError(str(e)) from None
