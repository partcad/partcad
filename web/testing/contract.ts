// What a visitor sees and does, the same whichever package draws it. Each of
// them runs this on its own components, so that none can come to differ.
import type { Content, Details } from '@partcad/core'
import { IDE_URL } from '@partcad/core'
import { fireEvent, waitFor, within } from '@testing-library/dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { bolt, content, serve } from './fixture'

export interface Mounted {
  /** The element everything is in: a shadow root's own, for a custom element. */
  container: HTMLElement
  unmount(): void | Promise<void>
}

export interface Adapter {
  /** Put `<Repository>` on the page, below '/repository' in the address bar's hash. */
  repository(props: { content?: Content; src?: string }): Mounted
  /** Put the 3D view of the bolt of `content` on the page, alone. */
  model(): Mounted
}

// jsdom draws nothing. What is around the stage is tested here, and the stage in
// a browser: 'scripts/smoke.mjs'.
export const stage = {
  update: vi.fn(),
  dispose: vi.fn()
}
export const createStage = vi.fn(
  async (element: HTMLElement, options: { onProgress(b: number): void }) => {
    element.append(document.createElement('canvas'))
    options.onProgress(1048576)
    return { missing: 1, ...stage }
  }
)

export function contract(name: string, adapter: Adapter) {
  describe(name, () => {
    let mounted: Mounted | undefined
    const errors = vi.spyOn(console, 'error')
    const warnings = vi.spyOn(console, 'warn')

    afterEach(async () => {
      await mounted?.unmount()
      mounted = undefined
      window.history.replaceState(null, '', '/')
      vi.unstubAllGlobals()
      // A framework says there what it was given wrong.
      expect(errors.mock.calls).toEqual([])
      expect(warnings.mock.calls).toEqual([])
      vi.clearAllMocks()
    })

    const open = (path: string, props: object = { content }) => {
      window.history.replaceState(null, '', `/#${path}`)
      mounted = adapter.repository(props)
      return within(mounted.container)
    }

    const openBolt = async (details: Details = bolt, query = '') => {
      serve({
        '/partcad/bolt.part.json': details,
        '/partcad/bolt.part.tree.json': {
          root: { name: '//pub/std/metric:bolt', ports: [{ name: 'top' }] },
          sizes: { cafe: 1048576 }
        }
      })
      const screen = open(`/repository/part/std/metric:bolt${query}`)
      await screen.findByRole('tab', { name: 'Operations' })
      return screen
    }

    type Screen = ReturnType<typeof open>

    const tab = async (screen: Screen, name: string) => {
      fireEvent.click(await screen.findByRole('tab', { name }))
      await waitFor(() => {
        const found = screen.getByRole('tab', { name })
        expect(found.getAttribute('aria-selected')).toBe('true')
      })
    }

    const expectUnsupported = async (screen: Screen) => {
      const note = await screen.findByRole('note')
      expect(note.textContent?.replace(/\s+/g, ' ')).toContain(
        'Not supported in PartCAD Web yet, use PartCAD IDE'
      )
      const link = within(note).getByRole('link', { name: 'PartCAD IDE' })
      expect(link.getAttribute('href')).toBe(IDE_URL)
    }

    it('lists what is in a package, and leads to it', async () => {
      serve({})
      const screen = open('/repository/package/std/metric')
      await screen.findByRole('heading', { name: /^Assemblies/ })
      const page = within(screen.getByRole('article'))
      const link = page.getByRole('link', { name: /A bolt/ })
      expect(link.getAttribute('href')).toBe(
        '#/repository/part/std/metric:bolt'
      )
      fireEvent.click(link)
      await screen.findByRole('heading', { name: /^bolt/ })
      expect(window.location.hash).toBe('#/repository/part/std/metric:bolt')
    })

    it('shows the picture of a package, or a place for one', async () => {
      const screen = open('/repository/')
      await screen.findByRole('heading', { name: /^Packages/ })
      const [lego, std] = ['lego', 'std'].map((name) =>
        within(screen.getByRole('article'))
          .getByRole('link', { name })
          .querySelector('.pc-cover')!
      )
      expect(std!.querySelector('img')!.getAttribute('src')).toBe(
        '/partcad/std.svg'
      )
      expect(std!.hasAttribute('data-empty')).toBe(false)
      expect(lego!.querySelector('img')).toBeNull()
      expect(lego!.hasAttribute('data-empty')).toBe(true)
    })

    it('leaves a click for a new tab to the browser', async () => {
      const screen = open('/repository/package/std/metric')
      await screen.findByRole('heading', { name: /^Assemblies/ })
      const page = within(screen.getByRole('article'))
      const link = page.getByRole('link', { name: /A bolt/ })
      // jsdom would follow it.
      link.parentElement!.addEventListener('click', (e) => e.preventDefault())
      fireEvent.click(link, { ctrlKey: true })
      expect(window.location.hash).toBe('#/repository/package/std/metric')
    })

    it('follows the address bar', async () => {
      const screen = open('/repository/package/std')
      await screen.findByRole('heading', { name: /^std/ })
      window.location.hash = '#/repository/package/std/metric'
      await screen.findByRole('heading', { name: /^metric/ })
    })

    it('shows the revision of a package, and no other', async () => {
      const screen = open('/repository/package/std/metric')
      await tab(screen, 'Operations')
      expect(screen.getByText('cafe')).toBeTruthy()
      await expectUnsupported(screen)
      expect(window.location.hash).toContain('?tab=operations/all')
    })

    it('describes an external repository, lists nothing of it and asks it nothing', async () => {
      const fetched = serve({})
      const screen = open('/repository/package/lego/ldraw')
      await screen.findByText('The parts library')
      expect(screen.getByText('//pub/lego:ldraw_repo')).toBeTruthy()
      expect(screen.queryByRole('tab')).toBeNull()
      const row = screen.getByRole('link', { current: 'page' })
      expect(within(row.parentElement!).queryByRole('button')).toBeNull()
      expect(fetched).not.toHaveBeenCalled()
      await expectUnsupported(screen)
    })

    it('opens and closes a package of the tree', async () => {
      const screen = open('/repository/')
      const twist = await screen.findByRole('button', { name: 'Expand std' })
      expect(screen.queryByRole('link', { name: /◆|^metric/ })).toBeNull()
      fireEvent.click(twist)
      const close = await screen.findByRole('button', { name: 'Collapse std' })
      expect(close.getAttribute('aria-expanded')).toBe('true')
      fireEvent.click(close)
      await screen.findByRole('button', { name: 'Expand std' })
    })

    it('opens an object in 3D, and draws it once', async () => {
      const screen = await openBolt()
      const drawn = screen.getByRole('tab', { name: '3D' })
      expect(drawn.getAttribute('aria-selected')).toBe('true')
      await screen.findByText(/1 of 1 shapes could not be loaded/)
      expect(mounted!.container.querySelectorAll('canvas')).toHaveLength(1)
      expect(createStage).toHaveBeenCalledTimes(1)
      expect(createStage.mock.calls[0]![1]).toMatchObject({
        geometryUrl: '/partcad/geometry'
      })
    })

    it('tells the stage what to show, and takes it down with the tab', async () => {
      const screen = await openBolt()
      await screen.findByText(/could not be loaded/)
      fireEvent.click(screen.getByLabelText('Ports'))
      const slider = screen.getByLabelText('Opacity') as HTMLInputElement
      fireEvent.input(slider, { target: { value: '0.5' } })
      fireEvent.click(screen.getByRole('button', { name: '-X' }))
      await waitFor(() =>
        expect(stage.update.mock.lastCall![0]).toMatchObject({
          ports: true,
          opacity: 0.5,
          aim: { view: '-X' }
        })
      )
      const port = screen.getByLabelText(/top/) as HTMLInputElement
      expect(port.checked).toBe(true)
      expect(stage.dispose).not.toHaveBeenCalled()
      await tab(screen, 'Operations')
      await waitFor(() => expect(stage.dispose).toHaveBeenCalledTimes(1))
      // Back again, it is as the visitor left it.
      await tab(screen, 'Design')
      await waitFor(() => expect(createStage).toHaveBeenCalledTimes(2))
      const ports = screen.getByLabelText('Ports') as HTMLInputElement
      expect(ports.checked).toBe(true)
    })

    it('renders nothing with other parameters', async () => {
      const screen = await openBolt()
      const apply = (await screen.findByRole('button', {
        name: 'Apply'
      })) as HTMLButtonElement
      expect(apply.disabled).toBe(true)
      const length = screen.getByLabelText('length') as HTMLInputElement
      const head = screen.getByLabelText('head') as HTMLSelectElement
      expect([length.value, head.value]).toEqual(['10', 'hex'])
      fireEvent.input(length, { target: { value: '12' } })
      fireEvent.change(head, { target: { value: 'socket' } })
      await waitFor(() => expect(apply.disabled).toBe(false))
      expect(screen.queryByRole('note')).toBeNull()
      fireEvent.click(apply)
      await expectUnsupported(screen)
      fireEvent.click(screen.getByRole('button', { name: 'Reset' }))
      await waitFor(() => expect(screen.queryByRole('note')).toBeNull())
      expect([length.value, head.value]).toEqual(['10', 'hex'])
    })

    it('has no Qualification tab without a receipt', async () => {
      const screen = await openBolt()
      expect(screen.queryByRole('tab', { name: 'Qualification' })).toBeNull()
    })

    it('shows what a receipt recorded, and that it is out of date', async () => {
      const screen = await openBolt({
        ...bolt,
        qualification: {
          file: 'partcad-qual.yaml',
          current: false,
          tests: [
            { name: 'cad', title: 'CAD', subtype: 'basic', verdict: 'failed' }
          ]
        }
      })
      await tab(screen, 'Qualification')
      expect(screen.getByText('Failed')).toBeTruthy()
      expect(screen.getByRole('alert').textContent).toContain('has changed')
    })

    it('sends other revisions to the IDE, and references where they lead', async () => {
      const screen = await openBolt()
      await tab(screen, 'Operations')
      await expectUnsupported(screen)
      await tab(screen, 'Impact')
      await expectUnsupported(screen)
      await tab(screen, 'Dependencies')
      const link = screen.getByRole('link', { name: '//pub/lego/ldraw:3001' })
      expect(link.getAttribute('href')).toBe('#/repository/package/lego/ldraw')
      await tab(screen, 'Used By')
      fireEvent.click(
        screen.getByRole('link', { name: '//pub/std/metric:bolted' })
      )
      await screen.findByRole('heading', { name: /^bolted/ })
    })

    it('opens the tab an address asks for, and moves between them by key', async () => {
      const screen = await openBolt(bolt, '?tab=operations/usedby')
      const used = screen.getByRole('tab', { name: 'Used By' })
      expect(used.getAttribute('aria-selected')).toBe('true')
      expect(used.tabIndex).toBe(0)
      fireEvent.keyDown(used, { key: 'ArrowRight' })
      await waitFor(() => {
        const impact = screen.getByRole('tab', { name: 'Impact' })
        expect(impact.getAttribute('aria-selected')).toBe('true')
        const { activeElement } = impact.getRootNode() as Document
        expect(activeElement).toBe(impact)
      })
    })

    it('says when an object cannot be loaded, and when there is none', async () => {
      serve({})
      const screen = open('/repository/part/std/metric:bolt')
      await screen.findByText(/cannot be loaded: HTTP 404/)
      window.location.hash = '#/repository/part/std/metric:gone'
      const alert = await screen.findByRole('alert')
      expect(alert.textContent).toContain('no part')
    })

    it('finds what is searched for', async () => {
      const screen = open('/repository/')
      const box = (await screen.findByRole('searchbox')) as HTMLInputElement
      fireEvent.input(box, { target: { value: 'bolt' } })
      await screen.findByText('2 found')
      fireEvent.input(box, { target: { value: '' } })
      await waitFor(() => expect(screen.queryByText('2 found')).toBeNull())
    })

    it('refuses the content of another version', async () => {
      const other = { name: '/', package: '//pub', children: {} } as never
      const screen = open('/repository/', { content: other })
      const alert = await screen.findByRole('alert')
      expect(alert.textContent).toContain('prerender.py')
    })

    it('fetches its content, whose addresses are relative to where it was', async () => {
      const fetched = serve({ '/site/partcad.json': content })
      const screen = open('/repository/part/std/metric:bolt', {
        src: '/site/partcad.json'
      })
      await screen.findByText(/cannot be loaded: HTTP 404/)
      expect(fetched.mock.calls.map(([url]) => url)).toEqual([
        '/site/partcad.json',
        '/site/partcad/bolt.part.json'
      ])
    })

    it('shows one object on its own', async () => {
      serve({
        '/partcad/bolt.part.json': bolt,
        '/partcad/bolt.part.tree.json': { root: { label: 'bolt' }, sizes: {} }
      })
      mounted = adapter.model()
      const screen = within(mounted.container)
      await screen.findByRole('list', { name: 'Model tree' })
      expect(screen.queryByRole('tab')).toBeNull()
      expect(screen.getByLabelText('length')).toBeTruthy()
    })
  })
}
