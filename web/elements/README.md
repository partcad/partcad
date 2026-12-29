# @partcad/elements

> `<partcad-viewer>`: [PartCAD](https://github.com/partcad/partcad) packages
> rendered ahead of time, on any page

One HTML element, for Angular, Astro, HTMX, WordPress, or a file with a `<script>`
in it:

```html
<script
  type="module"
  src="https://cdn.jsdelivr.net/npm/@partcad/elements@VERSION/dist/standalone/partcad.js"
></script>

<partcad-viewer src="/partcad.json"></partcad-viewer>
```

Put a version in place of `VERSION`: the one of the PartCAD that rendered the
packages. Write the address in full, since the script loads the 3D view from
beside itself. To serve it yourself, copy all of `dist/standalone`.

First [render the packages](https://github.com/partcad/partcad/tree/main/web/core#render)
with the `prerender.py` of `@partcad/core`, and serve what it writes.

## With a build

```bash
npm install @partcad/elements
```

```js
import '@partcad/elements'
```

`@partcad/elements/viewer` has the class `PartcadViewer` and defines nothing, for a
page that wants another name for it.

## Attributes

| Attribute    | Default                |                                                                            |
| ------------ | ---------------------- | -------------------------------------------------------------------------- |
| `src`        |                        | The address of the index `prerender.py` wrote                              |
| `object`     |                        | Show this object alone, in 3D: `//pub/std/metric:bolt`                     |
| `theme`      | the page's             | `light` or `dark`                                                          |
| `navigation` | `hash`                 | Where the address is kept: `hash`, `history`, or `memory` for nowhere      |
| `base-path`  |                        | The path everything is below, with `navigation="history"`                  |
| `assets-url` | the directory of `src` | What the addresses in the index are relative to                            |

A second browser on a page needs `navigation="memory"`, or both follow one address.

`content` is a property, for a page that has the index already. The element fires
`partcad-navigate` when it shows another page, with the `location` and `target` in
`detail`.

## Style it

It draws in a shadow root, so the page's styles stay out and its own stay in. The
[`--partcad-*` variables](https://github.com/partcad/partcad/tree/main/web/core#style-it)
go through, and every element inside has a `part`:

```css
partcad-viewer {
  --partcad-accent: rebeccapurple;
  --partcad-height: 600px;
}
partcad-viewer::part(card) {
  border-radius: 8px;
}
```

Everything is described in
[`AGENTS.md`](https://github.com/partcad/partcad/blob/main/web/elements/AGENTS.md).

## License

Apache License 2.0 © [PartCAD](https://github.com/partcad/partcad)
