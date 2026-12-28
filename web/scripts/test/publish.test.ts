// What 'publish.mjs' hands to npm, for what the registry says it has. The registry
// is a server here, and 'npm' a script that writes down what it was asked.
import { spawn } from 'node:child_process'
import {
  chmodSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync
} from 'node:fs'
import { createServer, type Server } from 'node:http'
import type { AddressInfo } from 'node:net'
import { tmpdir } from 'node:os'
import path from 'node:path'

import { afterEach, beforeEach, expect, test } from 'vitest'

import { WORKSPACES } from '../packages.mjs'

const SCRIPT = path.resolve(import.meta.dirname, '../publish.mjs')
const NAMES: string[] = WORKSPACES.map(({ name }) => name)
const VERSION: string = WORKSPACES[0].manifest.version
const [MAJOR, MINOR, PATCH] = VERSION.split('.').map(Number)
const OLDER = `${MAJOR}.${MINOR - 1}.999`
const NEWER = `${MAJOR}.${MINOR}.${PATCH + 1}`
/** What npm made to hold a name before its first version. */
const HELD = '0.0.0-stage'

let directory: string
let server: Server
let registry: Record<string, string[]>
let status: number

beforeEach(async () => {
  directory = mkdtempSync(path.join(tmpdir(), 'partcad-publish-'))
  for (const name of NAMES) {
    const file = `${name.replace('@', '').replace('/', '-')}-${VERSION}.tgz`
    writeFileSync(path.join(directory, file), '')
  }
  const npm = path.join(directory, 'npm')
  writeFileSync(npm, '#!/bin/sh\necho "$2" >> "$PUBLISHED"\n')
  chmodSync(npm, 0o755)
  writeFileSync(path.join(directory, 'published'), '')

  registry = {}
  status = 404
  server = createServer((request, response) => {
    const versions = registry[decodeURIComponent(request.url!.slice(1))]
    response.statusCode = versions ? 200 : status
    response.end(
      JSON.stringify({
        versions: Object.fromEntries((versions ?? []).map((each) => [each, {}]))
      })
    )
  })
  await new Promise<void>((done) => server.listen(0, '127.0.0.1', done))
})

afterEach(async () => {
  await new Promise((done) => server.close(done))
  rmSync(directory, { recursive: true })
})

async function publish(...args: string[]) {
  const { port } = server.address() as AddressInfo
  const child = spawn(process.execPath, [SCRIPT, directory, ...args], {
    env: {
      ...process.env,
      GITHUB_ACTIONS: 'true',
      PATH: `${directory}${path.delimiter}${process.env.PATH}`,
      PUBLISHED: path.join(directory, 'published'),
      npm_config_registry: `http://127.0.0.1:${port}`
    }
  })
  let output = ''
  child.stdout.on('data', (data) => (output += data))
  child.stderr.on('data', (data) => (output += data))
  const code = await new Promise((done) => child.on('close', done))
  const files = readFileSync(path.join(directory, 'published'), 'utf8')
  const published = NAMES.filter((name) =>
    files.includes(
      `${path.sep}${name.replace('@', '').replace('/', '-')}-${VERSION}.tgz\n`
    )
  )
  return { code, output, published }
}

const all = (...versions: string[]) =>
  Object.fromEntries(NAMES.map((name) => [name, versions]))

test('a newer version is published, whatever order the registry lists', async () => {
  // As text, the second one would be the newest.
  registry = all(`${MAJOR}.${MINOR - 1}.10`, `${MAJOR}.${MINOR - 1}.9`, HELD)
  const { code, output, published } = await publish()
  expect(output).not.toContain('::warning::')
  expect(published).toEqual(NAMES)
  expect(code).toBe(0)
})

test('a version older than one that is published is left out', async () => {
  registry = all(HELD, OLDER, NEWER)
  const { code, output, published } = await publish()
  expect(published).toEqual([])
  for (const name of NAMES) {
    expect(output).toContain(
      `::warning::${name} ${VERSION} is not published: npm has ${NEWER}, which is newer`
    )
  }
  expect(code).toBe(0)
})

test('a package is not published without the one it needs', async () => {
  registry = { ...all(OLDER), '@partcad/core': [NEWER] }
  const { code, output, published } = await publish()
  expect(published).toEqual([])
  expect(output).toContain('it needs @partcad/core, which is not')
  expect(code).toBe(0)
})

test('what a failed run did not get to is published by the next', async () => {
  registry = { ...all(OLDER), '@partcad/core': [OLDER, VERSION] }
  const { code, published } = await publish()
  expect(published).toEqual(NAMES.filter((name) => name !== '@partcad/core'))
  expect(code).toBe(0)
})

test('the first version is published only when that is asked for', async () => {
  const without = await publish()
  expect(without.published).toEqual([])
  expect(without.output).toContain('publish the first version by hand')
  expect(without.code).toBe(0)
  expect((await publish('--first')).published).toEqual(NAMES)
})

test('a registry that does not say stops it', async () => {
  status = 503
  const { code, output, published } = await publish()
  expect(output).toContain('answered 503')
  expect(published).toEqual([])
  expect(code).toBe(1)
})
