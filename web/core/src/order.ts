// What is bought, and how the services that take the money are told of it. None of
// it needs a browser: the part that has to be right runs on the seller's server.
import type { Configuration, Option, Product } from './product.js'

/** One product as it was chosen. Plain data, to be sent anywhere. */
export interface Order {
  /** The product in PartCAD, without what was chosen: `//shop:hook`. */
  product: string
  /**
   * This configuration of it, by the name PartCAD makes it under:
   * `hook;size=M,width=40`. No two have the same.
   */
  sku: string
  /** What to call it: `Wall hook`. */
  title: string
  /** What was chosen, to be read by people: `Size: M, Width: 40`. */
  description?: string
  values: Record<string, Option>
  /** In `currency`. Never what to charge, where it comes from a browser. */
  price?: number
  /** An ISO 4217 code. */
  currency?: string
}

/** The name of a parameter as a label: 'peg_length' is 'Peg length'. */
export const labelOf = (name: string): string => {
  const words = name.replace(/[_-]+/g, ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

export const textOf = (value: Option): string =>
  typeof value === 'boolean' ? (value ? 'Yes' : 'No') : String(value)

/** The configuration of a choice, given as places in `values`, where it can be had. */
export function configurationOf(
  { parameters, configurations }: Product,
  chosen: number[]
): Configuration | undefined {
  const at = parameters.reduce(
    (sum, { values }, i) => sum * values.length + chosen[i]!,
    0
  )
  const found = configurations[at]
  return found && !found.error ? found : undefined
}

/** The order of a choice, given in the same way. */
export function orderAt(product: Product, chosen: number[]): Order | undefined {
  const configuration = configurationOf(product, chosen)
  if (!configuration) return undefined
  const values = product.parameters.map(
    ({ name, values }, i) => [name, values[chosen[i]!]!] as const
  )
  const { price } = configuration
  return {
    product: product.object,
    sku: configuration.name,
    title: product.title ?? labelOf(product.name),
    description:
      values
        .map(([name, value]) => `${labelOf(name)}: ${textOf(value)}`)
        .join(', ') || undefined,
    values: Object.fromEntries(values),
    ...(price !== undefined && product.currency
      ? { price, currency: product.currency }
      : {})
  }
}

/**
 * The order of `values` which somebody sent, with the price `product` has for it:
 * for a server to charge. Throws unless they are exactly a configuration on offer.
 */
export function orderOf(product: Product, values: unknown): Order {
  const asked = Object(values) as Record<string, unknown>
  const chosen = product.parameters.map(({ name, values: offered }) => {
    const value = Object.hasOwn(asked, name) ? asked[name] : undefined
    const at =
      value === undefined || value === null || typeof value === 'object'
        ? -1
        : offered.findIndex((each) => String(each) === String(value))
    if (at === -1) {
      throw new Error(`${product.object} is not offered with this '${name}'`)
    }
    return at
  })
  const order = orderAt(product, chosen)
  if (!order) throw new Error(`${product.object} cannot be had like this`)
  return order
}

const priced = ({ sku, price, currency }: Order) => {
  if (price === undefined || !currency) throw new Error(`${sku} has no price`)
  return { price, currency: currency.toUpperCase() }
}

// https://docs.stripe.com/currencies#minor-units
const WHOLE = /^(BIF|CLP|DJF|GNF|JPY|KMF|KRW|MGA|PYG|RWF|VND|VUV|XAF|XOF|XPF)$/
const THOUSANDTHS = /^(BHD|JOD|KWD|OMR|TND)$/
/** Sold in whole ones, and written as if there were hundredths of them. */
const WHOLE_IN_HUNDREDTHS = /^(ISK|UGX)$/

/** A price in the smallest unit of its currency, as Stripe and Square count. */
function minorOf(price: number, currency: string): number {
  if (WHOLE.test(currency)) return Math.round(price)
  if (WHOLE_IN_HUNDREDTHS.test(currency)) return Math.round(price) * 100
  // Its last digit has to be 0.
  if (THOUSANDTHS.test(currency)) return Math.round(price * 100) * 10
  return Math.round(price * 100)
}

export interface StripeLineItem {
  quantity: number
  price_data: {
    currency: string
    unit_amount: number
    product_data: {
      name: string
      description?: string
      metadata: Record<string, string>
    }
  }
}

/** One of the `line_items` of a Stripe Checkout Session, or of a Payment Link. */
export function stripeLineItem(order: Order): StripeLineItem {
  const { price, currency } = priced(order)
  const { title, description, product, sku } = order
  return {
    quantity: 1,
    price_data: {
      currency: currency.toLowerCase(),
      unit_amount: minorOf(price, currency),
      product_data: {
        name: title,
        ...(description ? { description } : {}),
        // No longer than Stripe takes.
        metadata: { product: product.slice(0, 500), sku: sku.slice(0, 500) }
      }
    }
  }
}

export interface PayPalMoney {
  currency_code: string
  value: string
}

export interface PayPalPurchaseUnit {
  custom_id: string
  amount: PayPalMoney & { breakdown: { item_total: PayPalMoney } }
  items: {
    name: string
    description?: string
    sku: string
    quantity: string
    unit_amount: PayPalMoney
  }[]
}

/** One of the `purchase_units` of an order of PayPal's Orders API, version 2. */
export function paypalPurchaseUnit(order: Order): PayPalPurchaseUnit {
  const { price, currency } = priced(order)
  const { title, description, sku } = order
  const money: PayPalMoney = {
    currency_code: currency,
    // https://developer.paypal.com/api/rest/reference/currency-codes/
    value: price.toFixed(/^(HUF|JPY|TWD)$/.test(currency) ? 0 : 2)
  }
  return {
    custom_id: sku.slice(0, 255),
    amount: { ...money, breakdown: { item_total: money } },
    items: [
      {
        name: title.slice(0, 127),
        ...(description ? { description: description.slice(0, 2048) } : {}),
        sku: sku.slice(0, 127),
        quantity: '1',
        unit_amount: money
      }
    ]
  }
}

export interface SquareLineItem {
  name: string
  quantity: string
  variation_name?: string
  note: string
  base_price_money: { amount: number; currency: string }
}

/** One of the `line_items` of the `order` in a payment link of Square's Checkout API. */
export function squareLineItem(order: Order): SquareLineItem {
  const { price, currency } = priced(order)
  const { title, description, sku } = order
  return {
    name: title.slice(0, 512),
    quantity: '1',
    ...(description ? { variation_name: description.slice(0, 400) } : {}),
    note: sku.slice(0, 2000),
    base_price_money: { amount: minorOf(price, currency), currency }
  }
}
