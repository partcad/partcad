<!-- A piece that follows a store of its own. -->
<script lang="ts">
  import type { Region } from '@partcad/core'

  import Render from './Render.svelte'
  import { useStore } from './store.svelte.js'

  let { region }: { region: Region } = $props()

  const state = useStore(() => region.store)
  const view = $derived.by(() => {
    // Read for Svelte to know that this is drawn again when it changes.
    void state.current
    return region.view()
  })
</script>

<Render {view} />
