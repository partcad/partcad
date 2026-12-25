// The stylesheet of '@partcad/core', where whoever installed only this package
// can import it: some package managers keep a dependency's files out of reach.
import { copyFileSync } from 'node:fs'

copyFileSync(
  new URL('../core/dist/styles.css', import.meta.url),
  'dist/styles.css'
)
