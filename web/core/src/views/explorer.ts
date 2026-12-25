import {
  childrenOf,
  KIND_NAMES,
  KINDS,
  objectsOf,
  objectUrl,
  packageUrl,
  shortName
} from '../content.js'
import type { Repository } from '../repository.js'
import { FOUND } from '../repository.js'
import type { FoundObject, Package } from '../types.js'
import type { View, ViewElement } from '../view.js'
import { h, part, region } from '../view.js'
import { link, more, noTwist, twist } from './common.js'

// This many rows of a level are drawn before a way to see the rest.
const PAGE = 100

const mark = (kind: string) =>
  h(
    'span',
    {
      part: 'kind',
      attributes: { 'data-kind': kind, 'aria-hidden': 'true' }
    },
    kind === 'package' ? '▤' : kind === 'external' ? '⇗' : '◆'
  )

const current = (selected: boolean) => (selected ? 'page' : undefined)

const objectRow = (
  repository: Repository,
  { kind, name, pkg }: FoundObject,
  selected = false
): ViewElement =>
  part(
    'div',
    'row',
    noTwist(),
    link(
      repository,
      objectUrl(repository.base, kind, pkg, name),
      {
        part: 'row-link',
        attributes: {
          'aria-current': current(selected),
          title: `${KINDS[kind].one} ${pkg.package}:${name}`
        }
      },
      mark(kind),
      name
    )
  )

function packageRow(repository: Repository, pkg: Package): ViewElement {
  const { explorer, base } = repository
  const { target } = repository.get()
  const { opened, limits } = explorer.get()
  const inside =
    target.path === pkg.name ||
    pkg.name === '/' ||
    target.path.startsWith(`${pkg.name}/`)
  // Until the visitor opens or closes it, it follows the page.
  const open = opened[pkg.name] ?? inside
  const limit = limits[pkg.name] ?? PAGE
  const name = shortName(pkg)
  // Not worked out for a closed package, and most of them are.
  const packages = open ? childrenOf(pkg) : []
  const objects = open ? KIND_NAMES.flatMap((kind) => objectsOf(pkg, kind)) : []
  const count = packages.length + objects.length
  const selected = target.kind === 'package' && target.path === pkg.name
  return h(
    'li',
    { key: pkg.name },
    part(
      'div',
      'row',
      pkg.external
        ? noTwist()
        : twist(name, open, (open) => explorer.open(pkg.name, open)),
      link(
        repository,
        packageUrl(base, pkg),
        {
          part: 'row-link',
          attributes: {
            'aria-current': current(selected),
            title: pkg.external
              ? `External repository ${pkg.package}`
              : pkg.package
          }
        },
        mark(pkg.external ? 'external' : 'package'),
        name
      )
    ),
    count > 0 &&
      h('ul', {}, [
        ...packages.slice(0, limit).map((each) => packageRow(repository, each)),
        ...objects
          .slice(0, Math.max(limit - packages.length, 0))
          .map((object) =>
            h(
              'li',
              { key: `${object.kind}:${object.name}` },
              objectRow(
                repository,
                object,
                object.kind === target.kind &&
                  object.name === target.name &&
                  pkg.name === target.path
              )
            )
          ),
        count > limit &&
          more(count - limit, () => explorer.showMore(pkg.name, limit + PAGE))
      ])
  )
}

/** The box that searches the packages. */
export const searchView = (repository: Repository): View =>
  region('search', repository.explorer, () =>
    h('input', {
      part: 'search',
      attributes: {
        type: 'search',
        placeholder: 'Search packages and objects',
        'aria-label': 'Search packages and objects'
      },
      control: { value: repository.explorer.get().text },
      on: {
        input: (event) =>
          repository.explorer.search((event.target as HTMLInputElement).value)
      }
    })
  )

function foundRow(
  repository: Repository,
  found: Package | FoundObject
): ViewElement {
  if ('pkg' in found) {
    const key = `${found.kind}:${found.pkg.package}:${found.name}`
    return h('li', { key }, objectRow(repository, found))
  }
  return h(
    'li',
    { key: found.package },
    part(
      'div',
      'row',
      noTwist(),
      link(
        repository,
        packageUrl(repository.base, found),
        { part: 'row-link' },
        mark(found.external ? 'external' : 'package'),
        found.package
      )
    )
  )
}

/** The tree of packages, or what the search box finds in it. */
export const packageTreeView = (repository: Repository): View =>
  // Two stores: the page that is shown, and what is open and searched for.
  region('page', repository, () =>
    region('tree', repository.explorer, () => {
      const { index } = repository.get()
      const { found } = repository.explorer.get()
      if (!index) return null
      if (!found) {
        return part('ul', 'tree', [packageRow(repository, index.root)])
      }
      return [
        h(
          'p',
          { key: 'count', part: 'note', attributes: { role: 'status' } },
          found.length === 0
            ? 'Nothing found. External repositories are not searched.'
            : found.length === FOUND
              ? `The first ${FOUND} matches`
              : `${found.length} found`
        ),
        h('ul', { key: 'found', part: 'tree' }, [
          ...found.map((each) =>
            foundRow(repository, 'name' in each ? each : each.pkg)
          )
        ])
      ]
    })
  )

/** The tree of packages with a search box over it. */
export const explorerView = (repository: Repository): View =>
  h(
    'nav',
    { part: 'explorer', attributes: { 'aria-label': 'Packages' } },
    searchView(repository),
    packageTreeView(repository)
  )
