// What each tab but the 3D one shows of an object, from what `prerender.py`
// wrote of it. `repository` is what makes a reference a link, where there is one.
import { KINDS, QUALIFICATION } from '../content.js'
import type { Repository } from '../repository.js'
import type { Block, Details, PlanStep, Test, Use } from '../types.js'
import type { View, ViewElement } from '../view.js'
import { h, part } from '../view.js'
import {
  badge,
  fields,
  nothing,
  reference,
  referenceTo,
  unsupported
} from './common.js'

type Links = Repository | undefined

const table = (head: string[], rows: ViewElement[]) =>
  part(
    'div',
    'scroll',
    h(
      'table',
      {},
      h(
        'thead',
        {},
        h(
          'tr',
          {},
          head.map((title) => h('th', { key: title }, title))
        )
      ),
      h('tbody', {}, rows)
    )
  )

const tableRow = (key: string | number, ...cells: View[]) =>
  h('tr', { key: String(key) }, ...cells.map((cell) => h('td', {}, cell)))

const REQUIREMENTS: Record<string, string> = {
  features: 'Features',
  ports: 'Ports',
  interfaces: 'Interfaces',
  physics: 'Physics',
  match: 'Matches',
  price: 'Price',
  has: 'Specified'
}

export function requirementsView(details: Details): View {
  const { features = [], requirements: measured = [] } =
    details.requirements ?? {}
  const sections = [...new Set(measured.map((row) => row.section))]
  return [
    features.length > 0 &&
      h(
        'section',
        { key: 'features', part: 'section' },
        h('h3', {}, 'Features'),
        fields({ '': features })
      ),
    ...sections.map((section) =>
      h(
        'section',
        { key: section, part: 'section' },
        h('h3', {}, REQUIREMENTS[section] ?? section),
        table(
          ['Name', 'Required'],
          measured
            .filter((row) => row.section === section)
            .map((row, i) =>
              tableRow(i, row.name, String(row.requirement ?? ''))
            )
        )
      )
    )
  ]
}

const swatch = (color: string | undefined) =>
  color &&
  h('span', {
    part: 'swatch',
    style: { background: color },
    attributes: { 'aria-hidden': 'true' }
  })

// PartCAD's own colours carry the value in the name, which says it better.
const cmfName = (repository: Links, name: string): View =>
  name.startsWith('//builtin/color:')
    ? h('code', {}, `#${name.split('color=').pop()}`)
    : referenceTo(repository, name)

export const cmfView = (repository: Links, { cmf }: Details): View =>
  table(
    ['Item', 'Count', 'Color, material, finish', 'Notes'],
    (cmf?.items ?? []).map((item) => {
      const sets = item.cmf?.sets ?? []
      return tableRow(
        item.name,
        referenceTo(repository, item.name),
        item.count,
        sets.length === 0
          ? 'Not specified'
          : part(
              'ul',
              'sets',
              sets.map((set, i) =>
                h(
                  'li',
                  { key: String(i) },
                  swatch(set.display),
                  (['color', 'material', 'finish'] as const).map((key) => {
                    const name = set[key]
                    return name && h('span', { key }, cmfName(repository, name))
                  })
                )
              )
            ),
        item.error ?? (item.findings.join('; ') || item.exempt)
      )
    })
  )

export function declarationView({ declaration, errors }: Details): View {
  if (!declaration) {
    return nothing(`The declaration could not be read: ${errors?.declaration}`)
  }
  const { display, displayText, facts, ids, desc, alias } = declaration
  return part(
    'div',
    'declaration',
    display && h('div', { part: 'big-swatch', style: { background: display } }),
    fields({
      Reference: declaration.reference,
      desc,
      alias,
      Color: displayText,
      ...facts,
      ids
    })
  )
}

export const analysisView = (details: Details, analysis: string): View => [
  ...(details.analyses?.[analysis] ?? []).map((scenario) =>
    h(
      'section',
      { key: scenario.name, part: 'result' },
      h('h3', {}, scenario.name),
      scenario.desc && h('p', {}, scenario.desc),
      fields({
        Implementation: scenario.implementation,
        Conditions: scenario.features
      }),
      Boolean(scenario.validation) &&
        h('pre', {}, String(scenario.validation).trim())
    )
  ),
  h('div', { key: 'unsupported' }, unsupported('Running this analysis:'))
]

const planStep = (repository: Links, step: PlanStep, i: number): ViewElement =>
  h(
    'li',
    { key: String(step.id ?? i) },
    referenceTo(
      repository,
      step.name,
      step.type === 'link' ? step.title : undefined
    ),
    (step.count ?? 1) > 1 && ` × ${step.count}`,
    Boolean(step.children?.length) &&
      h(
        'ol',
        {},
        step.children!.map((child, i) => planStep(repository, child, i))
      )
  )

