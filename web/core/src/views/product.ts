// One product to choose the configuration of: its 3D view, its options, its price.
import type { BuyHandler } from '../checkout.js'
import { labelOf, textOf } from '../order.js'
import type { Configurator, Option, ProductParameter } from '../product.js'
import { choicesOf, formatPrice } from '../product.js'
import type { View, ViewElement, ViewEvent } from '../view.js'
import { h, part, region } from '../view.js'
import { waiting } from './common.js'
import { stageView, viewControlsView } from './model.js'

// More than this are a list to open, rather than buttons beside each other.
const BUTTONS = 6

/** Whether values are numbers a slider can go through: more than two, evenly apart. */
function isEven(values: Option[]): values is number[] {
  if (values.length < 3 || values.some((each) => typeof each !== 'number')) {
    return false
  }
  const numbers = values as number[]
  const step = numbers[1]! - numbers[0]!
  return (
    step > 0 &&
    numbers.every(
      (each, i) => Math.abs(each - (numbers[0]! + i * step)) < step * 1e-6
    )
  )
}

const valueOf = (event: ViewEvent) => (event.target as HTMLInputElement).value

function optionView(
  configurator: Configurator,
  { name, desc, values }: ProductParameter
): ViewElement {
  const choices = choicesOf(configurator.get(), name)
  const at = choices.findIndex(({ chosen }) => chosen)
  const label = labelOf(name)
  const choose = (event: ViewEvent) =>
    configurator.choose(name, values[Number(valueOf(event))]!)
  const note = desc && part('span', 'option-desc', desc)

  if (
    values.length === 2 &&
    values.every((each) => typeof each === 'boolean')
  ) {
    return h(
      'label',
      { key: name, part: 'option' },
      part(
        'span',
        'option-row',
        part('span', 'option-name', label),
        h('input', {
          part: 'switch',
          attributes: { type: 'checkbox' },
          control: { checked: values[at] === true },
          on: {
            change: (event) =>
              configurator.choose(
                name,
                (event.target as HTMLInputElement).checked
              )
          }
        })
      ),
      note
    )
  }
  if (isEven(values)) {
    // By their place in the list, which has no rounding to get wrong.
    return h(
      'label',
      { key: name, part: 'option' },
      part(
        'span',
        'option-row',
        part('span', 'option-name', label),
        part('span', 'option-value', textOf(values[at]!))
      ),
      note,
      h('input', {
        part: 'range',
        attributes: {
          type: 'range',
          min: 0,
          max: values.length - 1,
          step: 1,
          'aria-label': label,
          'aria-valuetext': textOf(values[at]!)
        },
        control: { value: String(at) },
        on: { input: choose }
      })
    )
  }
  if (values.length > BUTTONS) {
    return h(
      'label',
      { key: name, part: 'option' },
      part('span', 'option-name', label),
      note,
      h(
        'select',
        {
          part: 'list',
          attributes: { 'aria-label': label },
          control: { value: String(at) },
          on: { change: choose }
        },
        choices.map(({ value, chosen, available }, i) =>
          h(
            'option',
            {
              key: String(i),
              attributes: { value: String(i) },
              control: { selected: chosen }
            },
            available ? textOf(value) : `${textOf(value)} (not available)`
          )
        )
      )
    )
  }
  return h(
    'fieldset',
    { key: name, part: 'option' },
    part('legend', 'option-name', label),
    note,
    part(
      'div',
      'choices',
      choices.map(({ value, chosen, available }, i) =>
        h(
          'label',
          {
            key: String(i),
            part: 'choice',
            attributes: {
              'data-available': String(available),
              title: available
                ? undefined
                : 'Not available with the other options'
            }
          },
          h('input', {
            // A form keeps its own names to itself, so two products may share one.
            attributes: { type: 'radio', name, value: String(i) },
            control: { checked: chosen },
            on: { change: choose }
          }),
          textOf(value)
        )
      )
    )
  )
}

