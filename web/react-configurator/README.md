# @partcad/react-configurator

> A page of one product made with [PartCAD](https://github.com/partcad/partcad):
> choose its parameters, see it in 3D, and what it costs

```bash
npm install @partcad/react-configurator @partcad/core
```

A website runs no PartCAD, so every combination that can be chosen is built ahead
of time, in the Python environment PartCAD is installed in:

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

[Every option of it](https://github.com/partcad/partcad/tree/main/web/core#render-one-product-to-be-configured)
is described with `@partcad/core`. Then:

```jsx
import { Configurator } from '@partcad/react-configurator'
import '@partcad/react-configurator/styles.css'

import product from './product.json'

export default function App() {
  return <Configurator product={product} title='Wall hook' />
}
```

A product without parameters is shown as well, with nothing to choose.

The **Buy** button is there and cannot be pressed yet: there is no shop behind it.

## Props

| Prop                                         |                                                                               |
| -------------------------------------------- | ----------------------------------------------------------------------------- |
| `product`, or `src`                          | What `configurator.py` wrote, or its address                                  |
| `assetsUrl`                                  | Where `public/` is served, `/` by default                                     |
| `values`                                     | What is chosen at first: `{ size: 'S', width: 60 }`                           |
| `title`                                      | What to call the product, rather than by its name in PartCAD                  |
| `controls`                                   | Show the controls of the camera, the opacity and the animation                |
| `locale`                                     | How a price is written, `de-DE`. English without it, on a server as well      |
| `theme`, `className`, `classNames`, `style`  | As those of [`@partcad/react-prerendered`](https://github.com/partcad/partcad/tree/main/web/react-prerendered) |

Every file is marked `'use client'`, so a Server Component of Next.js can use
`<Configurator>` as it is, and the page it makes has the options and the price in it.

## Your own layout

With children, only they are shown:

```jsx
<Configurator product={product}>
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
```

Nothing is styled without the stylesheet. With it, set the
[`--partcad-*` variables](https://github.com/partcad/partcad/tree/main/web/core#style-it).
Two more are for a product: `--partcad-side-width`, `340px` by default, and
`--partcad-control-radius` for the corners of its buttons.

Everything is described in
[`AGENTS.md`](https://github.com/partcad/partcad/blob/main/web/react-configurator/AGENTS.md).

## License

Apache License 2.0 © [PartCAD](https://github.com/partcad/partcad)
