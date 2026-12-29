'use client'

// For Next.js, with the App Router: a repository whose address is the page's.
import type { Navigation } from '@partcad/core'
import { usePathname, useRouter, useSearchParams } from 'next/navigation.js'
import { Suspense, useMemo } from 'react'

import type { RepositoryProps } from './components.js'
import { Repository as AnyRepository } from './components.js'

export interface NextRepositoryProps extends Omit<
  RepositoryProps,
  'navigation' | 'initialLocation' | 'basePath'
> {
  /** The path of the route, such as `/repository` for `app/repository/[[...path]]`. */
  basePath: string
}

function At({
  location,
  ...props
}: NextRepositoryProps & { location: string }) {
  const { push, replace } = useRouter()
  const navigation = useMemo<Navigation>(
    () => ({
      location,
      navigate: (to, options) =>
        // The page stays where it is: only what is in the frame changes.
        (options.replace ? replace : push)(to, { scroll: false })
    }),
    [location, push, replace]
  )
  return <AnyRepository {...props} navigation={navigation} />
}

function AtQuery(props: NextRepositoryProps) {
  const pathname = usePathname()
  const query = useSearchParams().toString()
  return <At {...props} location={query ? `${pathname}?${query}` : pathname} />
}

/**
 * A browser of packages for an optional catch-all route.
 *
 * A page made ahead of time has no query to read, and Next.js asks for
 * something to show until there is one: the same page, on its first tab.
 */
export function Repository(props: NextRepositoryProps) {
  const pathname = usePathname()
  return (
    <Suspense fallback={<At {...props} location={pathname} />}>
      <AtQuery {...props} />
    </Suspense>
  )
}
