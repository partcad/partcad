// The stylesheet, twice: as a file for a page, and as a string for a shadow root.
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'

const at = (path) => new URL(`../${path}`, import.meta.url)
const css = readFileSync(at('src/styles.css'), 'utf8')
mkdirSync(at('dist'), { recursive: true })
writeFileSync(at('dist/styles.css'), css)
writeFileSync(
  at('dist/styles.js'),
  `export const styles = ${JSON.stringify(css)}\n`
)
writeFileSync(
  at('dist/styles.d.ts'),
  '/** The stylesheet, for a shadow root: `@partcad/core/styles.css` as a string. */\nexport declare const styles: string\n'
)
