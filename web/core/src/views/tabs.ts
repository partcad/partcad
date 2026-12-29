import type { Tab, TabGroup } from '../content.js'
import type { View, ViewElement } from '../view.js'
import { h } from '../view.js'

const STEPS: Record<string, number> = { ArrowRight: 1, ArrowLeft: -1 }

function strip(
  name: 'groups' | 'tabs',
  label: string,
  tabs: Tab[],
  active: string | undefined,
  select: (id: string) => void
): ViewElement {
  return h(
    'div',
    {
      part: name,
      attributes: { role: 'tablist', 'aria-label': label },
      on: {
        // One stop for the Tab key, and the arrows between the tabs.
        keydown(event) {
          const step = STEPS[(event as unknown as KeyboardEvent).key]
          if (!step) return
          event.preventDefault()
          const at = tabs.findIndex((tab) => tab.id === active) + step
          const next = (at + tabs.length) % tabs.length
          const strip = event.currentTarget as HTMLElement
          strip.querySelectorAll<HTMLElement>('[role=tab]')[next]?.focus()
          select(tabs[next]!.id)
        }
      }
    },
    tabs.map((tab) =>
      h(
        'button',
        {
          key: tab.id,
          part: 'tab',
          attributes: {
            type: 'button',
            role: 'tab',
            'aria-selected': String(tab.id === active),
            tabindex: tab.id === active ? 0 : -1
          },
          on: { click: () => select(tab.id) }
        },
        tab.label
      )
    )
  )
}

/**
 * The Digital Thread's two strips: groups, and the tabs of the open group.
 *
 * `active` is '<group>/<tab>'. A group with one tab shows no second strip.
 */
export function tabsView(
  groups: TabGroup[],
  active: string,
  select: (tab: string) => void,
  children: View
): View[] {
  const [groupId, tabId] = active.split('/')
  const group = groups.find((each) => each.id === groupId)
  return [
    h(
      'div',
      { key: 'strips', part: 'strips' },
      strip('groups', 'Sections', groups, groupId, (id) =>
        select(`${id}/${groups.find((each) => each.id === id)!.tabs[0]!.id}`)
      ),
      group &&
        group.tabs.length > 1 &&
        strip('tabs', group.label, group.tabs, tabId, (id) =>
          select(`${groupId}/${id}`)
        )
    ),
    h(
      'div',
      { key: active, part: 'panel', attributes: { role: 'tabpanel' } },
      children
    )
  ]
}
