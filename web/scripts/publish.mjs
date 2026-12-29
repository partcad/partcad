// Publishes the tarballs 'check-packages.mjs --pack' made, in the order they need
// each other.
//
//   node scripts/publish.mjs <directory> [--first] [--dry-run]
//
// It can be run again: a version that is on the registry is left alone, so what a
// failed run did not get to is what the next one does.
//
// A version older than one that is on the registry is left out, with a warning: npm
// does not make it the latest, and refuses it. That is a release whose packages were
// published by hand, or one that is run again after the next.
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

/** What the registry has of a package, and an error when it does not say. */
async function published(name) {
  const address = `${registry}/${name.replace('/', '%2f')}`
  const response = await fetch(address)
  if (response.ok) return Object.keys((await response.json()).versions ?? {})
  if (response.status === 404) return undefined
  throw new Error(`${address} answered ${response.status}`)
}

/** How two versions compare, both of them releases: PartCAD has no other. */
function compare(a, b) {
  const [left, right] = [a, b].map((each) => each.split('.').map(Number))
  return left[0] - right[0] || left[1] - right[1] || left[2] - right[2]
}

/** The newest release among the versions, without what npm made to hold the name. */
const newest = (versions) =>
  versions
    .filter((each) => /^\d+\.\d+\.\d+$/.test(each))
    .sort(compare)
    .at(-1)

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

  const versions = await published(name)
  if (versions?.includes(version)) {
    console.log(`${what} is published already`)
    continue
  }
  const latest = newest(versions ?? [])
  if (latest && compare(version, latest) < 0) {
    warn(`${what} is not published: npm has ${latest}, which is newer`)
    left.add(name)
    continue
  }
  const missing = Object.keys(dependencies).find((each) => left.has(each))
  if (missing) {
    warn(`${what} is not published: it needs ${missing}, which is not`)
    left.add(name)
    continue
  }
  if (!first && !versions) {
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
