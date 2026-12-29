import { describe, expect, it } from 'vitest'

import {
  defaultTab,
  findObject,
  findReference,
  indexContent,
  objectUrl,
  packageUrl,
  pagesOf,
  parseUrl,
  pathTo,
  resolve,
  search,
  tabsOf
} from '@partcad/core'
import type { Details } from '@partcad/core'

import { content } from '../../testing/fixture'

const base = '/repository'
const index = indexContent(content)
const ids = (details: Partial<Details> & Pick<Details, 'kind'>) =>
  tabsOf(details).flatMap((group) =>
    group.tabs.map((tab) => `${group.id}/${tab.id}`)
  )

describe('addresses', () => {
  it('lead back to what they were made of', () => {
    const pkg = index.byPath.get('/std/metric')!
    const names = ['bolt', 'a b/50% #1?', 'nut:x', 'ключ']
    for (const name of names) {
      const url = new URL(objectUrl(base, 'part', pkg, name), 'http://x')
      expect(url.search + url.hash).toBe('')
      expect(parseUrl(base, url.pathname)).toEqual({
        kind: 'part',
        path: '/std/metric',
        name
      })
    }
    expect(parseUrl(base, packageUrl(base, pkg))).toEqual({
      kind: 'package',
      path: '/std/metric'
    })
  })

  it('lead back to the root and to what is declared in it', () => {
    expect(parseUrl(base, packageUrl(base, content)).path).toBe('/')
    expect(parseUrl(base, objectUrl(base, 'part', content, 'top'))).toEqual({
      kind: 'part',
      path: '/',
      name: 'top'
    })
  })

  it.each(['/repository', '/repository/', '/elsewhere', '/repository/part'])(
    'show the root for %s',
    (pathname) => {
      expect(parseUrl(base, pathname)).toEqual({ kind: 'package', path: '/' })
    }
  )

  it('may end with a slash', () => {
    const { path, name } = parseUrl(base, '/repository/part/std:bolt/')
    expect([path, name]).toEqual(['/std', 'bolt'])
    expect(parseUrl(base, '/repository/package/std/').path).toBe('/std')
    expect(parseUrl(base, '/repository/package/').path).toBe('/')
  })

  it('survive a broken escape', () => {
    expect(parseUrl(base, '/repository/part/std:100%').name).toBe('100%')
  })
})

describe('the index', () => {
  it('finds an object by its kind, package and name', () => {
    const found = findObject(index, {
      kind: 'part',
      path: '/std/metric',
      name: 'bolt'
    })
    expect(found?.desc).toBe('A bolt')
    const missing = { kind: 'sketch', path: '/std/metric', name: 'bolt' }
    expect(findObject(index, missing)).toBeUndefined()
    const inherited = { kind: 'part', path: '/std/metric', name: 'toString' }
    expect(findObject(index, inherited)).toBeUndefined()
  })

  it('knows the packages above a package', () => {
    const pkg = index.byPath.get('/std/metric')!
    expect(pathTo(index, pkg).map((each) => each.name)).toEqual([
      '/',
      '/std',
      '/std/metric'
    ])
  })

  it('leads a reference to the object, or to the external repository it is in', () => {
    expect(resolve(index, base, '//pub/std/metric', 'bolt;length=10')).toEqual({
      kind: 'part',
      to: '/repository/part/std/metric:bolt'
    })
    expect(resolve(index, base, '//pub/lego/ldraw/bricks', '3001')).toEqual({
      external: true,
      to: '/repository/package/lego/ldraw'
    })
    expect(resolve(index, base, '//builtin/color', 'rgba')).toEqual({})
    expect(resolve(index, base, '//pub/std/metric', 'gone')).toEqual({})
  })

  it('searches names and descriptions, for every word', () => {
    const names = (text: string) =>
      search(index, text).map((each) =>
        'name' in each ? each.name : each.pkg.package
      )
    expect(names('BOLT')).toEqual(['bolted', 'bolt'])
    expect(names('bolted plate')).toEqual(['bolted'])
    expect(names('ldraw')).toEqual(['//pub/lego/ldraw'])
    expect(search(index, 'o', 1)).toHaveLength(1)
  })
})

describe('every page', () => {
  it('is an address that leads somewhere', () => {
    const pages = pagesOf(content)
    expect(pages[0]).toEqual([])
    expect(pages).toContainEqual(['part', 'std', 'metric:bolt'])
    expect(pages).toContainEqual(['part', ':top'])
    expect(pages).toContainEqual(['package', 'lego', 'ldraw'])
    expect(new Set(pages.map(String)).size).toBe(pages.length)
    for (const page of pages.slice(1)) {
      const target = parseUrl(base, [base, ...page].join('/'))
      const found =
        target.kind === 'package'
          ? index.byPath.get(target.path)
          : findObject(index, target)
      expect(found, page.join('/')).toBeTruthy()
    }
  })
})

it('finds an object by what PartCAD calls it', () => {
  expect(findReference(index, '//pub/std/metric:bolt;length=5')).toMatchObject({
    kind: 'part',
    name: 'bolt'
  })
  expect(findReference(index, '//pub/std/metric')).toBeUndefined()
  expect(findReference(index, '//pub/std/metric:gone')).toBeUndefined()
})

describe('tabs', () => {
  it('has every analysis, and one it does not know by its key', () => {
    const analysis = { name: 'x' } as never
    const groups = tabsOf({
      kind: 'part',
      analyses: { later: [analysis], warpage: [analysis], fea: [analysis] }
    })
    expect(groups.find((group) => group.id === 'analysis')?.tabs).toEqual([
      expect.objectContaining({ id: 'fea', label: 'Static' }),
      expect.objectContaining({ id: 'warpage', label: 'Warpage' }),
      expect.objectContaining({ id: 'later', label: 'later' })
    ])
  })

  it('open a shape on its 3D view', () => {
    const groups = tabsOf({ kind: 'part', requirements: {} })
    expect(groups[0]?.id).toBe('requirements')
    expect(defaultTab(groups)).toBe('design/3d')
  })

  it('show no Qualification without a receipt', () => {
    const simulations = [{ name: 'falls' }]
    expect(ids({ kind: 'part', simulations }).join()).not.toContain(
      'qualification'
    )
  })

  it('show the kinds of results a receipt holds', () => {
    const qualification = {
      file: 'partcad-qual.yaml',
      tests: [{ name: 'cad', subtype: 'basic' }],
      simulations: { falls: 'passed' }
    }
    const shown = ids({ kind: 'part', qualification })
    expect(shown.filter((id) => id.startsWith('qual'))).toEqual([
      'qualification/basic',
      'qualification/simulation'
    ])
  })

  it('differ by the kind of object', () => {
    expect(ids({ kind: 'sketch', dependencies: [], usedBy: [] })).toEqual([
      'design/2d',
      'operations/revisions',
      'operations/deps',
      'operations/usedby'
    ])
    expect(ids({ kind: 'interface' })[0]).toBe('design/3d')
    expect(ids({ kind: 'software', usedBy: [] })).toEqual([
      'operations/revisions',
      'operations/usedby'
    ])
    expect(ids({ kind: 'color' })[0]).toBe('design/cmf')
  })
})
