'use client'

import type {
  Configurator as ConfiguratorStore,
  ConfiguratorOptions
} from '@partcad/core'
import {
  buyView,
  configuratorView,
  optionsView,
  priceView,
  productStageView,
  productViewControlsView
} from '@partcad/core'
import type { FrameProps } from '@partcad/react-prerendered'
import { Frame, Rendered } from '@partcad/react-prerendered'
import type { ReactNode } from 'react'

import {
  ConfiguratorContext,
  useConfigurator,
  useConfiguratorContext
} from './hooks.js'

export interface ConfiguratorProviderProps {
  /** What `useConfigurator()` answered. */
  configurator: ConfiguratorStore
  children?: ReactNode
}

/** Gives a configurator to the components inside, and puts no element around them. */
export function ConfiguratorProvider({
  configurator,
  children
}: ConfiguratorProviderProps) {
  return (
    <ConfiguratorContext value={configurator}>{children}</ConfiguratorContext>
  )
}

export interface PriceProps {
  /** How a price is written, such as `de-DE`. English without it. */
  locale?: string
}

export type ConfiguratorProps = ConfiguratorOptions &
  PriceProps &
  FrameProps & {
    /** What the product is called, rather than by its name in PartCAD. */
    title?: string
    /** Show the controls of the camera and of how the product is drawn. */
    controls?: boolean
  }

/** One product: its 3D view, its options and its price, of what `configurator.py` wrote. */
export function Configurator({
  product,
  src,
  assetsUrl,
  values,
  title,
  controls,
  locale,
  children,
  ...frame
}: ConfiguratorProps) {
  const configurator = useConfigurator({ product, src, assetsUrl, values })
  return (
    <ConfiguratorProvider configurator={configurator}>
      <Frame {...frame}>
        {children ?? (
          <Rendered
            view={configuratorView(configurator, { title, controls, locale })}
          />
        )}
      </Frame>
    </ConfiguratorProvider>
  )
}

/** The parameters, each with a control to choose its value by. */
export function Options() {
  return <Rendered view={optionsView(useConfiguratorContext())} />
}

/** What it costs as it is chosen. */
export function Price({ locale }: PriceProps) {
  return <Rendered view={priceView(useConfiguratorContext(), locale)} />
}

/** The button that will buy it. It cannot be pressed yet. */
export function BuyButton() {
  return <Rendered view={buyView()} />
}

/** The product in 3D. It fills the element it is in, which has to have a height. */
export function Stage() {
  return <Rendered view={productStageView(useConfiguratorContext())} />
}

/** Where the camera looks from, the opacity, and the animation. */
export function ViewControls() {
  return <Rendered view={productViewControlsView(useConfiguratorContext())} />
}
