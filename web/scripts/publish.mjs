// Publishes the tarballs 'check-packages.mjs --pack' made, in the order they need
// each other.
//
//   node scripts/publish.mjs <directory> [--first] [--dry-run]
//
// It can be run again: a version that is on the registry is left alone, so what a
// failed run did not get to is what the next one does.
//
// A package nobody has published yet is left out, with a warning. npm lets a
// workflow publish only a package that exists and that says so in its settings, so
// the first version of each is published by a maintainer, with '--first'. See "npm
// packages" in 'docs/source/contributing.rst'.
import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import path from 'node:path'

import { WORKSPACES } from './packages.mjs'

const args = process.argv.slice(2)
const [directory] = args.filter((arg) => !arg.startsWith('--'))
const first = args.includes('--first')
const dryRun = args.includes('--dry-run')
if (!directory) throw new Error('Say which directory the tarballs are in')

const registry = (
  process.env.npm_config_registry ?? 'https://registry.npmjs.org'
).replace(/\/$/, '')

/** Whether the registry has this, and an error when it does not say. */
async function has(address) {
  const response = await fetch(`${registry}/${address}`)
  if (response.ok) return true
  if (response.status === 404) return false
  throw new Error(`${registry}/${address} answered ${response.status}`)
}

/** What a run on GitHub shows at its top. */
const warn = (text) =>
  console.log(process.env.GITHUB_ACTIONS ? `::warning::${text}` : text)

const left = new Set()
for (const { name, manifest } of WORKSPACES) {
  const { version, dependencies = {} } = manifest
  const what = `${name} ${version}`
  const file = path.resolve(
    directory,
    `${name.replace('@', '').replace('/', '-')}-${version}.tgz`
  )
  if (!existsSync(file)) throw new Error(`There is no ${file}`)

  const address = name.replace('/', '%2f')
  if (await has(`${address}/${version}`)) {
    console.log(`${what} is published already`)
    continue
  }
  const missing = Object.keys(dependencies).find((each) => left.has(each))
  if (missing) {
    warn(`${what} is not published: it needs ${missing}, which is not`)
    left.add(name)
    continue
  }
  if (!first && !(await has(address))) {
    warn(
      `${what} is not published: a maintainer has to publish the first version ` +
        `by hand (see "npm packages" in docs/source/contributing.rst)`
    )
    left.add(name)
    continue
  }
  console.log(`Publishing ${what}`)
  const { status } = spawnSync(
    'npm',
    [
      'publish',
      file,
      '--access',
      'public',
      '--registry',
      `${registry}/`,
      ...(dryRun ? ['--dry-run'] : [])
    ],
    { stdio: 'inherit' }
  )
  if (status !== 0) {
    // What comes after needs this one, or would be left for the next run anyway.
    throw new Error(`${what} could not be published`)
  }
}
