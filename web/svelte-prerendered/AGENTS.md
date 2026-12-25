# @partcad/svelte-prerendered, for AI agents

Svelte 5 bindings of `@partcad/core`, whose `AGENTS.md` describes the content, the
stores and their states. ESM only.

## Rules

- The content comes from `prerender.py` in `@partcad/core`. Run it first; do not
  write `partcad.json` by hand.
- The rune functions take **functions** and answer an object with `current`:
  `useStore(() => repository.current)`, not `useStore(repository)`. Do not
  destructure `current`, which ends the reactivity.
- Call them while a component is initialised, or in a `.svelte.js`/`.svelte.ts`
  file: never in a handler.
- Do not put `content` into `$state`, which would make a proxy of all of it.
  Import it, or use `$state.raw`.
- Import `@partcad/svelte-prerendered/styles.css` once, or not at all for unstyled
  markup. Without it `Stage` still needs an element with a height around it.

## Components

`<Repository>`: a browser of packages. Props `RepositoryProps`: the options of
`createRepository` (`content` or `src`, `assetsUrl`, `basePath`, `navigation`,
`initialLocation`) and `FrameProps`.

`<Model>`: the 3D view of one object. Props `ModelProps`: `object` (a row of the
content, such as `content.parts.bolt`), `assetsUrl`, and `FrameProps`.

`FrameProps`: `theme` (`'light'` or `'dark'`; the page's `color-scheme` without
it), `class`, `classNames` (`{ [part]: 'class' }`, a part being what follows `pc-`
in a class), `style`, and `children`, which replace the usual layout.

| Inside `<Repository>`                             | Inside `<Model>`                                  |
| ------------------------------------------------- | ------------------------------------------------- |
| `<Explorer>`: `<Search>` and `<PackageTree>`      | `<Stage>`: the drawing                            |
| `<Search>`: the box; results are in `PackageTree` | `<ModelTree>`: what is drawn, with check boxes    |
| `<PackageTree>`                                   | `<ViewControls>`: camera, opacity, animation      |
| `<Breadcrumbs>`                                   | `<Parameters>`: applying them takes the PartCAD IDE|
| `<Page>`: the package or object at the address    |                                                   |

None of them takes props.

`<RepositoryProvider repository>` and `<ModelProvider object>` (props
`RepositoryProviderProps`, `ModelProviderProps`) take the `current` of what a rune
function answered, and put no element around their children. Put a `<Frame>`
somewhere above if the stylesheet is to apply.

## Runes and stores

| Function                                 | Its `current`                                |
| ---------------------------------------- | -------------------------------------------- |
| `useRepository(() => options)`           | A `Repository` store                         |
| `useObject(() => ({ object, assetsUrl }))` | An `ObjectStore`                           |
| `useStore(() => store)`                  | The state of any store                       |
| `useRepositoryContext()`                 | The repository around; throws outside of one |
| `useObjectContext()`                     | The object around; throws outside of one     |

`toReadable(store)` makes a Svelte store of one of the core's, for `$store` and
`get()`.

```svelte
<script>
  import { useObjectContext, useStore } from '@partcad/svelte-prerendered'

  const object = useObjectContext()
  const state = useStore(() => object.current)
</script>

<p>{state.current.details?.desc}</p>
```
