.. _dt-manufacturing-bvb:

############
Build vs Buy
############

**Build vs Buy** is the first of the Manufacturing tabs, and the one the other
four follow from: for every part, piece of stock and sub-assembly the object is
made of, a switch saying whether *you* are going to make it or buy it.

It is the one decision in the whole Digital Thread that is **not** in the
package. The package says what can be bought and how what can be made is made;
which of the two a particular person chooses is a fact about who has which
machines, so it is kept on the machine of whoever made it. A checkout does not
carry it, and two people can build the same product differently without the
product differing.

In the UI
=========

Every line is one thing the object is made of, with a picture of it, how many
are needed, its size, its weight and its material, and a **Build** / **Buy**
switch.

- A line that can only be bought, or only be built, has its switch fixed and
  says why -- a part with a ``vendor:`` and no ``manufacturing:`` cannot be
  made here, and one with a ``manufacturing:`` and no supplier cannot be
  bought.
- A part with a ``manufacturing:`` can be bought too, **made to order**, when a
  manufacturer takes its CAD model, or the program that prints it, and works its
  material (see :ref:`made-to-order`): it is then bought from that manufacturer until you
  switch it to **Build**.
- A line that can be neither is marked **Incomplete**. That is the useful
  failure of this tab: it is where a part nobody can obtain shows itself,
  before anybody orders anything.
- Building a line brings in what *it* is made of -- its stock, its own parts --
  and buying it hides them, because what is bought is bought whole.

.. image:: /images/dt-manufacturing.png
  :width: 100%
  :align: center
  :alt: The Manufacturing group's Build vs Buy tab: a line per item, each with a picture and a Build/Buy switch

The choices are written under ``~/.partcad/shops/<shop>/bvb/`` -- ``default``, or
the shop you use if you have several (see :ref:`tools-shop`) -- one file per
object, and every other tab and command that asks what is built reads the same
files:

- ``pc instructions`` and the **Assembly** tab write the steps for what you are
  building rather than for everything the package could build, and the bill of
  materials at the front of the book lists the stock of the parts you chose to
  build (and nothing for the parts of a sub-assembly you buy whole) -- whether
  or not the book says how to make them, which ``-b``/``--build-parts`` adds;
- ``pc bom`` and the **Bill of Materials** tab list a line you build as what it
  is made of -- a part as its stock, a sub-assembly as its own parts -- and a
  line you buy as itself;
- ``pc supply find``, ``pc supply quote`` and the **Buy** tab look for and quote
  what you buy, and never what you build: a part you make is quoted as the
  stock it is cut from;
- ``pc qual test`` tests a line you build as made here, from its stock, and a
  line you buy as bought -- by its SKU, or made to order by the manufacturers
  that would make it, who are asked whether they would.

Where nothing has been chosen, a line that can be either is **bought**. A line
that can only be one of the two is that one, whatever a file says: a choice
saved for a line that has since lost its vendor, or whose steps no longer say
how it goes together, is not followed.

A printed part you build is printed on **your** printer, the default ``3d-printer``
of your shop, and one you have made to order on the service's: which of the two it
is decides what ``pc design cam`` writes and what ``pc cae`` and ``pc qual`` analyse
(see :ref:`tools-which`). The service is the first that would make the part, which
need not be the one you order from in the end, and it has to say what it prints on:
otherwise, and for a part bought by its vendor and SKU, the part is analysed as it
is declared, on no printer.

The choices are those of the object whose table they were made in: choosing
to build a part inside ``robot``'s table changes ``pc bom robot`` and not
``pc bom arm``, though ``arm`` uses the same part. And they are read by the
client -- ``pc``, the editor -- and sent with each request, never read by the
daemon, which may be on somebody else's machine.

On the command line
===================

``pc manuf bvb`` lists the same lines and makes the same choices, in the same file:

.. code-block:: shell

  pc manuf bvb :robot                  # every line, how many, built or bought, and why where it is fixed
  pc manuf bvb --build bracket :robot  # build this one; '--buy' buys it, and both may be repeated
  pc manuf bvb --reset bracket :robot  # forget the choice; '--reset-all' forgets every one

A choice that would not be followed is refused, with what stands in its way: to
build a line that can only be bought, say, or one used only in what is bought whole.
Two things are listed that the tab leaves out: what is in a sub-assembly that is
**Incomplete**, and what is in the object itself while it is bought. ``pc bom``
lists both, so there is something to choose. The tab keeps what was chosen for
them. It reads the choices as it is shown, and a switch moved in it saves the ones
it holds: after ``pc manuf bvb``, show the tab again before choosing in it.

Nothing is chosen for you: these are the one input to this phase that is nobody
else's to guess. What reads the choices is:

.. code-block:: shell

  pc ide view --manufacturing-bvb :robot    # the tab itself
  pc instructions robot                     # the steps for what you chose to build
  pc bom robot                              # what has to be procured, given those choices
  pc supply quote :robot                    # what that costs: only what you chose to buy
  pc qual test -f manufacturability robot   # whether it can be had, as you chose to have it

Agent skills
============

No skill chooses for you. ``/pc:manuf-bvb`` works out what of the object can be
bought and what can be made, recommends one or the other for each line, and
records the choices -- in the same file this tab writes -- only once you have
said yes to them. ``/pc:qual-test`` reads the bill of materials and the assembly
instructions that follow from whatever was chosen, as part of giving a
requirement its verdict.
