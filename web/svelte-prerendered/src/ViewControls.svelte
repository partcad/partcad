<!--
  @component
  Where the camera looks from, the opacity, and the animation.
-->
<script lang="ts">
  import { viewControlsView } from '@partcad/core'

  import Render from './Render.svelte'
  import { useObjectContext, useStore } from './store.svelte.js'

  const object = useObjectContext()
  const state = useStore(() => object.current)
</script>

{#if state.current.model}
  <Render view={viewControlsView(state.current.model)} />
{/if}
