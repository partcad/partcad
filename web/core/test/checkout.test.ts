// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { product } from '../../testing/fixture'
import type { Order, Product } from '../src'
import {
  checkoutAt,
  checkoutLinks,
  createConfigurator,
  orderOf,
  paypalPurchaseUnit,
  shopifyCart,
  squareLineItem,
  stripeLineItem,
  wooCommerceCart
} from '../src'

const sku = 'wall_hook;size=M,width=50'
const order = orderOf(product, { size: 'M', width: 50 })
const costing = (price: number, currency: string): Order => ({
  ...order,
  price,
  currency
})

afterEach(() => vi.unstubAllGlobals())

describe('an order', () => {
  it('has the price the product has for it, whatever else it was sent', () => {
    const sent = { size: 'M', width: '50', price: 0.01, currency: 'JPY' }
    expect(orderOf(product, sent)).toEqual({
      product: '//shop:wall_hook',
      sku,
      title: 'Wall hook',
      description: 'Width: 50, Size: M',
      values: { width: 50, size: 'M' },
      price: 13.5,
      currency: 'USD'
    })
  })

  it.each([
    ['nothing', undefined],
    ['null', null],
    ['text', 'size=M'],
    ['a value missing', { size: 'M' }],
    ['a value nobody offers', { size: 'M', width: 51 }],
    ['a list', { size: ['M'], width: 50 }],
    ['what was left out', { size: 'S', width: 60 }],
    ['what does not build', { size: 'M', width: 60 }]
  ])('is not made of %s', (_, values) => {
    expect(() => orderOf(product, values)).toThrow('//shop:wall_hook')
  })

  it('is called what the product is', () => {
    const plain: Product = {
      ...product,
      title: 'Hook No. 1',
      parameters: [],
      configurations: [{ name: 'wall_hook' }]
    }
    expect(orderOf(plain, {})).toEqual({
      product: '//shop:wall_hook',
      sku: 'wall_hook',
      title: 'Hook No. 1',
      values: {}
    })
  })
})

describe('what a service is told', () => {
  it('is what Stripe takes', () => {
    expect(stripeLineItem(order)).toEqual({
      quantity: 1,
      price_data: {
        currency: 'usd',
        unit_amount: 1350,
        product_data: {
          name: 'Wall hook',
          description: 'Width: 50, Size: M',
          metadata: { product: '//shop:wall_hook', sku }
        }
      }
    })
  })

  it.each([
    [19.99, 'USD', 1999],
    [1.15, 'EUR', 115],
    [1200, 'JPY', 1200],
    [1200, 'ISK', 120000],
    [1.25, 'KWD', 1250]
  ])('counts %d %s as %d', (price, currency, amount) => {
    const { price_data: data } = stripeLineItem(costing(price, currency))
    expect(data.unit_amount).toBe(amount)
  })

  it('is what PayPal takes', () => {
    const money = { currency_code: 'USD', value: '13.50' }
    expect(paypalPurchaseUnit(order)).toEqual({
      custom_id: sku,
      amount: { ...money, breakdown: { item_total: money } },
      items: [
        {
          name: 'Wall hook',
          description: 'Width: 50, Size: M',
          sku,
          quantity: '1',
          unit_amount: money
        }
      ]
    })
    expect(paypalPurchaseUnit(costing(1200, 'JPY')).amount.value).toBe('1200')
  })

  it('is what Square takes', () => {
    expect(squareLineItem(order)).toEqual({
      name: 'Wall hook',
      variation_name: 'Width: 50, Size: M',
      quantity: '1',
      note: sku,
      base_price_money: { amount: 1350, currency: 'USD' }
    })
  })

  it('is never without a price', () => {
    const unpriced = { ...order, price: undefined }
    for (const tell of [stripeLineItem, paypalPurchaseUnit, squareLineItem]) {
      expect(() => tell(unpriced)).toThrow('has no price')
    }
  })
})

