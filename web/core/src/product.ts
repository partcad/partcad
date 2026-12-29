// One product, and what a visitor chooses of it: what `configurator.py` writes,
// and which of its configurations is shown.
import type { BuyHandler } from './checkout.js'
import { leaveFor } from './checkout.js'
import type { Asset } from './fetch.js'
import { assetsAt, directoryOf, loading } from './fetch.js'
import type { Model, ViewOptions } from './model.js'
import { createModel } from './model.js'
import { configurationOf, orderAt } from './order.js'
import type { Store } from './store.js'
import { createStore } from './store.js'
import type { Details, Kind } from './types.js'

/** The layout of a product this library knows; `FORMAT` in `configurator.py`. */
export const PRODUCT_FORMAT = 1

export type Option = string | number | boolean

export interface ProductParameter {
  name: string
  /** `string`, `bool`, `int` or `float`. */
  type: string
  desc?: string
  /** What can be chosen, two at least. */
  values: Option[]
  /** Which of `values` it begins with. */
  default: number
}

/** One combination of values, as it was built. */
export interface Configuration {
  /** What PartCAD makes it under: `hook;size=M,width=40`. The `sku` of an order. */
  name: string
  /** The address of the tree the 3D view draws, relative to `assetsUrl`. */
  model?: string
  /** The address of its picture, relative to `assetsUrl`. */
  cover?: string
  /** In the product's `currency`; without one, nobody knows. */
  price?: number
  /** It could not be built. */
  error?: boolean
}

/** What `configurator.py` writes. */
export interface Product {
  format: number
  /** Its PartCAD name: `//shop:hook`. */
  object: string
  package: string
  name: string
  kind: Kind
  /** What to call it, where `name` is not for people. */
  title?: string
  desc?: string
  /** The address of the directory the shapes are in, relative to `assetsUrl`. */
  geometry: string
  /** An ISO 4217 code, where there are prices. */
  currency?: string
  parameters: ProductParameter[]
  /**
   * One for each combination of values, the last parameter's changing first;
   * null for one that was left out.
   */
  configurations: (Configuration | null)[]
}

export interface ConfiguratorState {
  status: 'loading' | 'ready' | 'failed' | 'incompatible'
  message?: string
  product?: Product
  /** Which of its `values` each parameter has, in the order of `parameters`. */
  chosen: number[]
  /** The same, by name: what an order would say. */
  values: Record<string, Option>
  /** What was chosen; without one, it cannot be had. */
  configuration?: Configuration
  /** The 3D view. Of what could be had last, while `configuration` is missing. */
  model?: Model
  /** `busy` from a click on Buy until the visitor is sent on; `failed` when that did not work. */
  purchase: 'idle' | 'busy' | 'failed'
}

export interface Configurator extends Store<ConfiguratorState> {
  readonly asset: Asset
  /** Choose a value of a parameter; the one nearest to it, of a number. */
  choose(name: string, value: Option): void
  /**
   * Buy what is chosen: `handler` is called with the order, and the visitor sent
   * where it answers. Nothing happens while that cannot be had, or is under way.
   */
  buy(handler: BuyHandler): Promise<void>
}

/** The 3D view of a product. All of it is off that a visitor did not come for. */
export interface ProductViewOptions extends ViewOptions {
  /** Show the controls of the camera, the opacity and the animation. */
  controls?: boolean
}

export interface ConfiguratorOptions {
  /** What `configurator.py` wrote. This, or `src`. */
  product?: Product
  /** Its address, to be fetched. */
  src?: string
  /** What the addresses in it are relative to: the directory of `src`, or `/`. */
  assetsUrl?: string
  /** What is chosen at first, by the name of the parameter; the defaults without it. */
  values?: Record<string, Option>
  /** How the 3D view begins; from an angle, and with nothing around it, without this. */
  view?: ViewOptions
}

/** Which of a parameter's values is meant by `value`; -1 for none. */
function indexOf({ values }: ProductParameter, value: Option): number {
  const exact = values.findIndex((each) => String(each) === String(value))
  const number = Number(value)
  if (
    exact !== -1 ||
    typeof values[0] !== 'number' ||
    String(value).trim() === '' ||
    Number.isNaN(number)
  ) {
    return exact
  }
  const off = (values as number[]).map((each) => Math.abs(each - number))
  return off.indexOf(Math.min(...off))
}

