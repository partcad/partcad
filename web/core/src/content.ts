// What `prerender.py` writes, read: finding packages and objects in it, and the
// addresses they have in the browser. Nothing here needs a browser.
import type {
  Content,
  Details,
  Found,
  FoundObject,
  Kind,
  Package,
  Row,
  Rows
} from './types.js'

// The layout of the content this component knows; `FORMAT` in `prerender.py`.
export const FORMAT = 2

export const IDE_URL =
  'https://partcad.readthedocs.io/en/latest/installation.html#partcad-ide'

interface KindInfo {
  section:
    | 'assemblies'
    | 'parts'
    | 'scenes'
    | 'sketches'
    | 'interfaces'
    | 'software'
    | 'materials'
    | 'colors'
    | 'finishes'
  label: string
  one: string
}

// Every kind of object, in the order a package shows them: the section of a
// package it is listed under, and what it is called.
export const KINDS: Record<Kind, KindInfo> = {
  assembly: { section: 'assemblies', label: 'Assemblies', one: 'Assembly' },
  part: { section: 'parts', label: 'Parts', one: 'Part' },
  scene: { section: 'scenes', label: 'Scenes', one: 'Scene' },
  sketch: { section: 'sketches', label: 'Sketches', one: 'Sketch' },
  interface: { section: 'interfaces', label: 'Interfaces', one: 'Interface' },
  software: { section: 'software', label: 'Software', one: 'Software' },
  material: { section: 'materials', label: 'Materials', one: 'Material' },
  color: { section: 'colors', label: 'Colors', one: 'Color' },
  finish: { section: 'finishes', label: 'Finishes', one: 'Finish' }
}

export const KIND_NAMES = Object.keys(KINDS) as Kind[]

const CMF_KINDS: Kind[] = ['material', 'color', 'finish']

const isKind = (kind: string): kind is Kind => Object.hasOwn(KINDS, kind)

const rowOf = (rows: Rows | undefined, name: string): Row | undefined =>
  rows && Object.hasOwn(rows, name) ? rows[name] : undefined

/** Every package of a content, by its address here and by its PartCAD name. */
export interface ContentIndex {
  root: Package
  byPath: Map<string, Package>
  byPackage: Map<string, Package>
}

/** What an address names. An object has a `name`, a package has none. */
export interface Target {
  kind: string
  path: string
  name?: string
}

/** Where a reference leads: nowhere, without a `to`. */
export interface Resolved {
  kind?: Kind
  to?: string
  external?: boolean
}

export interface Tab {
  id: string
  label: string
}

export interface TabGroup extends Tab {
  tabs: Tab[]
}

/** The objects of one kind a package has, as `{ kind, name, pkg, ...row }`. */
export function objectsOf(pkg: Package, kind: Kind): FoundObject[] {
  return Object.entries(pkg[KINDS[kind].section] ?? {}).map(([name, row]) => ({
    ...row,
    kind,
    name,
    pkg
  }))
}

export function childrenOf(pkg: Package): Package[] {
  return Object.values(pkg.children ?? {})
}

/** The last segment of a package's path; the whole package name for the root. */
export function shortName(pkg: Package): string {
  return pkg.name === '/'
    ? pkg.package
    : pkg.name.slice(pkg.name.lastIndexOf('/') + 1)
}

/** Every package of the content, by its address here (`/std/metric`) and by its PartCAD name. */
export function indexContent(content: Content): ContentIndex {
  const byPath = new Map<string, Package>()
  const byPackage = new Map<string, Package>()
  const visit = (pkg: Package) => {
    byPath.set(pkg.name, pkg)
    byPackage.set(pkg.package, pkg)
    childrenOf(pkg).forEach(visit)
  }
  visit(content)
  return { root: content, byPath, byPackage }
}

/** The packages from the root down to this one, itself included. */
export function pathTo(index: ContentIndex, pkg: Package): Package[] {
  const path = [index.root]
  const segments = pkg.name.split('/').filter(Boolean)
  for (let i = 1; i <= segments.length; i++) {
    const found = index.byPath.get('/' + segments.slice(0, i).join('/'))
    if (found) path.push(found)
  }
  return path
}

