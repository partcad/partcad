import type { Component } from 'svelte'
import { flushSync, mount, unmount } from 'svelte'
import { get } from 'svelte/store'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { createStore } from '@partcad/core'

import { content, serve } from '../../testing/fixture'
import { Repository, toReadable } from '../src'
import Headless from './Headless.svelte'
import { state } from './state.svelte'

let container: HTMLElement
let app: Record<string, unknown> | undefined

beforeEach(() => {
  serve({})
  container = document.createElement('div')
  document.body.append(container)
})

afterEach(async () => {
  if (app) await unmount(app)
  app = undefined
  container.remove()
  window.history.replaceState(null, '', '/')
  vi.unstubAllGlobals()
})

it('begins at the address it is given', () => {
  const props = {
    content,
    navigation: 'history',
    basePath: '/parts',
    initialLocation: '/parts/package/std/metric'
  }
  window.history.replaceState(null, '', '/parts/package/std/metric')
  app = mount(Repository as Component<object>, { target: container, props })
  flushSync()
  const html = container.innerHTML
  expect(html).toContain('A bolt')
  expect(html).toContain('href="/parts/part/std/metric:bolt"')
  container.querySelector<HTMLElement>('.pc-breadcrumbs a')!.click()
  flushSync()
  expect(container.querySelector('h2')!.textContent).toContain('//pub')
})

it('is put together by the page, and follows a router of its own', () => {
  const props = state({ location: '/package/std', navigate: vi.fn() })
  app = mount(Headless, { target: container, props })
  flushSync()
  expect(container.querySelector('.pc-root')).toBeNull()
  const card = container.querySelector<HTMLElement>('.pc-card')!
  expect(card.className).toBe('pc-card mine')
  expect(container.querySelector('h1')!.textContent).toBe('//pub/std')
  card.click()
  expect(props.navigate).toHaveBeenCalledWith('/package/std/metric', {
    replace: false
  })
  props.location = '/package/lego'
  flushSync()
  expect(container.querySelector('h1')!.textContent).toBe('//pub/lego')
})

it("is a store of Svelte's as well", () => {
  const store = createStore({ a: 1 })
  const told: number[] = []
  const end = toReadable(store).subscribe(({ a }) => told.push(a))
  store.set({ a: 2 })
  end()
  store.set({ a: 3 })
  expect(told).toEqual([1, 2])
  expect(get(toReadable(store))).toEqual({ a: 3 })
})
