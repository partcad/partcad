'use client'

import type {
  BuyOptions,
  Configurator as ConfiguratorStore,
  ConfiguratorOptions,
  ProductViewOptions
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
import { createContext, useContext } from 'react'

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

/** What a `<BuyButton>` inside does, where it is not told itself. */
const BuyContext = createContext<BuyOptions>({})

export type ConfiguratorProps = Omit<ConfiguratorOptions, 'view'> &
  PriceProps &
  BuyOptions &
  FrameProps & {
    /** What to call the product here, rather than as `configurator.py` was told. */
    title?: string
    /** How its 3D view begins, and what is around it: nothing, without this. */
    view?: ProductViewOptions
  }

/** One product: its 3D view, its options and its price, of what `configurator.py` wrote. */
export function Configurator({
  product,
  src,
  assetsUrl,
  values,
  title,
  view,
  locale,
  onBuy,
  buyLabel,
  children,
  ...frame
}: ConfiguratorProps) {
  const options = { product, src, assetsUrl, values, view }
  const configurator = useConfigurator(options)
  const buying = { onBuy, buyLabel }
  return (
    <ConfiguratorProvider configurator={configurator}>
      <BuyContext value={buying}>
        <Frame {...frame}>
          {children ?? (
            <Rendered
              view={configuratorView(configurator, {
                title,
                controls: view?.controls,
                locale,
                ...buying
              })}
            />
          )}
        </Frame>
      </BuyContext>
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

export type BuyButtonProps = BuyOptions

/** The button that buys it: what `onBuy` does, here or on the `<Configurator>` around. */
export function BuyButton({ onBuy, buyLabel }: BuyButtonProps) {
  const around = useContext(BuyContext)
  return (
    <Rendered
      view={buyView(useConfiguratorContext(), {
        onBuy: onBuy ?? around.onBuy,
        buyLabel: buyLabel ?? around.buyLabel
      })}
    />
  )
}

/** The product in 3D. It fills the element it is in, which has to have a height. */
export function Stage() {
  return <Rendered view={productStageView(useConfiguratorContext())} />
}

/** Where the camera looks from, the opacity, and the animation. */
export function ViewControls() {
  return <Rendered view={productViewControlsView(useConfiguratorContext())} />
}
