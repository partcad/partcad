import type {
  Content,
  Navigation,
  NavigationKind,
  ObjectStore,
  Repository,
  Target
} from '@partcad/core'
import {
  createObject,
  createRepository,
  findReference,
  objectModelView,
  region,
  repositoryView
} from '@partcad/core'
import { styles } from '@partcad/core/styles'
import type { PropertyValues } from 'lit'
import { css, html, LitElement, unsafeCSS } from 'lit'
import { property } from 'lit/decorators.js'

import { render } from './render.js'

/** What `partcad-navigate` says: the address shown now, and what it names. */
export interface NavigateDetail {
  location: string
  target: Target
}

/**
 * `<partcad-viewer src="partcad.json">`: a browser of the packages `prerender.py`
 * exported, or with `object="//package:name"` the 3D view of that one object.
 *
 * It draws in a shadow root. A page styles it with the `--partcad-*` variables
 * and with `::part()`.
 *
 * @fires partcad-navigate - Another page of the repository is shown.
 */
export class PartcadViewer extends LitElement {
  static override styles = [
    css`
      :host {
        display: block;
      }
      :host([hidden]) {
        display: none;
      }
    `,
    unsafeCSS(styles)
  ]

  /** The address of the index `prerender.py` wrote. */
  @property() src?: string

  /** The index itself, for a page that has it already. */
  @property({ attribute: false }) content?: Content

  /** What the addresses in the index are relative to: the directory of `src`, unless it says. */
  @property({ attribute: 'assets-url' }) assetsUrl?: string

  /** Show this object alone, by its PartCAD name: `//pub/std/metric:bolt`. */
  @property() object?: string

  /** Light or dark colours; those of the page's `color-scheme` without it. */
  @property() theme?: 'light' | 'dark'

  /** Where the address is kept: `hash`, `history` or `memory`, or a router's own as a property. */
  @property() navigation: NavigationKind | Navigation = 'hash'

  /** The path every address here is below, such as `/repository`. */
  @property({ attribute: 'base-path' }) basePath = ''

  private repository?: Repository
  private shown?: { object: string; store: ObjectStore }
  private end?: () => void
  private location = ''

  /** What to show, and what it is doing: the core's own, for a script of the page. */
  get store(): Repository | undefined {
    return this.repository
  }

  override willUpdate(changed: PropertyValues<this>) {
    const made = (
      [
        'src',
        'content',
        'assetsUrl',
        'navigation',
        'basePath',
        'object'
      ] as const
    ).some((name) => changed.has(name))
    if (!made && this.repository) return
    const { src, content } = this
    this.end?.()
    this.end = this.repository = this.shown = undefined
    if (!content && !src) return
    this.repository = createRepository({
      src,
      content,
      assetsUrl: this.assetsUrl,
      basePath: this.basePath,
      // One object alone has no pages to keep the address of.
      navigation: this.object ? 'memory' : this.navigation
    })
    if (this.isConnected) this.follow()
  }

  private follow() {
    const { repository } = this
    if (!repository || this.object || this.end) return
    this.location = repository.get().location
    this.end = repository.subscribe(() => {
      const { location, target } = repository.get()
      if (location === this.location) return
      this.location = location
      this.dispatchEvent(
        new CustomEvent<NavigateDetail>('partcad-navigate', {
          detail: { location, target },
          bubbles: true,
          composed: true
        })
      )
    })
  }

  override connectedCallback() {
    super.connectedCallback()
    this.follow()
  }

  override disconnectedCallback() {
    super.disconnectedCallback()
    this.end?.()
    this.end = undefined
  }

  private alone(repository: Repository, name: string) {
    const { index, status, message } = repository.get()
    if (!index) {
      return status === 'loading' ? 'Loading…' : message
    }
    const object = findReference(index, name)
    if (!object) return `There is no object ${name} here.`
    if (this.shown?.object !== name) {
      const store = createObject({ object, assetsUrl: repository.assetsUrl })
      this.shown = { object: name, store }
    }
    return objectModelView(this.shown.store)
  }

  override render() {
    const { repository, object } = this
    return html`<div class="pc-root" part="root" data-theme=${this.theme ?? ''}>
      <div class="pc-frame" part="frame">
        ${
          repository
            ? render(
                object
                  ? region('alone', repository, () =>
                      this.alone(repository, object)
                    )
                  : repositoryView(repository)
              )
            : html`<p class="pc-waiting" part="waiting" role="alert">
                Say what to show: src="…/partcad.json"
              </p>`
        }
      </div>
    </div>`
  }
}

declare global {
  interface HTMLElementTagNameMap {
    'partcad-viewer': PartcadViewer
  }
  interface GlobalEventHandlersEventMap {
    'partcad-navigate': CustomEvent<NavigateDetail>
  }
}
