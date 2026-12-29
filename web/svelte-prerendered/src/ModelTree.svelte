<!--
  @component
  What the model is made of, with a box for each.
-->
<script lang="ts">
  import { modelTreeView } from '@partcad/core'

  import Render from './Render.svelte'
  import { useObjectContext, useStore } from './store.svelte.js'

  const object = useObjectContext()
  const state = useStore(() => object.current)
</script>

{#if state.current.model}
  <Render view={modelTreeView(state.current.model)} />
{/if}
