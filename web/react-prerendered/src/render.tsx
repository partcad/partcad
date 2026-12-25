'use client'

import type { ClassNames, Region, View } from '@partcad/core'
import { classOf, isElement, isRegion } from '@partcad/core'
import type { ReactNode } from 'react'
import {
  createContext,
  createElement,
  useContext,
  useSyncExternalStore
} from 'react'

export const ClassNamesContext = createContext<ClassNames | undefined>(
  undefined
)

// The attributes React spells otherwise than HTML does.
const SPELLED: Record<string, string> = {
  novalidate: 'noValidate',
  tabindex: 'tabIndex'
}

// React's 'onChange' is the event of every change, as it is made.
const HANDLERS = {
  click: 'onClick',
  input: 'onChange',
  change: 'onChange',
  submit: 'onSubmit',
  keydown: 'onKeyDown'
} as const

function RegionView({ region }: { region: Region }) {
  const { subscribe, get } = region.store
  useSyncExternalStore(subscribe, get, get)
  return render(region.view(), useContext(ClassNamesContext))
}

/** A view of '@partcad/core', as React's own elements. */
export function render(view: View, classNames?: ClassNames): ReactNode {
  if (Array.isArray(view)) return view.map((each) => render(each, classNames))
  if (isRegion(view)) return <RegionView key={view.key} region={view} />
  if (!isElement(view)) return view
  const props: Record<string, unknown> = {
    key: view.key,
    className: classOf(view, classNames),
    style: view.style,
    ref: view.mount
  }
  for (const [name, value] of Object.entries(view.attributes)) {
    props[SPELLED[name] ?? name] = value
  }
  for (const [name, handler] of Object.entries(view.on)) {
    props[HANDLERS[name as keyof typeof HANDLERS]] = handler
  }
  if (view.control) {
    // A list says what is selected itself, and React minds an option that does.
    const { value, checked } = view.control
    if (value !== undefined) props.value = value
    if (checked !== undefined) props.checked = checked
  }
  const children = view.children.map((each) => render(each, classNames))
  return createElement(view.tag, props, ...children)
}
