<!--
  @component
  The parameters of the object, where it has any.
-->
<script lang="ts">
  import { parametersView } from '@partcad/core'

  import Render from './Render.svelte'
  import { useObjectContext, useStore } from './store.svelte.js'

  const object = useObjectContext()
  const state = useStore(() => object.current)
</script>

{#if state.current.model}
  <Render view={parametersView(state.current.model)} />
{/if}
