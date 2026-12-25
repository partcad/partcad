<script lang="ts">
  import type { Content } from '@partcad/core'
  import { Repository } from '@partcad/svelte-prerendered'

  import json from './partcad.json'

  const content = json as unknown as Content
</script>

<Repository {content} assetsUrl="." theme="dark" />
