// The 3D view: what is beside the stage, and the stage itself.
import type { Model, ModelState, ViewName } from '../model.js'
import { parameterText } from '../model.js'
import type { ModelRow } from '../tree.js'
import { isChecked } from '../tree.js'
import type { Parameter } from '../types.js'
import type { View, ViewElement, ViewEvent } from '../view.js'
import { h, part, region } from '../view.js'
import { button, more, noTwist, twist, unsupported, waiting } from './common.js'

// Beyond this a level is cut, with a way to see the rest: some assemblies hold thousands.
const PAGE = 200

const VIEW_NAMES: ViewName[] = ['Isometric', 'X', '-X', 'Y', '-Y', 'Z', '-Z']

const megabytes = (bytes: number) => `${(bytes / 1048576).toFixed(1)} MB`

const checkedOf = (event: ViewEvent) =>
  (event.target as HTMLInputElement).checked

const check = (
  label: string,
  checked: boolean,
  set: (checked: boolean) => void
) =>
  part(
    'label',
    'check',
    h('input', {
      attributes: { type: 'checkbox' },
      control: { checked },
      on: { change: (event) => set(checkedOf(event)) }
    }),
    label
  )

function nodeRow(
  model: Model,
  state: ModelState,
  row: ModelRow,
  depth: number
): ViewElement {
  const open = state.opened[row.id] ?? depth === 0
  const limit = state.limits[row.id] ?? PAGE
  const { children } = row
  return h(
    'li',
    { key: row.id },
    part(
      'div',
      'row',
      children.length > 0
        ? twist(row.label, open, (open) => model.open(row.id, open))
        : noTwist(),
      h(
        'label',
        { part: 'row-label', attributes: { title: row.title } },
        h('input', {
          attributes: { type: 'checkbox' },
          control: { checked: isChecked(row, state.ticked, state.ports) },
          on: { change: (event) => model.tick(row.id, checkedOf(event)) }
        }),
        row.port && part('span', 'port-mark', 'port'),
        row.label
      )
    ),
    open &&
      children.length > 0 &&
      h('ul', {}, [
        ...children
          .slice(0, limit)
          .map((child) => nodeRow(model, state, child, depth + 1)),
        children.length > limit &&
          more(children.length - limit, () =>
            model.showMore(row.id, limit + PAGE)
          )
      ])
  )
}

/** What a model is made of, each with a box that says whether it is drawn. */
export const modelTreeView = (model: Model): View =>
  region('nodes', model, () => {
    const state = model.get()
    if (!state.rows) return null
    return h(
      'div',
      { part: 'model-tree' },
      h('ul', { part: 'nodes', attributes: { 'aria-label': 'Model tree' } }, [
        nodeRow(model, state, state.rows, 0)
      ]),
      check('Ports', state.ports, model.setPorts),
      check('Port names', state.portNames, model.setPortNames)
    )
  })

/** The model, drawn. */
export const stageView = (model: Model): View =>
  region('stage', model, () => {
    const { status, message, drawing, tree, changing } = model.get()
    const { loaded, total, missing } = drawing
    const drawn = drawing.status === 'ready'
    return h(
      'div',
      { part: 'stage', attributes: { 'aria-busy': changing && 'true' } },
      status === 'ready' &&
        h('div', {
          part: 'canvas',
          attributes: { role: 'img', 'aria-label': model.details.name },
          mount: model.attach
        }),
      (status !== 'ready' || !drawn) &&
        waiting(
          'status',
          status !== 'ready'
            ? (message ?? 'Loading the model…')
            : `Loading the model: ${megabytes(loaded)} of ${megabytes(total)}`
        ),
      missing > 0 &&
        h(
          'p',
          { part: 'missing', attributes: { role: 'alert' } },
          `${missing} of ${Object.keys(tree?.sizes ?? {}).length} shapes could not be loaded and are missing from the view.`
        )
    )
  })

