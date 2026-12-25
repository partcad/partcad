# @partcad/vue-prerendered, for AI agents

Vue 3.5 bindings of `@partcad/core`, whose `AGENTS.md` describes the content, the
stores and their states. ESM only.

## Rules

- The content comes from `prerender.py` in `@partcad/core`. Run it first; do not
  write `partcad.json` by hand.
- Do not put `content` into a deep `ref` or `reactive`. It may be of any size and
  never changes: import it, or use `shallowRef`.
- A router's `navigation` is a `computed` object with a new identity when the
  route changes. That is what is followed.
- Import `@partcad/vue-prerendered/styles.css` once, or not at all for unstyled
  markup. Without it `Stage` still needs an element with a height around it.
- Nothing is fetched on a server: stores are followed from `onMounted`.

## Components

`<Repository>`: a browser of packages. Props: the options of `createRepository`
(`content` or `src`, `assets-url`, `base-path`, `navigation`, `initial-location`),
and those of `<Frame>`.

`<Model>`: the 3D view of one object. Props: `object` (a row of the content, such
as `content.parts.bolt`), `assets-url`, and those of `<Frame>`.

`<Frame>`: `theme` (`light` or `dark`; the page's `color-scheme` without it) and
`class-names` (`{ [part]: 'class' }`, a part being what follows `pc-` in a class).
`class` and `style` go to the outermost element. The default slot replaces the
usual layout.

| Inside `<Repository>`                             | Inside `<Model>`                                  |
| ------------------------------------------------- | ------------------------------------------------- |
| `<Explorer>`: `<Search>` and `<PackageTree>`      | `<Stage>`: the drawing                            |
| `<Search>`: the box; results are in `PackageTree` | `<ModelTree>`: what is drawn, with check boxes    |
| `<PackageTree>`                                   | `<ViewControls>`: camera, opacity, animation      |
| `<Breadcrumbs>`                                   | `<Parameters>`: applying them takes the PartCAD IDE|
| `<Page>`: the package or object at the address    |                                                   |

None of them takes props.

`<RepositoryProvider :repository>` and `<ModelProvider :object>` give what a
composable answered to those components without an element around them. Put a
`<Frame>` somewhere above if the stylesheet is to apply.

## Composables

All answer a read-only shallow ref, and take a plain value, a ref or a getter.

| Composable                         | Its value                                    |
| ---------------------------------- | -------------------------------------------- |
| `useRepository(options)`           | A `Repository` store                         |
| `useObject({ object, assetsUrl })` | An `ObjectStore`                             |
| `useStore(store)`                  | The state of any store                       |
| `useRepositoryContext()`           | The repository around; throws outside of one |
| `useObjectContext()`               | The object around; throws outside of one     |

```vue
<script setup>
import { useObjectContext, useStore } from '@partcad/vue-prerendered'

const state = useStore(useObjectContext())
</script>

<template>
  <p>{{ state.details?.desc }}</p>
</template>
```
