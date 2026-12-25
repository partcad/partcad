<!-- A view of '@partcad/core', as Svelte's own elements. -->
<script lang="ts">
  import type { View, ViewElement } from '@partcad/core'
  import { classOf, isElement, isRegion, VOID } from '@partcad/core'

  import Region from './Region.svelte'
  import Self from './Render.svelte'
  import { classNamesAround } from './store.svelte.js'

  let { view }: { view: View } = $props()

  const classNames = classNamesAround()

  const styleOf = (style: Record<string, string>) =>
    Object.entries(style)
      .map(([name, value]) => `${name}: ${value}`)
      .join('; ')

  const attributesOf = (view: ViewElement) => ({
    ...view.attributes,
    ...view.control,
    class: classOf(view, classNames?.()),
    style: view.style && styleOf(view.style),
    ...Object.fromEntries(
      Object.entries(view.on).map(([name, handler]) => [`on${name}`, handler])
    )
  })

  const keyOf = (view: View, i: number) =>
    (isElement(view) || isRegion(view) ? view.key : undefined) ?? i
</script>

{#if Array.isArray(view)}
  {#each view as each, i (keyOf(each, i))}
    <Self view={each} />
  {/each}
{:else if isRegion(view)}
  {#key view.store}
    <Region region={view} />
  {/key}
{:else if isElement(view)}
  {#if VOID.has(view.tag)}
    <svelte:element this={view.tag} {...attributesOf(view)} />
  {:else}
    <svelte:element
      this={view.tag}
      {...attributesOf(view)}
      {@attach view.mount}
    >
      {#each view.children as child, i (i)}
        <Self view={child} />
      {/each}
    </svelte:element>
  {/if}
{:else if view !== null && view !== undefined && view !== false}
  {view}
{/if}
