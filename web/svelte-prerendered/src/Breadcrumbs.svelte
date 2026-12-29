<!--
  @component
  The packages above what is shown, each a link.
-->
<script lang="ts">
  import { breadcrumbsView } from '@partcad/core'

  import Render from './Render.svelte'
  import { useRepositoryContext } from './store.svelte.js'

  const repository = useRepositoryContext()
</script>

<Render view={breadcrumbsView(repository.current)} />
