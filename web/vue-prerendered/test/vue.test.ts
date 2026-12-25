import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { App, Component } from 'vue'
import {
  computed,
  createApp,
  createSSRApp,
  defineComponent,
  h,
  nextTick,
  reactive,
  shallowRef
} from 'vue'
import { renderToString } from 'vue/server-renderer'
import {
  createMemoryHistory,
  createRouter,
  RouterView,
  useRoute,
  useRouter
} from 'vue-router'

import { content, serve } from '../../testing/fixture'
import {
  Page,
  Repository,
  RepositoryProvider,
  useRepository,
  useStore
} from '../src'

let container: HTMLElement
let app: App | undefined
const warnings = vi.spyOn(console, 'warn')
const errors = vi.spyOn(console, 'error')

beforeEach(() => {
  serve({})
  container = document.createElement('div')
  document.body.append(container)
})

afterEach(() => {
  app?.unmount()
  app = undefined
  container.remove()
  window.history.replaceState(null, '', '/')
  vi.unstubAllGlobals()
  expect(warnings.mock.calls).toEqual([])
  expect(errors.mock.calls).toEqual([])
})

const show = (component: Component, make = createApp) => {
  app = make(component)
  app.mount(container)
}

const heading = () => container.querySelector('h2')?.textContent

it('is made on a server with its content in it, and taken over as it is', async () => {
  const page = () =>
    h(Repository, {
      content,
      navigation: 'history',
      basePath: '/parts',
      initialLocation: '/parts/package/std/metric'
    })
  const html = await renderToString(createSSRApp(page))
  expect(html).toContain('A bolt')
  expect(html).toContain('href="/parts/part/std/metric:bolt"')
  expect(fetch).not.toHaveBeenCalled()
  container.innerHTML = html
  window.history.replaceState(null, '', '/parts/package/std/metric')
  const card = container.querySelector('.pc-card')
  show(page, createSSRApp)
  await nextTick()
  expect(container.querySelector('.pc-card')).toBe(card)
  container.querySelector<HTMLElement>('.pc-breadcrumbs a')!.click()
  await nextTick()
  expect(heading()).toContain('//pub')
})

it('follows a router of the page, and other content', async () => {
  const push = vi.fn()
  // What 'useRoute()' answers changes in place.
  const route = reactive({ fullPath: '/parts/package/std' })
  const shown = shallowRef(content)
  show({
    setup: () => () =>
      h(Repository, {
        content: shown.value,
        basePath: '/parts',
        navigation: { location: route.fullPath, navigate: push }
      })
  })
  await nextTick()
  expect(heading()).toContain('std')
  container.querySelector<HTMLElement>('.pc-card')!.click()
  expect(push).toHaveBeenCalledWith('/parts/package/std/metric', {
    replace: false
  })
  route.fullPath = '/parts/package/lego'
  await nextTick()
  await nextTick()
  expect(heading()).toContain('lego')
  shown.value = { ...content, package: '//other' }
  route.fullPath = '/parts/package/'
  await nextTick()
  await nextTick()
  expect(heading()).toContain('//other')
})

describe('without the usual layout', () => {
  it('is put together by the page, with classes of its own', async () => {
    show({
      setup() {
        const repository = useRepository({ content, navigation: 'memory' })
        const state = useStore(repository)
        return () =>
          h(
            RepositoryProvider,
            { repository: repository.value, classNames: { card: 'mine' } },
            () => [h('h1', state.value.pkg?.package), h(Page)]
          )
      }
    })
    await nextTick()
    expect(container.querySelector('.pc-root')).toBeNull()
    const card = container.querySelector<HTMLElement>('.pc-card')!
    expect(card.className).toBe('pc-card mine')
    expect(container.querySelector('h1')!.textContent).toBe('//pub')
  })
})

it('goes where Vue Router does, the way the README says', async () => {
  const Packages = defineComponent(() => {
    const route = useRoute()
    const router = useRouter()
    const navigation = computed(() => ({
      location: route.fullPath,
      href: (to: string) => router.resolve(to).href,
      navigate: (to: string, { replace }: { replace: boolean }) =>
        void router[replace ? 'replace' : 'push'](to)
    }))
    return () =>
      h(Repository, {
        content,
        basePath: '/repository',
        navigation: navigation.value
      })
  })
  const router = createRouter({
    history: createMemoryHistory('/site/'),
    routes: [{ path: '/repository/:path(.*)*', component: Packages }]
  })
  await router.push('/repository/package/std')
  app = createApp(RouterView)
  app.use(router).mount(container)
  await vi.waitFor(() => expect(heading()).toBe('std Package'))

  // The first card is that of the package below it.
  const card = container.querySelector<HTMLAnchorElement>('a.pc-card')!
  expect(card.getAttribute('href')).toBe('/site/repository/package/std/metric')
  card.click()
  await vi.waitFor(() => expect(heading()).toBe('metric Package'))
  expect(router.currentRoute.value.path).toBe('/repository/package/std/metric')

  router.back()
  await vi.waitFor(() => expect(heading()).toBe('std Package'))
})