describe('where a visitor is sent', () => {
  it('is a link of the configuration, or nowhere', () => {
    const buy = checkoutLinks({ [sku]: 'https://buy.stripe.com/1' })
    expect(buy(order)).toBe('https://buy.stripe.com/1')
    expect(() => buy({ ...order, sku: 'toString' })).toThrow('no link')
  })

  it('is what a server answers, which is told no price', async () => {
    const fetched = vi.fn(async (_url: string, _init: RequestInit) =>
      Response.json({ url: 'https://checkout.stripe.com/c/1' })
    )
    vi.stubGlobal('fetch', fetched)
    const buy = checkoutAt('/api/buy', { headers: { 'x-shop': '1' } })
    expect(await buy(order)).toBe('https://checkout.stripe.com/c/1')
    const [url, { method, headers, body }] = fetched.mock.calls[0]!
    expect([url, method]).toEqual(['/api/buy', 'POST'])
    expect(Object.fromEntries(headers as Headers)).toEqual({
      'content-type': 'application/json',
      'x-shop': '1'
    })
    expect(JSON.parse(String(body))).toEqual({
      product: '//shop:wall_hook',
      values: { width: 50, size: 'M' }
    })
    fetched.mockResolvedValueOnce(Response.json({}))
    await expect(buy(order)).rejects.toThrow('no url')
    fetched.mockResolvedValueOnce(new Response('', { status: 500 }))
    await expect(buy(order)).rejects.toThrow('500')
  })

  it('is a cart of Shopify or WooCommerce', () => {
    const address = shopifyCart({
      shop: 'hooks.myshopify.com',
      variants: { [sku]: 70881412 }
    })(order) as string
    const { origin, pathname, searchParams } = new URL(address)
    expect(origin + pathname).toBe(
      'https://hooks.myshopify.com/cart/70881412:1'
    )
    const properties = searchParams.get('properties')!
    expect(
      JSON.parse(atob(properties.replace(/-/g, '+').replace(/_/g, '/')))
    ).toEqual({ _partcad: sku })
    expect(
      wooCommerceCart({
        shop: 'https://example.com/shop/',
        variations: { [sku]: '39' }
      })(order)
    ).toBe('https://example.com/shop/checkout/?add-to-cart=39&quantity=1')
  })
})

describe('buying', () => {
  const assign = vi.fn()
  const error = vi.spyOn(console, 'error').mockImplementation(() => {})
  beforeEach(() => {
    vi.clearAllMocks()
    vi.stubGlobal('location', { href: 'https://shop.example/a?b=1', assign })
    vi.stubGlobal('addEventListener', vi.fn())
  })

  it('stays where there is nowhere to go', async () => {
    const configurator = createConfigurator({ product })
    await configurator.buy(() => {})
    await configurator.buy(() => 'mailto:shop@example.com')
    expect(configurator.get().purchase).toBe('idle')
    await configurator.buy(() => '#order')
    expect(configurator.get().purchase).toBe('idle')
    expect(assign).toHaveBeenCalledTimes(2)
  })

  it('is over once, though the page may be here again and time passes', async () => {
    vi.useFakeTimers()
    const page = new EventTarget()
    vi.stubGlobal('addEventListener', page.addEventListener.bind(page))
    vi.stubGlobal('removeEventListener', page.removeEventListener.bind(page))
    const configurator = createConfigurator({ product })
    await configurator.buy(() => '/checkout')
    expect(configurator.get().purchase).toBe('busy')
    page.dispatchEvent(new Event('pageshow'))
    expect(configurator.get().purchase).toBe('idle')
    const next = configurator.buy(() => new Promise<void>(() => {}))
    vi.advanceTimersByTime(20000)
    expect(configurator.get().purchase).toBe('busy')
    void next
    // Where the visitor stayed, the button comes back by itself.
    const other = createConfigurator({ product })
    await other.buy(() => '/checkout')
    vi.advanceTimersByTime(8000)
    expect(other.get().purchase).toBe('idle')
    vi.useRealTimers()
  })

  it('runs nothing that is given as an address', async () => {
    const configurator = createConfigurator({ product })
    await configurator.buy(async () => 'javascript:alert(1)')
    expect(assign).not.toHaveBeenCalled()
    expect(configurator.get().purchase).toBe('failed')
    expect(error).toHaveBeenCalledOnce()
  })

  it('is of nothing that cannot be had', async () => {
    const configurator = createConfigurator({ product })
    configurator.choose('width', 60)
    const handler = vi.fn()
    await configurator.buy(handler)
    expect(handler).not.toHaveBeenCalled()
  })
})