/** What is chosen at first: what was asked for, or else the first that can be had. */
function begin(product: Product, asked: Record<string, Option> = {}): number[] {
  const { parameters, configurations } = product
  const chosen = parameters.map((parameter) => {
    const value = asked[parameter.name]
    const index = value === undefined ? -1 : indexOf(parameter, value)
    return index === -1 ? parameter.default : index
  })
  if (configurationOf(product, chosen)) return chosen
  let first = configurations.findIndex((each) => each && !each.error)
  if (first === -1) return chosen
  return parameters
    .map(({ values }) => values.length)
    .reduceRight<number[]>((found, length) => {
      found.unshift(first % length)
      first = Math.floor(first / length)
      return found
    }, [])
}

/** One value a visitor may choose. */
export interface Choice {
  value: Option
  chosen: boolean
  /** Whether it can be had with everything else as it is chosen. */
  available: boolean
}

/** The values of a parameter, with what is chosen beside it. */
export function choicesOf(
  { product, chosen }: ConfiguratorState,
  name: string
): Choice[] {
  const at = product?.parameters.findIndex((each) => each.name === name) ?? -1
  if (!product || at === -1) return []
  return product.parameters[at]!.values.map((value, i) => ({
    value,
    chosen: chosen[at] === i,
    available: configurationOf(product, chosen.with(at, i)) !== undefined
  }))
}

/**
 * A price as text, `$12.00`. In English unless `locale` says otherwise, and not
 * as the browser does: a page made on a server has to come out the same.
 */
export const formatPrice = (
  price: number,
  currency: string,
  locale = 'en'
): string =>
  new Intl.NumberFormat(locale, { style: 'currency', currency }).format(price)

const detailsOf = (product: Product, { model, cover }: Configuration) =>
  ({
    object: product.object,
    package: product.package,
    name: product.name,
    kind: product.kind,
    geometry: product.geometry,
    model,
    cover
  }) satisfies Details

export function createConfigurator({
  product: given,
  src,
  assetsUrl,
  values,
  view
}: ConfiguratorOptions): Configurator {
  const asset = assetsAt(assetsUrl ?? (src ? directoryOf(src) : '/'))

  /** What the state is once `chosen` is. */
  const stateOf = (
    product: Product,
    chosen: number[],
    model?: Model
  ): Partial<ConfiguratorState> => {
    const configuration = configurationOf(product, chosen)
    if (configuration) {
      const details = detailsOf(product, configuration)
      if (model) model.show(details)
      else
        model = createModel(details, asset, {
          ...view,
          axes: view?.axes ?? false
        })
    }
    return {
      chosen,
      values: Object.fromEntries(
        product.parameters.map(({ name, values }, i) => [
          name,
          values[chosen[i]!]!
        ])
      ),
      configuration,
      model
    }
  }

  const accept = (product: Product): Partial<ConfiguratorState> =>
    product?.format === PRODUCT_FORMAT
      ? {
          status: 'ready',
          message: undefined,
          product,
          ...stateOf(product, begin(product, values))
        }
      : {
          status: 'incompatible',
          message:
            'This product was made by another version of PartCAD than this page is for. Run configurator.py again.'
        }

  const store = createStore<ConfiguratorState>(
    {
      status: 'loading',
      chosen: [],
      values: {},
      purchase: 'idle',
      ...(given
        ? accept(given)
        : src
          ? {}
          : {
              status: 'failed' as const,
              message: 'There is no product: give it one, or a src.'
            })
    },
    () => {
      if (!src || given || store.get().product) return () => {}
      return loading<Product>(
        src,
        (product) => store.set(accept(product)),
        (error) =>
          store.set({
            status: 'failed',
            message: `This product cannot be loaded: ${error.message}`
          })
      )
    }
  )

  return {
    get: store.get,
    subscribe: store.subscribe,
    asset,
    choose(name, value) {
      const { product, chosen, model, purchase } = store.get()
      const at =
        product?.parameters.findIndex((each) => each.name === name) ?? -1
      if (!product || at === -1) return
      const index = indexOf(product.parameters[at]!, value)
      if (index === -1 || index === chosen[at]) return
      store.set({
        ...stateOf(product, chosen.with(at, index), model),
        // What did not work was to buy another one.
        purchase: purchase === 'busy' ? 'busy' : 'idle'
      })
    },
    async buy(handler) {
      const { product, chosen, purchase } = store.get()
      const order = product && orderAt(product, chosen)
      if (!order || purchase === 'busy') return
      const end = () => store.set({ purchase: 'idle' })
      store.set({ purchase: 'busy' })
      try {
        const address = await handler(order)
        if (!address || !leaveFor(address, end)) end()
      } catch (error) {
        console.error('PartCAD: this cannot be bought', error)
        store.set({ purchase: 'failed' })
      }
    }
  }
}
