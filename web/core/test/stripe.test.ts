// @vitest-environment node
/// <reference types="node" />
// The script as it is run, against a server that keeps links as Stripe does.
import { execFile } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import type { Server } from 'node:http'
import { createServer } from 'node:http'
import type { AddressInfo } from 'node:net'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, beforeEach, expect, it } from 'vitest'

import { product } from '../../testing/fixture'
import type { Product } from '../src'

interface Link {
  id: string
  active: boolean
  url: string
  metadata: Record<string, string>
  form: Record<string, string>
}

const SCRIPT = fileURLToPath(new URL('../stripe.mjs', import.meta.url))
const KEY = 'sk_test_of_nobody'
let links: Link[]
let failing: number
let server: Server
let directory: string

beforeEach(async () => {
  directory = mkdtempSync(path.join(tmpdir(), 'partcad-stripe-'))
  links = []
  failing = 0
  server = createServer(async (request, response) => {
    let body = ''
    for await (const chunk of request) body += chunk
    const answer = (status: number, value: unknown) =>
      response.writeHead(status).end(JSON.stringify(value))
    const { pathname, searchParams } = new URL(request.url!, 'http://x')
    if (request.headers.authorization !== `Bearer ${KEY}`) {
      return answer(401, { error: { message: 'Invalid API Key provided' } })
    }
    if (failing-- > 0) return answer(503, {})
    if (request.method === 'GET') {
      // Pages of two, to have more than one.
      const active = links.filter((link) => link.active)
      const after = searchParams.get('starting_after')
      const from = active.findIndex(({ id }) => id === after) + 1
      return answer(200, {
        data: active.slice(from, from + 2),
        has_more: active.length > from + 2
      })
    }
    const form = Object.fromEntries(new URLSearchParams(body))
    const id = pathname.split('/')[3]
    if (id) {
      const link = links.find((each) => each.id === id)!
      link.active = form.active !== 'false'
      return answer(200, link)
    }
    const metadata = Object.fromEntries(
      Object.entries(form).flatMap(([name, value]) => {
        const key = /^metadata\[(\w+)\]$/.exec(name)?.[1]
        return key ? [[key, value]] : []
      })
    )
    const n = links.length + 1
    const url = `https://buy.stripe.com/test_${n}`
    links.push({ id: `plink_${n}`, active: true, url, metadata, form })
    return answer(200, links.at(-1))
  })
  await new Promise<void>((resolve) =>
    server.listen(0, '127.0.0.1', () => resolve())
  )
})
afterEach(() => {
  server.close()
  rmSync(directory, { recursive: true, force: true })
})

const run = async (of: Product, args: string[] = [], key = KEY) => {
  const index = path.join(directory, 'product.json')
  const output = path.join(directory, 'out', 'links.json')
  writeFileSync(index, JSON.stringify(of))
  const api = `http://127.0.0.1:${(server.address() as AddressInfo).port}`
  const { status, said } = await new Promise<{ status: number; said: string }>(
    (resolve) =>
      execFile(
        process.execPath,
        [SCRIPT, '--product', index, '--output', output, '--api', api, ...args],
        { env: { ...process.env, STRIPE_SECRET_KEY: key } },
        (error, stdout, stderr) =>
          resolve({
            status: error ? Number(error.code) : 0,
            said: stdout + stderr
          })
      )
  )
  const written = () =>
    JSON.parse(readFileSync(output, 'utf8')) as Record<string, string>
  return { status, said, written }
}

it('makes a link for each configuration that can be had, once', async () => {
  const first = await run(product, ['--ship-to', 'us, CA'])
  expect(first).toMatchObject({ status: 0 })
  expect(first.said).toContain('4 link(s), 4 of them new, in test mode')
  expect(first.written()).toEqual({
    'wall_hook;size=S,width=40': 'https://buy.stripe.com/test_1',
    'wall_hook;size=M,width=40': 'https://buy.stripe.com/test_2',
    'wall_hook;size=S,width=50': 'https://buy.stripe.com/test_3',
    'wall_hook;size=M,width=50': 'https://buy.stripe.com/test_4'
  })
  expect(links[1]!.form).toMatchObject({
    'line_items[0][quantity]': '1',
    'line_items[0][price_data][currency]': 'usd',
    'line_items[0][price_data][unit_amount]': '1250',
    'line_items[0][price_data][product_data][name]': 'Wall hook',
    'shipping_address_collection[allowed_countries][0]': 'US',
    'shipping_address_collection[allowed_countries][1]': 'CA',
    'payment_intent_data[metadata][sku]': 'wall_hook;size=M,width=40',
    'metadata[sku]': 'wall_hook;size=M,width=40'
  })
  const again = await run(product, ['--ship-to', 'US,CA'])
  expect(again.said).toContain('4 link(s), 0 of them new')
  expect(again.written()).toEqual(first.written())
})

it('makes another where the price is another, and ends the old one when told', async () => {
  await run(product)
  const dearer = structuredClone(product)
  dearer.configurations[0]!.price = 14
  const next = await run(dearer)
  expect(next.said).toContain('1 of them new')
  expect(next.said).toContain('1 old one(s) still work')
  expect(links.every((link) => link.active)).toBe(true)
  // Of another product, and nobody's to end here.
  links.push({ ...links[0]!, id: 'other', metadata: { product: '//x:y' } })
  const pruned = await run(dearer, ['--prune'])
  expect(pruned.said).toContain('1 old one(s) switched off')
  expect(links.filter((link) => !link.active).map(({ id }) => id)).toEqual([
    'plink_1'
  ])
  expect(pruned.written()).toEqual(next.written())
})

it('has a link for a product of any name, however long', async () => {
  const deep = `//${'a'.repeat(600)}:x`
  const named = (object: string, name: string): Product => ({
    ...product,
    object,
    parameters: [],
    configurations: [{ name, price: 1 }]
  })
  const { written } = await run(named(deep, '__proto__'))
  expect(Object.entries(written())).toEqual([
    ['__proto__', 'https://buy.stripe.com/test_1']
  ])
  expect(links[0]!.metadata.product!.length).toBeLessThanOrEqual(500)
  // One that only ends in another way is another product.
  await run(named(`${deep}y`, 'b'))
  expect(links[1]!.metadata.product).not.toBe(links[0]!.metadata.product)
  const again = await run(named(deep, '__proto__'), ['--prune'])
  expect(again.said).toContain('1 link(s), 0 of them new')
  expect(links.every((link) => link.active)).toBe(true)
})

it('tries again what failed for a moment', async () => {
  failing = 2
  expect(await run(product)).toMatchObject({ status: 0 })
  expect(links).toHaveLength(4)
})

it('says what is wrong, without the key', async () => {
  const refused = await run(product, [], 'sk_live_wrong')
  expect(refused.status).toBe(2)
  expect(refused.said).toContain('Stripe refused: Invalid API Key')
  expect(refused.said).not.toContain('sk_live_wrong')
  expect((await run(product, [], '')).said).toContain('STRIPE_SECRET_KEY')
  expect((await run(product, ['--ship-to', 'Mars'])).said).toContain("'MARS'")
  expect((await run(product, ['--shipto', 'US'])).status).toBe(2)
  const free = { ...product, currency: undefined }
  expect((await run(free)).said).toContain('--price')
})