export function buildView(repository: Links, details: Details): View {
  const steps = details.build?.children ?? []
  return h(
    'div',
    {},
    details.manufacturing && fields(details.manufacturing),
    steps.length > 0 && h('h3', {}, 'Put together in this order'),
    steps.length > 0 &&
      part(
        'ol',
        'plan',
        steps.map((step, i) => planStep(repository, step, i))
      )
  )
}

export const buyView = (details: Details): View =>
  h(
    'div',
    {},
    fields({
      Vendor: details.vendor,
      SKU: details.sku,
      'Items per SKU': details.count_per_sku,
      url: details.url
    }),
    unsupported('Finding suppliers and prices:')
  )

export function bomView(repository: Links, { bom }: Details): View {
  if (!bom || bom.items.length === 0) {
    return nothing('Nothing has to be procured.')
  }
  return h(
    'div',
    {},
    table(
      ['Item', 'Kind', 'Count', 'Vendor', 'SKU', 'Description'],
      bom.items.map((item) =>
        tableRow(
          item.name,
          referenceTo(repository, item.name),
          item.kind,
          item.count,
          item.vendor,
          item.sku,
          item.desc
        )
      )
    ),
    h('p', {}, `${bom.total} item${bom.total === 1 ? '' : 's'} in total`)
  )
}

const VERDICTS: Record<string, string> = {
  passed: 'Passed',
  failed: 'Failed',
  warned: 'Warning',
  skipped: 'Skipped',
  'not-applicable': 'Not applicable',
  'not-made': 'Not made'
}

const verdictOf = (verdict: string | undefined) =>
  h(
    'span',
    { part: 'verdict', attributes: { 'data-verdict': verdict } },
    VERDICTS[verdict ?? ''] ?? verdict ?? 'Unknown'
  )

function blockOf(block: Block, i: number): ViewElement {
  const key = String(i)
  if (block.type === 'list') {
    const items = block.items ?? []
    return h(
      'ul',
      { key },
      items.map((item, i) => h('li', { key: String(i) }, item))
    )
  }
  const tag = { code: 'pre', heading: 'h4' }[block.type] ?? 'p'
  return h(tag, { key }, block.text)
}

const testOf = (test: Test) =>
  h(
    'section',
    { key: test.name, part: 'result' },
    h('h3', {}, test.title ?? test.name, ' ', verdictOf(test.verdict)),
    Boolean(test.blocks?.length) &&
      h(
        'details',
        {},
        h('summary', {}, 'What it checks'),
        test.blocks!.map(blockOf)
      )
  )

export function qualificationView(details: Details, tab: string): View {
  const {
    file,
    current,
    tests = [],
    simulations = {}
  } = details.qualification ?? { file: '' }
  const asked = tests.filter((test) => test.subtype === tab)
  // Most checks are of another kind of object. Those are named, and that is all.
  const applies = (test: Test) => test.verdict !== 'not-applicable'
  const others = asked.filter((test) => !applies(test))
  const declared = new Map(
    (details.simulations ?? []).map((each) => [each.name, each])
  )
  const names = [...new Set([...declared.keys(), ...Object.keys(simulations)])]
  return h(
    'div',
    {},
    current === false &&
      h(
        'p',
        { part: 'warning', attributes: { role: 'alert' } },
        'The object has changed since these results were recorded in ',
        h('code', {}, file),
        '.'
      ),
    tab === 'simulation'
      ? names.map((name) =>
          h(
            'section',
            { key: name, part: 'result' },
            h(
              'h3',
              {},
              name,
              ' ',
              simulations[name]
                ? verdictOf(simulations[name])
                : badge('no result recorded')
            ),
            declared.get(name)?.desc && h('p', {}, declared.get(name)!.desc)
          )
        )
      : asked.filter(applies).map(testOf),
    others.length > 0 &&
      part(
        'p',
        'note',
        `Not applicable: ${others.map((test) => test.title ?? test.name).join(', ')}`
      ),
    tab !== 'simulation' &&
      asked.length === 0 &&
      nothing(
        h('code', {}, file),
        ` records no ${(QUALIFICATION[tab as keyof typeof QUALIFICATION] ?? tab).toLowerCase()} results for this object.`
      ),
    unsupported('Testing it again:')
  )
}

export const revisionsView = (revision: string | undefined): View =>
  h(
    'div',
    {},
    revision
      ? h('p', {}, 'Shown at revision ', h('code', {}, revision))
      : nothing('The revision of this package is not known.'),
    unsupported('Other revisions, and what changed between them:')
  )

export const usesView = (
  repository: Links,
  rows: Use[],
  none: string,
  note?: string
): View =>
  h(
    'div',
    {},
    rows.length === 0
      ? nothing(none)
      : table(
          ['Object', 'Kind', 'How', 'Count'],
          rows.map((row) =>
            tableRow(
              `${row.kind}${row.package}:${row.name}`,
              reference(repository, row.package, row.name),
              row.kind && KINDS[row.kind]?.one,
              row.how.join(', '),
              row.count
            )
          )
        ),
    note && part('p', 'note', note),
    unsupported('The same at another revision:')
  )
