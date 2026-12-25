// The packages of this workspace, in the order they are published: a package
// comes after those it needs.
import { readFileSync } from 'node:fs'
import path from 'node:path'

export const ROOT = path.resolve(import.meta.dirname, '..')

export const WORKSPACES = JSON.parse(
  readFileSync(path.join(ROOT, 'package.json'), 'utf8')
).workspaces.map((directory) => {
  const at = path.join(ROOT, directory)
  const manifest = JSON.parse(
    readFileSync(path.join(at, 'package.json'), 'utf8')
  )
  return { directory, at, name: manifest.name, manifest }
})
