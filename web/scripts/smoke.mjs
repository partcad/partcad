// Installs the packages the way a user does, and opens what is built in Chrome.
//
//   node scripts/smoke.mjs [--keep] [--tarballs <directory>] [name ...]
//
// The packages are packed (or taken from '--tarballs', as built by CI), copied
// with the projects of 'smoke/' into a temporary directory, and installed there:
// nothing of this workspace is in reach, so what is missing from a package is
// missing here too. CHROME names the browser, where it is not where it usually is.
import { execFile } from 'node:child_process'
import {
  cpSync,
  existsSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync
} from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { promisify } from 'node:util'

import puppeteer from 'puppeteer-core'

import { ROOT } from './packages.mjs'

const run = promisify(execFile)
const args = process.argv.slice(2)
const keep = args.includes('--keep')
const given = args.includes('--tarballs')
  ? path.resolve(args[args.indexOf('--tarballs') + 1])
  : undefined
const asked = args.filter(
  (arg, i) => !arg.startsWith('--') && args[i - 1] !== '--tarballs'
)

const CHROMES = [
  process.env.CHROME,
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
]
const chrome = CHROMES.find((each) => each && existsSync(each))
if (!chrome) throw new Error('No Chrome here: say where it is with CHROME')

const TYPES = {
  '.html': 'text/html',
  '.js': 'text/javascript',
  '.css': 'text/css',
  '.json': 'application/json',
  '.svg': 'image/svg+xml',
  '.txt': 'text/x-component'
}