const encode = (path: string) =>
  encodeURI(path).replace(/[?#]/g, encodeURIComponent)

export const packageUrl = (base: string, pkg: Package) =>
  `${base}/package${encode(pkg.name)}`

export const objectUrl = (
  base: string,
  kind: Kind,
  pkg: Package,
  name: string
) => `${base}/${kind}${encode(pkg.name)}:${encode(name)}`

/** What an address names: `{ kind: 'package', path }`, or `{ kind, path, name }` for an object. */
export function parseUrl(base: string, pathname: string): Target {
  const root = { kind: 'package', path: '/' }
  if (!pathname.startsWith(`${base}/`)) return root
  let rest = pathname.slice(base.length + 1)
  try {
    rest = decodeURIComponent(rest)
  } catch {
    // Not something this component wrote: looked for as it stands.
  }
  const slash = rest.indexOf('/')
  if (slash === -1) return root
  const kind = rest.slice(0, slash)
  // Some hosts put a '/' after every address.
  const target = rest.slice(slash).replace(/(.)\/$/, '$1')
  if (kind === 'package') return { kind, path: target }
  const colon = target.indexOf(':')
  return colon === -1
    ? { kind, path: target, name: '' }
    : { kind, path: target.slice(0, colon), name: target.slice(colon + 1) }
}

/** The object an address names, or undefined. */
export function findObject(
  index: ContentIndex,
  { kind, path, name }: Target
): FoundObject | undefined {
  const pkg = index.byPath.get(path)
  if (!pkg || !isKind(kind) || name === undefined) return
  const row = rowOf(pkg[KINDS[kind].section], name)
  return row && { ...row, kind, name, pkg }
}

/**
 * The object PartCAD calls `reference`, such as `//pub/std/metric:bolt`, or
 * undefined. A name is one object of its package whatever its kind.
 */
export function findReference(
  index: ContentIndex,
  reference: string
): FoundObject | undefined {
  const colon = reference.indexOf(':')
  if (colon === -1) return
  const pkg = index.byPackage.get(reference.slice(0, colon))
  const name = reference.slice(colon + 1).split(';')[0]!
  for (const kind of pkg ? KIND_NAMES : []) {
    const row = rowOf(pkg![KINDS[kind].section], name)
    if (row) return { ...row, kind, name, pkg: pkg! }
  }
}

/**
 * The address of every page, for a site generator to make them all: as the
 * decoded segments below the base, `['part', 'std', 'metric:bolt']`. The first,
 * `[]`, is the base itself.
 */
export function pagesOf(content: Content): string[][] {
  const pages: string[][] = [[]]
  for (const pkg of indexContent(content).byPath.values()) {
    const at = pkg.name.split('/').filter(Boolean)
    pages.push(['package', ...at])
    for (const kind of KIND_NAMES) {
      for (const { name } of objectsOf(pkg, kind)) {
        pages.push(`${kind}${pkg.name}:${name}`.split('/'))
      }
    }
  }
  return pages
}

/**
 * Where a reference to `<package>:<name>` leads.
 *
 * The object's page when it was exported. Otherwise the external repository the
 * package is in, which has a page and lists nothing. Otherwise nowhere: a
 * package outside of what was exported.
 */
export function resolve(
  index: ContentIndex,
  base: string,
  packageName: string,
  name: string
): Resolved {
  const object = findReference(index, `${packageName}:${name}`)
  if (object) {
    const { kind, pkg } = object
    return { kind, to: objectUrl(base, kind, pkg, object.name) }
  }
  for (let above = packageName; above.length > 2;) {
    const found = index.byPackage.get(above)
    if (found?.external) {
      return { external: true, to: packageUrl(base, found) }
    }
    if (found) return {}
    above = above.slice(0, Math.max(above.lastIndexOf('/'), 0))
  }
  return {}
}

/** Packages and objects whose name or description has every word of `text`, up to `limit` of them. */
export function search(
  index: ContentIndex,
  text: string,
  limit = 200
): Found[] {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean)
  const found: Found[] = []
  const matches = (...fields: (string | undefined)[]) => {
    const all = fields.filter(Boolean).join('\n').toLowerCase()
    return words.every((word) => all.includes(word))
  }
  for (const pkg of index.byPath.values()) {
    if (matches(pkg.package, pkg.desc)) found.push({ kind: 'package', pkg })
    for (const kind of KIND_NAMES) {
      for (const object of objectsOf(pkg, kind)) {
        if (matches(object.name, object.desc)) found.push(object)
      }
    }
    if (found.length >= limit) return found.slice(0, limit)
  }
  return found
}

const ANALYSES: Record<string, string> = {
  fea: 'Static',
  dynamic: 'Dynamic',
  thermal: 'Thermal',
  cfd: 'CFD',
  warpage: 'Warpage'
}

export const QUALIFICATION = {
  basic: 'Basic',
  topology: 'Topology',
  simulation: 'Simulation',
  other: 'Other'
}

const group = (
  id: string,
  label: string,
  tabs: (string[] | false | undefined)[]
): TabGroup => ({
  id,
  label,
  tabs: tabs
    .filter((tab) => Array.isArray(tab))
    .map(([id, label]) => ({ id: id!, label: label! }))
})

/**
 * The tabs of an object: groups, each with its tabs, in the Digital Thread's
 * order. Only what there is something to show in, except for what this
 * component cannot do and says so.
 */
export function tabsOf(
  details: Pick<Details, 'kind'> & Partial<Details>
): TabGroup[] {
  const { kind } = details
  const shape = ['part', 'assembly', 'scene'].includes(kind)
  const groups: TabGroup[] = []
  if (details.requirements) {
    groups.push(
      group('requirements', 'Requirements', [['requirements', 'Requirements']])
    )
  }
  if (CMF_KINDS.includes(kind)) {
    groups.push(group('design', 'Design', [['cmf', 'CMF']]))
  } else if (kind !== 'software') {
    groups.push(
      group('design', 'Design', [
        kind !== 'sketch' && ['3d', '3D'],
        kind !== 'interface' && ['2d', '2D'],
        details.cmf && ['cmf', 'CMF']
      ])
    )
  }
  if (details.analyses) {
    groups.push(
      group(
        'analysis',
        'Analysis',
        // In this order, and one this does not know yet after them, by its key
        [
          ...new Set([
            ...Object.keys(ANALYSES),
            ...Object.keys(details.analyses)
          ])
        ]
          .filter((id) => details.analyses?.[id])
          .map((id) => [id, ANALYSES[id] ?? id])
      )
    )
  }
  if (shape) {
    const made =
      details.manufacturing || details.build?.children?.length || details.bom
    if (made || details.vendor) {
      groups.push(
        group('manufacturing', 'Manufacturing', [
          kind !== 'scene' &&
            Boolean(
              details.manufacturing || details.build?.children?.length
            ) && ['build', 'Build'],
          Boolean(details.vendor) && ['buy', 'Buy'],
          details.bom && ['bom', 'Bill of Materials']
        ])
      )
    }
  }
  // Only where the package has a receipt ('partcad-qual.yaml').
  if (details.qualification) {
    const { tests = [], simulations = {} } = details.qualification
    const has = (subtype: string) =>
      tests.some((test) => test.subtype === subtype)
    groups.push(
      group('qualification', 'Qualification', [
        (!tests.length || has('basic')) && ['basic', QUALIFICATION.basic],
        has('topology') && ['topology', QUALIFICATION.topology],
        Boolean(Object.keys(simulations).length > 0 || details.simulations) && [
          'simulation',
          QUALIFICATION.simulation
        ],
        has('other') && ['other', QUALIFICATION.other]
      ])
    )
  }
  groups.push(
    group('operations', 'Operations', [
      ['revisions', 'Revisions'],
      details.dependencies && kind !== 'software' && ['deps', 'Dependencies'],
      details.usedBy && ['usedby', 'Used By'],
      shape && ['impact', 'Impact']
    ])
  )
  return groups.filter((each) => each.tabs.length > 0)
}

/** The tab an object opens on, as `<group>/<tab>`: its design, where it has one. */
export function defaultTab(groups: TabGroup[]): string {
  const first = groups.find((each) => each.id === 'design') ?? groups[0]
  return first ? `${first.id}/${first.tabs[0]!.id}` : ''
}

/** The tab that was asked for, where there is one of that name; `fallback` otherwise. */
export function tabOr(
  asked: string | null | undefined,
  groups: TabGroup[],
  fallback: string
): string {
  const [groupId, tabId] = (asked ?? '').split('/')
  const group = groups.find((each) => each.id === groupId)
  return group?.tabs.some((tab) => tab.id === tabId) ? asked! : fallback
}
