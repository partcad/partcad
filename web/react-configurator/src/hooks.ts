'use client'

import type { Configurator, ConfiguratorOptions } from '@partcad/core'
import { createConfigurator } from '@partcad/core'
import { createContext, useContext, useMemo } from 'react'

/**
 * A configurator, for as long as the component is there. It is made anew when
 * the product or its addresses change; the `values` and the `view` it begins with
 * are not followed.
 */
export function useConfigurator(options: ConfiguratorOptions): Configurator {
  const { product, src, assetsUrl } = options
  return useMemo(
    () => createConfigurator(options),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- where it begins is not followed
    [product, src, assetsUrl]
  )
}

export const ConfiguratorContext = createContext<Configurator | null>(null)

/** The configurator of the `<Configurator>` or `<ConfiguratorProvider>` around. */
export function useConfiguratorContext(): Configurator {
  const configurator = useContext(ConfiguratorContext)
  if (!configurator) {
    throw new Error('PartCAD: this has to be inside a <Configurator>')
  }
  return configurator
}
