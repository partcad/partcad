// What a Buy button does, in the browser: where to send a visitor with an order.
import type { Order } from './order.js'

/**
 * Called when a visitor buys. The address it answers with is where the visitor is
 * sent; without one, it did all there was to do. Throw where it cannot be bought:
 * the page then says that it did not work.
 */
export type BuyHandler = (
  order: Order
) => string | URL | null | void | Promise<string | URL | null | void>

const found = <T>(of: Record<string, T>, { sku }: Order, what: string): T => {
  const one = Object.hasOwn(of, sku) ? of[sku] : undefined
  if (one === undefined) throw new Error(`There is no ${what} for ${sku}`)
  return one
}

/**
 * An address for each configuration, by its `sku`: the Payment Links `partcad-stripe`
 * makes, or those of any other service.
 */
export const checkoutLinks =
  (links: Record<string, string>): BuyHandler =>
  (order) =>
    found(links, order, 'link')

/**
 * Ask a server of yours, which answers with `{ "url": … }`: the page of a Stripe
 * Checkout Session, a PayPal order, a Square payment link. It is sent `product`
 * and `values` and no price, which is the server's to know: see `orderOf`.
 */
export const checkoutAt =
  (address: string, init?: RequestInit): BuyHandler =>
  async ({ product, values }) => {
    const headers = new Headers(init?.headers)
    headers.set('content-type', 'application/json')
    const response = await fetch(address, {
      ...init,
      method: 'POST',
      headers,
      body: JSON.stringify({ product, values })
    })
    if (!response.ok) throw new Error(`${address} answered ${response.status}`)
    const { url } = (await response.json()) as { url?: unknown }
    if (typeof url !== 'string') throw new Error(`${address} answered no url`)
    return url
  }

/** The address of a shop, given as one or as a domain, without a '/' at its end. */
const shopAt = (shop: string) =>
  (/^https?:\/\//.test(shop) ? shop : `https://${shop}`).replace(/\/+$/, '')

/** JSON in what an address may have in it. */
const encoded = (value: unknown) =>
  btoa(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(value))))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '')

export interface ShopifyOptions {
  /** `my-shop.myshopify.com`, or a domain of the shop's own. */
  shop: string
  /** The variant each configuration is sold as, by its `sku`. Its price is Shopify's. */
  variants: Record<string, string | number>
}

/**
 * The checkout of a Shopify shop, with one of a variant in the cart. The order has
 * the `sku` as the property `_partcad` of its line, so several configurations of
 * one price can be one variant.
 */
export const shopifyCart =
  ({ shop, variants }: ShopifyOptions): BuyHandler =>
  (order) => {
    const variant = found(variants, order, 'variant')
    const properties = encoded({ _partcad: order.sku })
    return `${shopAt(shop)}/cart/${variant}:1?properties=${properties}`
  }

export interface WooCommerceOptions {
  /** Where WordPress is: `https://example.com`. */
  shop: string
  /** The variation each configuration is sold as, by its `sku`. Its price is the shop's. */
  variations: Record<string, string | number>
}

/** The checkout of a WooCommerce shop, with one of a variation in the cart. */
export const wooCommerceCart =
  ({ shop, variations }: WooCommerceOptions): BuyHandler =>
  (order) => {
    const variation = found(variations, order, 'variation')
    return `${shopAt(shop)}/checkout/?add-to-cart=${variation}&quantity=1`
  }

/**
 * Send the visitor to an address. Answers whether the page is on its way out, and
 * calls `stayed` when it turns out to be here still, or again.
 */
export function leaveFor(address: string | URL, stayed: () => void): boolean {
  const here = new URL(location.href)
  const url = new URL(address, here)
  // An answer may come from a server: a 'javascript:' address would be run here.
  if (!/^(https?|mailto|tel):$/.test(url.protocol)) {
    throw new Error(`A checkout cannot be at ${url.protocol}`)
  }
  location.assign(url.href)
  if (!url.protocol.startsWith('http')) return false
  if (url.hash && url.href.split('#')[0] === here.href.split('#')[0]) {
    return false
  }
  // 'Back' may show the page as it was left, and an address may be a download.
  // Once, whichever is first: the other must not end what is bought after it.
  const end = () => {
    clearTimeout(timer)
    removeEventListener('pageshow', end)
    stayed()
  }
  const timer = setTimeout(end, 8000)
  addEventListener('pageshow', end)
  return true
}
