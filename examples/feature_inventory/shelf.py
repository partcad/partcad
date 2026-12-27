"""An inventory system that is a CSV file: what is on the shelf, and how many of it are spoken for.

'partcad_inventory' is the toolkit PartCAD hands every provider script. The script
says how its system is asked; what PartCAD is answered, and how many of a line
the shelf can cover when it cannot cover all of it, is worked out by the toolkit.
"""

import csv

inventory = partcad_inventory  # noqa: F821


class Shelf(inventory.Inventory):
    NAME = "shelf"
    TITLE = "The shelf"
    # A file asks for no login, and this one is nobody's to order from.
    TAKE = ("to take off the shelf", "to be taken off the shelf by you, as this example changes no file")

    @property
    def rows(self):
        with open(self.parameter("file"), newline="") as f:
            return list(csv.DictReader(f))

    def find_items(self, line):
        """What is on the shelf under the vendor and SKU of a line of the cart."""
        return [
            inventory.Item(row["part"], row["part"], row=row)
            for row in self.rows
            if inventory.same_maker(line.vendor, row["vendor"])
            and inventory.same_number(line.sku, row["sku"])
        ]

    def lots(self, item):
        """How many of it are free: single parts, whatever bag they came in."""
        row = item.extra["row"]
        return [inventory.Lot(row["place"], int(row["on hand"]) - int(row["reserved"]), place=row["place"])]

    def ordered(self, marker):
        """What an order with this marker took already: nothing is written down here."""
        return []

    def take(self, picks, marker):
        return [inventory.Placed(marker)]


if __name__ in ("login", "caps", "avail", "quote", "order"):
    output = inventory.serve(Shelf)
