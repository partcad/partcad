<!--
  @component
  A browser of the packages `prerender.py` exported.
-->
<script lang="ts">
  import { repositoryView } from '@partcad/core'

  import Frame from './Frame.svelte'
  import Render from './Render.svelte'
  import { giveRepository, useRepository } from './store.svelte.js'
  import type { RepositoryProps } from './types.js'

  let {
    theme,
    class: className,
    classNames,
    style,
    children,
    ...options
  }: RepositoryProps = $props()

  const repository = useRepository(() => options)
  giveRepository(repository)
</script>

<Frame {theme} class={className} {classNames} {style}>
  {#if children}
    {@render children()}
  {:else}
    <Render view={repositoryView(repository.current)} />
  {/if}
</Frame>
