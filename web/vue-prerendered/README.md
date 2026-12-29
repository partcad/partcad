# @partcad/vue-prerendered

> Vue composables and components for [PartCAD](https://github.com/partcad/partcad)
> packages rendered ahead of time

```bash
npm install @partcad/vue-prerendered @partcad/core
```

First [render the packages](https://github.com/partcad/partcad/tree/main/web/core#render)
with the `prerender.py` of `@partcad/core`. Then:

```vue
<script setup>
import { Repository } from '@partcad/vue-prerendered'
import '@partcad/vue-prerendered/styles.css'

import content from './partcad.json'
</script>

<template>
  <Repository :content="content" theme="dark" />
</template>
```

That is a browser of all of them. It keeps its address after the `#`, so it works
on any static host. `<Model :object="content.children['/std'].parts.bolt" />` is
one object alone, in 3D.

## Your own layout

`<Repository>` and `<Model>` show the usual layout unless their slot has something
in it. The pieces of it are components:

```vue
<Repository :content="content" :class-names="{ card: 'shadow-lg' }">
  <aside><Search /><PackageTree /></aside>
  <main><Breadcrumbs /><Page /></main>
</Repository>

<Model :object="bolt">
  <Stage />
  <ViewControls />
</Model>
```

`Stage` fills the element it is in, which has to have a height.

Nothing is styled without the stylesheet. With it, set the
[`--partcad-*` variables](https://github.com/partcad/partcad/tree/main/web/core#style-it),
or add classes with `class-names`.

For markup entirely of your own, use the composables, which answer refs:

```js
const repository = useRepository({ content })
const state = useStore(repository)
```

## Vue Router and Nuxt

Give `navigation` the router's address, at a route that takes everything below
`basePath` (`/repository/:path(.*)*`, or `pages/repository/[...path].vue`):

```vue
<script setup>
const route = useRoute()
const router = useRouter()
const navigation = computed(() => ({
  location: route.fullPath,
  href: (to) => router.resolve(to).href,
  navigate: (to, { replace }) => router[replace ? 'replace' : 'push'](to)
}))
</script>

<template>
  <Repository
    :content="content"
    base-path="/repository"
    :navigation="navigation"
  />
</template>
```

Everything is rendered on a server too, except for the 3D view.

Everything is described in
[`AGENTS.md`](https://github.com/partcad/partcad/blob/main/web/vue-prerendered/AGENTS.md).

## License

Apache License 2.0 © [PartCAD](https://github.com/partcad/partcad)