/** Serve a directory, and nothing at all for what is not in it. */
const serve = async (directory) => {
  const server = createServer((request, response) => {
    const { pathname } = new URL(request.url, 'http://x')
    // A browser asks for it by itself, and no page here says it has one.
    if (pathname === '/favicon.ico') return response.writeHead(204).end()
    let file = path.join(directory, decodeURIComponent(pathname))
    if (existsSync(file) && statSync(file).isDirectory()) {
      file = path.join(file, 'index.html')
    }
    if (!file.startsWith(directory) || !existsSync(file)) {
      return response.writeHead(404).end()
    }
    const type = TYPES[path.extname(file)] ?? 'application/octet-stream'
    response.writeHead(200, { 'content-type': type }).end(readFileSync(file))
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  return { server, url: `http://127.0.0.1:${server.address().port}` }
}

const expect = (condition, what) => {
  if (!condition) throw new Error(`not so: ${what}`)
}

/** A page, and what is asked of one here: shadow roots are looked into. */
const open = async (browser, url) => {
  const page = await browser.newPage()
  await page.setViewport({ width: 1200, height: 800 })
  const problems = []
  page.on('pageerror', (error) => problems.push(String(error)))
  page.on('console', (message) => {
    if (message.type() === 'error') problems.push(message.text())
  })
  page.on('request', (request) => {
    const { origin } = new URL(url)
    if (/^http/.test(request.url()) && !request.url().startsWith(origin)) {
      problems.push(`asked elsewhere: ${request.url()}`)
    }
  })
  await page.goto(url, { waitUntil: 'networkidle0' })
  const find = (selector) => page.waitForSelector(`>>> ${selector}`)
  const text = async (selector) =>
    (await find(selector)).evaluate((element) => element.textContent)
  return {
    page,
    problems,
    find,
    text,
    click: async (selector) => (await find(selector)).click(),
    /** Wait for a selector to say something. */
    async says(selector, expected) {
      const until = Date.now() + 15000
      let said
      while (Date.now() < until) {
        said = await text(selector)
        if (said.includes(expected)) return
        await new Promise((resolve) => setTimeout(resolve, 100))
      }
      throw new Error(`${selector} says "${said}" and not "${expected}"`)
    }
  }
}

/** That the canvas shows a blue plate and a golden pin: what was exported, in its colours. */
const isDrawn = async ({ page, find }) => {
  const canvas = await find('canvas')
  // Drawn once the shapes are there, and in a frame after that.
  await new Promise((resolve) => setTimeout(resolve, 1500))
  const picture = await canvas.screenshot({ encoding: 'base64' })
  const { blue, gold } = await page.evaluate(async (data) => {
    const image = new Image()
    image.src = `data:image/png;base64,${data}`
    await image.decode()
    const { width, height } = image
    const context = new OffscreenCanvas(width, height).getContext('2d')
    context.drawImage(image, 0, 0)
    const { data: pixels } = context.getImageData(0, 0, width, height)
    const count = { blue: 0, gold: 0 }
    for (let i = 0; i < pixels.length; i += 4) {
      const [r, g, b] = pixels.slice(i, i + 3)
      if (b > r + 50 && b > g + 20) count.blue++
      if (r > b + 50 && g > b + 30) count.gold++
    }
    return count
  }, picture)
  expect(blue > 2000 && gold > 500, `drawn: ${blue} blue, ${gold} gold pixels`)
}

/** How many pixels of the canvas are of the blue the product has. */
const blueOf = async ({ page, find }) => {
  const canvas = await find('canvas')
  const picture = await canvas.screenshot({ encoding: 'base64' })
  return page.evaluate(async (data) => {
    const image = new Image()
    image.src = `data:image/png;base64,${data}`
    await image.decode()
    const { width, height } = image
    const context = new OffscreenCanvas(width, height).getContext('2d')
    context.drawImage(image, 0, 0)
    const { data: pixels } = context.getImageData(0, 0, width, height)
    let blue = 0
    for (let i = 0; i < pixels.length; i += 4) {
      const [r, g, b] = pixels.slice(i, i + 3)
      if (b > r + 50 && b > g + 20) blue++
    }
    return blue
  }, picture)
}

/** Chooses other values of a product, and sees its price and its shape follow. */
const configure = async (site) => {
  const settled = async () => {
    await site.page.waitForSelector('.pc-stage:not([aria-busy]) canvas')
    // Drawn in a frame after that.
    await new Promise((resolve) => setTimeout(resolve, 1500))
    return blueOf(site)
  }
  await site.says('h2', 'Small shelf')
  await site.says('.pc-price', '$12.00')
  const square = await settled()
  expect(square > 2000, `the product is drawn: ${square} blue pixels`)
  const canvas = await site.find('canvas')
  await site.page.focus('.pc-range')
  await site.page.keyboard.press('End')
  await site.says('.pc-price', '$16.00')
  const wide = await settled()
  expect(Math.abs(wide - square) > 500, `another shape: ${square}, ${wide}`)
  expect(
    await canvas.evaluate((element) => element.isConnected),
    'it is drawn on the same canvas'
  )
  await site.click('.pc-choice input[value="0"]')
  await site.says('.pc-price', 'Not available')
  await site.page.focus('.pc-range')
  await site.page.keyboard.press('Home')
  await site.says('.pc-price', '$12.00')
  await site.click('.pc-buy')
  await site.page.waitForFunction(() => location.search.includes('sku='))
  const bought = await site.page.evaluate(() => location.search)
  expect(
    new URLSearchParams(bought).get('sku') === 'shelf;size=S,width=40',
    `what was chosen is bought: ${bought}`
  )
}

/** What every one of them does with the sample package, from its root page on. */
const browse = async (site) => {
  await site.says('h2', '//sample')
  await site.find('.pc-card img')
  await site.click('.pc-card')
  await site.says('h2', 'stand')
  await isDrawn(site)
  await site.click('.pc-groups [role=tab]:last-child')
  await site.says('.pc-panel', 'Not supported in PartCAD Web yet')
  await site.page.goBack()
  await site.says('h2', '//sample')
}

const PROJECTS = {
  types: { framework: ['core', 'elements'] },
  next: {
    framework: ['core', 'react-prerendered', 'react-configurator'],
    index: 'partcad.json',
    files: 'public/partcad',
    product: ['product.json', 'public/product'],
    served: 'out',
    async check(browser, url, directory) {
      const made = (file) =>
        readFileSync(path.join(directory, 'out', file), 'utf8')
      expect(
        made('parts/index.html').includes('A pin on a plate'),
        'a page made ahead of time has its content in it'
      )
      expect(
        made('parts/assembly/:stand/index.html').includes('A pin on a plate'),
        'and so has the page of an object'
      )
      const site = await open(browser, `${url}/parts/`)
      await browse(site)
      const one = await open(browser, `${url}/one/`)
      await isDrawn(one)
      expect(
        made('product/index.html').includes('$12.00'),
        'and the page of a product has its price'
      )
      const product = await open(browser, `${url}/product/`)
      await configure(product)
      return [...site.problems, ...one.problems, ...product.problems]
    }
  },
  vue: {
    framework: ['core', 'vue-prerendered'],
    index: 'partcad.json',
    files: 'public/partcad',
    served: 'dist',
    async check(browser, url) {
      const site = await open(browser, url)
      expect(
        (await (
          await site.find('.pc-root')
        ).evaluate((root) => getComputedStyle(root).backgroundColor)) ===
          'rgb(255, 255, 255)',
        'a page with no color-scheme is light, after Vite rewrote the stylesheet'
      )
      await browse(site)
      return site.problems
    }
  },
  svelte: {
    framework: ['core', 'svelte-prerendered'],
    index: 'partcad.json',
    files: 'public/partcad',
    served: 'dist',
    async check(browser, url) {
      const site = await open(browser, url)
      await browse(site)
      return site.problems
    }
  },
  html: {
    framework: ['core', 'elements'],
    index: 'partcad.json',
    files: 'partcad',
    served: '.',
    async check(browser, url) {
      const site = await open(browser, url)
      const styleOf = async (selector, name) =>
        (await site.find(selector)).evaluate(
          (element, name) => getComputedStyle(element)[name],
          name
        )
      expect(
        (await styleOf('h2', 'fontSize')) === '18px',
        'the page does not style what is in the shadow root'
      )
      expect(
        (await styleOf('.pc-row-link[aria-current]', 'backgroundColor')) ===
          'rgb(1, 2, 3)',
        'its variables do'
      )
      expect(
        (await styleOf('.pc-card', 'borderRadius')) === '7px',
        'and so does ::part()'
      )
      await browse(site)
      const one = await open(browser, `${url}/one.html`)
      await isDrawn(one)
      return [...site.problems, ...one.problems]
    }
  }
}

const work = mkdtempSync(path.join(tmpdir(), 'partcad-web-'))
const tarballs = given ?? work
if (!given) {
  await run(
    'npm',
    ['pack', '--workspaces', '--ignore-scripts', '--pack-destination', work],
    { cwd: ROOT }
  )
}
const tarballOf = (name) => {
  const start = `partcad-${name}-`
  const found = readdirSync(tarballs).find(
    (file) => file.startsWith(start) && file.endsWith('.tgz')
  )
  if (!found) throw new Error(`no ${start}*.tgz in ${tarballs}`)
  return path.join(tarballs, found)
}

/** One for each project: Chrome draws nothing in a tab that is not in front. */
const launch = () =>
  puppeteer.launch({
    executablePath: chrome,
    // Of one answer: what takes longer is not coming.
    protocolTimeout: 30000,
    args: [
      '--no-sandbox',
      // A machine without a graphics card draws WebGL as well.
      '--use-angle=swiftshader',
      '--enable-unsafe-swiftshader'
    ]
  })

const check = async (name) => {
  const { framework, index, files, product, served, check } = PROJECTS[name]
  const directory = path.join(work, name)
  cpSync(path.join(ROOT, 'smoke', name), directory, { recursive: true })
  if (index) {
    const site = path.join(ROOT, 'testing/site')
    cpSync(path.join(site, 'partcad.json'), path.join(directory, index))
    cpSync(path.join(site, 'partcad'), path.join(directory, files), {
      recursive: true
    })
  }
  product?.forEach((to, i) => {
    const from = ['product.json', 'product'][i]
    cpSync(path.join(ROOT, 'testing/site', from), path.join(directory, to), {
      recursive: true
    })
  })
  const options = {
    cwd: directory,
    env: { ...process.env, NEXT_TELEMETRY_DISABLED: '1' },
    maxBuffer: 1 << 26
  }
  // By file, all of them: none is asked of the registry, which has none yet or
  // has the last release's.
  const manifest = JSON.parse(
    readFileSync(path.join(directory, 'package.json'), 'utf8')
  )
  manifest.dependencies = {
    ...manifest.dependencies,
    ...Object.fromEntries(
      framework.map((each) => [`@partcad/${each}`, `file:${tarballOf(each)}`])
    )
  }
  writeFileSync(
    path.join(directory, 'package.json'),
    JSON.stringify(manifest, null, 2)
  )
  await run('npm', ['install', '--no-audit', '--no-fund'], options)
  if (manifest.scripts?.build) await run('npm', ['run', 'build'], options)
  if (!check) return
  const { server, url } = await serve(path.join(directory, served))
  const browser = await launch()
  try {
    const problems = await check(browser, url, directory)
    expect(problems.length === 0, `nothing wrong said: ${problems.join('\n')}`)
  } finally {
    await browser.close()
    server.close()
    server.closeAllConnections()
  }
}

const names = asked.length > 0 ? asked : Object.keys(PROJECTS)
const results = await Promise.allSettled(
  names.map(async (name) => {
    const start = Date.now()
    await check(name)
    console.log(`ok    ${name} (${((Date.now() - start) / 1000).toFixed(0)}s)`)
  })
)
results.forEach(({ reason }, i) => {
  if (!reason) return
  console.error(`FAILED ${names[i]}: ${reason.message}`)
  // What a build says of why it failed.
  if (reason.stdout) console.error(reason.stdout.slice(-4000))
  if (reason.stderr) console.error(reason.stderr.slice(-4000))
  process.exitCode = 1
})
if (keep) console.log(`kept in ${work}`)
else rmSync(work, { recursive: true, force: true })
