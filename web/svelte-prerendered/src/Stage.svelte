<!--
  @component
  The drawing itself. It fills the element it is in, which has to have a height.
-->
<script lang="ts">
  import { stageView } from '@partcad/core'

  import Render from './Render.svelte'
  import { useObjectContext, useStore } from './store.svelte.js'

  const object = useObjectContext()
  const state = useStore(() => object.current)
</script>

{#if state.current.model}
  <Render view={stageView(state.current.model)} />
{/if}
