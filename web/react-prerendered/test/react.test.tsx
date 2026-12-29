import { act, StrictMode } from 'react'
import { createRoot, hydrateRoot } from 'react-dom/client'
import { renderToString } from 'react-dom/server'
import {
  createMemoryRouter,
  HashRouter,
  Route,
  RouterProvider,
  Routes
} from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { content, serve } from '../../testing/fixture'
import {
  PackageTree,
  Page,
  Repository,
  RepositoryProvider,
  Search,
  useRepository,
  useStore
} from '../src'
import { Repository as NextRepository } from '../src/next'
import { Repository as RouterRepository } from '../src/react-router'

const next = vi.hoisted(() => ({
  pathname: '/parts/package/std',
  query: '',
  router: { push: vi.fn(), replace: vi.fn() }
}))
vi.mock('next/navigation.js', () => ({
  usePathname: () => next.pathname,
  useRouter: () => next.router,
  useSearchParams: () => new URLSearchParams(next.query)
}))

let container: HTMLElement
let unmount: (() => void) | undefined

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  serve({})
  container = document.createElement('div')
  document.body.append(container)
})

afterEach(async () => {
  await act(async () => unmount?.())
  unmount = undefined
  container.remove()
  window.history.replaceState(null, '', '/')
  vi.unstubAllGlobals()
})

const show = (element: React.ReactNode) =>
  act(async () => {
    const root = createRoot(container)
    unmount = () => root.unmount()
    root.render(<StrictMode>{element}</StrictMode>)
  })

const heading = () => container.querySelector('h2')?.textContent
const click = (selector: string) =>
  act(async () => container.querySelector<HTMLElement>(selector)!.click())

describe('a page made on a server', () => {
  const page = (
    <Repository
      content={content}
      navigation='history'
      basePath='/parts'
      initialLocation='/parts/package/std/metric'
    />
  )

  it('has its content in it, and is taken over as it is', async () => {
    const html = renderToString(page)
    expect(html).toContain('A bolt')
    expect(html).toContain('href="/parts/part/std/metric:bolt"')
    expect(fetch).not.toHaveBeenCalled()
    container.innerHTML = html
    window.history.replaceState(null, '', '/parts/package/std/metric')
    const errors = vi.fn()
    const link = container.querySelector('.pc-card')
    await act(async () => {
      const root = hydrateRoot(container, page, { onRecoverableError: errors })
      unmount = () => root.unmount()
    })
    expect(errors).not.toHaveBeenCalled()
    expect(container.querySelector('.pc-card')).toBe(link)
    await click('.pc-breadcrumbs a')
    expect(heading()).toContain('//pub')
  })
})

describe('with React Router', () => {
  it('has the address of the router, and what the router puts before it', async () => {
    window.history.replaceState(null, '', '/#/repository/package/std/metric')
    await show(
      <HashRouter>
        <Routes>
          <Route
            path='/repository/*'
            element={
              <RouterRepository content={content} basePath='/repository' />
            }
          />
        </Routes>
      </HashRouter>
    )
    expect(heading()).toContain('metric')
    const card = container.querySelector('.pc-card')!
    expect(card.getAttribute('href')).toBe(
      '#/repository/assembly/std/metric:bolted'
    )
    await click('.pc-card')
    expect(window.location.hash).toBe('#/repository/assembly/std/metric:bolted')
    expect(heading()).toContain('bolted')
  })

  it('follows where the router goes', async () => {
    const router = createMemoryRouter(
      [
        {
          path: '/repository/*',
          element: <RouterRepository content={content} basePath='/repository' />
        }
      ],
      { basename: '/site', initialEntries: ['/site/repository/package/std'] }
    )
    await show(<RouterProvider router={router} />)
    expect(container.querySelector('.pc-card')!.getAttribute('href')).toBe(
      '/site/repository/package/std/metric'
    )
    await act(() => router.navigate('/repository/package/lego'))
    expect(heading()).toContain('lego')
  })
})

describe('with Next.js', () => {
  it('has the address of the page, and goes on through its router', async () => {
    const page = <NextRepository content={content} basePath='/parts' />
    await show(page)
    expect(heading()).toContain('std')
    await click('.pc-card')
    expect(next.router.push).toHaveBeenCalledWith('/parts/package/std/metric', {
      scroll: false
    })
    await click('[role=tab][aria-selected=false]')
    expect(next.router.replace).toHaveBeenCalledWith(
      '/parts/package/std?tab=operations/all',
      { scroll: false }
    )
  })
})

describe('without the usual layout', () => {
  it('is put together by the page, with no look and with classes of its own', async () => {
    function Mine() {
      const repository = useRepository({ content, navigation: 'memory' })
      const { pkg } = useStore(repository)
      return (
        <RepositoryProvider
          repository={repository}
          classNames={{ card: 'mine' }}
        >
          <h1>{pkg?.package}</h1>
          <Search />
          <Page />
        </RepositoryProvider>
      )
    }
    await show(<Mine />)
    expect(container.querySelector('.pc-root')).toBeNull()
    expect(container.querySelector('.pc-tree')).toBeNull()
    expect(container.querySelector('.pc-card')!.className).toBe('pc-card mine')
    await click('.pc-card[href="#"]:last-child')
    expect(container.querySelector('h1')!.textContent).not.toBe('//pub')
  })

  it('says so when a piece is left without a repository', () => {
    expect(() => renderToString(<PackageTree />)).toThrow('<Repository>')
  })
})
