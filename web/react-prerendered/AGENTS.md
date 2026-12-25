# @partcad/react-prerendered, for AI agents

React 19 bindings of `@partcad/core`, whose `AGENTS.md` describes the content,
the stores and their states. ESM only.

## Rules

- The content comes from `prerender.py` in `@partcad/core`. Run it first; do not
  write `partcad.json` by hand.
- Every file here begins with `'use client'`. Do not add a wrapper with that
  directive around them, and pass only serializable props from a Server Component:
  `content`, `object`, `src` are, a `navigation` object or `classNames` from a
  function is not.
- In Next.js import `Repository` from `@partcad/react-prerendered/next`, not from
  the main entry, when the address is to be the site's own. `basePath` has to be
  the path of the `[[...path]]` route.
- With React Router import it from `@partcad/react-prerendered/react-router`, at a
  route ending in `/*`.
- `next` and `react-router` are optional peers: only their own entries import them.
- Import `@partcad/react-prerendered/styles.css` once, or not at all for unstyled
  markup. Without it `Stage` still needs an element with a height around it.
- `useRepository` makes a new repository when `content` changes by identity. Keep
  `content` out of the render: a module, a state, or `useMemo`.

## Components

`<Repository>`: a browser of packages. Props `RepositoryProps`: the options of
`createRepository` (`content` or `src`, `assetsUrl`, `basePath`, `navigation`,
`initialLocation`) and `FrameProps`.

`<Model>`: the 3D view of one object. Props `ModelProps`: `object` (a row of the
content, such as `content.parts.bolt`), `assetsUrl`, and `FrameProps`.

`FrameProps`: `theme` (`'light'` or `'dark'`; the page's `color-scheme` without
it), `className`, `classNames` (`{ [part]: 'class' }`, a part being what follows
`pc-` in a class), `style`, and `children`, which replace the usual layout.

| Inside `<Repository>`                             | Inside `<Model>`                                    |
| ------------------------------------------------- | --------------------------------------------------- |
| `<Explorer>`: `<Search>` and `<PackageTree>`      | `<Stage>`: the drawing                              |
| `<Search>`: the box; results are in `PackageTree` | `<ModelTree>`: what is drawn, with check boxes      |
| `<PackageTree>`                                   | `<ViewControls>`: camera, opacity, animation        |
| `<Breadcrumbs>`                                   | `<Parameters>`: applying them takes the PartCAD IDE|
| `<Page>`: the package or object at the address    |                                                     |

None of them takes props.

`<Rendered view>` (props `RenderedProps`) draws any `View` of `@partcad/core`, which is
what all of these do and what a package built on this one is made with.

`<RepositoryProvider repository>` and `<ModelProvider object>` (props
`RepositoryProviderProps`, `ModelProviderProps`) give what a hook answered to those
components without an element around them. Put a `<Frame>` somewhere above if the
stylesheet is to apply.

## Hooks

| Hook                                | Answers                                              |
| ----------------------------------- | ---------------------------------------------------- |
| `useRepository(options)`            | A `Repository` store, for the life of the component  |
| `useObject({ object, assetsUrl })`  | An `ObjectStore`                                     |
| `useStore(store)`                   | The state of any store, and a render when it changes |
| `useRepositoryContext()`            | The repository around; throws outside of one         |
| `useObjectContext()`                | The object around; throws outside of one             |

```tsx
'use client'
import { useObjectContext, useStore } from '@partcad/react-prerendered'

export function Weight() {
  const { details } = useStore(useObjectContext())
  return <p>{details?.desc}</p>
}
```

## Entries

- `@partcad/react-prerendered/next`: `Repository`, props `NextRepositoryProps`
- `@partcad/react-prerendered/react-router`: `Repository`, props `RouterRepositoryProps`

Both take `basePath`, which is required, and no `navigation`.
