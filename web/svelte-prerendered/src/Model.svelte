<!--
  @component
  The 3D view of one object on its own.
-->
<script lang="ts">
  import { objectModelView } from '@partcad/core'

  import Frame from './Frame.svelte'
  import Render from './Render.svelte'
  import { giveObject, useObject } from './store.svelte.js'
  import type { ModelProps } from './types.js'

  let {
    object,
    assetsUrl,
    theme,
    class: className,
    classNames,
    style,
    children
  }: ModelProps = $props()

  const store = useObject(() => ({ object, assetsUrl }))
  giveObject(store)
</script>

<Frame {theme} class={className} {classNames} {style}>
  {#if children}
    {@render children()}
  {:else}
    <Render view={objectModelView(store.current)} />
  {/if}
</Frame>
