.. _tutorial-react-website:

####################################
A design on a React website of yours
####################################

This tutorial takes a design you have in PartCAD to a page of your own website: a wall hook that a visitor turns in 3D,
chooses the size of, sees the price of, and buys. You will model the hook with parameters, decide which of their values
are on offer and what each combination costs, make a React page of it, have Stripe take the money, show the design
itself below, and publish the website with GitHub Pages.

.. image:: ../images/tutorial-react-website.png
  :alt: The finished page: the hook in 3D, its size, width and holes to choose, its price, and a button to buy it
  :align: center

A website cannot run PartCAD: there is no CAD kernel in a browser. So everything that can be chosen is **built ahead of
time**, once for each combination, and the page shows the one that was chosen. That makes the website a directory of
files any web server can serve, and it means that what is on offer is what you list: a visitor cannot type a width you
have not built.

The design is made as in any other tutorial here, in the PartCAD IDE or on the command line. The website is made on the
command line.

.. contents:: Steps
  :local:
  :depth: 1

================
Before you start
================

You need:

* PartCAD installed **as a Python package**, ``pip install partcad``, with the ``python`` of that environment on the
  ``PATH``: the scripts that build the website's files import it, and the standalone tools and the IDE do not provide
  that. See :doc:`/installation`.
* `Node.js <https://nodejs.org/>`_ 22 or newer, which has ``npm``.
* To sell it, an account at `Stripe <https://stripe.com>`_, or at another service. A new one can try everything here
  without any money being moved.
* For the last step, a repository on GitHub.

=================
1. Model the hook
=================

.. code-block:: shell

  mkdir wall-hook
  cd wall-hook
  pc init

``pc init`` wrote a ``partcad.yaml`` with an empty ``parts:`` section. Declare the hook there, with what may differ from
one hook to another as :ref:`parameters <howto-parameters>`:

.. code-block:: yaml

  parts:
    hook:
      type: build123d
      desc: A printed wall hook, for bags, coats and cables.
      parameters:
        size:
          type: string
          enum: [S, M, L]
          default: M
          desc: How far it reaches from the wall
        width:
          type: float
          min: 32
          max: 80
          default: 40
          desc: In millimetres, along the wall
        holes:
          type: int
          enum: [2, 3]
          default: 2
          desc: For the screws
      properties:
        color: "#2f6f5e"

The descriptions are worth writing: a visitor reads them beside each control. Then the part itself, in ``hook.py``:

.. code-block:: python

  from build123d import *

  # PartCAD replaces these with the values of the part's parameters.
  width = 40.0
  size = "M"
  holes = 2

  reach = {"S": 25, "M": 40, "L": 60}[size]

  with BuildPart() as hook:
      # The plate on the wall, standing on its edge
      with BuildSketch(Plane.XZ):
          RectangleRounded(width, 60, 6)
      extrude(amount=5)
      # The arm, and what keeps a strap from sliding off it
      with BuildSketch(Plane.XZ.offset(5)):
          with Locations((0, -14)):
              RectangleRounded(16, 12, 3)
      extrude(amount=reach)
      with BuildSketch(Plane.XZ.offset(reach - 1)):
          with Locations((0, -8)):
              RectangleRounded(16, 24, 3)
      extrude(amount=6)
      # The holes for the screws, above the arm
      with BuildSketch(Plane.XZ):
          with Locations((0, 20)):
              with GridLocations((width - 16) / (holes - 1), 0, holes, 1):
                  Circle(2.25)
      extrude(amount=5, mode=Mode.SUBTRACT)

  show_object(hook)

Look at it, as it is and as another one:

.. code-block:: shell

  pc ide view hook
  pc ide view hook -p size=L -p width=80

An agent does all of this step with ``/pc:des-part-gen`` and ``/pc:des-params-add``.

=====================
2. Create the website
=====================

Inside of the package, so that the two are one repository:

.. code-block:: shell

  npm create vite@latest website -- --template react --no-interactive
  cd website
  npm install
  npm install @partcad/core @partcad/react-configurator @partcad/react-prerendered

