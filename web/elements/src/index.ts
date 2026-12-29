// Importing this is what makes '<partcad-viewer>' an element of the page.
import { PartcadViewer } from './viewer.js'

// Twice on one page, from two scripts, is a mistake that need not break it.
if (!customElements.get('partcad-viewer')) {
  customElements.define('partcad-viewer', PartcadViewer)
}

export type { NavigateDetail } from './viewer.js'
export { PartcadViewer }
