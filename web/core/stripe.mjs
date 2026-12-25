#!/usr/bin/env node
// Makes a Stripe Payment Link for each configuration of a product, which is what a
// website without a server needs to sell it.
//
//   STRIPE_SECRET_KEY=… npx partcad-stripe --product src/product.json \
//     --output src/links.json --ship-to US,CA
//
// '--output' is one JSON file, the address of each by its 'sku', for
// `checkoutLinks()`. The links themselves remember what they are of, so a second
// run makes those that are missing, or that cost something else now, and no more.
//
// The key is read from the environment alone, and goes to Stripe and nowhere else.
import { createHash, randomUUID } from 'node:crypto'
import { readFileSync, realpathSync } from 'node:fs'
import { mkdir, rename, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { parseArgs } from 'node:util'

import { PRODUCT_FORMAT, stripeLineItem } from './dist/index.js'
import { orderAt } from './dist/order.js'

const HELP = `usage: partcad-stripe --product FILE --output FILE [options]

Make a Stripe Payment Link for each configuration of a product.
STRIPE_SECRET_KEY is the key: one with permission to write Payment Links, Products
and Prices is enough. With a key of a sandbox, the links are for trying out.

  --product FILE     what configurator.py wrote with --index
  --output FILE      the file for the links, by the sku of a configuration
  --ship-to US,CA    ask for an address in one of these countries
  --thanks URL       where a customer goes who has paid, rather than Stripe's page
  --set NAME=VALUE   any other parameter of a Payment Link, as Stripe writes it:
                     --set 'automatic_tax[enabled]=true'
  --prune            switch off the links of this product that this run does not
                     use; do so once the website that has the new ones is online
  --api URL          another address for Stripe's API, such as that of stripe-mock`

/** What cannot be done as it was asked for. */
export class Failure extends Error {}

/** `{ a: { b: [1] } }` as Stripe reads it: `a[b][0]=1`. */
const pairsOf = (value, name) =>
  value !== null && typeof value === 'object'
    ? Object.entries(value).flatMap(([key, item]) =>
        pairsOf(item, name ? `${name}[${key}]` : key)
      )
    : [[name, String(value)]]

const digestOf = (value) =>
  createHash('sha256').update(JSON.stringify(value)).digest('hex').slice(0, 32)

/** A name as the metadata of Stripe holds it: 500 characters, and still no other's. */
const boundOf = (name) =>
  name.length <= 500 ? name : `${name.slice(0, 460)}… ${digestOf(name)}`

/** An order for each configuration that can be had. */
export function ordersOf(product) {
  if (product?.format !== PRODUCT_FORMAT) {
    throw new Failure(
      'This product was made by another version of PartCAD: run configurator.py again'
    )
  }
  const lengths = product.parameters.map(({ values }) => values.length)
  return product.configurations.flatMap((_, at) => {
    const chosen = lengths.reduceRight((found, length) => {
      found.unshift(at % length)
      at = Math.floor(at / length)
      return found
    }, [])
    return orderAt(product, chosen) ?? []
  })
}

function client(key, api) {
  return async (method, resource, pairs = []) => {
    const form = new URLSearchParams(pairs)
    // One for all attempts: Stripe then makes one link, whatever got lost on the way.
    const once = method === 'POST' ? { 'idempotency-key': randomUUID() } : {}
    for (let attempt = 1; ; attempt++) {
      let response, answer
      try {
        response = await fetch(
          `${api}/v1/${resource}${method === 'GET' ? `?${form}` : ''}`,
          {
            method,
            headers: { authorization: `Bearer ${key}`, ...once },
            body: method === 'POST' ? form : undefined
          }
        )
        answer = await response.json()
      } catch (error) {
        if (attempt === 5) {
          const why = error.cause?.message ?? error.message
          throw new Failure(`Stripe cannot be reached: ${why}`)
        }
      }
      if (response?.ok && answer) return answer
      const again = !response || !answer || response.status === 429
      if (!(again || response.status >= 500) || attempt === 5) {
        const why = answer?.error?.message ?? `it answered ${response.status}`
        throw new Failure(`Stripe refused: ${why}`)
      }
      await new Promise((resolve) => setTimeout(resolve, 250 * 2 ** attempt))
    }
  }
}

/** All of the links that work and are of this product. */
async function linksOf(call, product) {
  const found = []
  let after = []
  for (;;) {
    const { data, has_more: more } = await call('GET', 'payment_links', [
      ['active', 'true'],
      ['limit', '100'],
      ...after
    ])
    found.push(
      ...data.filter(
        ({ metadata }) => metadata?.product === boundOf(product.object)
      )
    )
    if (!more || data.length === 0) return found
    after = [['starting_after', data.at(-1).id]]
  }
}

/** Have a link for each configuration with a price. */
export async function makeLinks({
  key,
  product,
  shipTo = [],
  thanks,
  set = [],
  prune = false,
  api = 'https://api.stripe.com'
}) {
  const call = client(key, api)
  const orders = ordersOf(product)
  const sold = orders.filter(({ price }) => price !== undefined)
  if (sold.length === 0) {
    throw new Failure(
      'Nothing here has a price: run configurator.py with --price'
    )
  }
  const there = await linksOf(call, product)
  const used = new Set()
  // Without what every object has: a product may be called anything.
  const links = Object.create(null)
  let made = 0
  for (const order of sold) {
    const { sku } = order
    const metadata = { product: boundOf(product.object), sku: boundOf(sku) }
    const pairs = [
      ...pairsOf({
        line_items: [stripeLineItem(order)],
        // On the payment as well, which is what a seller is shown.
        payment_intent_data: { metadata },
        ...(shipTo.length > 0
          ? { shipping_address_collection: { allowed_countries: shipTo } }
          : {}),
        ...(thanks
          ? {
              after_completion: { type: 'redirect', redirect: { url: thanks } }
            }
          : {})
      }),
      ...set
    ]
    const digest = digestOf(pairs)
    let link = there.find(({ metadata }) => metadata.digest === digest)
    if (!link) {
      link = await call('POST', 'payment_links', [
        ...pairs,
        ...pairsOf({ metadata: { ...metadata, digest } })
      ])
      made++
    }
    used.add(link.id)
    links[sku] = link.url
  }
  const old = there.filter(({ id }) => !used.has(id))
  if (prune) {
    for (const { id } of old) {
      await call('POST', `payment_links/${id}`, [['active', 'false']])
    }
  }
  return { links, made, unpriced: orders.length - sold.length, old: old.length }
}

function optionsOf(args) {
  const text = { type: 'string' }
  const { values } = parseArgs({
    args,
    options: {
      product: text,
      output: text,
      'ship-to': text,
      thanks: text,
      set: { type: 'string', multiple: true, default: [] },
      prune: { type: 'boolean', default: false },
      api: text,
      help: { type: 'boolean', short: 'h', default: false }
    }
  })
  if (values.help) return values
  if (!values.product || !values.output) {
    throw new Failure(`--product and --output are needed\n\n${HELP}`)
  }
  const shipTo = (values['ship-to'] ?? '')
    .split(',')
    .map((each) => each.trim().toUpperCase())
    .filter(Boolean)
  const wrong = shipTo.find((each) => !/^[A-Z]{2}$/.test(each))
  if (wrong) throw new Failure(`'${wrong}' is no country: write it as US or DE`)
  const set = values.set.map((each) => {
    const at = each.indexOf('=')
    if (at < 1) throw new Failure(`'${each}' is not <name>=<value>`)
    return [each.slice(0, at), each.slice(at + 1)]
  })
  return { ...values, shipTo, set }
}

export async function main(args, env = process.env) {
  try {
    const options = optionsOf(args)
    if (options.help) {
      console.log(HELP)
      return 0
    }
    const key = env.STRIPE_SECRET_KEY?.trim()
    if (!key) {
      throw new Failure(
        'STRIPE_SECRET_KEY is not set: https://dashboard.stripe.com/apikeys has it'
      )
    }
    let product
    try {
      product = JSON.parse(readFileSync(options.product, 'utf8'))
    } catch (error) {
      throw new Failure(`${options.product} cannot be read: ${error.message}`)
    }
    const { links, made, unpriced, old } = await makeLinks({
      ...options,
      key,
      product
    })
    await mkdir(path.dirname(path.resolve(options.output)), { recursive: true })
    const partial = `${options.output}.partial`
    await writeFile(partial, `${JSON.stringify(links, null, 2)}\n`)
    await rename(partial, options.output)
    const count = Object.keys(links).length
    console.log(
      `partcad-stripe: ${count} link(s), ${made} of them new${/_test_/.test(key) ? ', in test mode' : ''}`
    )
    if (unpriced > 0) console.log(`  ${unpriced} without a price have none`)
    if (options.shipTo.length === 0) {
      console.log('  No customer is asked for an address: see --ship-to')
    }
    if (old > 0) {
      console.log(
        options.prune
          ? `  ${old} old one(s) switched off`
          : `  ${old} old one(s) still work: see --prune`
      )
    }
    return 0
  } catch (error) {
    // What 'parseArgs' says of an option is for whoever wrote it.
    const known =
      error instanceof Failure || /^ERR_PARSE_ARGS/.test(error.code ?? '')
    console.error(`partcad-stripe: ${known ? error.message : error.stack}`)
    return known ? 2 : 1
  }
}

// By its real path: npm puts a link to it where commands are.
if (
  process.argv[1] &&
  realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)
) {
  process.exitCode = await main(process.argv.slice(2))
}