The packages have PartCAD's own version numbers, and what one version of them reads is made by that version of PartCAD.
``pc version`` and ``npm ls @partcad/core`` should say the same.

==========================
3. Decide what is on offer
==========================

``@partcad/core`` comes with ``configurator.py``, which builds one product in every combination of the values you give
it. Add it to the ``scripts`` of ``website/package.json``:

.. code-block:: json

  "product": "python node_modules/@partcad/core/configurator.py --workspace .. --product :hook --title \"Wall hook\" --parameter size=S,M,L --parameter width=40:80:10 --price \"8 + 0.1 * width + pick(size, ['S', 'M', 'L'], [0, 1.5, 3])\" --index src/product.json --output public/product --prune",

and run it:

.. code-block:: shell

  npm run product

It ends with ``30 combination(s) of 3 parameter(s)``, and there are now ``src/product.json``, which is what can be
chosen, and ``public/product/``, which has the models. What it was told:

``--title``
  What to call it, on the page and on a customer's receipt. Without it, that is made of the part's name: *Hook*.

``--parameter size=S,M,L``
  Offer these values. ``size`` and ``holes`` have an ``enum``, which is offered without being named; naming one says
  which of its values, and puts it first on the page.

``--parameter width=40:80:10``
  Offer the numbers from 40 to 80 by 10. A number has no values to offer until you say which. One that you do not name
  stays at its default, and the script says so.

``--price``
  What a combination costs: an expression over the part's parameters, in US dollars unless ``--currency EUR`` says
  otherwise. ``pick`` looks a value up in a list. Only the result is written, so your formula is not on the website.

Each combination is built, and they multiply: three sizes, five widths and two numbers of holes are 30. Beyond 200 the
script stops and asks for ``--limit``. Leave out the ones that make no sense with ``--exclude size=S,width=80``: the
page says that they are not available. Running it again builds only what changed.

.. note::

  When what the product is made of has suppliers (see :ref:`howto-buy`), an expression may use ``cost``: what they
  quote for it, as ``pc supply quote`` asks them. ``--price "cost * 1.4"`` sells it for 40% more, and neither figure is
  written. The price is that of the day you ran it, so run it again when their prices move.

================
4. Make the page
================

Replace ``website/src/App.jsx``:

.. code-block:: jsx

  import { Configurator } from '@partcad/react-configurator'
  import '@partcad/react-configurator/styles.css'

  import product from './product.json'

  export default function App() {
    return (
      <Configurator product={product} assetsUrl={import.meta.env.BASE_URL} />
    )
  }

and ``website/src/index.css``, which has the styles of Vite's own example:

.. code-block:: css

  body {
    margin: 0;
  }

Look at it:

.. code-block:: shell

  npm run dev

Choose another size: the hook changes, the camera stays where you put it, and the price follows. **Buy** is grey, since
nothing is behind it yet; that is the next step.

A visitor sees the hook and nothing around it, and turns it by dragging. How the view begins is yours to choose, with
``view``:

.. code-block:: jsx

  <Configurator
    product={product}
    assetsUrl={import.meta.env.BASE_URL}
    view={{ from: [1, -2, 0.6], animate: true }}
  />

``from`` is the side the camera is on: a direction, or one of ``'Isometric'``, ``'X'``, ``'-X'``, ``'Y'``, ``'-Y'``,
``'Z'`` and ``'-Z'``. ``animate`` turns the camera around the hook, and ``opacity`` lets one see through it. For
visitors who are engineers rather than customers, ``axes`` shows which way X, Y and Z are, and ``controls`` puts buttons
for all of this beside the hook:

.. image:: ../images/tutorial-react-website-view.png
  :alt: The same page with the axes in a corner of the 3D view, and the buttons of the camera beside it
  :align: center

The look is yours to change, by variables or by classes of your own:

.. code-block:: css

  .pc-root {
    --partcad-accent: #2f6f5e;
    --partcad-control-radius: 8px;
    --partcad-font: 15px/1.5 Georgia, serif;
  }

and so is the layout. With children, ``<Configurator>`` shows those and nothing else:

