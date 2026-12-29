# @partcad/elements, for AI agents

`<partcad-viewer>`, one custom element made with Lit over `@partcad/core`, whose
`AGENTS.md` describes the content and the stores. In a React, Vue or Svelte
project use the adapter for it instead.

## Rules

- The content comes from `prerender.py` in `@partcad/core`. Run it first; do not
  write `partcad.json` by hand.
- Without a build use `dist/standalone/partcad.js` with `type="module"`, by its
  full address and with a version. A CDN's short address
  (`cdn.jsdelivr.net/npm/@partcad/elements`) does not work: the script loads its
  other files from beside itself.
- With a build `import '@partcad/elements'`. Do not import the standalone file
  there: it carries copies of lit and three.js.
- The element needs a closing tag: `<partcad-viewer src="..."></partcad-viewer>`.
- It cannot be drawn on a server. In Astro or Next.js load it in the browser.
- Angular: add `CUSTOM_ELEMENTS_SCHEMA` to the component that uses it.
- Two browsers on one page: give all but one `navigation="memory"`.

## API

| Attribute    | Property     |                                                                          |
| ------------ | ------------ | ------------------------------------------------------------------------ |
| `src`        | `src`        | The address of the index                                                 |
|              | `content`    | The index itself (`Content`); this, or `src`                             |
| `object`     | `object`     | A PartCAD name, `//package:name`: the 3D view of it alone                |
| `theme`      | `theme`      | `light` or `dark`; the page's `color-scheme` without it                  |
| `navigation` | `navigation` | `hash` (the default), `history`, `memory`; a `Navigation` as a property  |
| `base-path`  | `basePath`   | The path everything is below                                             |
| `assets-url` | `assetsUrl`  | What addresses in the index are relative to; the directory of `src`      |
|              | `store`      | Read-only: the core's `Repository`, to follow or to drive from a script  |

Event `partcad-navigate`, a bubbling `CustomEvent<NavigateDetail>`: `detail.location`
and `detail.target`.

```js
const viewer = document.querySelector('partcad-viewer')
viewer.addEventListener('partcad-navigate', ({ detail }) => {
  console.log(detail.target.kind, detail.target.path, detail.target.name)
})
viewer.store.navigate('/part/std/metric:bolt')
```

Style it with the `--partcad-*` variables of the core and with `::part(name)`, a
name being what the core has after `pc-`: `root`, `card`, `tree`, `stage`, `tab`.

## Entries

| Import                         |                                                                |
| ------------------------------ | -------------------------------------------------------------- |
| `@partcad/elements`            | Defines the element, and exports `PartcadViewer`, `NavigateDetail` |
| `@partcad/elements/viewer`     | The class alone; `customElements.define` is yours to call       |
| `@partcad/elements/standalone` | The one file for a `<script>`, with everything in it but the 3D view, which it loads |