/** Where the camera looks from, and how the model is drawn. */
export const viewControlsView = (model: Model): View =>
  region('controls', model, () => {
    const { animate, opacity } = model.get()
    return part(
      'div',
      'view-controls',
      h('h3', {}, 'View'),
      part(
        'div',
        'views',
        VIEW_NAMES.map((name) =>
          button({ key: name, part: 'view' }, () => model.look(name), name)
        )
      ),
      check('Animate', animate, model.setAnimate),
      part(
        'label',
        'slider',
        'Opacity',
        h('input', {
          attributes: { type: 'range', min: '0.1', max: '1', step: '0.05' },
          control: { value: String(opacity) },
          on: {
            input: (event) =>
              model.setOpacity(Number((event.target as HTMLInputElement).value))
          }
        })
      )
    )
  })

function parameterInput(
  model: Model,
  name: string,
  { type = '', enum: choices, min, max }: Parameter
): ViewElement {
  const value = parameterText(model, name)
  const set = (event: ViewEvent) =>
    model.setParameter(name, (event.target as HTMLInputElement).value)
  if (Array.isArray(choices)) {
    return h(
      'select',
      { control: { value }, on: { change: set } },
      choices.map(String).map((choice) =>
        h(
          'option',
          {
            key: choice,
            attributes: { value: choice },
            control: { selected: choice === value }
          },
          choice
        )
      )
    )
  }
  if (type === 'bool') {
    return h('input', {
      attributes: { type: 'checkbox' },
      control: { checked: value.toLowerCase() === 'true' },
      on: {
        change: (event) => model.setParameter(name, String(checkedOf(event)))
      }
    })
  }
  const isNumber =
    ['int', 'float', 'move', 'turn'].includes(type) &&
    // A default that is no number would be drawn as nothing at all.
    !Number.isNaN(Number(model.details.parameters?.[name]?.default ?? 0))
  return h('input', {
    attributes: {
      type: isNumber ? 'number' : 'text',
      step: isNumber ? (type === 'int' ? 1 : 'any') : undefined,
      min,
      max
    },
    control: { value },
    on: { input: set }
  })
}

/** The parameters an object is rendered with, and why it is not rendered with others. */
export const parametersView = (model: Model): View => {
  const { parameters } = model.details
  if (!parameters) return null
  return region('parameters', model, () => {
    const changed = model.isChanged()
    return h(
      'form',
      {
        part: 'parameters',
        attributes: { 'aria-label': 'Parameters', novalidate: true },
        on: {
          submit(event) {
            event.preventDefault()
            model.applyParameters()
          }
        }
      },
      h('h3', {}, 'Parameters'),
      Object.entries(parameters).map(([name, parameter]) =>
        h(
          'label',
          {
            key: name,
            part: 'parameter',
            attributes: { title: parameter.desc }
          },
          part('span', 'parameter-name', name),
          parameterInput(model, name, parameter)
        )
      ),
      part(
        'div',
        'buttons',
        h(
          'button',
          { part: 'apply', attributes: { type: 'submit', disabled: !changed } },
          'Apply'
        ),
        button(
          { part: 'reset', attributes: { disabled: !changed } },
          model.resetParameters,
          'Reset'
        )
      ),
      model.get().asked && unsupported('Rendering with other parameters:')
    )
  })
}

/** A model as the IDE's 3D tab shows it, or its picture where it cannot be drawn. */
export const modelView = (model: Model): View =>
  region('model', model, () => {
    const { status, message } = model.get()
    const { details, asset } = model
    if (status === 'loading') return waiting('status', 'Loading the model…')
    if (status !== 'ready') {
      return part(
        'div',
        'flat',
        h('p', { attributes: { role: 'status' } }, message),
        details.cover &&
          h('img', {
            part: 'picture',
            attributes: { src: asset(details.cover), alt: details.name }
          }),
        parametersView(model)
      )
    }
    return part(
      'div',
      'model',
      part('div', 'pane', modelTreeView(model), parametersView(model)),
      stageView(model),
      viewControlsView(model)
    )
  })
