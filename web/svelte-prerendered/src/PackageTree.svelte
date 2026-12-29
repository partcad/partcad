<!--
  @component
  The tree of packages, or what is searched for.
-->
<script lang="ts">
  import { packageTreeView } from '@partcad/core'

  import Render from './Render.svelte'
  import { useRepositoryContext } from './store.svelte.js'

  const repository = useRepositoryContext()
</script>

<Render view={packageTreeView(repository.current)} />
