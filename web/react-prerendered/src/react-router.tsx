'use client'

// For React Router 7 and newer: a repository whose address is the router's.
import type { Navigation } from '@partcad/core'
import { useMemo } from 'react'
import { useHref, useLocation, useNavigate } from 'react-router'

import type { RepositoryProps } from './components.js'
import { Repository as AnyRepository } from './components.js'

export interface RouterRepositoryProps extends Omit<
  RepositoryProps,
  'navigation' | 'initialLocation' | 'basePath'
> {
  /** The path the route is at, such as `/repository` for `<Route path='/repository/*'>`. */
  basePath: string
}

/** A browser of packages, for a route that takes everything below `basePath`. */
export function Repository(props: RouterRepositoryProps) {
  const { pathname, search } = useLocation()
  const navigate = useNavigate()
  // What the router puts before a path: a '#', or the directory of the site.
  const before = useHref('/').replace(/\/$/, '')
  const navigation = useMemo<Navigation>(
    () => ({
      location: pathname + search,
      href: (to) => before + to,
      navigate: (to, options) => void navigate(to, options)
    }),
    [pathname, search, before, navigate]
  )
  return <AnyRepository {...props} navigation={navigation} />
}
