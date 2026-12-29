<!--
  @component
  The search box and the tree of packages.
-->
<script lang="ts">
  import { explorerView } from '@partcad/core'

  import Render from './Render.svelte'
  import { useRepositoryContext } from './store.svelte.js'

  const repository = useRepositoryContext()
</script>

<Render view={explorerView(repository.current)} />
