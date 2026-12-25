<!--
  @component
  Gives a repository to the components inside, and puts no element around them.
-->
<script lang="ts">
  import { giveClassNames, giveRepository } from './store.svelte.js'
  import type { RepositoryProviderProps } from './types.js'

  let { repository, classNames, children }: RepositoryProviderProps = $props()

  giveRepository({
    get current() {
      return repository
    }
  })
  giveClassNames(() => classNames)
</script>

{@render children?.()}
