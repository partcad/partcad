import { svelte } from '@sveltejs/vite-plugin-svelte'
import { defineConfig } from 'vitest/config'

// Each package on its own, on the built '@partcad/core': what is published.
const project = (name, { test = {}, ...options } = {}) => ({
  ...options,
  test: {
    name,
    root: name,
    environment: 'jsdom',
    include: ['test/**/*.test.{ts,tsx}'],
    ...test
  }
})

export default defineConfig({
  test: {
    projects: [
      project('core'),
      project('react-prerendered'),
      project('react-configurator'),
      project('vue-prerendered'),
      project('svelte-prerendered', {
        plugins: [svelte({ configFile: false })],
        resolve: { conditions: ['browser'] },
        test: { exclude: ['test/ssr.test.ts'] }
      }),
      // Svelte's own compiler makes something else for a server.
      project('svelte-prerendered', {
        plugins: [svelte({ configFile: false })],
        test: {
          name: 'svelte-prerendered (server)',
          environment: 'node',
          include: ['test/ssr.test.ts']
        }
      }),
      project('elements'),
      project('scripts', { test: { environment: 'node' } })
    ]
  }
})