/** The parameters, each with a control to choose its value by. */
export const optionsView = (configurator: Configurator): View =>
  region('options', configurator, () => {
    const { product } = configurator.get()
    if (!product || product.parameters.length === 0) return null
    return h(
      'form',
      {
        part: 'options',
        attributes: { 'aria-label': 'Options' },
        // It asks nobody anything: what is chosen is there at once.
        on: { submit: (event) => event.preventDefault() }
      },
      product.parameters.map((parameter) => optionView(configurator, parameter))
    )
  })

/** What it costs as it is chosen, or why there is no price. */
export const priceView = (configurator: Configurator, locale?: string): View =>
  region('price', configurator, () => {
    const { product, configuration } = configurator.get()
    if (!product) return null
    const price = configuration?.price
    const known = price !== undefined && product.currency !== undefined
    return h(
      'p',
      {
        part: 'price',
        attributes: { role: 'status', 'data-known': String(known) }
      },
      known
        ? formatPrice(price, product.currency!, locale)
        : configuration
          ? 'Price on request'
          : 'Not available with these options'
    )
  })

export interface BuyOptions {
  /** What the button does. Without it, it is there and cannot be pressed. */
  onBuy?: BuyHandler
  /** What it says; `Buy` without it. */
  buyLabel?: string
}

/** The button that buys what is chosen, and a line below it when that did not work. */
export const buyView = (
  configurator: Configurator,
  { onBuy, buyLabel = 'Buy' }: BuyOptions = {}
): View =>
  region('buy', configurator, () => {
    const { configuration, purchase } = configurator.get()
    const busy = purchase === 'busy'
    return [
      h(
        'button',
        {
          key: 'buy',
          part: 'buy',
          attributes: {
            type: 'button',
            disabled: !onBuy || !configuration,
            // Not disabled while it works, which would take the keyboard off it.
            'aria-disabled': busy ? 'true' : undefined,
            'aria-busy': busy ? 'true' : undefined,
            title: onBuy ? undefined : 'Buying online is not available yet'
          },
          on: { click: () => onBuy && void configurator.buy(onBuy) }
        },
        busy ? 'One moment…' : buyLabel
      ),
      purchase === 'failed' &&
        h(
          'p',
          { key: 'failed', part: 'buy-failed', attributes: { role: 'alert' } },
          'That did not work. Please try again.'
        )
    ]
  })

/** The product in 3D, as it is chosen. */
export const productStageView = (configurator: Configurator): View =>
  region('product-stage', configurator, () => {
    const { model, configuration, message, status } = configurator.get()
    if (status !== 'ready') return waiting('status', message ?? 'Loading…')
    return h(
      'div',
      {
        part: 'product-stage',
        attributes: { 'data-available': String(Boolean(configuration)) }
      },
      model
        ? stageView(model)
        : waiting('status', 'This product cannot be shown.')
    )
  })

/** Where the camera looks from, and how the product is drawn. */
export const productViewControlsView = (configurator: Configurator): View =>
  region('product-controls', configurator, () => {
    const { model } = configurator.get()
    return model ? viewControlsView(model) : null
  })

export interface ConfiguratorViewOptions extends BuyOptions {
  /** What to call the product here, rather than as `configurator.py` was told. */
  title?: string
  /** Show the controls of the camera, the opacity and the animation. */
  controls?: boolean
  /** How a price is written, such as `de-DE`. */
  locale?: string
}

/** A page of one product. */
export const configuratorView = (
  configurator: Configurator,
  { title, controls = false, locale, ...buying }: ConfiguratorViewOptions = {}
): View =>
  region('product', configurator, () => {
    const { product } = configurator.get()
    if (!product) return productStageView(configurator)
    return h(
      'article',
      { part: 'product' },
      part(
        'div',
        'product-view',
        productStageView(configurator),
        controls && productViewControlsView(configurator)
      ),
      part(
        'div',
        'product-side',
        h('h2', {}, title ?? product.title ?? labelOf(product.name)),
        product.desc && part('p', 'desc', product.desc),
        optionsView(configurator),
        part(
          'div',
          'purchase',
          priceView(configurator, locale),
          buyView(configurator, buying)
        )
      )
    )
  })
