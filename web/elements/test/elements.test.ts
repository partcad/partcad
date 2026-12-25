import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { content, serve } from '../../testing/fixture'
import type { NavigateDetail, PartcadViewer } from '../src'
import '../src'

let element: PartcadViewer

beforeEach(() => {
  serve({ 'http://x/site/partcad.json': content })
})

afterEach(() => {
  element.remove()
  document.body.replaceChildren()
  window.history.replaceState(null, '', '/')
  vi.unstubAllGlobals()
})

const show = async (html: string) => {
  document.body.innerHTML = html
  element = document.querySelector('partcad-viewer')!
  await vi.waitFor(() => {
    expect(text()).toMatch(/\S/)
    expect(text()).not.toMatch(/Loading/)
  })
}
const text = () => element.shadowRoot!.textContent!.replace(/\s+/g, ' ')
const find = (selector: string) =>
  element.shadowRoot!.querySelector<HTMLElement>(selector)

it('takes an attribute and nothing else to show packages', async () => {
  await show(
    '<partcad-viewer src="http://x/site/partcad.json"></partcad-viewer>'
  )
  expect(find('h2')!.textContent).toContain('//pub')
  // What a page can style: every part by its name, and nothing by accident.
  expect(find('[part=card]')!.className).toBe('pc-card')
  expect(element.shadowRoot!.adoptedStyleSheets.length).toBeGreaterThan(0)
  expect(document.querySelector('.pc-root')).toBeNull()
})

it('says where it goes', async () => {
  await show(
    '<partcad-viewer src="http://x/site/partcad.json"></partcad-viewer>'
  )
  const told: NavigateDetail[] = []
  document.addEventListener('partcad-navigate', ({ detail }) =>
    told.push(detail)
  )
  find('[part=card]')!.click()
  expect(told.map(({ location }) => location)).toEqual(['/part/:top'])
  expect(told[0]!.target).toMatchObject({ kind: 'part', name: 'top' })
  expect(window.location.hash).toBe('#/part/:top')
})

it('shows one object by its name, or that there is none', async () => {
  await show(
    '<partcad-viewer src="http://x/site/partcad.json" object="//pub/std/metric:gone"></partcad-viewer>'
  )
  expect(text()).toContain('There is no object //pub/std/metric:gone here.')
  element.object = '//pub/std/metric:bolt'
  await vi.waitFor(() =>
    expect(fetch).toHaveBeenCalledWith(
      'http://x/site/partcad/bolt.part.json',
      expect.anything()
    )
  )
})

it('goes on after it was moved to another place of the page', async () => {
  await show(
    '<partcad-viewer src="http://x/site/partcad.json"></partcad-viewer>'
  )
  const place = document.createElement('main')
  document.body.append(place)
  element.remove()
  await new Promise((resolve) => setTimeout(resolve))
  window.location.hash = '#/package/lego'
  place.append(element)
  await vi.waitFor(() => expect(find('h2')!.textContent).toContain('lego'))
})

it('says what is missing', async () => {
  await show('<partcad-viewer></partcad-viewer>')
  expect(text()).toContain('Say what to show')
})
