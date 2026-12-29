<script setup lang="ts">
import type { Content } from '@partcad/core'
import { Repository } from '@partcad/vue-prerendered'

import json from './partcad.json'

const content = json as unknown as Content
</script>

<template>
  <Repository :content="content" assets-url="." />
</template>
