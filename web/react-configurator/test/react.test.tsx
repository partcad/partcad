import { fireEvent, waitFor, within } from '@testing-library/dom'
import { StrictMode } from 'react'
import { flushSync } from 'react-dom'
import { createRoot, hydrateRoot } from 'react-dom/client'
import { renderToString } from 'react-dom/server'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { product, serve } from '../../testing/fixture'
import type { Order } from '../src'
import {
  BuyButton,
  Configurator,
  Options,
  Price,
  Stage,
  useConfiguratorContext,
  useStore
} from '../src'

const stage = vi.hoisted(() => ({
  missing: 0,
  update: vi.fn(),
  replace: vi.fn(async () => {}),
  dispose: vi.fn()
}))
const createStage = vi.hoisted(() => vi.fn(async () => stage))
vi.mock('../../core/dist/stage.js', () => ({ createStage }))

const errors = vi.spyOn(console, 'error')
let unmount = () => {}

beforeEach(() => {
  const files = ['s40', 'm40', 's50', 'm50'].map((name) => [
    `/hook/${name}.json`,
    { root: { name }, sizes: { cafe: 10 } }
  ])
  serve(Object.fromEntries(files))
})
afterEach(() => {
  unmount()
  document.body.replaceChildren()
  vi.unstubAllGlobals()
  expect(errors.mock.calls).toEqual([])
  vi.clearAllMocks()
})

const show = (element: React.ReactNode) => {
  const container = document.createElement('div')
  document.body.append(container)
  const root = createRoot(container)
  flushSync(() => root.render(<StrictMode>{element}</StrictMode>))
  unmount = () => flushSync(() => root.unmount())
  return { container, ...within(container) }
}

it('shows a product, its options and its price', async () => {
  const page = show(<Configurator product={product} />)
  page.getByRole('heading', { name: 'Wall hook' })
  page.getByText('A plate with a peg')
  page.getByText('How long the peg is')
  page.getByText('$12.50')
  const m = page.getByRole<HTMLInputElement>('radio', { name: 'M' })
  expect(m.checked).toBe(true)
  await waitFor(() => expect(stage.update).toHaveBeenCalled())
  expect(page.queryByText('Isometric')).toBeNull()
})

it('follows what is chosen, on one stage', async () => {
  const page = show(<Configurator product={product} />)
  await waitFor(() => expect(createStage).toHaveBeenCalled())
  const made = createStage.mock.calls.length
  fireEvent.click(page.getByRole('radio', { name: 'S' }))
  expect(page.getByText('$12.00').className).toContain('pc-price')
  const width = page.getByRole<HTMLInputElement>('slider', { name: 'Width' })
  fireEvent.change(width, { target: { value: '1' } })
  expect(width.getAttribute('aria-valuetext')).toBe('50')
  page.getByText('$13.00')
  await waitFor(() => expect(stage.replace).toHaveBeenCalled())
  expect(createStage).toHaveBeenCalledTimes(made)
})

it('says when a configuration cannot be had, and which values are to blame', () => {
  const page = show(<Configurator product={product} />)
  fireEvent.change(page.getByRole('slider'), { target: { value: '2' } })
  expect(page.getByText(/^Not available with/).className).toContain('pc-price')
  const choices = page.container.querySelectorAll('.pc-choice')
  expect(
    [...choices].map((each) => each.getAttribute('data-available'))
  ).toEqual(['false', 'false'])
  expect(
    page.container
      .querySelector('.pc-product-stage')
      ?.getAttribute('data-available')
  ).toBe('false')
})

it('cannot be bought yet', () => {
  const page = show(<Configurator product={product} />)
  const buy = page.getByRole<HTMLButtonElement>('button', { name: 'Buy' })
  expect(buy.disabled).toBe(true)
})

it('shows the product alone, and more of the view where the page asks for it', async () => {
  const seen = () =>
    vi.mocked(stage.update).mock.lastCall as unknown as [object]
  const plain = show(<Configurator product={product} />)
  await waitFor(() => expect(stage.update).toHaveBeenCalled())
  expect(seen()[0]).toMatchObject({ axes: false, animate: false })
  expect(plain.container.querySelector('.pc-view-controls')).toBeNull()
  unmount()
  stage.update.mockClear()
  const page = show(
    <Configurator
      product={product}
      title='Hook 1'
      view={{ controls: true, axes: true, from: 'X', opacity: 0.5 }}
    />
  )
  page.getByRole('heading', { name: 'Hook 1' })
  page.getByRole('button', { name: 'Isometric' })
  await waitFor(() => expect(stage.update).toHaveBeenCalled())
  expect(seen()[0]).toMatchObject({
    axes: true,
    opacity: 0.5,
    aim: { view: 'X' }
  })
})

