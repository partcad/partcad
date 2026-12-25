# @partcad/react-prerendered

> React hooks and components for [PartCAD](https://github.com/partcad/partcad)
> packages rendered ahead of time

```bash
npm install @partcad/react-prerendered @partcad/core
```

First [render the packages](https://github.com/partcad/partcad/tree/main/web/core#render)
with the `prerender.py` of `@partcad/core`. Then:

```jsx
import { Repository } from '@partcad/react-prerendered'
import '@partcad/react-prerendered/styles.css'

import content from './partcad.json'

export default function App() {
  return <Repository content={content} theme='dark' />
}
```

That is a browser of all of them. It keeps its address after the `#`, so it works
on any static host. One object alone, in 3D:

```jsx
import { Model } from '@partcad/react-prerendered'

<Model object={content.children['/std'].parts.bolt} />
```

## Next.js

Every component and hook is marked `'use client'`, so a Server Component can use
them as they are. For addresses of the site's own, take `Repository` from `/next`
and put it at an optional catch-all route:

```tsx
// app/repository/[[...path]]/page.tsx
import { pagesOf } from '@partcad/core'
import { Repository } from '@partcad/react-prerendered/next'

import { content } from '../../../content'

export const generateStaticParams = () =>
  pagesOf(content).map((path) => ({ path }))

export default function Page() {
  return <Repository content={content} basePath='/repository' />
}
```

Every page is made ahead of time, with its text in it. Import the stylesheet in
`app/layout.tsx`.

The index is in every page this way. For a large tree of packages serve
`partcad.json` from `public/` and give `src='/partcad.json'` instead, which leaves
the pages without their text until the browser has it.

## React Router

```jsx
import { Repository } from '@partcad/react-prerendered/react-router'

<Route
  path='/repository/*'
  element={<Repository content={content} basePath='/repository' />}
/>
```

## Your own layout

`<Repository>` and `<Model>` show the usual layout unless they have children. The
pieces of it are components:

```jsx
<Repository content={content} classNames={{ card: 'shadow-lg' }}>
  <aside>
    <Search />
    <PackageTree />
  </aside>
  <main>
    <Breadcrumbs />
    <Page />
  </main>
</Repository>

<Model object={bolt}>
  <Stage />
  <ViewControls />
</Model>
```

`Stage` fills the element it is in, which has to have a height.

Nothing is styled without the stylesheet. With it, set the
[`--partcad-*` variables](https://github.com/partcad/partcad/tree/main/web/core#style-it),
or add classes with `classNames`.

For markup entirely of your own, use the hooks:

```jsx
const repository = useRepository({ content })
const { pkg, object } = useStore(repository)
```

Everything is described in
[`AGENTS.md`](https://github.com/partcad/partcad/blob/main/web/react-prerendered/AGENTS.md).

## License

Apache License 2.0 © [PartCAD](https://github.com/partcad/partcad)
