import type { Content, Details, Product } from '@partcad/core'
import { FORMAT, PRODUCT_FORMAT } from '@partcad/core'
import { vi } from 'vitest'

const row = (desc: string, data: string) => ({
  desc,
  data: `partcad/${data}.json`
})

export const content: Content = {
  format: FORMAT,
  name: '/',
  package: '//pub',
  parts: { top: row('At the root', 'top.part') },
  children: {
    '/std': {
      name: '/std',
      package: '//pub/std',
      cover: 'partcad/std.svg',
      children: {
        '/std/metric': {
          name: '/std/metric',
          package: '//pub/std/metric',
          revision: 'cafe',
          children: {},
          assemblies: { bolted: row('A plate', 'bolted.assembly') },
          parts: { bolt: row('A bolt', 'bolt.part') }
        }
      }
    },
    '/lego': {
      name: '/lego',
      package: '//pub/lego',
      children: {
        '/lego/ldraw': {
          name: '/lego/ldraw',
          package: '//pub/lego/ldraw',
          desc: 'The parts library',
          url: 'https://library.ldraw.org/',
          external: { plugin: '//pub/lego:ldraw_repo', type: 'basic' }
        }
      }
    }
  }
}

export const bolt: Details = {
  object: '//pub/std/metric:bolt',
  package: '//pub/std/metric',
  name: 'bolt',
  kind: 'part',
  model: 'partcad/bolt.part.tree.json',
  geometry: 'partcad/geometry',
  revision: 'cafe',
  parameters: {
    length: { type: 'float', default: 10 },
    head: { type: 'string', default: 'hex', enum: ['hex', 'socket'] },
    coated: { type: 'bool', default: false }
  },
  bom: { total: 1, items: [{ name: '//pub/lego/ldraw:3001', count: 1 }] },
  dependencies: [
    { package: '//pub/lego/ldraw', name: '3001', how: ['alias'], count: 1 }
  ],
  usedBy: [
    {
      package: '//pub/std/metric',
      name: 'bolted',
      kind: 'assembly',
      how: ['placed'],
      count: 4
    }
  ]
}

/** Nothing is 60 wide: a small one was left out, and the other does not build. */
export const product: Product = {
  format: PRODUCT_FORMAT,
  object: '//shop:wall_hook',
  package: '//shop',
  name: 'wall_hook',
  kind: 'part',
  desc: 'A plate with a peg',
  geometry: 'hook/geometry',
  currency: 'USD',
  parameters: [
    { name: 'width', type: 'float', values: [40, 50, 60], default: 0 },
    {
      name: 'size',
      type: 'string',
      desc: 'How long the peg is',
      values: ['S', 'M'],
      default: 1
    }
  ],
  configurations: [
    { name: 'wall_hook;size=S,width=40', model: 'hook/s40.json', price: 12 },
    { name: 'wall_hook;size=M,width=40', model: 'hook/m40.json', price: 12.5 },
    { name: 'wall_hook;size=S,width=50', model: 'hook/s50.json', price: 13 },
    { name: 'wall_hook;size=M,width=50', model: 'hook/m50.json', price: 13.5 },
    null,
    { name: 'wall_hook;size=M,width=60', error: true }
  ]
}

/** Answer every fetch from `files`, by address; anything else is not found. */
export function serve(files: Record<string, unknown>) {
  const fetched = vi.fn(async (url: string) => ({
    ok: url in files,
    status: url in files ? 200 : 404,
    json: async () => files[url]
  }))
  vi.stubGlobal('fetch', fetched)
  return fetched
}
