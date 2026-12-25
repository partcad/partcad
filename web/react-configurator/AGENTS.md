# @partcad/react-configurator, for AI agents

One PartCAD product on a page: controls for its parameters, a 3D view, a price, and
a Buy button that is disabled. React 19, ESM only, built on `@partcad/core` and
`@partcad/react-prerendered`.

## Rules

- `product.json` comes from `configurator.py` in `@partcad/core`
  (`node_modules/@partcad/core/configurator.py`), run by a Python that has `partcad`
  of the same version. Do not write or edit it by hand.
- A visitor can choose what was built, and nothing between: to offer another value,
  run the script again with it. Combinations multiply, so offer few of each.
- Set the price with `--price`, not in the page: it is then one number for each
  combination, and what it was worked out from is not on the website.
- The Buy button does nothing by design. Do not enable it with CSS or a wrapper; for
  a shop of your own put a button beside `<Price>` and leave `<BuyButton>` out. Never
  take a price from the browser as what to charge: look `values` up again on the server.
- Every file begins with `'use client'`. From a Server Component pass serializable
  props only, which all props but `children` are.
- Keep `product` out of the render: a new object is a new configurator.
- Import `@partcad/react-configurator/styles.css` once, or not at all for unstyled
  markup. It contains the styles of `@partcad/react-prerendered` too: one is enough.

## Components

`<Configurator>`, props `ConfiguratorProps`: the options of `createConfigurator`
(`product` or `src`, `assetsUrl`, `values`), `title`, `controls`, `locale`, and the
`FrameProps` of `@partcad/react-prerendered` (`theme`, `className`, `classNames`,
`style`, `children`). Children replace the usual layout. Inside of it:

| Component        |                                                                        |
| ---------------- | ---------------------------------------------------------------------- |
| `<Stage>`        | The product in 3D; needs an element with a height around it            |
| `<Options>`      | A control for each parameter                                           |
| `<Price>`        | The price, or why there is none. `PriceProps`: `locale`                |
| `<BuyButton>`    | The disabled button                                                    |
| `<ViewControls>` | Camera, opacity, animation                                             |

`<ConfiguratorProvider configurator>` (`ConfiguratorProviderProps`) gives what
`useConfigurator` answered to those without an element around them.

The control follows the values: a check box for a `bool`, a slider for numbers evenly
apart, buttons for up to six values, and a list for more. A value that does not go
with the others can still be chosen, and the price then says it is not available.

## Hooks

| Hook                        | Answers                                                           |
| --------------------------- | ----------------------------------------------------------------- |
| `useConfigurator(options)`  | A `Configurator` store, for the life of the component             |
| `useConfiguratorContext()`  | The one around; throws outside of one                             |
| `useStore(store)`           | Its state: `values`, `configuration`, `product`, `model`, `status` |

```tsx
'use client'
import { useConfiguratorContext, useStore } from '@partcad/react-configurator'

export function Order() {
  const { values, configuration } = useStore(useConfiguratorContext())
  if (!configuration) return null
  return <a href={`/contact?${new URLSearchParams(Object.entries(values).map(([k, v]) => [k, String(v)]))}`}>Ask for it</a>
}
```
