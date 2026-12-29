import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { bolt, serve } from '../../testing/fixture'
import type { Details } from '../src'
import { createModel } from '../src'

const stage = vi.hoisted(() => ({
  missing: 0,
  update: vi.fn(),
  replace: vi.fn(async (_options: { tree: unknown }) => {}),
  dispose: vi.fn()
}))
const createStage = vi.hoisted(() =>
  vi.fn(async (_element: unknown, _options: { tree: unknown }) => stage)
)
vi.mock('../src/stage.js', () => ({ createStage }))

const tree = (name: string) => ({ root: { name }, sizes: { cafe: 10 } })
const other: Details = { ...bolt, name: 'nut', model: 'partcad/nut.json' }

beforeEach(() => {
  serve({
    '/partcad/bolt.part.tree.json': tree('bolt'),
    '/partcad/nut.json': tree('nut')
  })
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

const drawn = async () => {
  const model = createModel(bolt, (path) => path && `/${path}`)
  const end = model.subscribe(() => {})
  await vi.waitFor(() => expect(model.get().status).toBe('ready'))
  const detach = model.attach(document.createElement('div'))
  await vi.waitFor(() => expect(model.get().drawing.status).toBe('ready'))
  return { model, end, detach }
}

it('draws another object on the same stage, and shows the first until then', async () => {
  const { model, end, detach } = await drawn()
  let arrive = () => {}
  stage.replace.mockImplementationOnce(
    () => new Promise((resolve) => (arrive = () => resolve()))
  )
  model.setOpacity(0.5)
  model.show(other)
  expect(model.get()).toMatchObject({ status: 'ready', changing: true })
  await vi.waitFor(() => expect(stage.replace).toHaveBeenCalledOnce())
  expect(model.get().changing).toBe(true)
  arrive()
  await vi.waitFor(() => expect(model.get().changing).toBe(false))
  expect(model.get()).toMatchObject({ opacity: 0.5, tree: tree('nut') })
  expect(model.details.name).toBe('nut')
  expect(createStage).toHaveBeenCalledOnce()
  detach()
  end()
  expect(stage.dispose).toHaveBeenCalledOnce()
})

it('draws the last of several asked for in a row', async () => {
  const { model, end, detach } = await drawn()
  model.show(other)
  model.show(bolt)
  model.show(other)
  await vi.waitFor(() => expect(model.get().changing).toBe(false))
  expect(stage.replace.mock.lastCall![0].tree).toEqual(tree('nut'))
  detach()
  end()
})

it('begins as it was told, and turns for nobody who minds', async () => {
  const asset = (path?: string) => path && `/${path}`
  const view = { from: '-Y', opacity: 0.4, animate: true, axes: false } as const
  const model = createModel(bolt, asset, view)
  expect(model.get()).toMatchObject({
    aim: { view: '-Y' },
    opacity: 0.4,
    animate: true,
    axes: false
  })
  vi.stubGlobal('matchMedia', () => ({ matches: true }))
  const end = model.subscribe(() => {})
  await vi.waitFor(() => expect(model.get().status).toBe('ready'))
  const detach = model.attach(document.createElement('div'))
  expect(model.get().animate).toBe(false)
  // Asked for by the visitor, it does turn; and so it stays, on another stage as well.
  model.setAnimate(true)
  detach()
  model.attach(document.createElement('div'))()
  expect(model.get().animate).toBe(true)
  end()
})

it('changes without a stage, and before anybody looks', async () => {
  const model = createModel(bolt, (path) => path && `/${path}`)
  model.show(other)
  expect(fetch).not.toHaveBeenCalled()
  const end = model.subscribe(() => {})
  await vi.waitFor(() => expect(model.get().tree).toEqual(tree('nut')))
  model.show(bolt)
  await vi.waitFor(() => expect(model.get().tree).toEqual(tree('bolt')))
  expect(model.get().changing).toBe(false)
  end()
})

it('says so when the other cannot be loaded, and comes back from it', async () => {
  const { model, end, detach } = await drawn()
  model.show({ ...bolt, name: 'lost', model: 'partcad/lost.json' })
  await vi.waitFor(() => expect(model.get().status).toBe('failed'))
  expect(model.get().changing).toBe(false)
  detach()
  model.show(other)
  await vi.waitFor(() => expect(model.get().status).toBe('ready'))
  expect(model.get().message).toBeUndefined()
  end()
})
