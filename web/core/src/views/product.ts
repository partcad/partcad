// One product to choose the configuration of: its 3D view, its options, its price.
import type { Configurator, Option, ProductParameter } from '../product.js'
import { choicesOf, formatPrice } from '../product.js'
import type { View, ViewElement, ViewEvent } from '../view.js'
import { h, part, region } from '../view.js'
import { waiting } from './common.js'
import { stageView, viewControlsView } from './model.js'

// More than this are a list to open, rather than buttons beside each other.
const BUTTONS = 6

/** The name of a parameter as a label: 'peg_length' is 'Peg length'. */
const labelOf = (name: string) => {
  const words = name.replace(/[_-]+/g, ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

const textOf = (value: Option) =>
  typeof value === 'boolean' ? (value ? 'Yes' : 'No') : String(value)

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

/** The button that will buy it. There is nothing behind it yet, so it cannot be pressed. */
export const buyView = (): View =>
  h(
    'button',
    {
      part: 'buy',
      attributes: {
        type: 'button',
        disabled: true,
        title: 'Buying online is not available yet'
      }
    },
    'Buy'
  )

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

/** A page of one product: `title` instead of its PartCAD name, `controls` for the camera's. */
export const configuratorView = (
  configurator: Configurator,
  {
    title,
    controls = false,
    locale
  }: { title?: string; controls?: boolean; locale?: string } = {}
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
        h('h2', {}, title ?? labelOf(product.name)),
        product.desc && part('p', 'desc', product.desc),
        optionsView(configurator),
        part('div', 'purchase', priceView(configurator, locale), buyView())
      )
    )
  })
