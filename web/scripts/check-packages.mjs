// What is wrong with a package only once it is installed: read off the tarballs
// that would be published. Run it after a build.
//
//   node scripts/check-packages.mjs [--pack <directory>]
//
// '--pack' keeps the tarballs there, for CI to publish what was checked.
import { execFile } from 'node:child_process'
import {
  copyFileSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync
} from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { promisify } from 'node:util'

import { publint } from 'publint'
import { formatMessage } from 'publint/utils'
import { build } from 'vite'

import { ROOT, WORKSPACES } from './packages.mjs'

const run = promisify(execFile)
const problems = []
const wrong = (name, what) => problems.push(`${name}: ${what}`)

const at = process.argv.indexOf('--pack')
const kept = at === -1 ? undefined : path.resolve(process.argv[at + 1])
const directory = kept ?? mkdtempSync(path.join(tmpdir(), 'partcad-pack-'))
mkdirSync(directory, { recursive: true })

const { version } = WORKSPACES[0].manifest

/** Every name a page can import from a package, and where it is from. */
async function namesOf({ at, manifest }) {
  const names = []
  for (const [entry, target] of Object.entries(manifest.exports)) {
    if (!target.types) continue
    const text = readFileSync(path.join(at, target.types), 'utf8')
    for (const [, list] of text.matchAll(/^export (?:type )?\{([^}]*)\}/gm)) {
      for (const each of list.split(',')) {
        const name = each
          .trim()
          .split(/\s+as\s+/)
          .pop()
        if (name) names.push({ entry, name })
      }
    }
    for (const [, name] of text.matchAll(
      /^export (?:declare )?(?:const|function|class|interface|type) (\w+)/gm
    )) {
      names.push({ entry, name })
    }
  }
  return names
}

async function check(workspace) {
  const { at, name, manifest } = workspace
  // npm takes a license from the package's own directory only.
  copyFileSync(path.join(ROOT, '../LICENSE.txt'), path.join(at, 'LICENSE.txt'))
  const { stdout } = await run(
    'npm',
    ['pack', '--json', '--ignore-scripts', '--pack-destination', directory],
    { cwd: at, maxBuffer: 1 << 26 }
  )
  const [{ filename, files }] = JSON.parse(stdout)
  const packed = new Set(files.map((file) => file.path))
  for (const file of ['README.md', 'AGENTS.md', 'llms.txt', 'LICENSE.txt']) {
    if (!packed.has(file)) wrong(name, `has no ${file}`)
  }
  for (const file of packed) {
    if (/(^|\/)(src|test|node_modules)\//.test(file)) {
      wrong(name, `publishes ${file}`)
    }
  }

  if (manifest.version !== version) {
    wrong(name, `is ${manifest.version}, and the others are ${version}`)
  }
  for (const [needed, range] of Object.entries(manifest.dependencies ?? {})) {
    // One release: the views of one core are drawn by the adapters of the same.
    if (needed.startsWith('@partcad/') && range !== version) {
      wrong(name, `needs ${needed} ${range}, and not ${version}`)
    }
  }

  const { messages } = await publint({ pkgDir: at, strict: true })
  for (const message of messages) {
    wrong(name, formatMessage(message, manifest) ?? message.code)
  }

  // Types that resolve for a bundler and for Node, whichever way they are asked.
  const attw = path.join(ROOT, 'node_modules/.bin/attw')
  const profile = ['--profile', 'esm-only', '--format', 'ascii']
  const css = Object.keys(manifest.exports).filter((entry) =>
    /\.(css|py|json)$|standalone$/.test(entry)
  )
  await run(attw, [
    path.join(directory, filename),
    ...profile,
    // A '.svelte' file is found by a bundler, and by nothing else there is.
    ...(manifest.svelte ? ['--ignore-rules', 'internal-resolution-error'] : []),
    '--exclude-entrypoints',
    ...css
  ]).catch((error) => wrong(name, `types:\n${error.stdout}`))

  const guide = readFileSync(path.join(at, 'AGENTS.md'), 'utf8')
  for (const { entry, name: each } of await namesOf(workspace)) {
    if (!new RegExp(`\\b${each}\\b`).test(guide)) {
      wrong(name, `AGENTS.md says nothing of ${each}, from "${entry}"`)
    }
  }
}

/** What a page that imports this and nothing else is given. */
async function bundled(code) {
  const id = 'virtual:page'
  const { output } = await build({
    root: ROOT,
    logLevel: 'silent',
    configFile: false,
    plugins: [
      {
        name: 'page',
        resolveId: (asked) => (asked === id ? `\0${id}` : undefined),
        load: (asked) => (asked === `\0${id}` ? code : undefined)
      }
    ],
    build: {
      write: false,
      minify: false,
      rolldownOptions: {
        input: id,
        preserveEntrySignatures: 'strict',
        external: ['react', 'react/jsx-runtime', 'vue']
      }
    }
  })
  return output.filter((chunk) => chunk.type === 'chunk' && chunk.isEntry)[0]
    .code
}

/** That a page pays for what it uses. */
async function checkShaking() {
  const alone = await bundled(
    "export { objectUrl, KINDS } from '@partcad/core'"
  )
  for (const other of ['createRepository', 'pc-', 'fetch(', 'three']) {
    if (alone.includes(other)) {
      wrong('@partcad/core', `two small names bring ${other} along`)
    }
  }
  const price = await bundled(
    "export { Price } from '@partcad/react-configurator'"
  )
  for (const other of ['explorerView', 'bomView', 'WebGLRenderer']) {
    if (price.includes(other)) {
      wrong('@partcad/react-configurator', `Price brings ${other} along`)
    }
  }
  for (const framework of ['react', 'vue']) {
    const name = `@partcad/${framework}-prerendered`
    const code = await bundled(`export { Stage } from '${name}'`)
    if (!code.includes('stageView')) wrong(name, 'Stage draws no stage')
    for (const other of ['explorerView', 'bomView', 'WebGLRenderer']) {
      if (code.includes(other)) wrong(name, `Stage brings ${other} along`)
    }
  }
}

/** That Next.js takes every component and hook for a client's. */
function checkUseClient({ at, name, manifest }) {
  const seen = new Set()
  const visit = (file) => {
    if (seen.has(file)) return
    seen.add(file)
    const text = readFileSync(file, 'utf8')
    const client = /^['"]use client['"]/.test(text)
    if (/from ['"](react|next|react-router)\b/.test(text) && !client) {
      wrong(name, `${path.relative(at, file)} does not begin with "use client"`)
    }
    for (const [, next] of text.matchAll(/from ['"](\.[^'"]+)['"]/g)) {
      visit(path.resolve(path.dirname(file), next))
    }
  }
  for (const target of Object.values(manifest.exports)) {
    if (target.default) visit(path.join(at, target.default))
  }
  if (seen.size < 3) wrong(name, 'nothing was found to look into')
}

try {
  WORKSPACES.filter(({ directory }) => directory.startsWith('react')).forEach(
    checkUseClient
  )
  await Promise.all([...WORKSPACES.map(check), checkShaking()])
} finally {
  if (!kept) rmSync(directory, { recursive: true, force: true })
}
if (problems.length > 0) {
  console.error(problems.join('\n'))
  process.exitCode = 1
} else {
  console.log(`${WORKSPACES.length} packages of ${version} can be published`)
}
