import { vi } from 'vitest'

import { contract, createStage } from '../../testing/contract'
import { content } from '../../testing/fixture'
import type { PartcadViewer } from '../src'
import '../src'

vi.mock('../../core/dist/stage.js', () => ({ createStage }))

const mount = (props: Partial<PartcadViewer>) => {
  const element = document.createElement('partcad-viewer')
  Object.assign(element, props)
  document.body.append(element)
  // The queries want an element, and take a shadow root for one.
  const container = element.renderRoot as unknown as HTMLElement
  return { container, unmount: () => element.remove() }
}

contract('Custom element', {
  repository: (props) =>
    mount({ basePath: '/repository', theme: 'dark', ...props }),
  model: () =>
    mount({ content, assetsUrl: '/', object: '//pub/std/metric:bolt' })
})