.. code-block:: jsx

  <Configurator product={product}>
    <div style={{ height: 480 }}>
      <Stage />
    </div>
    <Options />
    <Price />
    <BuyButton />
  </Configurator>

The `README of the package <https://github.com/partcad/partcad/tree/main/web/react-configurator#readme>`_ has the rest,
Next.js included.

==========
5. Sell it
==========

``onBuy`` is what the button does: a function that is given the order, and answers with the address to send the customer
to. The order says what was chosen, and has a ``sku`` of its own for each combination:
``hook;holes=2,size=M,width=40``.

It has a price too, and **that one is only for showing**. A visitor can change whatever their browser sends, so what is
charged has to come from somewhere else. A website of files has no server to ask, and needs none: `Stripe
<https://docs.stripe.com/payment-links>`_ has *Payment Links*, an address for each thing that is sold, with the price
kept at Stripe. ``@partcad/core`` has a command that makes one for each combination. Add it to the ``scripts``:

.. code-block:: json

  "links": "partcad-stripe --product src/product.json --output src/links.json --ship-to US,CA",

``--ship-to`` lists the countries you deliver to, and has Stripe ask for the address. Now run it with the secret key
of a *sandbox*, where no money moves. It begins with ``sk_test_``, and is on the page `API keys
<https://dashboard.stripe.com/test/apikeys>`_:

.. code-block:: shell

  read -rs STRIPE_SECRET_KEY && export STRIPE_SECRET_KEY    # paste the key, and press Enter
  npm run links

It ends with ``30 link(s), 30 of them new, in test mode``, and ``src/links.json`` has their addresses. Give them to the
button, in ``App.jsx``:

.. code-block:: jsx

  import { checkoutLinks, Configurator } from '@partcad/react-configurator'
  import '@partcad/react-configurator/styles.css'

  import links from './links.json'
  import product from './product.json'

  export default function App() {
    return (
      <Configurator
        product={product}
        assetsUrl={import.meta.env.BASE_URL}
        onBuy={checkoutLinks(links)}
      />
    )
  }

Press **Buy**, and pay with the card ``4242 4242 4242 4242``, any date to come, and any three digits. The payment is in
your `dashboard <https://dashboard.stripe.com/test/payments>`_, and its metadata has the ``sku``. That is the name
PartCAD makes this very hook under:

.. code-block:: shell

  pc design export -t stl ":hook;holes=2,size=M,width=40"

Run ``npm run links`` again after ``npm run product``. It finds the links it made in your account, and makes only those
that are missing or whose price has changed.

.. warning::

  The key can move money. It is for the command alone: never write it into a file of the website, and never into a
  variable that begins with ``VITE_``, which Vite puts into the page.

Stripe is one of many. The same ``onBuy`` takes:

``checkoutLinks({ 'hook;holes=2,size=M,width=40': 'https://…' })``
  Payment links of any other service.

``shopifyCart({ shop, variants })`` and ``wooCommerceCart({ shop, variations })``
  The checkout of a shop you have, with the variant that each ``sku`` is sold as.

``checkoutAt('/api/buy')``
  A server of yours, for a Stripe Checkout Session, PayPal or Square. It is told what was chosen and not what that
  costs, and looks the price up in ``product.json``.

``({ sku }) => 'https://example.com/quote?item=' + encodeURIComponent(sku)``
  Anything else.

The `README of the package <https://github.com/partcad/partcad/tree/main/web/react-configurator#sell-it>`__ has an
example of each.

==========================
6. Show the design as well
==========================

A product page shows what is for sale. ``@partcad/react-prerendered`` shows the package as the IDE does: its parts and
assemblies, their requirements, bills of materials and what they are made with. Leave this step out if that is not for
everybody to see.

Its files come from ``prerender.py``. Add a second script:

.. code-block:: json

  "design": "python node_modules/@partcad/core/prerender.py --workspace .. --package // --exclude //pub --index src/partcad.json --output public/partcad --prune",

.. warning::

  Keep ``--exclude //pub``. ``pc init`` made the public index a dependency of your package, and a package is exported
  with everything below it: without that option, your website gets every part of the index, over many hours.

