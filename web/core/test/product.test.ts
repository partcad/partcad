// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest'

import { product } from '../../testing/fixture'
import type { Product } from '../src'
import { choicesOf, createConfigurator, formatPrice } from '../src'

afterEach(() => vi.unstubAllGlobals())

const made = (values?: Record<string, string | number | boolean>) =>
  createConfigurator({ product, values })

describe('a configurator', () => {
  it('begins with the defaults, and needs no browser for it', () => {
    const { status, values, configuration, model } = made().get()
    expect(status).toBe('ready')
    expect(values).toEqual({ width: 40, size: 'M' })
    expect(configuration?.price).toBe(12.5)
    expect(model?.details.model).toBe('hook/m40.json')
  })

  it('finds the configuration of every combination', () => {
    const configurator = made()
    const prices = [40, 50, 60].flatMap((width) =>
      ['S', 'M'].map((size) => {
        configurator.choose('width', width)
        configurator.choose('size', size)
        return configurator.get().configuration?.price
      })
    )
    expect(prices).toEqual([12, 12.5, 13, 13.5, undefined, undefined])
  })

  it('has none for what was left out or did not build, and keeps the last model', () => {
    const configurator = made()
    const { model } = configurator.get()
    configurator.choose('width', 60)
    expect(configurator.get().configuration).toBeUndefined()
    expect(configurator.get().model).toBe(model)
    expect(model!.details.model).toBe('hook/m40.json')
    configurator.choose('width', 50)
    expect(configurator.get().model).toBe(model)
    expect(model!.details.model).toBe('hook/m50.json')
  })

  it('takes the nearest number, and no other text', () => {
    const configurator = made()
    configurator.choose('width', 52.4)
    expect(configurator.get().values.width).toBe(50)
    configurator.choose('width', '')
    configurator.choose('width', 'wide')
    configurator.choose('size', 'XXL')
    configurator.choose('colour', 'red')
    expect(configurator.get().values).toEqual({ width: 50, size: 'M' })
  })

  it('begins with what was asked for', () => {
    expect(made({ size: 'S', width: '50' }).get().values).toEqual({
      width: 50,
      size: 'S'
    })
  })

  it('begins with something that can be had', () => {
    expect(made({ width: 60 }).get().values).toEqual({ width: 40, size: 'S' })
    const none = createConfigurator({
      product: { ...product, configurations: Array(6).fill(null) }
    }).get()
    expect(none.model).toBeUndefined()
    expect(none.values).toEqual({ width: 40, size: 'M' })
  })

  it('says which values go with the others', () => {
    const configurator = made()
    const available = (name: string) =>
      choicesOf(configurator.get(), name).map((choice) => choice.available)
    expect(available('width')).toEqual([true, true, false])
    expect(available('size')).toEqual([true, true])
    expect(choicesOf(configurator.get(), 'colour')).toEqual([])
  })

  it('shows a product with nothing to choose', () => {
    const { configuration, values } = createConfigurator({
      product: {
        ...product,
        parameters: [],
        configurations: [{ name: 'wall_hook', price: 3 }]
      }
    }).get()
    expect(configuration?.price).toBe(3)
    expect(values).toEqual({})
  })

  it('begins its 3D view as the page says, and with nothing around it', () => {
    const { model } = made().get()
    expect(model!.get()).toMatchObject({
      axes: false,
      animate: false,
      opacity: 1,
      aim: { view: 'Isometric' }
    })
    const unset = createConfigurator({ product, view: { axes: undefined } })
    expect(unset.get().model!.get().axes).toBe(false)
    const view = { axes: true, from: [1, -2, 0.5] as [number, number, number] }
    const other = createConfigurator({ product, view }).get().model!
    expect(other.get()).toMatchObject({ axes: true, aim: { view: view.from } })
  })

  it('refuses what another version made', () => {
    const other = { ...product, format: 99 }
    expect(createConfigurator({ product: other }).get().status).toBe(
      'incompatible'
    )
    expect(createConfigurator({}).get().status).toBe('failed')
  })

  it('fetches its product once somebody looks, and finds its files beside it', async () => {
    const fetched = vi.fn(async () => ({
      ok: true,
      json: async (): Promise<Product> => product
    }))
    vi.stubGlobal('fetch', fetched)
    const configurator = createConfigurator({ src: '/shop/hook.json' })
    expect(fetched).not.toHaveBeenCalled()
    const end = configurator.subscribe(() => {})
    await vi.waitFor(() => expect(configurator.get().status).toBe('ready'))
    expect(configurator.asset('hook/m40.json')).toBe('/shop/hook/m40.json')
    end()
  })
})

it('writes a price the same way everywhere', () => {
  expect(formatPrice(1234.5, 'USD')).toBe('$1,234.50')
  expect(formatPrice(12, 'EUR', 'de-DE')).toBe('12,00\u00a0€')
  expect(formatPrice(1200, 'JPY')).toBe('¥1,200')
})
