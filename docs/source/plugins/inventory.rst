.. _plugin-inventory:

#################
Inventory systems
#################

What you have on the shelf, and the vendors you buy from already, are in an inventory system: InvenTree, ERPNext,
Odoo, Zoho Inventory. A plugin makes one of those two **suppliers** of your designs, so that ``pc supply`` takes
what is in stock from there first, and buys the rest where you always do.

.. list-table::
   :header-rows: 1
   :widths: 22 40 38

   * - System
     - Package
     - What an order from stock does
   * - `InvenTree <https://inventree.org>`_
     - `svc-inventory-inventree <https://github.com/partcad/svc-inventory-inventree>`_
     - removes the stock
   * - `ERPNext <https://erpnext.com>`_
     - `svc-inventory-erpnext <https://github.com/partcad/svc-inventory-erpnext>`_
     - submits a Stock Entry, a Material Issue
   * - `Odoo <https://www.odoo.com/app/inventory>`_
     - `svc-inventory-odoo <https://github.com/partcad/svc-inventory-odoo>`_
     - reserves the stock, with a delivery to pick
   * - `Zoho Inventory <https://www.zoho.com/inventory/>`_
     - `svc-inventory-zoho <https://github.com/partcad/svc-inventory-zoho>`_
     - makes an inventory adjustment

They are packages like any other. Import the one you need, list both of its providers, and log in:

.. code-block:: yaml

  dependencies:
    inventree:
      type: git
      url: https://github.com/partcad/svc-inventory-inventree

  suppliers:
    "inventree:stock":
    "inventree:purchasing":

.. code-block:: shell

  pc login inventree:stock
  pc supply quote :my-robot#1

``stock``
  What is on the shelf, and free: what is reserved for something else is not there. Where that is not enough for a
  line, it supplies what there is and the next supplier the rest: with four of ten screws free, six are bought (see
  :ref:`supply-split`). It is free of charge, a price of 0.00, so it comes before anything bought.
  With ``useCost`` it is at the cost the system has for it instead, and what the system has no cost for has no
  price then: unknown is not free, and ranks after every supplier that says one.

``purchasing``
  The vendors the system knows, at the prices it has for them: price breaks, packs and least quantities included,
  where the system has them. An order is one purchase order per vendor, left as a draft to review and send, or
  placed with ``placeOrders``.

One login serves both. The system finds a part by the ``vendor`` and ``sku`` the part declares: a vendor's own part
number, a manufacturer's, or, with the system's name as the vendor (``vendor: inventree``), your internal one. The
README of each package says what it looks at, and what else is particular to the system.

``pc supply order`` orders a quote once. What it makes carries a marker, ``PartCAD-3fa9c01b77de``, and a second order of
the same quote is refused with the name of the first.

Another system
==============

A plugin for another system is a ``store`` provider (see :ref:`providers`) whose script says how that system is
asked. What PartCAD is answered is worked out by PartCAD's own toolkit, which every plugin is handed as
``partcad_inventory``, beside ``partcad_user`` and ``partcad_login``:

.. code-block:: python

  class Shelves(partcad_inventory.Inventory):
      NAME, TITLE, URL = "shelves", "The Shelves", "https://shelves.example.com"
      CREDENTIALS = {"url": "SHELVES_URL", "api_key": "SHELVES_API_KEY"}

      def headers(self): ...                       # what signs a request
      def find_items(self, line): ...              # the Items a vendor and SKU name
      def lots(self, item): ...                    # the Lots of one that are free, and what they cost
      def offers(self, line): ...                  # the Offers of the vendors that sell it
      def take(self, picks, marker): ...           # take out of stock: [Placed]
      def draft(self, vendor_id, buys, marker): ...  # a draft purchase order: a Placed, with its total
      def place(self, placed): ...                 # send it to the vendor
      def ordered(self, marker): ...               # what an order with this marker made already

      def home(self): ...                          # the page of the system: its 'url', unless this says another

      def asks(self): ...                          # what a login asks for: {name: (label, secret)}
      def account(self): ...                       # who the credentials are, for 'Logged in as ...'

  if __name__ in ("login", "caps", "avail", "quote", "order", "open"):
      output = partcad_inventory.serve(Shelves)

The toolkit does the rest, the same for every system: it matches companies by name (``mcmaster`` is McMaster-Carr)
and part numbers exactly; shares one shelf among the lines of a cart; says how many there are when they are too few;
works out packs, price breaks and least quantities; refuses a quote in two currencies; holds an order to the total
and the currency agreed to, asking the system what it made the order come to before it is placed; sends what changes
something once, never retrying it; and says, when an order was sent and not answered, what to look for before
ordering again.

``"open"`` in that last list is what ``pc supply open`` and the editor's **Find in...** ask (see
:ref:`provider-open`). An ``Item`` that ``find_items`` gives a ``url`` is opened on that page, and any other on
``home``, with a line saying what the system calls the item, or that it has none. A PartCAD
from before ``pc supply open`` never asks ``"open"``, so having it in the list does it no harm.

``self.read(path, what)`` and ``self.write(method, path, what, data)`` are requests to the system, with its errors told as
the user should read them.

The package declares two providers with one script, told apart by a parameter called ``role``:

.. code-block:: yaml

  providers:
    stock:
      type: store
      path: shelves.py
      parameters:
        role: { type: string, enum: [stock], default: stock }
        url: { type: string, default: "", shared: true }
        api_key: { type: string, default: "", shared: true }
        useCost: { type: bool, default: false }
        location: { type: string, default: "" }
    purchasing:
      type: store
      path: shelves.py
      parameters:
        role: { type: string, enum: [purchasing], default: purchasing }
        url: { type: string, default: "", shared: true }
        api_key: { type: string, default: "", shared: true }
        placeOrders: { type: bool, default: false }

``shared: true`` is what makes one login serve both (see :ref:`shared-parameters`). A package that uses the toolkit says
``partcad: ">=0.10.149"``, the first release that has it. The four above are written this way, and are the examples to
start from, after `examples/feature_inventory
<https://github.com/partcad/partcad/tree/main/examples/feature_inventory>`_, whose inventory system is a CSV file; the
module's docstrings, in `plugin_inventory.py
<https://github.com/partcad/partcad/blob/devel/src/partcad/wrappers/plugin_inventory.py>`_, are its reference.
