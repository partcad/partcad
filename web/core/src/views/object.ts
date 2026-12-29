import { KINDS, tabOr } from '../content.js'
import type { ObjectState, ObjectStore } from '../object.js'
import type { Repository } from '../repository.js'
import type { FoundObject } from '../types.js'
import type { View } from '../view.js'
import { h, part, region } from '../view.js'
import { badge, nothing, outside, unsupported, waiting } from './common.js'
import { modelView } from './model.js'
import { breadcrumbsView } from './package.js'
import * as panels from './panels.js'
import { tabsView } from './tabs.js'

function panelView(
  repository: Repository,
  { details, model }: ObjectState,
  tab: string
): View {
  if (!details) return null
  const [group, id = ''] = tab.split('/')
  switch (group) {
    case 'requirements':
      return panels.requirementsView(details)
    case 'analysis':
      return panels.analysisView(details, id)
    case 'qualification':
      return panels.qualificationView(details, id)
  }
  switch (id) {
    case '3d':
      return model && modelView(model)
    case '2d':
      return details.cover
        ? h('img', {
            part: 'picture',
            attributes: {
              src: repository.asset(details.cover),
              alt: details.name
            }
          })
        : nothing(
            'There is no picture of this object',
            details.errors?.picture && `: ${details.errors.picture}`
          )
    case 'cmf':
      return details.cmf
        ? panels.cmfView(repository, details)
        : panels.declarationView(details)
    case 'build':
      return panels.buildView(repository, details)
    case 'buy':
      return panels.buyView(details)
    case 'bom':
      return panels.bomView(repository, details)
    case 'revisions':
      return panels.revisionsView(details.revision)
    case 'deps':
      return panels.usesView(
        repository,
        details.dependencies ?? [],
        'It uses nothing else.'
      )
    case 'usedby':
      return panels.usesView(
        repository,
        details.usedBy ?? [],
        'Nothing on this website uses it.',
        'Only what is on this website is counted.'
      )
    case 'impact':
      return unsupported('What a change to this object reaches:')
  }
  return null
}

/** One object of a repository: what it is, and its tabs. */
export const objectView = (
  repository: Repository,
  object: FoundObject,
  store: ObjectStore
): View =>
  region(object.data, store, () => {
    const state = store.get()
    const { details, groups, defaultTab, message } = state
    const tab = tabOr(repository.get().tab, groups, defaultTab)
    return h(
      'article',
      { part: 'page' },
      part(
        'header',
        'header',
        breadcrumbsView(repository),
        h(
          'h2',
          {},
          object.name,
          ' ',
          badge(KINDS[object.kind].one),
          object.type && badge(object.type)
        ),
        object.desc && part('p', 'desc', object.desc),
        details?.url && outside(details.url, details.url)
      ),
      details
        ? tabsView(
            groups,
            tab,
            repository.openTab,
            panelView(repository, state, tab)
          )
        : waiting('status', message ?? 'Loading…')
    )
  })

/** The 3D view of one object on its own, once its details are there. */
export const objectModelView = (store: ObjectStore): View =>
  region('object', store, () => {
    const { model, message } = store.get()
    return model ? modelView(model) : waiting('status', message ?? 'Loading…')
  })