Run it with ``npm run design``, and show it below the product in ``App.jsx``:

.. code-block:: jsx

  import { checkoutLinks, Configurator } from '@partcad/react-configurator'
  import { Repository } from '@partcad/react-prerendered'
  import '@partcad/react-configurator/styles.css'

  import links from './links.json'
  import design from './partcad.json'
  import product from './product.json'

  export default function App() {
    return (
      <>
        <Configurator
          product={product}
          assetsUrl={import.meta.env.BASE_URL}
          onBuy={checkoutLinks(links)}
        />
        <h2>How it is designed</h2>
        <Repository content={design} assetsUrl={import.meta.env.BASE_URL} />
      </>
    )
  }

=============
7. Publish it
=============

GitHub Pages serves a website below the name of its repository, so have its addresses be relative to the page, in
``website/vite.config.js``:

.. code-block:: js

  export default defineConfig({
    base: './',
    plugins: [react()],
  })

``npm run build`` makes ``website/dist``, and that directory is the website: any web server, or any host of static
files, can serve it. ``npm run preview`` shows it as it will be.

To have GitHub build and publish it at every push, first keep what the scripts write out of the repository, since they
write it again there. Add to ``website/.gitignore``:

.. code-block:: text

  public/product
  public/partcad
  src/product.json
  src/partcad.json
  src/links.json

Then add ``.github/workflows/website.yml`` to the repository:

.. code-block:: yaml

  name: Website
  on:
    push:
      branches: [main]
  # One after the other: the last step of one would switch off the new links of the next
  concurrency:
    group: website
    cancel-in-progress: false
  permissions:
    contents: read
    pages: write
    id-token: write
  jobs:
    publish:
      runs-on: ubuntu-latest
      environment: github-pages
      env:
        PC_PYTHON_SANDBOX: venv
      defaults:
        run:
          working-directory: website
      steps:
        - uses: actions/checkout@v7
        - uses: actions/setup-python@v7
          with:
            python-version: "3.12"
        - uses: actions/setup-node@v7
          with:
            node-version: "22"
        - run: npm ci
        # The version of PartCAD the packages are of
        - run: pip install "partcad==$(node -p "require('@partcad/core/package.json').version")"
        - run: npm run product
        - run: npm run links
          env:
            STRIPE_SECRET_KEY: ${{ secrets.STRIPE_SECRET_KEY }}
        - run: npm run design
        - run: npm run build
        - uses: actions/upload-pages-artifact@v5
          with:
            path: website/dist
        - uses: actions/deploy-pages@v5
        # What the website no longer uses, such as the links at an older price
        - run: npm run links -- --prune
          env:
            STRIPE_SECRET_KEY: ${{ secrets.STRIPE_SECRET_KEY }}

In the repository on GitHub, set **Settings > Pages > Source** to **GitHub Actions**, and add your Stripe key under
**Settings > Secrets and variables > Actions**, as ``STRIPE_SECRET_KEY``. That of the sandbox makes a website to
try. When you are ready to sell, put a live key there, with `permission
<https://docs.stripe.com/keys#assign-permissions>`_ to write Payment Links, Products and Prices and nothing else. Then
push. The address of the website is on the page **Pages** when the workflow is done.

A configuration that fails to build fails the workflow, and what is online stays as it was.

=======================
When the design changes
=======================

Push the change: the website is built again from it. To see it first, run ``npm run product`` and ``npm run dev``. To
move to a newer PartCAD, move the packages and PartCAD together:

.. code-block:: shell

  pc upgrade
  npm install @partcad/core@latest @partcad/react-configurator@latest @partcad/react-prerendered@latest

============
What is next
============

* A whole catalogue on a website, with a page for every part:
  `the example website <https://github.com/partcad/partcad/tree/main/examples/feature_web_react>`_ shows PartCAD's own
  examples.
* Another framework: a package can be shown with Vue, Svelte, or a single HTML element for any page; see `web/ <https://github.com/partcad/partcad/tree/main/web#readme>`_. The configurator is for React.
* Whether the hook holds: :doc:`printed_stand` asks a printed part that question.
