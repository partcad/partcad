# @partcad/core

> Reads, addresses and draws [PartCAD](https://github.com/partcad/partcad)
> packages rendered ahead of time. TypeScript, and no framework.

A website cannot run PartCAD, so there are two halves, and both are here:

- `prerender.py` walks a tree of packages with PartCAD and writes what a browser
  needs as static files: an index, and the geometry, picture and details of
  every object.
- The library reads those files, keeps what a visitor does with them, and draws
  the 3D view.

Most websites want one of the packages built on it:

| Package                                                                                                | For                                        |
| ------------------------------------------------------------------------------------------------------ | ------------------------------------------ |
| [`@partcad/react-prerendered`](https://github.com/partcad/partcad/tree/main/web/react-prerendered)   | React 19, Next.js, React Router            |
| [`@partcad/react-configurator`](https://github.com/partcad/partcad/tree/main/web/react-configurator) | One product with its options and price, in React |
| [`@partcad/vue-prerendered`](https://github.com/partcad/partcad/tree/main/web/vue-prerendered)       | Vue 3.5, Nuxt                              |
| [`@partcad/svelte-prerendered`](https://github.com/partcad/partcad/tree/main/web/svelte-prerendered) | Svelte 5, SvelteKit                        |
| [`@partcad/elements`](https://github.com/partcad/partcad/tree/main/web/elements)                     | Everything else: one HTML element, no build |

Use the same version of all of them, and of PartCAD: `prerender.py` and the
library agree on a format, and a library that is given another says so.

## Render

In the Python environment PartCAD is installed in, from the website's directory:

```bash
npm install @partcad/core
python node_modules/@partcad/core/prerender.py \
  --workspace ../my-packages \
  --package //pub \
  --index src/partcad.json \
  --output public/partcad
```

| Option              | What it does                                                                                  |
| ------------------- | --------------------------------------------------------------------------------------------- |
| `--workspace`       | The directory whose `partcad.yaml` reaches the package.                                       |
| `--package`         | The package to export with everything below it, `//pub` by default.                           |
| `--url-prefix`      | The path `--output` is served at, `partcad` by default.                                       |
| `--exclude PATTERN` | Leave out a package (`//pub/examples`) or an object (`//pub/std:bolt*`). May be repeated.     |
| `--fast-only`       | Leave out what declares a `timeout:`, which is what is slow to build.                         |
| `--metadata-only`   | Build nothing: a complete tree in minutes, without geometry, pictures, or bills of materials. |
| `--jobs N`          | How many objects to work on at once.                                                          |
| `--prune`           | Remove geometry nothing uses any more.                                                        |
| `--force`           | Draw again what has not changed.                                                              |

A package made by `pc init` depends on the public index, which is then below it:
`--exclude //pub` leaves that out, and without it the whole index is rendered.

Run it again to update: an object that has not changed is not drawn again. An
object that fails is listed at the end and shown with its error, the others are
written, and the exit status is 1.

A scene whose file lists nothing, because an analysis puts its subject in it, is
exported without a picture. That is not a failure.

A dependency of `type: external` is a catalogue a plugin serves on request, such
as a store or a model site. It gets a page saying what it is and what serves it.
It is never opened, and nothing in it is listed.

## Render one product, to be configured

A website cannot build a part with other parameters, but it can have every
combination that is for sale. `configurator.py` makes those, for
[`@partcad/react-configurator`](https://github.com/partcad/partcad/tree/main/web/react-configurator):

```bash
python node_modules/@partcad/core/configurator.py \
  --workspace ../my-shop \
  --product //shop:hook \
  --parameter size=S,M,L \
  --parameter width=40:80:10 \
  --price "8 + 0.1 * width" \
  --index src/product.json \
  --output public/product
```

| Option                      | What it does                                                                                       |
| --------------------------- | -------------------------------------------------------------------------------------------------- |
| `--product`                 | The part, assembly or scene.                                                                       |
| `--parameter NAME=VALUES`   | What to offer of a parameter: `S,M,L`, or numbers from, to and by, `40:80:10`. May be repeated.    |
| `--exclude NAME=VALUE,...`  | Leave out the combinations with all of these values. May be repeated.                              |
| `--title`                   | What to call the product, on the page and in an order. From its name without it.                   |
| `--price EXPRESSION`        | What a combination costs, over the object's parameters and `cost`.                                 |
| `--currency`                | The code of what the price is in, `USD` by default.                                                |
| `--limit N`                 | How many combinations are not a mistake, 200 by default.                                           |

`--workspace`, `--url-prefix` (`product` by default), `--jobs`, `--prune` and `--force`
are those of `prerender.py`.

A parameter with an `enum`, and a `bool`, is offered without being named. Any other
stays at its default, and the script says so. `cost` is what the suppliers of the
package quote for the object, as `pc supply quote` asks them. Only what the price
comes to is written: neither the expression nor the cost is on the website.

### Sell it with Stripe, without a server

`partcad-stripe` makes a [Payment Link](https://docs.stripe.com/payment-links) for each
configuration that has a price, and writes their addresses down:

```bash
STRIPE_SECRET_KEY=… npx partcad-stripe \
  --product src/product.json \
  --output src/links.json \
  --ship-to US,CA
```

| Option             | What it does                                                                                        |
| ------------------ | --------------------------------------------------------------------------------------------------- |
| `--ship-to US,CA`  | Ask for an address, in one of these countries. Without it, nobody is asked for one.                 |
| `--thanks URL`     | Where a customer goes who has paid, rather than Stripe's own page.                                  |
| `--set NAME=VALUE` | Any other parameter of a Payment Link: `--set 'automatic_tax[enabled]=true'`. May be repeated.      |
| `--prune`          | Switch off the links this run does not use. Do so once the website that has the new ones is online, and in one run at a time. |

Run it again whenever `product.json` was made again. It finds the links it made in your
account, and makes those that are missing or whose price has changed. The price is in
Stripe and not in the page, so a visitor cannot change it. Each payment has the metadata
`sku`, `hook;size=M,width=40`, which is what PartCAD makes that one under.

The key is read from the environment and goes to Stripe alone. Never give it to the
website's code. One with [permission](https://docs.stripe.com/keys#assign-permissions) to
write Payment Links, Products and Prices is enough, and with a key of a sandbox you can
try it all.

### Sell it from a server of yours

A server charges what `product.json` says and not what a browser does. `orderOf` looks
that up, and throws for anything which is not on offer. The rest makes of an order what
a service takes:

| Function                    | What it makes                                                                                                   |
| --------------------------- | --------------------------------------------------------------------------------------------------------------- |
| `orderOf(product, values)`  | The `Order`, with its price                                                                                     |
| `stripeLineItem(order)`     | One of the `line_items` of a [Stripe Checkout Session](https://docs.stripe.com/api/checkout/sessions/create)    |
| `paypalPurchaseUnit(order)` | One of the `purchase_units` of a [PayPal order](https://developer.paypal.com/docs/api/orders/v2/)               |
| `squareLineItem(order)`     | One of the `line_items` of a [Square payment link](https://developer.squareup.com/docs/checkout-api)            |

The README of [`@partcad/react-configurator`](https://github.com/partcad/partcad/tree/main/web/react-configurator#sell-it)
has an endpoint for each.

## Use

A store has the current state and says when it changes. Nothing is fetched until
somebody subscribes, and it stops when the last one leaves, so that a store can
be made on a server as well.

```ts
import { createRepository } from '@partcad/core'

const repository = createRepository({ src: '/partcad.json' })

const end = repository.subscribe(() => {
  const { status, pkg, object } = repository.get()
  document.title = object?.name ?? pkg?.package ?? status
})

repository.navigate('/part/std/metric:bolt')
```

The 3D view of one object, in an element that has a height:

```ts
import { createObject } from '@partcad/core'

const object = createObject({ object: content.parts.bolt, assetsUrl: '/' })

object.subscribe(() => {
  const { model } = object.get()
  // `model.attach(element)` draws once the model's own state is `ready`.
})
```

three.js is loaded when something is drawn, and by nobody who does not draw.

## Style it

`@partcad/core/styles.css` is the look of PartCAD, and the packages above carry a
copy. Leave it out and the markup has none: every element has a class that says
what it is (`pc-card`, `pc-tree`, `pc-stage`), and that does not change within a
major version.

With it, these variables are yours to set on any element around:

| Variable                                                                                         |                                                        |
| ------------------------------------------------------------------------------------------------ | ------------------------------------------------------ |
| `--partcad-back`, `--partcad-side`, `--partcad-raised`, `--partcad-hover`, `--partcad-field`     | Backgrounds: the page, the explorer, a card, a row under the pointer, a text box |
| `--partcad-text`, `--partcad-strong`, `--partcad-dim`, `--partcad-link`, `--partcad-accent`      | Text, headings, notes, links, and what is chosen       |
| `--partcad-good`, `--partcad-bad`, `--partcad-warn`                                              | Verdicts                                               |
| `--partcad-line`, `--partcad-border`, `--partcad-radius`                                         | Lines, and the border and corners of the whole         |
| `--partcad-stage`, `--partcad-paper`                                                             | Behind a model, and behind a picture                   |
| `--partcad-height`, `--partcad-min-height`, `--partcad-explorer-width`                           | Sizes: `80vh`, `560px` and `280px` by default          |
| `--partcad-font`                                                                                 | A whole `font`, such as `14px/1.5 Inter`               |

Colours follow the `color-scheme` of the page. The stylesheet needs a browser of
2024 or later (`light-dark()`).

## What it does not do

Whatever takes PartCAD to answer sends the visitor to the
[PartCAD IDE](https://partcad.readthedocs.io/en/latest/installation.html#partcad-ide)
instead: rendering with other parameters, other revisions and what changed
between them, running an analysis or a test, finding suppliers, and browsing an
external repository.

The Qualification tab is there for packages that have a qualification receipt
(`partcad-qual.yaml`, which `pc qual test` writes).

## License

Apache License 2.0 © [PartCAD](https://github.com/partcad/partcad)
