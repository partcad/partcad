<!--
  @component
  The outermost element, `pc-root`: what the stylesheet and its variables hold on to.
-->
<script lang="ts">
  import { classNamesAround, giveClassNames } from './store.svelte.js'
  import type { FrameProps } from './types.js'

  let {
    theme,
    class: className,
    classNames,
    style,
    children
  }: FrameProps = $props()

  const outer = classNamesAround()
  giveClassNames(() => classNames ?? outer?.())
</script>

<div class={['pc-root', className]} data-theme={theme} {style}>
  <div class="pc-frame">{@render children?.()}</div>
</div>
