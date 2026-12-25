import { vi } from 'vitest'
import type { Component } from 'vue'
import { createApp } from 'vue'

import { contract, createStage } from '../../testing/contract'
import { content } from '../../testing/fixture'
import { Model, Repository } from '../src'

vi.mock('../../core/dist/stage.js', () => ({ createStage }))

const mount = (component: Component, props: Record<string, unknown>) => {
  const container = document.createElement('div')
  document.body.append(container)
  const app = createApp(component, props)
  app.mount(container)
  return {
    container,
    unmount() {
      app.unmount()
      container.remove()
    }
  }
}

contract('Vue', {
  repository: (props) =>
    mount(Repository, { basePath: '/repository', theme: 'dark', ...props }),
  model: () =>
    mount(Model, {
      object: content.children!['/std']!.children!['/std/metric']!.parts!.bolt
    })
})
