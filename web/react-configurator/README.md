# @partcad/react-configurator

> A page of one product made with [PartCAD](https://github.com/partcad/partcad):
> choose its parameters, see it in 3D, and buy it

```bash
npm install @partcad/react-configurator @partcad/core
```

A website runs no PartCAD, so every combination that can be chosen is built ahead
of time, in the Python environment PartCAD is installed in:

```bash
python node_modules/@partcad/core/configurator.py \
  --workspace ../my-shop \
  --product //shop:hook \
  --title "Wall hook" \
  --parameter size=S,M,L \
  --parameter width=40:80:10 \
  --price "8 + 0.1 * width" \
  --index src/product.json \
  --output public/product
```

[Every option of it](https://github.com/partcad/partcad/tree/main/web/core#render-one-product-to-be-configured)
is described with `@partcad/core`. Then:

```jsx
import { Configurator } from '@partcad/react-configurator'
import '@partcad/react-configurator/styles.css'

import product from './product.json'

export default function App() {
  return <Configurator product={product} />
}
```

A product without parameters is shown as well, with nothing to choose.

## Props

| Prop                                         |                                                                               |
| -------------------------------------------- | ----------------------------------------------------------------------------- |
| `product`, or `src`                          | What `configurator.py` wrote, or its address                                  |
| `assetsUrl`                                  | Where `public/` is served, `/` by default                                     |
| `values`                                     | What is chosen at first: `{ size: 'S', width: 60 }`                           |
| `view`                                       | [How the 3D view begins](#the-3d-view), and what is around it                 |
| `onBuy`                                      | [What the Buy button does](#sell-it). Without it, the button is grey          |
| `buyLabel`                                   | What the button says, `Buy` by default                                        |
| `title`                                      | What to call the product here, rather than as the script was told             |
| `locale`                                     | How a price is written, `de-DE`. English without it, on a server as well      |
| `theme`, `className`, `classNames`, `style`  | As those of [`@partcad/react-prerendered`](https://github.com/partcad/partcad/tree/main/web/react-prerendered) |

Every file is marked `'use client'`, so a Server Component of Next.js can use
`<Configurator>` as it is, and the page it makes has the options and the price in it.

## The 3D view

A visitor sees the product and nothing else, and turns it by dragging. The rest is for
you to choose, and what you leave out stays as it is here:

```jsx
<Configurator
  product={product}
  view={{
    from: [1, -2, 0.6], // or a side: 'Isometric', 'X', '-X', 'Y', '-Y', 'Z', '-Z'
    animate: false, // turn around it, unless the visitor's system asks for less motion
    opacity: 1,
    axes: false, // which way X, Y and Z are, in a corner
    controls: false, // buttons for all of the above
    ports: false, // where it connects to other things, and
    portNames: false // what those places are called
  }}
/>
```

`from` is the side the camera is on. These are how the view begins: change them later
through `useConfiguratorContext()`, whose `model` has `look()`, `setAnimate()` and the like.
The background is the variable `--partcad-stage`.

## Sell it

`onBuy` is called with the order when a visitor buys:

```js
{
  product: '//shop:hook',
  sku: 'hook;size=M,width=40', // of this configuration, and what PartCAD makes it under
  title: 'Wall hook',
  description: 'Size: M, Width: 40',
  values: { size: 'M', width: 40 },
  price: 12,
  currency: 'USD'
}
```

Answer with an address, or a promise of one, and the visitor is sent there. Answer with
nothing where you did all there is to do: put it in a cart of yours, open a dialog. The
button is busy until then, and the page says that it did not work if you throw.

**The price in it is for showing.** A visitor can change anything their browser sends, so
what is charged has to come from the payment service or from your server. Everything
below does that.

### Stripe, without a server

Make a Payment Link for each configuration, with the command that is in `@partcad/core`:

```bash
STRIPE_SECRET_KEY=… npx partcad-stripe --product src/product.json --output src/links.json --ship-to US,CA
```

```jsx
import { checkoutLinks, Configurator } from '@partcad/react-configurator'

import links from './links.json'
import product from './product.json'

export default function App() {
  return <Configurator product={product} onBuy={checkoutLinks(links)} />
}
```

[Its options](https://github.com/partcad/partcad/tree/main/web/core#sell-it-with-stripe-without-a-server)
are described with `@partcad/core`. Payment links of any other service work as well:
`checkoutLinks` takes an address for each `sku`.

### Stripe, with a server

In Next.js, a Server Action is all there is to it, and `onBuy` takes one as it is:

```ts
// app/hook/buy.ts
'use server'

import type { Order, Product } from '@partcad/core'
import { orderOf, stripeLineItem } from '@partcad/core'
import Stripe from 'stripe'

import product from './product.json'

export async function buy({ values }: Order) {
  const stripe = new Stripe(process.env.STRIPE_SECRET_KEY!)
  const session = await stripe.checkout.sessions.create({
    mode: 'payment',
    line_items: [stripeLineItem(orderOf(product as Product, values))],
    shipping_address_collection: { allowed_countries: ['US', 'CA'] },
    success_url: 'https://example.com/thanks',
    cancel_url: 'https://example.com/hook'
  })
  return session.url
}
```

```tsx
<Configurator product={product} onBuy={buy} />
```

`orderOf` looks the price up in `product.json`, and throws for what is not on offer. With
any other server, have `onBuy={checkoutAt('/api/buy')}`: it posts `{ product, values }`,
and goes to the `url` in the answer.

```js
app.post('/api/buy', express.json(), async (request, response) => {
  const order = orderOf(product, request.body.values)
  const session = await stripe.checkout.sessions.create({ /* as above */ })
  response.json({ url: session.url })
})
```

### PayPal and Square

The same endpoint, with another service behind it. For
[PayPal](https://developer.paypal.com/docs/api/orders/v2/#orders_create), create an order
and answer with its link:

```js
const answer = await fetch('https://api-m.paypal.com/v2/checkout/orders', {
  method: 'POST',
  headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json' },
  body: JSON.stringify({
    intent: 'CAPTURE',
    purchase_units: [paypalPurchaseUnit(orderOf(product, request.body.values))],
    payment_source: {
      paypal: {
        experience_context: {
          return_url: 'https://example.com/paid',
          cancel_url: 'https://example.com/hook'
        }
      }
    }
  })
})
const { links } = await answer.json()
response.json({ url: links.find(({ rel }) => rel === 'payer-action').href })
```

The money moves when your page at `return_url`
[captures the order](https://developer.paypal.com/docs/api/orders/v2/#orders_capture).
For [Square](https://developer.squareup.com/reference/square/checkout-api/create-payment-link),
post `{ idempotency_key, order: { location_id, line_items: [squareLineItem(order)] } }` to
`/v2/online-checkout/payment-links`, and answer with `payment_link.url`.

### Shopify and WooCommerce

Where the product is in a shop already, say which variant each configuration is. The shop
has the price, and the stock, the taxes and the shipping:

```jsx
<Configurator
  product={product}
  onBuy={shopifyCart({
    shop: 'my-shop.myshopify.com',
    variants: { 'hook;size=M,width=40': 70881412 }
  })}
/>
```

`wooCommerceCart({ shop: 'https://example.com', variations: { … } })` does the same. An
order in Shopify has the `sku` as the property `_partcad` of its line, so several
configurations of one price can be one variant.

### Anything else

`onBuy` is a function, so another service needs no support here:

```jsx
onBuy={({ sku }) => `https://example.com/quote?item=${encodeURIComponent(sku)}`}
```

Paddle and Lemon Squeezy are left out on purpose: they are for digital goods, and not for
what is made and shipped.

## Your own layout

With children, only they are shown:

```jsx
<Configurator product={product} onBuy={checkoutLinks(links)}>
  <div style={{ height: 480 }}>
    <Stage />
  </div>
  <Options />
  <Price />
  <BuyButton />
</Configurator>
```

`Stage` fills the element it is in, which has to have a height. For markup of your
own, use the hooks:

```jsx
const configurator = useConfigurator({ product })
const { values, configuration } = useStore(configurator)

<button onClick={() => configurator.choose('size', 'L')}>Large</button>
<button onClick={() => configurator.buy(checkoutLinks(links))}>Buy</button>
```

Nothing is styled without the stylesheet. With it, set the
[`--partcad-*` variables](https://github.com/partcad/partcad/tree/main/web/core#style-it).
Two more are for a product: `--partcad-side-width`, `340px` by default, and
`--partcad-control-radius` for the corners of its buttons.

Everything is described in
[`AGENTS.md`](https://github.com/partcad/partcad/blob/main/web/react-configurator/AGENTS.md).

## License

Apache License 2.0 © [PartCAD](https://github.com/partcad/partcad)
