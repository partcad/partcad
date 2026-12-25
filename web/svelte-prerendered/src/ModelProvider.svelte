<!--
  @component
  Gives an object to the components of a 3D view inside, and puts no element around them.
-->
<script lang="ts">
  import { giveClassNames, giveObject } from './store.svelte.js'
  import type { ModelProviderProps } from './types.js'

  let { object, classNames, children }: ModelProviderProps = $props()

  giveObject({
    get current() {
      return object
    }
  })
  giveClassNames(() => classNames)
</script>

{@render children?.()}
