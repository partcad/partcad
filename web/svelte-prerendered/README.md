# @partcad/svelte-prerendered

> Svelte components, runes and stores for
> [PartCAD](https://github.com/partcad/partcad) packages rendered ahead of time

```bash
npm install @partcad/svelte-prerendered @partcad/core
```

First [render the packages](https://github.com/partcad/partcad/tree/main/web/core#render)
with the `prerender.py` of `@partcad/core`. Then, with Svelte 5:

```svelte
<script>
  import { Repository } from '@partcad/svelte-prerendered'
  import '@partcad/svelte-prerendered/styles.css'

  import content from './partcad.json'
</script>

<Repository {content} theme="dark" />
```

That is a browser of all of them. It keeps its address after the `#`, so it works
on any static host. `<Model object={content.children['/std'].parts.bolt} />` is one
object alone, in 3D.

## Your own layout

`<Repository>` and `<Model>` show the usual layout unless they have children. The
pieces of it are components:

```svelte
<Repository {content} classNames={{ card: 'shadow-lg' }}>
  <aside><Search /><PackageTree /></aside>
  <main><Breadcrumbs /><Page /></main>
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

For markup entirely of your own, follow the state with runes, or as a store:

```svelte
<script>
  const repository = useRepository(() => ({ content }))
  const state = useStore(() => repository.current)
</script>

{state.current.pkg?.desc}
```

## SvelteKit

Give `navigation` the page's address, at `src/routes/repository/[...path]`:

```svelte
<script>
  import { browser } from '$app/environment'
  import { goto } from '$app/navigation'
  import { page } from '$app/state'

  const navigation = $derived({
    // A page made ahead of time has no query to read.
    location: page.url.pathname + (browser ? page.url.search : ''),
    navigate: (to, { replace }) =>
      goto(to, { replaceState: replace, noScroll: true, keepFocus: true })
  })
</script>

<Repository {content} basePath="/repository" {navigation} />
```

To make every page ahead of time, list them in `+page.js`:

```js
import { pagesOf } from '@partcad/core'

export const prerender = true
export const entries = () =>
  pagesOf(content).map((path) => ({ path: path.join('/') }))
```

Everything is described in
[`AGENTS.md`](https://github.com/partcad/partcad/blob/main/web/svelte-prerendered/AGENTS.md).

## License

Apache License 2.0 © [PartCAD](https://github.com/partcad/partcad)
