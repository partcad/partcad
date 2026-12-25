import type { Repository } from '../src'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { bolt, content, serve } from '../../testing/fixture'
import { createObject, createRepository, createStore } from '../src'

const settled = () => new Promise((resolve) => setTimeout(resolve))
const shown = (repository: Repository) => {
  const { pkg, object } = repository.get()
  return pkg?.package ?? (object && `${object.pkg.package}:${object.name}`)
}

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState(null, '', '/')
})

describe('a store', () => {
  it('runs only while somebody follows it, and not again for a moment without', async () => {
    const stop = vi.fn()
    const start = vi.fn(() => stop)
    const store = createStore({ a: 1 }, start)
    expect(start).not.toHaveBeenCalled()
    store.subscribe(() => {})()
    const end = store.subscribe(() => {})
    await settled()
    expect(start).toHaveBeenCalledTimes(1)
    expect(stop).not.toHaveBeenCalled()
    end()
    end()
    await settled()
    expect(stop).toHaveBeenCalledTimes(1)
  })

  it('says nothing of what is no change', () => {
    const store = createStore({ a: 1 })
    const told = vi.fn()
    store.subscribe(told)
    const before = store.get()
    store.set({ a: 1 })
    expect(told).not.toHaveBeenCalled()
    expect(store.get()).toBe(before)
    store.set({ a: 2 })
    expect(told).toHaveBeenCalledTimes(1)
  })
})

describe('a repository', () => {
  it('shows no page before it knows the address, and reads none until it is followed', () => {
    window.history.replaceState(null, '', '/#/package/std')
    const repository = createRepository({ content })
    expect(repository.get().status).toBe('loading')
    expect(shown(repository)).toBeUndefined()
    repository.subscribe(() => {})
    expect(repository.get().status).toBe('ready')
    expect(shown(repository)).toBe('//pub/std')
  })

  it('is there at once for a server that says the address', () => {
    const repository = createRepository({
      content,
      navigation: 'history',
      basePath: '/parts/',
      initialLocation: '/parts/part/std/metric:bolt?tab=design/2d'
    })
    expect(repository.get()).toMatchObject({ status: 'ready' })
    expect(shown(repository)).toBe('//pub/std/metric:bolt')
    expect(repository.get().tab).toBe('design/2d')
  })

  it('keeps what it loaded of an object when only the tab changes', () => {
    const repository = createRepository({ content, navigation: 'memory' })
    repository.subscribe(() => {})
    repository.navigate('/part/std/metric:bolt')
    const { details } = repository.get()
    repository.openTab('design/2d')
    expect(repository.get().tab).toBe('design/2d')
    expect(repository.get().details).toBe(details)
    repository.navigate('/part/:top')
    expect(repository.get().details).not.toBe(details)
  })

  it('goes back and forth with the browser', async () => {
    window.history.replaceState(null, '', '/parts/package/std')
    const repository = createRepository({
      content,
      navigation: 'history',
      basePath: '/parts'
    })
    repository.subscribe(() => {})
    repository.navigate('/parts/package/lego')
    expect(window.location.pathname).toBe('/parts/package/lego')
    expect(shown(repository)).toBe('//pub/lego')
    window.history.back()
    await vi.waitFor(() => expect(shown(repository)).toBe('//pub/std'))
  })

  it('leaves the address to a router that has one', () => {
    const navigate = vi.fn()
    const at = (location: string) => ({ location, navigate })
    const repository = createRepository({
      content,
      navigation: at('/package/std')
    })
    expect(shown(repository)).toBe('//pub/std')
    repository.navigate('/package/lego')
    expect(navigate).toHaveBeenCalledWith('/package/lego', { replace: false })
    expect(shown(repository)).toBe('//pub/std')
    repository.follow(at('/package/lego'))
    expect(shown(repository)).toBe('//pub/lego')
  })
})

it('fetches an object once, and gives up when nobody waits for it', async () => {
  const fetched = serve({ '/files/partcad/bolt.part.json': bolt })
  const object = createObject({
    object: { data: 'partcad/bolt.part.json' },
    assetsUrl: '/files/'
  })
  object.subscribe(() => {})()
  await settled()
  expect(object.get().status).toBe('loading')
  object.subscribe(() => {})
  await vi.waitFor(() => expect(object.get().status).toBe('ready'))
  object.subscribe(() => {})
  expect(object.get()).toMatchObject({ defaultTab: 'design/3d' })
  expect(object.get().model?.get().status).toBe('loading')
  expect(fetched).toHaveBeenCalledTimes(2)
})
