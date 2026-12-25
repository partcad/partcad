# @partcad/react-configurator, for AI agents

One PartCAD product on a page: controls for its parameters, a 3D view, a price, and
a Buy button that does what you give it. React 19, ESM only, built on `@partcad/core` and
`@partcad/react-prerendered`.

## Rules

- `product.json` comes from `configurator.py` in `@partcad/core`
  (`node_modules/@partcad/core/configurator.py`), run by a Python that has `partcad`
  of the same version. Do not write or edit it by hand.
- A visitor can choose what was built, and nothing between: to offer another value,
  run the script again with it. Combinations multiply, so offer few of each.
- Set the price with `--price`, not in the page: it is then one number for each
  combination, and what it was worked out from is not on the website.
- The Buy button is disabled until `onBuy` is given. Do not enable it with CSS.
- Never charge a `price` that came from a browser. Without a server, use
  `checkoutLinks` with what `npx partcad-stripe` wrote; with one, look `values` up again
  there: `orderOf(product, values)` from `@partcad/core`. A secret key stays on the
  server or in CI, never in the website's code.
- What a customer paid for is the `sku`: `hook;size=M,width=40` is an object PartCAD makes.
- The 3D view shows the product alone. Do not add `view={{ controls: true, axes: true }}`
  unless asked: a customer does not need them.
- Every file begins with `'use client'`. From a Server Component pass serializable
  props only: `onBuy` can be a Server Action there, and any other function needs a
  Client Component around the `<Configurator>`. Return an address from an action rather
  than calling `redirect()`.
- Keep `product` out of the render: a new object is a new configurator.
- Import `@partcad/react-configurator/styles.css` once, or not at all for unstyled
  markup. It contains the styles of `@partcad/react-prerendered` too: one is enough.

## Components

`<Configurator>`, props `ConfiguratorProps`: the options of `createConfigurator`
(`product` or `src`, `assetsUrl`, `values`), `view` (`ProductViewOptions`: `from`, a side
or `[x, y, z]`; `animate`, `opacity`, `axes`, `controls`, `ports`, `portNames`), `onBuy`,
`buyLabel`, `title`, `locale`, and the `FrameProps` of `@partcad/react-prerendered` (`theme`, `className`, `classNames`,
`style`, `children`). Children replace the usual layout. Inside of it:

| Component        |                                                                        |
| ---------------- | ---------------------------------------------------------------------- |
| `<Stage>`        | The product in 3D; needs an element with a height around it            |
| `<Options>`      | A control for each parameter                                           |
| `<Price>`        | The price, or why there is none. `PriceProps`: `locale`                |
| `<BuyButton>`    | The button. `BuyButtonProps`: `onBuy` and `buyLabel`, rather than those of the `<Configurator>` |
| `<ViewControls>` | Camera, opacity, animation                                             |

`<ConfiguratorProvider configurator>` (`ConfiguratorProviderProps`) gives what
`useConfigurator` answered to those without an element around them.

The control follows the values: a check box for a `bool`, a slider for numbers evenly
apart, buttons for up to six values, and a list for more. A value that does not go
with the others can still be chosen, and the price then says it is not available.

## Buying

`onBuy: BuyHandler` is given an `Order` (`product`, `sku`, `title`, `description`,
`values`, `price`, `currency`), and answers the address to send the visitor to, or a
promise of it, or nothing. These make one, and are those of `@partcad/core`:

| Function                                | For                                                                          |
| --------------------------------------- | ---------------------------------------------------------------------------- |
| `checkoutLinks(links)`                  | An address for each `sku`: Stripe Payment Links, or those of another service |
| `checkoutAt(address)`                   | A server of yours: posts `{ product, values }`, goes to the `url` it answers |
| `shopifyCart({ shop, variants })`       | A Shopify variant for each `sku`                                             |
| `wooCommerceCart({ shop, variations })` | A WooCommerce variation for each `sku`                                       |

`stripeLineItem`, `paypalPurchaseUnit` and `squareLineItem` make of an order what those
services take. Import them on the server, from `@partcad/core`.

## Hooks

| Hook                        | Answers                                                           |
| --------------------------- | ----------------------------------------------------------------- |
| `useConfigurator(options)`  | A `Configurator` store, for the life of the component             |
| `useConfiguratorContext()`  | The one around; throws outside of one                             |
| `useStore(store)`           | Its state: `values`, `configuration`, `product`, `model`, `status`, `purchase` |

`product.json` is a `Product`. A `Configurator` also has `choose(name, value)` and `buy(handler)`.

```tsx
'use client'
import { useConfiguratorContext, useStore } from '@partcad/react-configurator'

export function Order() {
  const { values, configuration } = useStore(useConfiguratorContext())
  if (!configuration) return null
  return <a href={`/contact?${new URLSearchParams(Object.entries(values).map(([k, v]) => [k, String(v)]))}`}>Ask for it</a>
}
```
