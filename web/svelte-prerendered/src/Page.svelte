<!--
  @component
  What the address names: a package, or an object with its tabs.
-->
<script lang="ts">
  import { pageView } from '@partcad/core'

  import Render from './Render.svelte'
  import { useRepositoryContext } from './store.svelte.js'

  const repository = useRepositoryContext()
</script>

<Render view={pageView(repository.current)} />
