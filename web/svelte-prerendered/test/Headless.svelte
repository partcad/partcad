<script lang="ts">
  import { Page, RepositoryProvider, useRepository, useStore } from '../src'
  import { content } from '../../testing/fixture'

  let {
    location,
    navigate
  }: {
    location: string
    navigate: (to: string) => void
  } = $props()

  const repository = useRepository(() => ({
    content,
    navigation: { location, navigate }
  }))
  const state = useStore(() => repository.current)
</script>

<RepositoryProvider
  repository={repository.current}
  classNames={{ card: 'mine' }}
>
  <h1>{state.current.pkg?.package}</h1>
  <Page />
</RepositoryProvider>
