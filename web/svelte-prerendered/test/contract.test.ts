import type { Component } from 'svelte'
import { flushSync, mount as mountSvelte, unmount } from 'svelte'
import { vi } from 'vitest'

import { contract, createStage } from '../../testing/contract'
import { content } from '../../testing/fixture'
import { Model, Repository } from '../src'

vi.mock('../../core/dist/stage.js', () => ({ createStage }))

const mount = <P extends Record<string, unknown>>(
  component: Component<P>,
  props: P
) => {
  const target = document.createElement('div')
  document.body.append(target)
  const app = mountSvelte(component, { target, props })
  flushSync()
  return {
    container: target,
    async unmount() {
      await unmount(app)
      target.remove()
    }
  }
}

contract('Svelte', {
  repository: (props) =>
    mount(Repository as Component<object>, {
      basePath: '/repository',
      theme: 'dark',
      ...props
    }),
  model: () =>
    mount(Model as Component<object>, {
      object: content.children!['/std']!.children!['/std/metric']!.parts!.bolt
    })
})