it('buys what is chosen, once, and sends the visitor on', async () => {
  const assign = vi.fn()
  vi.stubGlobal('location', { href: 'https://shop.example/hook', assign })
  let answer = (_address: string) => {}
  const onBuy = vi.fn(
    (_order: Order) => new Promise<string>((resolve) => (answer = resolve))
  )
  const page = show(
    <Configurator product={product} onBuy={onBuy} buyLabel='Order it' />
  )
  fireEvent.click(page.getByRole('radio', { name: 'S' }))
  const buy = page.getByRole<HTMLButtonElement>('button', { name: 'Order it' })
  expect(buy.disabled).toBe(false)
  fireEvent.click(buy)
  expect(onBuy).toHaveBeenCalledExactlyOnceWith({
    product: '//shop:wall_hook',
    sku: 'wall_hook;size=S,width=40',
    title: 'Wall hook',
    description: 'Width: 40, Size: S',
    values: { width: 40, size: 'S' },
    price: 12,
    currency: 'USD'
  })
  await waitFor(() => expect(buy.getAttribute('aria-busy')).toBe('true'))
  fireEvent.click(buy)
  expect(onBuy).toHaveBeenCalledOnce()
  answer('/checkout?id=1')
  await waitFor(() =>
    expect(assign).toHaveBeenCalledWith('https://shop.example/checkout?id=1')
  )
  // The page is on its way out; 'Back' may bring it as it was.
  expect(buy.getAttribute('aria-busy')).toBe('true')
  fireEvent(window, new Event('pageshow'))
  await waitFor(() => expect(buy.textContent).toBe('Order it'))
})

it('says so when it cannot be bought, until something else is chosen', async () => {
  errors.mockImplementationOnce(() => {})
  const page = show(
    <Configurator
      product={product}
      onBuy={() => {
        throw new Error('a secret of the shop')
      }}
    />
  )
  fireEvent.click(page.getByRole('button', { name: 'Buy' }))
  const alert = await page.findByRole('alert')
  expect(alert.textContent).toBe('That did not work. Please try again.')
  expect(errors).toHaveBeenCalledOnce()
  errors.mockClear()
  fireEvent.click(page.getByRole('radio', { name: 'S' }))
  expect(page.queryByRole('alert')).toBeNull()
})

it('sells nothing that cannot be had', () => {
  const page = show(<Configurator product={product} onBuy={() => {}} />)
  fireEvent.change(page.getByRole('slider'), { target: { value: '2' } })
  const buy = page.getByRole<HTMLButtonElement>('button', { name: 'Buy' })
  expect(buy.disabled).toBe(true)
})

it('chooses yes or no with a box, and from many values with a list', () => {
  const colours = ['red', 'green', 'blue', 'black', 'white', 'grey', 'pink']
  const page = show(
    <Configurator
      product={{
        ...product,
        parameters: [
          { name: 'lit', type: 'bool', values: [false, true], default: 0 },
          { name: 'colour', type: 'string', values: colours, default: 0 }
        ],
        configurations: Array.from({ length: 14 }, (_, i) =>
          i === 8 ? null : { name: `lamp;${i}`, price: i }
        )
      }}
    />
  )
  fireEvent.click(page.getByRole('checkbox', { name: /Lit/ }))
  page.getByText('$7.00')
  const list = page.getByRole<HTMLSelectElement>('combobox', { name: 'Colour' })
  expect([...list.options].map(({ text }) => text).slice(0, 3)).toEqual([
    'red',
    'green (not available)',
    'blue'
  ])
  fireEvent.change(list, { target: { value: '2' } })
  page.getByText('$9.00')
})

it('says there is no price where nobody worked one out', () => {
  const page = show(
    <Configurator
      product={{
        ...product,
        parameters: [],
        configurations: [{ name: 'wall_hook' }]
      }}
    />
  )
  page.getByText('Price on request')
})

it('is laid out by the page, with its own components', () => {
  function Summary() {
    const { values } = useStore(useConfiguratorContext())
    return <output>{JSON.stringify(values)}</output>
  }
  const onBuy = vi.fn()
  const page = show(
    <Configurator product={product} values={{ size: 'S' }} onBuy={onBuy}>
      <Stage />
      <Options />
      <Price locale='de-DE' />
      <BuyButton />
      <Summary />
    </Configurator>
  )
  page.getByText('{"width":40,"size":"S"}')
  page.getByText('12,00 $')
  expect(page.queryByRole('heading')).toBeNull()
  fireEvent.click(page.getByRole('button', { name: 'Buy' }))
  expect(onBuy).toHaveBeenCalledOnce()
})

it('is made on a server, and taken over by the browser as it is', async () => {
  const element = <Configurator product={product} />
  const html = renderToString(element)
  expect(html).toContain('$12.50')
  const container = document.createElement('div')
  container.innerHTML = html
  document.body.append(container)
  const root = hydrateRoot(container, element)
  await waitFor(() => expect(stage.update).toHaveBeenCalled())
  flushSync(() => root.unmount())
  unmount = () => {}
})

it('tells who uses a piece on its own what it is missing', () => {
  expect(() => renderToString(<Price />)).toThrow('inside a <Configurator>')
})
