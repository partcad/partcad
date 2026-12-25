<!--
  @component
  The search box alone. What it finds is shown by `<PackageTree>`.
-->
<script lang="ts">
  import { searchView } from '@partcad/core'

  import Render from './Render.svelte'
  import { useRepositoryContext } from './store.svelte.js'

  const repository = useRepositoryContext()
</script>

<Render view={searchView(repository.current)} />
