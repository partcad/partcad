import type { Repository } from '../repository.js'
import type { View } from '../view.js'
import { h, region } from '../view.js'
import { waiting } from './common.js'
import { explorerView } from './explorer.js'
import { objectView } from './object.js'
import { packageView } from './package.js'

/** What the address names: a package, an object, or that there is neither. */
export const pageView = (repository: Repository): View =>
  region('page', repository, () => {
    const { status, message, target, pkg, object, details } = repository.get()
    if (status === 'loading') return waiting('status', 'Loading the packages…')
    if (status !== 'ready') return waiting('alert', message)
    if (pkg) return packageView(repository, pkg)
    if (object && details) return objectView(repository, object, details)
    const name = target.name ? `:${target.name}` : ''
    return waiting(
      'alert',
      `There is no ${target.kind} `,
      h('code', {}, target.path + name),
      ' here.'
    )
  })

/** The whole browser: the tree of packages, and the page. */
export const repositoryView = (repository: Repository): View =>
  region('repository', repository, () => {
    const { status } = repository.get()
    return [
      (status === 'ready' || status === 'loading') &&
        region('explorer', repository.explorer, () => explorerView(repository)),
      pageView(repository)
    ]
  })
