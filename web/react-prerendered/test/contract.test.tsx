import { StrictMode } from 'react'
import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'
import { vi } from 'vitest'

import { contract, createStage } from '../../testing/contract'
import { content } from '../../testing/fixture'
import { Model, Repository } from '../src'

vi.mock('../../core/dist/stage.js', () => ({ createStage }))

const mount = (element: React.ReactNode) => {
  const container = document.createElement('div')
  document.body.append(container)
  const root = createRoot(container)
  flushSync(() => root.render(element))
  return {
    container,
    unmount() {
      flushSync(() => root.unmount())
      container.remove()
    }
  }
}

contract('React', {
  repository: (props) =>
    mount(<Repository basePath='/repository' theme='dark' {...props} />),
  model: () =>
    mount(
      <StrictMode>
        <Model
          object={
            content.children!['/std']!.children!['/std/metric']!.parts!.bolt!
          }
        />
      </StrictMode>
    )
})
