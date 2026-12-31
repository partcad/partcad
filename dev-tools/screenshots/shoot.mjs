//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Retake the screenshots under docs/source/images.
//
//   cd dev-tools/screenshots && npm install
//   node shoot.mjs                    # every screenshot this script knows
//   node shoot.mjs vscode1 vscode2    # some of them
//
// It runs on the host, with a desktop, and needs a 'partcad-json-rpc' of the
// PartCAD to be pictured (PC_SCREENSHOT_SERVICE, or the one on the PATH) and the
// extension built from this checkout (ide/vscode/partcad.vsix: 'npm run
// vsce-package' there). docs/notes/screenshots.md says why it is done this way,
// what each screenshot is of, and which ones this script does not take.

import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
    bvbChoose,
    canvas,
    command,
    drawer,
    resetView,
    expand,
    filled,
    hideSave,
    installExtension,
    launch,
    layout,
    openFile,
    orbit,
    paneHeight,
    part,
    partcadView,
    rowAction,
    select,
    shot,
    shown,
    showStill,
    sleep,
    slide,
    tab,
    terminal,
    terminalShows,
    tidy,
    trimmed,
    videoMetadata,
    viewer,
    viewPanel,
    webviewFrame,
    WIDTH,
    zoom,
} from './vscode.mjs';

const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
// The examples tree, or - for a picture of what only a plugin the index does
// not have yet can show ('dt-analysis-controls') - a copy of it whose packages
// name that plugin's checkout (docs/notes/screenshots.md says which, and how).
const EXAMPLES = process.env.PC_SCREENSHOT_EXAMPLES ?? path.join(REPO, 'examples');
const OUT = process.env.PC_SCREENSHOT_OUT ?? path.join(REPO, 'docs', 'source', 'images');
const WORK = process.env.PC_SCREENSHOT_WORK ?? path.join(os.tmpdir(), 'partcad-screenshots');

/** The VS Code to drive: the newest one the extension's tests downloaded, unless told otherwise. */
function vscodeBinary() {
    if (process.env.PC_SCREENSHOT_CODE) {
        return process.env.PC_SCREENSHOT_CODE;
    }
    const downloads = path.join(REPO, 'ide', 'vscode', '.vscode-test');
    const builds = fs.existsSync(downloads)
        ? fs.readdirSync(downloads).filter((name) => name.startsWith('vscode-')).sort()
        : [];
    if (!builds.length) {
        throw new Error('No VS Code to drive: run the extension tests once (npm test in ide/vscode), or set PC_SCREENSHOT_CODE');
    }
    return path.join(downloads, builds[builds.length - 1], 'code');
}

/** The 'partcad-json-rpc' the extension is pointed at. */
function serviceBinary() {
    if (process.env.PC_SCREENSHOT_SERVICE) {
        return process.env.PC_SCREENSHOT_SERVICE;
    }
    const found = spawnSync('which', ['partcad-json-rpc'], { encoding: 'utf8' }).stdout.trim();
    if (!found) {
        throw new Error('No partcad-json-rpc on the PATH: install this checkout somewhere and set PC_SCREENSHOT_SERVICE');
    }
    return found;
}

const CODE = vscodeBinary();
const SERVICE = serviceBinary();
const PC = path.join(path.dirname(SERVICE), 'pc');
const PROFILE = path.join(WORK, 'profile');
const EXTENSIONS = path.join(WORK, 'extensions');

// What the window looks like: VS Code's default dark theme, nothing that greets
// or suggests, and a terminal with a prompt that says nothing about whoever took
// the picture.
const SETTINGS = {
    'partcad.servicePath': SERVICE,
    'workbench.colorTheme': 'Default Dark Modern',
    'workbench.startupEditor': 'none',
    'workbench.welcomePage.walkthroughs.openOnInstall': false,
    'workbench.tips.enabled': false,
    'workbench.enableExperiments': false,
    'workbench.secondarySideBar.defaultVisibility': 'hidden',
    // A tree keeps the row being expanded under a sticky header of its parents,
    // and a header over a twistie is a header that takes the click meant for it
    // ("intercepts pointer events"). Off, so that 'expand()' walks a path -- and
    // so that a picture of the Explorer is the tree rather than the tree with
    // part of itself repeated at the top.
    'workbench.tree.enableStickyScroll': false,
    'security.workspace.trust.enabled': false,
    'update.mode': 'none',
    'extensions.autoUpdate': false,
    'extensions.autoCheckUpdates': false,
    'extensions.ignoreRecommendations': true,
    'telemetry.telemetryLevel': 'off',
    'chat.disableAIFeatures': true,
    'window.restoreWindows': 'none',
    'window.titleBarStyle': 'custom',
    // A native dialog stops the window drawing until somebody answers it, and
    // nobody will; drawn by VS Code instead, it is at least in the picture.
    'window.dialogStyle': 'custom',
    'git.enabled': false,
    'terminal.integrated.enablePersistentSessions': false,
    'terminal.integrated.profiles.linux': {
        plain: { path: 'bash', args: ['--noprofile', '--norc'], env: { PS1: '\\W $ ' } },
    },
    'terminal.integrated.defaultProfile.linux': 'plain',
    'files.simpleDialog.enable': true,
    'editor.fontSize': 14,
    'terminal.integrated.fontSize': 13,
    'terminal.integrated.gpuAcceleration': 'off',
};

/**
 * Open VS Code on 'folder', run 'steps' in it, and close it again.
 *
 * The workspace's PartCAD daemon is stopped first, so that the one the extension
 * starts is a child of this VS Code: it inherits PARTCAD_IDE_PORT from it, which
 * is what sends what it shows to this window. It works in the default shop,
 * whichever one its taker does: that is the one 'shopRestore' puts back.
 */
async function inVSCode(folder, steps, more = {}) {
    const env = { PC_SHOP: 'default', ...more };
    spawnSync(PC, ['--no-ansi', 'daemon', 'stop'], { cwd: folder, stdio: 'ignore', env: { ...process.env, ...env } });
    const vscode = await launch({
        code: CODE,
        profile: PROFILE,
        extensions: EXTENSIONS,
        settings: SETTINGS,
        folder,
        env,
    });
    try {
        // The extension's own terminals, its first load of the package.
        await sleep(15000);
        await command(vscode.page, 'View: Close All Editors');
        await steps(vscode.page);
    } catch (error) {
        // What the window looked like when it went wrong is most of the answer.
        await shot(vscode.page, path.join(WORK, 'failed.png')).catch(() => {});
        throw error;
    } finally {
        await vscode.close();
    }
}

const out = (name) => path.join(OUT, `${name}.png`);

/**
 * An internal state directory of this run's own with two shops in it, made by
 * the commands a user makes them with: what a picture shows is not what its
 * taker has, and taking it changes nothing of theirs.
 */
function scratchShops(folder) {
    const state = path.join(WORK, 'shops-state');
    fs.rmSync(path.join(state, 'shops'), { recursive: true, force: true });
    const env = { PC_INTERNAL_STATE_DIR: state, PC_SHOP: 'default' };
    const pc = (...args) => {
        const ran = spawnSync(PC, ['--no-ansi', 'manuf', ...args], {
            cwd: folder,
            encoding: 'utf8',
            env: { ...process.env, ...env },
        });
        if (ran.status !== 0) {
            throw new Error(`pc manuf ${args.join(' ')}: ${ran.stdout}${ran.stderr}`);
        }
    };
    pc('tools', 'add', '//builtin/tools:screwdriver');
    pc('tools', 'add', 'vise');
    pc('shops', 'add', 'lab', '--name', 'The lab at work');
    pc('tools', 'add', '--shop', 'lab', '//builtin/tools:screwdriver');
    return env;
}

/**
 * Quotes for the first shop of 'scratchShops', as 'partcad_utils.quotes' keeps
 * them: one of each kind, by suppliers that do not exist, so that nobody is
 * asked for anything and the picture is the same every time.
 */
function scratchQuotes(env) {
    const now = Math.floor(Date.now() / 1000);
    const day = 24 * 3600;
    const quotes = path.join(env.PC_INTERNAL_STATE_DIR, 'shops', 'default', 'quotes');
    fs.mkdirSync(quotes, { recursive: true, mode: 0o700 });
    const quote = (id, provider, status, items, rest) =>
        fs.writeFileSync(
            path.join(quotes, `${id}.json`),
            JSON.stringify({
                id,
                provider,
                qos: null,
                status,
                items: items.map(([name, count, price]) => ({ name: `//pub/examples/partcad/feature_tools:${name}`, count, price })),
                destination: 'Springfield, IL, 62701, US',
                answer: null,
                state: null,
                message: '',
                error: '',
                askAt: null,
                asked: now - 7 * 60,
                updated: now - 7 * 60,
                expires: now + 7 * day,
                objects: [':screw-in-block'],
                // The root package of the examples, which is what is loaded of a folder in it.
                workspace: EXAMPLES,
                ...rest,
            }),
            { mode: 0o600 },
        );
    quote('5f0c1d9ab27e4438', '//acme/print:service', 'completed', [['block', 4, 31.6], ['jaw', 2, 48.2]], {
        answer: { price: 88.75, currency: 'USD', cartId: 'Q-20417' },
        message: 'Printed in 2 days. $8.95 of it is postage',
        updated: now - 60,
        expires: now + 3 * day,
    });
    quote('a83e47c06d15b92f', '//acme/farm:prints', 'pending', [['block', 40]], {
        message: '30 of 40 priced, and Acme gives 30 prices an hour',
        askAt: now + 24 * 60,
        updated: now - 2 * 60,
    });
    quote('c2917be4f05a6d83', '//acme/metal:shop', 'failed', [['vise', 1]], {
        error: 'It is 120 mm long, and the largest that Acme mills is 100 mm',
        updated: now - 5 * 60,
    });
}

/**
 * The Build vs Buy choices saved on this machine, file by file: a shot that
 * makes a choice puts them back with 'shopRestore' when it is done, so that
 * taking a picture changes nothing about what its taker builds.
 *
 * Where they are is PartCAD's to say - its internal state directory, which a
 * configuration can move - so 'pc config' is asked; under it the layout is
 * fixed: 'shops/default/bvb', a file per object (see 'partcad_utils.shops').
 * Listing the shops is what gives a directory of an earlier PartCAD, 'garage',
 * that name: the editor would, and choices found there only after the shot
 * would be taken for the shot's own.
 */
function shopSnapshot() {
    const listed = spawnSync(PC, ['--no-ansi', 'manuf', 'shops', 'list'], { encoding: 'utf8' });
    if (listed.status !== 0) {
        throw new Error(`pc manuf shops list: ${listed.stdout}${listed.stderr}`);
    }
    const config = spawnSync(PC, ['--no-ansi', 'config'], { encoding: 'utf8' });
    const found = /internal_state_dir: (.+)$/m.exec(`${config.stdout ?? ''}${config.stderr ?? ''}`);
    if (!found) {
        throw new Error("'pc config' did not say where PartCAD keeps its state (internal_state_dir)");
    }
    const state = found[1].trim();
    // Where it could not be given that name, it is used where it is until it
    // can be, which may be in the middle of the shot.
    if (!fs.existsSync(path.join(state, 'shops')) && fs.existsSync(path.join(state, 'garage'))) {
        throw new Error(`'${path.join(state, 'garage')}' has to be renamed to 'shops' first, and PartCAD could not`);
    }
    const directory = path.join(state, 'shops', 'default', 'bvb');
    // The folders a choice would create, deepest first, for 'shopRestore'
    // to take away again.
    const absent = [directory, path.dirname(directory), path.dirname(path.dirname(directory))].filter(
        (folder) => !fs.existsSync(folder),
    );
    const files = new Map();
    for (const name of fs.existsSync(directory) ? fs.readdirSync(directory) : []) {
        if (name.endsWith('.json')) {
            files.set(name, fs.readFileSync(path.join(directory, name)));
        }
    }
    return { directory, absent, files };
}

/**
 * Put the choices 'shopSnapshot' found back: what a shot added goes, what it
 * changed is as it was, and a folder it created goes once it is empty again.
 */
function shopRestore({ directory, absent, files }) {
    for (const name of fs.existsSync(directory) ? fs.readdirSync(directory) : []) {
        if (name.endsWith('.json') && !files.has(name)) {
            fs.rmSync(path.join(directory, name));
        }
    }
    for (const [name, bytes] of files) {
        const file = path.join(directory, name);
        if (!fs.existsSync(file) || !fs.readFileSync(file).equals(bytes)) {
            fs.writeFileSync(file, bytes);
        }
    }
    for (const folder of absent) {
        // Its lock file is the one thing a choice leaves besides itself.
        fs.rmSync(path.join(folder, '.lock'), { force: true });
        if (fs.existsSync(folder) && fs.readdirSync(folder).length === 0) {
            fs.rmdirSync(folder);
        }
    }
}

/**
 * Run 'steps' with no Build vs Buy choice saved for any of 'objects', and the
 * shop put back afterwards.
 *
 * A picture of a Manufacturing tab is of what PartCAD does with nothing chosen:
 * the choices of whoever takes it are theirs, not PartCAD's, and would be in
 * the picture otherwise - a cylinder they once switched to Build shown on
 * Build. An object is named as its package's own (`provider_store:nut`), so
 * that it is found under whatever package the examples were opened as; its
 * file is found by the object it says it is for, not by its name, whose
 * escaping is the extension's to know (see 'partcad_utils.shops').
 */
async function withoutChoices(objects, steps) {
    const shop = shopSnapshot();
    try {
        for (const [name, bytes] of shop.files) {
            let object;
            try {
                object = JSON.parse(bytes.toString('utf8')).object;
            } catch {
                continue;
            }
            if (typeof object === 'string' && objects.some((one) => object === one || object.endsWith(`/${one}`))) {
                fs.rmSync(path.join(shop.directory, name));
            }
        }
        await steps();
    } finally {
        shopRestore(shop);
    }
}

/**
 * The Digital Thread panel alone, as a rectangle to cut a screenshot to.
 *
 * The tab strips are above the 3D view and outside '#viewer', so this is the
 * webview's own frame element rather than the canvas: a picture of a tab has to
 * have the tab in it.
 */
async function panel(page) {
    const box = await page.locator('iframe.webview, .webview').last().boundingBox();
    if (!box) {
        throw new Error('the Digital Thread panel is not on screen');
    }
    return box;
}

/** Open the Digital Thread beside the editor. */
async function openViewer(page) {
    await command(page, 'Open Digital Thread');
    await sleep(3000);
}

const FEATURE_INTERFACE = ['feature_interface'];

// The package docs/source/tutorials/printed_stand.rst builds, as it stands at its
// end. Each picture is of a copy of it in the work directory, wound back to the
// step the picture is of (see the changes below).
const TUTORIAL_STAND = path.join(REPO, 'dev-tools', 'screenshots', 'tutorial-stand');

/**
 * The window below its title bar, as a rectangle to cut a screenshot to.
 *
 * The title bar names the folder, and -- where the editor runs as root, as it
 * does in a container -- says '[Superuser]' after it, which is about the machine
 * the picture was taken on and not about anything the picture shows.
 */
async function belowTitle(page) {
    const title = await page.locator('.part.titlebar').first().boundingBox();
    const size = page.viewportSize() ?? (await page.evaluate(() => ({ width: innerWidth, height: innerHeight })));
    const top = title ? title.y + title.height : 0;
    return { x: 0, y: top, width: size.width, height: size.height - top };
}

/** A fresh copy of the tutorial's package, its 'partcad.yaml' put through 'change'. */
function tutorialStand(change = (text) => text) {
    const folder = path.join(WORK, 'printed-stand');
    fs.rmSync(folder, { recursive: true, force: true });
    fs.mkdirSync(folder, { recursive: true });
    const yaml = fs.readFileSync(path.join(TUTORIAL_STAND, 'partcad.yaml'), 'utf8');
    fs.writeFileSync(path.join(folder, 'partcad.yaml'), change(yaml));
    fs.copyFileSync(path.join(TUTORIAL_STAND, 'stand-with-block.assy'), path.join(folder, 'stand-with-block.assy'));
    return folder;
}

/** 'text' with 'old' replaced by 'replacement', which has to be there exactly once: a step that is not undone is a wrong picture. */
function undo(text, old, replacement) {
    const at = text.indexOf(old);
    if (at < 0 || text.indexOf(old, at + 1) >= 0) {
        throw new Error(`the tutorial's package does not say ${JSON.stringify(old)} exactly once`);
    }
    return text.slice(0, at) + replacement + text.slice(at + old.length);
}

// The tutorial's changes, each undone. Before step 17, the top was 2.8 mm thick.
const thinTop = (text) =>
    undo(
        text,
        'cuboid: [200, 120, 6]\n    offset: [[0, 0, 59.8], [0, 0, 1], 0]',
        'cuboid: [200, 120, 2.8]\n    offset: [[0, 0, 61.4], [0, 0, 1], 0]',
    );
// Before step 16, nothing limited how far the stand moves.
const noSagLimit = (text) => undo(text, '        max_displacement: 2\n', '        max_displacement: null\n');
// Before step 14, it was printed at 10% infill.
const sparse = (text) => undo(text, 'infill: 50%', 'infill: 10%');
// Before step 11, it had no 'cae:' section: step 9 is the scenario as the skill writes it.
const noCae = (text) => {
    // From its comment to the scenarios' 'fea:', at the stand's own indent: the
    // 'fea:' inside 'cae:' is indented further, and stays out with it.
    const at = text.indexOf('\n    # How far the stand may move');
    const end = text.indexOf('\n    fea:\n', at);
    if (at < 0 || end < 0) {
        throw new Error("the tutorial's package has no 'cae:' section to take out");
    }
    return text.slice(0, at) + text.slice(end);
};
// Steps 2 to 13: the thin top, sparse, asked about its strength alone.
const early = (text) => sparse(noSagLimit(thinTop(text)));
// Steps 14 and 15: printed denser.
const denser = (text) => noSagLimit(thinTop(text));
// Step 16: held to a 2 mm sag.
const sagLimited = (text) => thinTop(text);

/** The Digital Thread on 'object' of the tutorial's package, on the tab 'group'/'sub'. */
async function tutorialObject(page, object, group, sub, { assembly = false, editor = 640 } = {}) {
    await partcadView(page, ['Explorer']);
    if (assembly) {
        // An assembly's row opens its ASSY file in the editor group the
        // Digital Thread would open in: selected first, the file goes there
        // and the Digital Thread beside it.
        await select(page, object, 1);
    }
    await openViewer(page);
    await layout(page, { sidebar: 300, editor });
    await showStill(page, object, 1);
    if (group) {
        await tab(page, group, ...way(sub), 8000);
    }
}

/** The tabs opened on the way to 'sub', a tab of its group's strip or a study of FEA's or CFD's: itself, after what holds it. */
function way(sub) {
    const [holder] = /^analysis-(?:fea|cfd)(?=-)/.exec(sub ?? '') ?? [];
    return [holder, sub].filter(Boolean);
}

/** An object of one of the simulation examples, on the tab that shows its runs. */
async function simulated(package_, object, group, sub, steps) {
    await inVSCode(EXAMPLES, async (page) => {
        await partcadView(page, ['Explorer']);
        await expand(page, [package_]);
        await openViewer(page);
        await layout(page, { sidebar: 300, editor: 820 });
        await showStill(page, object, 2);
        await tab(page, group, ...way(sub), 8000);
        await steps(page);
    });
}

/**
 * Wait for the run on Analysis -> Multibody to be played: in 3D, held at 'time', in seconds; or - for an engine that
 * hands over no poses - as its video, once it knows how long it is, which must not do where 'in3d' says so.
 */
async function playedAt(page, time, in3d = false) {
    await filled(page, `.simulation-3d-stage canvas${in3d ? '' : ', .simulation-video-media, .simulation-pictures'}`);
    if (!in3d && (await (await viewer(page)).locator('.simulation-3d-stage canvas:visible').count()) === 0) {
        await videoMetadata(page);
        return;
    }
    const frame = await webviewFrame(page, '.simulation-3d-play');
    await frame.locator('.simulation-3d-play:visible').first().click();
    await slide(frame, '.simulation-3d-time:visible', time);
    await sleep(2000);
}

/** The package 'dt-qualification-multibody-*' are of: a stack that claims to stand, and does not. */
async function judgedStack(steps) {
    const folder = path.join(WORK, 'stack');
    fs.mkdirSync(folder, { recursive: true });
    const examples = path.join(REPO, 'examples', 'feature_simulate');
    fs.copyFileSync(path.join(examples, 'unstable.assy'), path.join(folder, 'stack.assy'));
    fs.copyFileSync(path.join(examples, 'block.py'), path.join(folder, 'block.py'));
    fs.writeFileSync(
        path.join(folder, 'partcad.yaml'),
        [
            'desc: Two blocks, one on the other',
            '',
            'dependencies:',
            '  pub:',
            '    type: git',
            '    url: https://github.com/partcad/partcad-index.git',
            '    track: devel',
            '',
            'materials:',
            '  aluminium: {formal: Aluminium, density: 2700, mu: 1.0}',
            '',
            'parts:',
            '  block:',
            '    type: cadquery',
            '    parameters:',
            '      material: {type: string, default: ":aluminium"}',
            '',
            'scenes:',
            '  stack:',
            '    type: assy',
            '    multibody:',
            '      stands:',
            '        desc: Both blocks stay where they were put',
            '        offset: [[0, 0, 10], [0, 0, 1], 0]',
            '        validation:',
            '          bottom-stays: abs(after["bodies"]["bottom"]["pos"][0] - before["bodies"]["bottom"]["pos"][0]) < 5',
            '          top-stays: before["bodies"]["top"]["pos"][2] - after["bodies"]["top"]["pos"][2] < 1',
            '',
        ].join('\n'),
    );
    await inVSCode(folder, async (page) => {
        await partcadView(page, ['Explorer']);
        await openViewer(page);
        await layout(page, { sidebar: 300, editor: 820 });
        await showStill(page, 'stack', 1);
        await openViewer(page);
        await tab(page, 'qualification', 'qualification-multibody', 8000);
        await filled(page, '.state-rows');
        await steps(page, await webviewFrame(page, '.simulation-judged-tabs'));
    });
}

/** Run 'line' in a terminal of its own, maximized, and wait for 'pattern'. */
async function tutorialTerminal(page, line, pattern) {
    await command(page, 'View: Close Primary Side Bar');
    await command(page, 'Terminal: Create New Terminal');
    await sleep(2000);
    await command(page, 'View: Toggle Maximized Panel');
    // Cleared first, on its own: a 'clear' on the same line would clear the
    // command off the picture with everything else.
    await terminal(page, 'clear');
    await sleep(1000);
    await terminal(page, line);
    await terminalShows(page, pattern);
    await sleep(2000);
}

// Where the stand's top is cut to show its inside: 61.4 mm up its 64.8 (the top
// of the seat), half way through the top's 2.8 mm, between its solid skins. In
// the view panel's steps, a thousand from the bottom of the object to its top.
const THROUGH_THE_TOP = Math.round((61.4 / 64.8) * 1000);

/**
 * Cut the shown object with the Z slider of the view panel of 'pane' -- every tab that draws in 3D has a panel of
 * its own -- and wait for the cut geometry to arrive.
 */
async function tutorialSection(page, pane = '3d') {
    await viewPanel(page, true);
    const frame = await viewer(page);
    await slide(frame, `#pane-${pane} input[aria-label="Z to"]`, THROUGH_THE_TOP);
    // The pane holds a '.working' line while the daemon cuts, which a banner
    // says; the preview is up at once and the cut geometry replaces it when it comes.
    const deadline = Date.now() + 900000;
    for (;;) {
        await sleep(3000);
        const { busy, failed } = await frame.evaluate((id) => {
            const notes = [...document.querySelectorAll(`#pane-${id} .view-note`)];
            const error = notes.find((note) => note.classList.contains('error') && note.textContent.trim());
            // A cut that failed is said as an error banner over the panel, not
            // in the pane, which then waits for nothing.
            const banner = document.querySelector('#activity-banners .activity-banner.error');
            return {
                busy: document.querySelector(`#pane-${id} .working`) !== null,
                failed: error ? error.textContent.trim() : banner ? banner.textContent.replace(/×$/, '').trim() : undefined,
            };
        }, pane);
        // A cut that failed leaves what was drawn before on the stage: a picture
        // of that is not a picture of the section.
        if (failed) {
            throw new Error(`the section could not be drawn: ${failed}`);
        }
        if (!busy) {
            break;
        }
        if (Date.now() > deadline) {
            throw new Error('the section never arrived');
        }
    }
    await sleep(3000);
    // Looked at more from above and closer, once the cut has arrived (a new
    // geometry is fitted to the view): a line of infill is half a millimetre
    // wide, and the whole stand is 200.
    await orbit(page, { up: 35 });
    await zoom(page, 1.25);
}

/** Untick the 3D view's port and interface names, where what a picture is about is the shape under them. */
async function hidePortNames(page) {
    const frame = await viewer(page);
    await frame.evaluate(() => {
        for (const label of document.querySelectorAll('#pane-3d label.control-label')) {
            const box = label.querySelector('input[type="checkbox"]');
            if (box?.checked && /^(Port|Interface) names$/.test(label.textContent.trim())) {
                box.click();
            }
        }
    });
    await sleep(2000);
}

/** 'partcad.yaml' of the package as 'change' leaves it, open, with the lines from 'from' to 'until' picked out. */
async function tutorialYaml(file, change, from, until) {
    const folder = tutorialStand(change);
    const yaml = path.join(folder, 'partcad.yaml');
    await inVSCode(folder, async (page) => {
        await partcadView(page, ['Explorer']);
        await openFile(page, yaml);
        await lineOf(page, yaml, from, until);
        await tidy(page);
        await shot(page, out(file), await belowTitle(page));
    });
}

/** The FEA tab of the stand as 'change' leaves it, with its finding(s) under the model when 'failed'. */
async function tutorialFeaShot(file, change, failed) {
    await inVSCode(tutorialStand(change), async (page) => {
        await tutorialFea(page);
        if (failed) {
            await filled(page, '.cae-finding');
        }
        await tidy(page);
        await shot(page, out(file), await panel(page));
    });
}

/**
 * `pc qual test -f fea :stand` in a terminal, on the package as 'change' leaves it.
 *
 * A verdict PartCAD has given before on the same package is said again from its
 * cache, with "remembered from an earlier run" after it: clear
 * `~/.partcad/cache/tests` first for the picture of a first run.
 */
async function tutorialCheck(file, change) {
    await inVSCode(tutorialStand(change), async (page) => {
        await tutorialTerminal(page, 'pc --no-ansi qual test -f fea :stand; echo "exit status $?"', /exit status \d/);
        await tidy(page);
        await shot(page, out(file), await belowTitle(page));
    });
}

/** The FEA tab of the stand, once it has run its scenario. */
async function tutorialFea(page) {
    await tutorialObject(page, 'stand', 'analysis', 'analysis-fea-static');
    // Opening the tab runs the scenario: the print first, then the solver.
    await filled(page, '.cae-model canvas');
    await sleep(3000);
}

/**
 * A copy of one of the 'wind' tutorials' packages, which are examples, on its own in the work directory, its
 * 'partcad.yaml' put through 'change'.
 *
 * What an example takes from the repository by a path is taken by a whole one. The OpenFOAM that solves a flow around
 * something is not in the index yet, nor is the MuJoCo that reads one: PC_SCREENSHOT_OPENFOAM and PC_SCREENSHOT_MUJOCO are
 * checkouts of 'partcad-cae-openfoam' and 'partcad-sim-mujoco' that have them, and the pictures of a flow that was solved
 * ('solved'), or of something that flew in one ('flown'), cannot be taken without.
 */
function windTutorial(example, folderName, change = (text) => text, { solved = false, flown = false } = {}) {
    const folder = path.join(WORK, folderName);
    fs.rmSync(folder, { recursive: true, force: true });
    fs.mkdirSync(folder, { recursive: true });
    const source = path.join(REPO, 'examples', example);
    for (const file of fs.readdirSync(source).filter((each) => /\.(assy|py)$/.test(each))) {
        fs.copyFileSync(path.join(source, file), path.join(folder, file));
    }
    let text = fs.readFileSync(path.join(source, 'partcad.yaml'), 'utf8');
    if (!/^dependencies:$/m.test(text)) {
        text = undo(text, '\nmaterials:\n', '\ndependencies:\n\nmaterials:\n');
    }
    const dependencies = ['dependencies:', '  pub: {type: git, url: "https://github.com/partcad/partcad-index.git"}'];
    for (const [wanted, name, variable, repository, published] of [
        [solved, 'openfoam', 'PC_SCREENSHOT_OPENFOAM', 'partcad-cae-openfoam', '//pub/feature/cae/openfoam:'],
        [flown, 'mujoco', 'PC_SCREENSHOT_MUJOCO', 'partcad-sim-mujoco', '//pub/feature/simulate/mujoco:'],
    ]) {
        if (!wanted) {
            continue;
        }
        const checkout = process.env[variable];
        if (!checkout) {
            throw new Error(`${variable} has to name a checkout of ${repository}`);
        }
        dependencies.push(`  ${name}: {type: local, path: ${JSON.stringify(checkout)}}`);
        text = text.replaceAll(published, `${name}:`);
    }
    text = undo(text, 'dependencies:\n', dependencies.join('\n') + '\n');
    text = text.replaceAll('path: ../../', `path: ${REPO}/`);
    fs.writeFileSync(path.join(folder, 'partcad.yaml'), change(text));
    return folder;
}

// The chair's steps, each undone. Before step 8 it had no base; before step 6 nobody said what the patio is made of.
const bareChair = (text) => undo(text, '        default: true\n', '        default: false\n');
const unknownPatio = (text) => bareChair(undo(text, '      material: ":concrete"\n    parameters:', '    parameters:'));

/** An assembly of a 'wind' tutorial on its CFD tab, its first scenario run and then 'scenario', or on 'group'/'sub'. */
async function windShot(file, folder, object, { scenario, point, group = 'analysis', sub = 'analysis-cfd-external', wait = '.cae-points' } = {}) {
    await inVSCode(folder, async (page) => {
        await tutorialObject(page, object, group, sub, { assembly: true });
        if (scenario) {
            // By its name: the points of the first one, once it has run, are rows between the two.
            const frame = await viewer(page);
            await filled(page, '.cae-results, .cae-points');
            await frame.locator('.cae-item:visible').filter({ hasText: new RegExp(`^\\W*${scenario}\\W*$`) }).click();
            await sleep(2000);
        }
        await filled(page, wait);
        if (point) {
            // The model is that of the first point until another is asked for.
            await (await viewer(page)).locator(`.cae-point[data-point="${point}"]`).first().click();
            await sleep(4000);
        }
        if (group === 'analysis') {
            await filled(page, '.cae-model canvas');
        }
        await sleep(3000);
        await tidy(page);
        await shot(page, out(file), await panel(page));
    });
}

/** An assembly of a 'wind' tutorial on its 3D tab. */
async function windDesign(file, folder, object) {
    await inVSCode(folder, async (page) => {
        await tutorialObject(page, object, null, null, { assembly: true });
        await tidy(page);
        await shot(page, out(file), await panel(page));
    });
}

/** The pictures of the 'wind' tutorials, and the CFD tab of an assembly the documentation of it shows. */
function windTutorialShots() {
    const chair = (change) => windTutorial('wind_garden_chair', 'garden-chair', change);
    return {
        async 'tutorial-chair-01-design'() {
            await windDesign('tutorial-chair-01-design', chair(bareChair), 'chair');
        },
        async 'tutorial-chair-02-not-known'() {
            await windShot('tutorial-chair-02-not-known', chair(unknownPatio), 'chair');
        },
        async 'tutorial-chair-03-fails'() {
            await windShot('tutorial-chair-03-fails', chair(bareChair), 'chair');
        },
        async 'dt-analysis-cfd-assembly'() {
            await windShot('dt-analysis-cfd-assembly', chair(), 'chair', { point: 'yaw=180' });
        },
        async 'tutorial-chair-04-ensured'() {
            await windShot('tutorial-chair-04-ensured', chair(), 'chair', {
                group: 'requirements',
                sub: null,
                wait: '.banner.ensured',
            });
        },
        async 'tutorial-carport-01-look'() {
            const folder = windTutorial('wind_carport', 'carport', undefined, { solved: true });
            await windShot('tutorial-carport-01-look', folder, 'carport');
        },
        async 'tutorial-carport-02-storm'() {
            const folder = windTutorial('wind_carport', 'carport', undefined, { solved: true });
            await windShot('tutorial-carport-02-storm', folder, 'carport', { scenario: 'storm' });
        },
        async 'tutorial-carport-03-post'() {
            // The post's load is of the storm, so that is solved first where no cache has it.
            await inVSCode(windTutorial('wind_carport', 'carport', undefined, { solved: true }), async (page) => {
                // Its script opens where the Digital Thread would, as an assembly's file does.
                await tutorialObject(page, 'post', 'analysis', 'analysis-fea-static', { assembly: true });
                await filled(page, '.cae-model canvas');
                await sleep(3000);
                await tidy(page);
                await shot(page, out('tutorial-carport-03-post'), await panel(page));
            });
        },
        async 'tutorial-van-01-look'() {
            const folder = windTutorial('drag_van', 'delivery-van', undefined, { solved: true });
            await windShot('tutorial-van-01-look', folder, 'van');
        },
        async 'tutorial-van-02-flow'() {
            const folder = windTutorial('drag_van', 'delivery-van', undefined, { solved: true });
            await windShot('tutorial-van-02-flow', folder, 'van', { scenario: 'motorway', wait: '.cae-results' });
        },
        async 'tutorial-quadcopter-01-frame'() {
            await windDesign('tutorial-quadcopter-01-frame', windTutorial('quadcopter_frame', 'quadcopter'), 'quadcopter');
        },
        async 'tutorial-quadcopter-02-hover'() {
            // Step 3 has the thrust that carries the weight alone, before the solved air adds to it.
            const folder = windTutorial('quadcopter_frame', 'quadcopter', (text) => undo(text, 'default: 2.53', 'default: 2.33'));
            await windShot('tutorial-quadcopter-02-hover', folder, 'quadcopter', { wait: '.cae-results' });
        },
        async 'tutorial-quadcopter-03-downwash'() {
            const folder = windTutorial('quadcopter_frame', 'quadcopter', undefined, { solved: true });
            await windShot('tutorial-quadcopter-03-downwash', folder, 'quadcopter', { scenario: 'downwash', wait: '.cae-results' });
        },
        async 'tutorial-glider-01-glider'() {
            await windDesign('tutorial-glider-01-glider', windTutorial('glider', 'glider'), 'glider');
        },
        async 'tutorial-glider-02-pitch'() {
            await windShot('tutorial-glider-02-pitch', windTutorial('glider', 'glider'), 'glider');
        },
        async 'tutorial-glider-03-flight'() {
            await inVSCode(windTutorial('glider', 'glider', undefined, { flown: true }), async (page) => {
                await tutorialObject(page, 'glider', 'analysis', 'analysis-multibody', { assembly: true });
                // The engine hands over no poses, so it is its video that is played.
                await playedAt(page, 5);
                await tidy(page);
                await shot(page, out('tutorial-glider-03-flight'), await panel(page));
            });
        },
        async 'tutorial-boat-01-boat'() {
            await windDesign('tutorial-boat-01-boat', windTutorial('boat_and_submersible', 'boat'), 'boat');
        },
        async 'tutorial-boat-02-afloat'() {
            const folder = windTutorial('boat_and_submersible', 'boat');
            await windShot('tutorial-boat-02-afloat', folder, 'boat', { wait: '.cae-results' });
        },
        async 'tutorial-boat-03-submersible'() {
            const folder = windTutorial('boat_and_submersible', 'boat');
            await windShot('tutorial-boat-03-submersible', folder, 'submersible', { wait: '.cae-results' });
        },
    };
}

function tutorialStandShots() {
    const name = (step) => `tutorial-stand-${step}`;
    return {
        // Step 1: the package 'pc init' writes, open in the IDE.
        async [name('01-package')]() {
            const folder = path.join(WORK, 'printed-stand-new');
            fs.rmSync(folder, { recursive: true, force: true });
            fs.mkdirSync(folder, { recursive: true });
            spawnSync(PC, ['--no-ansi', 'init'], { cwd: folder, stdio: 'ignore' });
            await inVSCode(folder, async (page) => {
                await partcadView(page, ['Explorer']);
                await openFile(page, path.join(folder, 'partcad.yaml'));
                await layout(page, { sidebar: 300 });
                await tidy(page);
                await shot(page, out(name('01-package')), await belowTitle(page));
            });
        },

        // Step 3: the design, solid, in the 3D view.
        async [name('02-design')]() {
            await inVSCode(tutorialStand(early), async (page) => {
                await tutorialObject(page, 'stand-design');
                await tidy(page);
                await shot(page, out(name('02-design')), await panel(page));
            });
        },

        // Step 4: the print, cut through its top: walls, skins and the sparse
        // infill between them.
        async [name('03-print')]() {
            await inVSCode(tutorialStand(early), async (page) => {
                await tutorialObject(page, 'stand');
                // The names of its feet and its pad, which step 2 was about, are
                // in the way of its inside, which this step is about.
                await hidePortNames(page);
                await tutorialSection(page);
                await tidy(page);
                await shot(page, out(name('03-print')), await panel(page));
            });
        },

        // Step 6: the block on the stand.
        async [name('04-assembly')]() {
            await inVSCode(tutorialStand(early), async (page) => {
                await tutorialObject(page, 'stand-with-block', null, null, { assembly: true });
                await tidy(page);
                await shot(page, out(name('04-assembly')), await panel(page));
            });
        },

        // Step 7: the simulation, passed, with what holds the assembly up.
        async [name('05-simulation')]() {
            await inVSCode(tutorialStand(early), async (page) => {
                await tutorialObject(page, 'stand-with-block', 'analysis', 'analysis-multibody', {
                    assembly: true,
                    editor: 260,
                });
                await playedAt(page, 1);
                const frame = await webviewFrame(page, 'button.simulation-detail-tab[data-detail="after"]');
                await frame.locator('button.simulation-detail-tab[data-detail="after"]').first().evaluate((b) => b.click());
                await sleep(1500);
                // What the step is about is the loads, further down the state
                // than the panel is tall: scrolled to, in whatever scrolls them.
                await frame.evaluate(() => {
                    const shown = [...document.querySelectorAll('pre, code')].find((e) => e.textContent.includes('"loads"'));
                    if (!shown) {
                        return;
                    }
                    const lines = shown.textContent.split('\n');
                    const at = lines.findIndex((line) => line.includes('"loads"'));
                    for (let box = shown; box; box = box.parentElement) {
                        if (box.scrollHeight > box.clientHeight + 4) {
                            box.scrollTop = (shown.scrollHeight / lines.length) * Math.max(at - 3, 0);
                            break;
                        }
                    }
                });
                await sleep(500);
                await tidy(page);
                await shot(page, out(name('05-simulation')), await panel(page));
            });
        },

        // Step 8: the same simulation in the terminal, and what it ended in.
        async [name('06-cli-simulation')]() {
            await inVSCode(tutorialStand(early), async (page) => {
                await tutorialTerminal(
                    page,
                    'pc --no-ansi cae export --multibody -a stand-with-block -f stands -t yaml --at after 2>&1 | tail -3; cat stand-with-block.stands.after.yaml',
                    /joints:/,
                );
                await tidy(page);
                await shot(page, out(name('06-cli-simulation')), await belowTitle(page));
            });
        },

        // Step 9: the scenario the skill adds, in the editor.
        async [name('07-scenario')]() {
            await tutorialYaml(name('07-scenario'), (text) => noCae(early(text)), /^ {4}fea:/, /^ {8}gravity:/);
        },

        // Step 11: the displacement limit switched off, for the stand.
        async [name('08-sag-off')]() {
            await tutorialYaml(name('08-sag-off'), early, /^ {4}# How far the stand may move/, /max_displacement:/);
        },

        // Step 12: the analysis, failed on strength.
        async [name('09-fea-fails-strength')]() {
            await tutorialFeaShot(name('09-fea-fails-strength'), early, true);
        },

        // Step 13: the check, failed on strength, in the terminal.
        async [name('10-cli-fails-strength')]() {
            await tutorialCheck(name('10-cli-fails-strength'), early);
        },

        // Step 14: the CAM tab, the infill raised to 50% and not saved yet, cut
        // through the top as in step 4.
        async [name('11-cam')]() {
            await inVSCode(tutorialStand(early), async (page) => {
                await tutorialObject(page, 'stand', 'design', 'cam');
                await filled(page, '.cam-field');
                const frame = await webviewFrame(page, 'input.cam-field[aria-label="Infill"]');
                await frame.locator('input.cam-field[aria-label="Infill"]').evaluate((input) => {
                    input.value = '50%';
                    input.dispatchEvent(new Event('input', { bubbles: true }));
                });
                // The print is made again with the new infill before anything is cut.
                await sleep(5000);
                await tutorialSection(page, 'cam');
                await tidy(page);
                await shot(page, out(name('11-cam')), await panel(page));
            });
        },

        // Step 14: the check again, printed denser, passed.
        async [name('12-cli-passes-strength')]() {
            await tutorialCheck(name('12-cli-passes-strength'), denser);
        },

        // Step 15: the analysis, passed.
        async [name('13-fea-passes-strength')]() {
            await tutorialFeaShot(name('13-fea-passes-strength'), denser, false);
        },

        // Step 16: held to a 2 mm sag, the analysis failed again, on that alone.
        async [name('14-fea-fails-sag')]() {
            await tutorialFeaShot(name('14-fea-fails-sag'), sagLimited, true);
        },

        // Step 16: the same in the terminal.
        async [name('15-cli-fails-sag')]() {
            await tutorialCheck(name('15-cli-fails-sag'), sagLimited);
        },

        // Step 17: the thicker top, in the editor and in the 3D view beside it.
        async [name('16-thicker-top')]() {
            const folder = tutorialStand();
            const file = path.join(folder, 'partcad.yaml');
            await inVSCode(folder, async (page) => {
                await partcadView(page, ['Explorer']);
                // The file first, so that the Digital Thread opens beside it.
                await openFile(page, file);
                await openViewer(page);
                await layout(page, { sidebar: 300, editor: 760 });
                await showStill(page, 'stand-design', 1);
                await hidePortNames(page);
                // The side bar has done its job: its room goes to the 3D view.
                await command(page, 'View: Close Primary Side Bar');
                await sleep(3000);
                // Back in the file, the lines this step changes picked out.
                await command(page, 'View: Focus First Editor Group');
                await lineOf(page, file, /^ {2}top:/, /^ {4}offset:/);
                await tidy(page);
                await shot(page, out(name('16-thicker-top')), await belowTitle(page));
            });
        },

        // Step 18: the check, passed, in the terminal.
        async [name('17-cli-passes')]() {
            await tutorialCheck(name('17-cli-passes'), (text) => text);
        },

        // Step 18: the analysis, passed.
        async [name('18-fea-passes')]() {
            await tutorialFeaShot(name('18-fea-passes'), (text) => text, false);
        },
    };
}

const SHOTS = {
    // The README's picture of the extension: a package's assembly open in the
    // editor and drawn in the Digital Thread, with what PartCAD said while doing
    // it in the terminal.
    async vscode1() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Context', 'Explorer']);
            await expand(page, ['//pub', 'robotics', 'parts', 'gobilda']);
            // Loading a package from //pub goes on for a moment after its row is
            // there, and a request that arrives while it does can fail.
            await sleep(10000);
            await rowAction(page, 'examples/wormgear', 5, 'Edit');
            await openViewer(page);
            await layout(page, { sidebar: 330, editor: 520, panel: 250 });
            await showStill(page, 'examples/wormgear', 5);
            await tidy(page);
            // Below the title bar, which names the machine the picture was taken on (`belowTitle`).
            await shot(page, out('vscode1'), await belowTitle(page));
        });
    },

    // The same, for an assembly that takes parameters: the Parameters drawer,
    // under the object's header, lists them.
    async vscode2() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Context', 'Explorer']);
            await expand(page, FEATURE_INTERFACE);
            await sleep(5000);
            await rowAction(page, 'connect-mates', 2, 'Edit');
            await openViewer(page);
            await layout(page, { sidebar: 330, editor: 520, panel: 250 });
            await showStill(page, 'connect-mates', 2);
            await drawer(page, 'parameters');
            // The drawer takes its height from the view, which was framed
            // before it opened: frame it again, then closer by less than
            // before, since the view is now the shorter of the two.
            await resetView(page);
            await zoom(page, 1.15);
            await tidy(page);
            await shot(page, out('vscode2'), await belowTitle(page));
        });
    },

    // My Shops, with a tool of it in the Digital Thread: docs/source/config_tools.rst.
    async 'vscode-shops'() {
        const folder = path.join(EXAMPLES, 'feature_tools');
        const env = scratchShops(folder);
        await inVSCode(
            folder,
            async (page) => {
                await partcadView(page, ['Explorer', 'My Shops']);
                await openViewer(page);
                await layout(page, { sidebar: 420 });
                await command(page, 'View: Close Panel').catch(() => {});
                await paneHeight(page, 'My Shops', 260);
                await page.locator('.pane-body .monaco-list-row', { hasText: 'screwdriver' }).first().click();
                await sleep(15000);
                await tidy(page);
                const side = await part(page, 'sidebar');
                const view = await canvas(page);
                await shot(page, out('vscode-shops'), {
                    x: side.x,
                    y: side.y,
                    width: view.x + view.width - side.x,
                    height: side.height,
                });
            },
            env,
        );
    },

    // The quotes a shop keeps, one of them open: docs/source/tools_vscode.rst, "Quotes".
    async 'vscode-quotes'() {
        const folder = path.join(EXAMPLES, 'feature_tools');
        const env = scratchShops(folder);
        scratchQuotes(env);
        await inVSCode(
            folder,
            async (page) => {
                await partcadView(page, ['Explorer', 'My Shops']);
                await layout(page, { sidebar: 420 });
                await command(page, 'View: Close Panel').catch(() => {});
                await paneHeight(page, 'My Shops', 260);
                await page.locator('.pane-body .monaco-list-row', { hasText: 'Quotes' }).first().click();
                await sleep(4000);
                const quotes = await webviewFrame(page, '#quotes');
                await quotes.locator('[data-key^="open 5f0c1d9ab27e4438"]').click();
                await page.mouse.move(5, 5);
                await tidy(page);
                const side = await part(page, 'sidebar');
                await shot(page, out('vscode-quotes'), { x: side.x, y: side.y, width: WIDTH - side.x, height: side.height });
            },
            env,
        );
    },

    // A port, and the sketch that is its boundary, as the Digital Thread draws
    // them: docs/source/config_interfaces.rst, "Port boundary".
    async 'interface-m3'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, FEATURE_INTERFACE);
            await openViewer(page);
            await layout(page, { editor: 300 });
            await showStill(page, 'm3', 2);
            await hideSave(page);
            await tidy(page);
            await shot(page, out('interface-m3'), await trimmed(page, await canvas(page)));
        });
    },

    // The four mounting ports of a NEMA-17 motor, seen from above, each one's
    // X axis pointing at the next one round: "Matching multiple ports". The
    // second picture is the same view with the motor itself made invisible
    // (the opacity slider), which leaves the ports.
    async 'interface-orientation'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, FEATURE_INTERFACE);
            await openViewer(page);
            await layout(page, { editor: 300 });
            await showStill(page, 'example-motor', 2);
            await orbit(page, { left: 36.87, up: 70 });
            // Seen end on, the motor is a small square in a view framed for
            // all 60 mm of its length.
            await zoom(page, 1.9);
            await hideSave(page);
            await tidy(page);
            // Both pictures cut to the motor, so that the second one is the
            // first one without it.
            const clip = await trimmed(page, await canvas(page));
            await shot(page, out('interface-orientation'), clip);
            await slide(await viewer(page), '#opacity-slider', 0);
            await tidy(page);
            await shot(page, out('interface-orientation-2'), clip);
        });
    },

    // Adding the part selected in the Explorer to an ASSY file by completion:
    // docs/source/howto/design.rst, "Put parts together in an assembly".
    async 'assy-autocompletion'() {
        const assy = path.join(WORK, 'tutorial.assy');
        fs.writeFileSync(assy, 'links:\n');
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, FEATURE_INTERFACE);
            await select(page, 'example-bracket', 2);
            // Selecting it shows it, too; the completion only needs it selected.
            await command(page, 'View: Close All Editors');
            await openFile(page, assy);
            await page.keyboard.press('Control+End');
            await page.keyboard.type('- pa', { delay: 80 });
            await page.keyboard.press('Control+Space');
            await page.waitForSelector('.suggest-widget.visible', { timeout: 20000 });
            await sleep(1500);
            const editor = await page.locator('.editor-group-container .monaco-editor').first().boundingBox();
            const widget = await page.locator('.suggest-widget.visible').boundingBox();
            await shot(page, out('assy-autocompletion'), {
                x: editor.x,
                y: editor.y,
                width: Math.min(editor.width, widget.x + widget.width + 40 - editor.x),
                height: widget.y + widget.height + 12 - editor.y,
            });
            await page.keyboard.press('Enter');
            await sleep(1500);
            await page.mouse.move(editor.x + editor.width - 20, editor.y + editor.height - 20);
            await sleep(500);
            await shot(page, out('assy-autocompletion-done'), {
                x: editor.x,
                y: editor.y,
                width: Math.min(editor.width, 620),
                height: 19 * 7 + 8,
            });
        });
    },

    // --- The Digital Thread, one picture per tab ----------------------------
    //
    // docs/source/digital_thread/lifecycle/*.rst, each in its "In the UI"
    // section: one picture per phase ('dt-<phase>') and one per sub-tab of it
    // ('dt-<phase>-<tab>'). All of them are the panel alone rather than the
    // whole window: what is being shown is the tab, and the editor beside it
    // would be the same picture twenty times over.
    //
    // The first sub-tab of a group has no picture of its own, because the
    // group's own picture is taken on it: 'dt-analysis' *is* the FEA tab,
    // 'dt-manufacturing' is Build vs Buy, 'dt-validation' is Qualification -> Basic. Those pages
    // use that file, and nothing here takes the same picture twice.
    //
    // The view panel stays folded in every picture but 'dt-design-3d', whose
    // page is about it.

    // Design: the object itself, and the tree of what it is made of.
    async 'dt-design'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, FEATURE_INTERFACE);
            await openViewer(page);
            await layout(page, { sidebar: 300, editor: 820 });
            await showStill(page, 'connect-mates', 2);
            await zoom(page, 1.5);
            await tidy(page);
            await shot(page, out('dt-design'), await panel(page));
        });
    },

    // The 3D tab with the view panel out: the gizmo, the axis views, the
    // viewpoint with its projection and the section sliders, which is what
    // that page is about.
    async 'dt-design-3d'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, FEATURE_INTERFACE);
            await openViewer(page);
            await layout(page, { sidebar: 300, editor: 700 });
            await showStill(page, 'connect-mates', 2);
            await viewPanel(page, true);
            await tidy(page);
            await shot(page, out('dt-design-3d'), await panel(page));
        });
    },

    // The 2D tab: the object rendered to a picture, as 'pc render' renders it.
    async 'dt-design-2d'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, FEATURE_INTERFACE);
            await openViewer(page);
            await layout(page, { sidebar: 300, editor: 820 });
            await showStill(page, 'connect-mates', 2);
            await tab(page, 'design', '2d');
            await filled(page, '.render-body img, .render-body canvas, .image-view');
            await tidy(page);
            await shot(page, out('dt-design-2d'), await panel(page));
        });
    },

    // The Draft tab: a dimensioned drawing. The first one is slow - PartCAD
    // installs the drawing package into a sandbox before it can draw anything -
    // so this waits as long as 'filled' allows.
    async 'dt-design-draft'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, FEATURE_INTERFACE);
            await openViewer(page);
            await layout(page, { sidebar: 300, editor: 820 });
            await showStill(page, 'example-bracket', 2);
            await tab(page, 'design', 'draft');
            await filled(page, '.render-body img, .render-body canvas, .image-view');
            await tidy(page);
            await shot(page, out('dt-design-draft'), await panel(page));
        });
    },

    // Analysis: the FEA tab of a part that declares scenarios of it, which is
    // the scenario list and what was found, not a run started by the shutter.
    async 'dt-analysis'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, ['feature_cae']);
            await openViewer(page);
            await layout(page, { sidebar: 300, editor: 820 });
            await showStill(page, 'cantilever', 2);
            await tab(page, 'analysis', ...way('analysis-fea-static'));
            await tidy(page);
            await shot(page, out('dt-analysis'), await panel(page));
        });
    },

    // Analysis, as a result handed over as values is drawn: the FEA tab of the
    // same part with the view panel out, and beside the model what it can be
    // drawn as - Field, Range, Deformation, Play (10.2) - which a solver that
    // colours its own model offers none of. Taken from a copy of the examples
    // whose CalculiX is a release that hands its result over as values
    // ('PC_SCREENSHOT_EXAMPLES'), until the index pins one.
    async 'dt-analysis-controls'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, ['feature_cae']);
            await openViewer(page);
            await layout(page, { sidebar: 300, editor: 820 });
            await showStill(page, 'cantilever', 2);
            await tab(page, 'analysis', ...way('analysis-fea-static'));
            await filled(page, '.cae-control-field');
            await viewPanel(page, true);
            // The terminal the extension opens takes the bottom of the window,
            // and the controls under the legend with it: Play was cut in half.
            await command(page, 'View: Hide Panel');
            await sleep(1000);
            await tidy(page);
            await shot(page, out('dt-analysis-controls'), await panel(page));
        });
    },

    // The other analyses, each its own question. One function, three names: what
    // differs is the study, the part and the output file.
    ...Object.fromEntries(
        [
            ['dt-analysis-dynamic', 'analysis-fea-dynamic', 'cantilever'],
            ['dt-analysis-thermal', 'analysis-fea-thermal', 'cantilever'],
            ['dt-analysis-cfd', 'analysis-cfd-internal', 'pipe'],
        ].map(([name, study, object]) => [
            name,
            async () => {
                await inVSCode(EXAMPLES, async (page) => {
                    await partcadView(page, ['Explorer']);
                    await expand(page, ['feature_cae']);
                    await openViewer(page);
                    await layout(page, { sidebar: 300, editor: 820 });
                    await showStill(page, object, 2);
                    await tab(page, 'analysis', ...way(study));
                    await filled(page, '.cae-model canvas, .cae-model img, .cae-findings-heading');
                    await tidy(page);
                    await shot(page, out(name), await panel(page));
                });
            },
        ]),
    ),

    // Manufacturing: Build vs Buy, the choice that decides the other four tabs.
    async 'dt-manufacturing'() {
        await withoutChoices(['provider_manufacturer:assembly'], () =>
            inVSCode(EXAMPLES, async (page) => {
                await partcadView(page, ['Explorer']);
                await expand(page, ['provider_manufacturer']);
                await openViewer(page);
                await layout(page, { sidebar: 300, editor: 820 });
                await showStill(page, 'assembly', 2);
                await tab(page, 'manufacturing', 'bvb');
                await filled(page, '.bvb .thumbnail');
                await tidy(page);
                await shot(page, out('dt-manufacturing'), await panel(page));
            }),
        );
    },

    // Qualification -> Basic: every basic test 'pc qual test' runs, with its verdict. The tests are
    // run by opening the tab, so this one waits for a verdict to appear.
    async 'dt-validation'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, FEATURE_INTERFACE);
            await openViewer(page);
            await layout(page, { sidebar: 300, editor: 820 });
            await showStill(page, 'example-bracket', 2);
            await tab(page, 'qualification', 'basic', 8000);
            await filled(page, '.test-verdict');
            await tidy(page);
            await shot(page, out('dt-validation'), await panel(page));
        });
    },

    // Build: the order to make something in, each built part after the step
    // that makes it. 'provider_manufacturer's cylinder is printed by the
    // package's own supplier, a manufacturer, so it is bought made to order
    // unless somebody chooses to build it - which is what 'dt-manufacturing'
    // shows. So this one chooses to, by its switch in Build vs Buy, as a person
    // would, and the Build tab then has the step that makes it. The choice is
    // saved in the shop of whoever takes the picture, so the shop is put
    // back as it was afterwards (see 'withoutChoices').
    async 'dt-manufacturing-build'() {
        await withoutChoices(['provider_manufacturer:assembly'], () =>
            inVSCode(EXAMPLES, async (page) => {
                await partcadView(page, ['Explorer']);
                await expand(page, ['provider_manufacturer']);
                await openViewer(page);
                await layout(page, { sidebar: 300, editor: 820 });
                await showStill(page, 'assembly', 2);
                await tab(page, 'manufacturing', 'bvb');
                await filled(page, '.bvb .thumbnail');
                await bvbChoose(page, '//pub/examples/partcad/provider_manufacturer:cylinder', true);
                await tab(page, 'manufacturing', 'build');
                await filled(page, '.build-tree .build-node');
                await tidy(page);
                await shot(page, out('dt-manufacturing-build'), await panel(page));
            }),
        );
    },

    // Buy: what is bought, from whom, and for how much. It has to be an object
    // that is bought by its SKU, so that the quote is a store's:
    // 'provider_manufacturer's cylinder is bought too, but made to order, by
    // the example's own G-code writer.
    // 'provider_store:nut' is a gobilda part with a vendor and an SKU, in a
    // package that lists a supplier carrying it, so there is a quote to show.
    async 'dt-manufacturing-buy'() {
        await withoutChoices(['provider_store:nut'], () =>
            inVSCode(EXAMPLES, async (page) => {
                await partcadView(page, ['Explorer']);
                await expand(page, ['provider_store']);
                // Loading what the alias points at goes on for a moment after the
                // row is there, and a request that arrives while it does can fail.
                await sleep(10000);
                await openViewer(page);
                await layout(page, { sidebar: 330, editor: 820 });
                await showStill(page, 'nut', 2);
                await tab(page, 'manufacturing', 'supply');
                await filled(page, 'table.grid, .option, .placeholder');
                await tidy(page);
                await shot(page, out('dt-manufacturing-buy'), await panel(page));
            }),
        );
    },

    // Bill of Materials: what has to be procured to have the assembly. An
    // assembly of several *different* things, so that the list is a list:
    // 'connect-mates' is a bracket, a motor and six screws of two sizes.
    async 'dt-manufacturing-bom'() {
        await withoutChoices(['feature_interface:connect-mates'], () =>
            inVSCode(EXAMPLES, async (page) => {
                await partcadView(page, ['Explorer']);
                await expand(page, FEATURE_INTERFACE);
                await openViewer(page);
                await layout(page, { sidebar: 300, editor: 820 });
                await showStill(page, 'connect-mates', 2);
                await tab(page, 'manufacturing', 'bom');
                await filled(page, 'table.grid');
                await tidy(page);
                await shot(page, out('dt-manufacturing-bom'), await panel(page));
            }),
        );
    },

    // Assembly: the instruction book. 'connect-mates' is put together by
    // connections rather than by coordinates, so it has steps to write.
    async 'dt-manufacturing-assembly'() {
        await withoutChoices(['feature_interface:connect-mates'], () =>
            inVSCode(EXAMPLES, async (page) => {
                await partcadView(page, ['Explorer']);
                await expand(page, FEATURE_INTERFACE);
                await openViewer(page);
                await layout(page, { sidebar: 300, editor: 820 });
                await showStill(page, 'connect-mates', 2);
                await tab(page, 'manufacturing', 'assembly');
                await filled(page, '.document-pages canvas, .document-pages img');
                await tidy(page);
                await shot(page, out('dt-manufacturing-assembly'), await panel(page));
            }),
        );
    },

    // Analysis -> Multibody: a run, played. The top block of 'unstable' on its way
    // off, held there. Played in 3D, so of a copy of the examples whose engine
    // hands over its poses ('PC_SCREENSHOT_EXAMPLES'), until the index pins one.
    async 'dt-analysis-multibody'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, ['feature_simulate']);
            await openViewer(page);
            await layout(page, { sidebar: 300, editor: 820 });
            await showStill(page, 'unstable', 2);
            await tab(page, 'analysis', 'analysis-multibody', 8000);
            await playedAt(page, 0.25, true);
            await tidy(page);
            await shot(page, out('dt-analysis-multibody'), await panel(page));
        });
    },

    // The same tab as the engine the index pins has it: a recording and two
    // pictures, and no poses - so the run is its video, on its title screen.
    async 'dt-analysis-multibody-video'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, ['feature_simulate']);
            await openViewer(page);
            await layout(page, { sidebar: 300, editor: 820 });
            await showStill(page, 'unstable', 2);
            await tab(page, 'analysis', 'analysis-multibody', 8000);
            await filled(page, '.simulation-video-media');
            await videoMetadata(page);
            await tidy(page);
            await shot(page, out('dt-analysis-multibody-video'), await panel(page));
        });
    },

    // Qualification -> Multibody, its two sub-tabs: a run judged, with a criterion
    // that holds and one that does not, so that both colours are in the picture.
    // No example fails, so this is of a package of its own.
    async 'dt-qualification-multibody-2d'() {
        await judgedStack(async (page, frame) => {
            await frame.locator('.state-rows:visible').first().waitFor({ timeout: 60000 });
            await tidy(page);
            await shot(page, out('dt-qualification-multibody-2d'), await panel(page));
        });
    },
    async 'dt-qualification-multibody-3d'() {
        await judgedStack(async (page, frame) => {
            await frame.locator('.simulation-judged-tabs button[data-show="3d"]:visible').click();
            await filled(page, '.simulation-3d-stage canvas');
            await sleep(3000);
            await tidy(page);
            await shot(page, out('dt-qualification-multibody-3d'), await panel(page));
        });
    },

    // The Requirements tab, which is only there for an object that declares
    // 'requirements:'. Nothing under examples/ does - the tree is what PartCAD
    // renders and tests, and a requirement on an example would be one more
    // thing for its checks to be about - so this one writes a package of its
    // own, outside the repository, and opens VS Code on that.
    async 'dt-requirements'() {
        const folder = path.join(WORK, 'requirements');
        fs.mkdirSync(folder, { recursive: true });
        fs.writeFileSync(
            path.join(folder, 'partcad.yaml'),
            [
                'desc: A shelf bracket, with the requirements it was asked to meet',
                '',
                'dependencies:',
                '  pub:',
                '    type: git',
                '    url: https://github.com/partcad/partcad-index.git',
                '    revision: devel',
                '    onlyInRoot: true',
                '',
                'interfaces:',
                '  mount:',
                '    desc: Where the bracket bolts to the wall',
                '    ports:',
                '      hole: [[0, 0, 2.5], [0, 0, 1], 0]',
                '  shelf:',
                '    desc: Where the shelf rests',
                '    ports:',
                '      edge:',
                '',
                'parts:',
                '  bracket:',
                '    type: build123d',
                '    path: bracket.py',
                '    desc: An L bracket that carries a shelf',
                '    parameters:',
                '      thickness: {type: float, min: 3, max: 8, default: 5}',
                '    implements:',
                '      mount: [[-20, 0, 0], [0, 0, 1], 0]',
                '      shelf: [[25, 0, 0], [0, 0, 1], 0]',
                '    properties:',
                '      physics: {density: 1270}',
                '    requirements:',
                '      features:',
                '        mounting: Bolts to the wall through the holes of a 40 mm square, from the front',
                '        shelf-load:',
                '          desc: Holds a 2 kg shelf at its free end without visible bending',
                '          conditions: {kind: fea, fix: mount, load: {shelf: ">=20 N"}}',
                '          expect: peak_displacement <= 1',
                '      parameters:',
                '        thickness:',
                '          desc: Thick enough to carry the shelf, thin enough to print',
                '          min: "<=4"',
                '          max: ">=6"',
                '      interfaces:',
                '        mount: null',
                '      physics:',
                '        mass: "<0.05"',
                '    fea:',
                '      loaded:',
                '        desc: The shelf on it, and the bolts held',
                '        feature: shelf-load',
                '        fix: mount',
                '        load: {shelf: 25 N}',
                '',
            ].join('\n'),
        );
        fs.writeFileSync(
            path.join(folder, 'bracket.py'),
            [
                'from build123d import *',
                '',
                'thickness = 5',
                '',
                'with BuildPart() as bracket:',
                '    Box(50, 40, thickness)',
                '    with Locations(Plane.XY.offset(0)):',
                '        with GridLocations(40, 30, 2, 2):',
                '            Hole(1.6)',
                '',
                'show_object(bracket.part)',
                '',
            ].join('\n'),
        );
        await inVSCode(folder, async (page) => {
            await partcadView(page, ['Explorer']);
            await openViewer(page);
            await layout(page, { sidebar: 300, editor: 820 });
            await select(page, 'bracket');
            await shown(page, 'bracket');
            // Selecting a scripted part opens its script, and with no editor
            // open yet that lands on top of the Digital Thread - whose tabs are
            // then not on screen, and not clickable. Ask for it again.
            await openViewer(page);
            await tab(page, 'requirements', 8000);
            // The features are drawn before the scenario the second one is held to is run.
            await filled(page, '.banner.ensured');
            await tidy(page);
            await shot(page, out('dt-requirements'), await panel(page));
        });
    },

    // --- The simulation examples --------------------------------------------
    //
    // docs/source/digital_thread/lifecycle/simulation.rst, "Examples": one of
    // each package, each on another of the views a run has.

    // The stack that stands, played: the two tabs' plainest run.
    async 'sim-example-stable'() {
        await simulated('feature_simulate', 'stable', 'analysis', 'analysis-multibody', async (page) => {
            await playedAt(page, 5);
            await tidy(page);
            await shot(page, out('sim-example-stable'), await panel(page));
        });
    },

    // A mechanism: the pendulum, held to its closed form.
    async 'sim-example-pendulum'() {
        await simulated('feature_simulate_joints', 'pendulum', 'qualification', 'qualification-multibody', async (page) => {
            await filled(page, '.state-rows');
            await tidy(page);
            await shot(page, out('sim-example-pendulum'), await panel(page));
        });
    },

    // The arm whose simulation an FEA scenario is then written from: the bodies
    // its criteria are about, where the run left them.
    async 'sim-example-arm'() {
        await simulated('feature_simulate_fea', 'arm', 'qualification', 'qualification-multibody', async (page) => {
            const frame = await webviewFrame(page, '.simulation-judged-tabs');
            await frame.locator('.simulation-judged-tabs button[data-show="3d"]:visible').click();
            await filled(page, '.simulation-3d-stage canvas');
            await sleep(3000);
            await tidy(page);
            await shot(page, out('sim-example-arm'), await panel(page));
        });
    },

    // --- A result per plugin kind -------------------------------------------

    // A part built by a package-defined partType: docs/source/plugins/part_types.rst.
    async 'plugin-part-type'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, ['produce_part_wrapper']);
            await openViewer(page);
            await layout(page, { sidebar: 300, editor: 820 });
            // No zoom: a show already frames this one, and a box fills the frame.
            await showStill(page, 'demo', 2);
            await tidy(page);
            await shot(page, out('plugin-part-type'), await panel(page));
        });
    },

    // A part served by a repository plugin rather than by a file:
    // docs/source/plugins/repositories.rst. 'example' is a package with no
    // source tree at all - the CSV plugin beside it answers for it.
    async 'plugin-repository'() {
        await inVSCode(EXAMPLES, async (page) => {
            await partcadView(page, ['Explorer']);
            await expand(page, ['plugin_repository_basic', 'example']);
            await openViewer(page);
            await layout(page, { sidebar: 330, editor: 820 });
            await showStill(page, 'bolt', 3);
            await zoom(page, 1.5);
            await tidy(page);
            await shot(page, out('plugin-repository'), await panel(page));
        });
    },

    // Running the integration tests in the dev container, from VS Code's
    // terminal: docs/source/contributing.rst.
    // The tutorial "A printed stand under load", a picture per step: see
    // TUTORIAL_STAND below.
    ...tutorialStandShots(),

    // The tutorials about wind: docs/source/tutorials/garden_chair.rst and the two after it.
    ...windTutorialShots(),

    async 'vs-code-behave'() {
        await inVSCode(REPO, async (page) => {
            await command(page, 'View: Close Primary Side Bar');
            await command(page, 'Terminal: Create New Terminal');
            await sleep(2000);
            await command(page, 'View: Toggle Maximized Panel');
            await terminal(page, 'clear; npx --yes @devcontainers/cli exec --workspace-folder . poetry run behave features/config.feature');
            // behave's summary, at the end of the run.
            await terminalShows(page, /\d+ steps? passed/);
            await sleep(3000);
            await tidy(page);
            await shot(page, out('vs-code-behave'));
        });
    },
};

// 'builtin' for an application that carries the extension already -- the
// PartCAD IDE, which refuses to have a built-in extension replaced: swap the
// one under its 'resources/app/extensions' for the checkout's instead (see
// docs/notes/screenshots.md).
/**
 * Select the lines of the editor's file from the first that matches 'pattern' to the first after it that
 * matches 'until' (or that one line alone), so that the picture points at them.
 */
async function lineOf(page, file, pattern, until = null) {
    const lines = fs.readFileSync(file, 'utf8').split('\n');
    const index = lines.findIndex((line) => pattern.test(line));
    if (index < 0) {
        throw new Error(`no line of ${file} matches ${pattern}`);
    }
    const last = until ? lines.findIndex((line, at) => at > index && until.test(line)) : index;
    await command(page, 'Go to Line/Column...');
    await page.keyboard.type(String(index + 1), { delay: 10 });
    await page.keyboard.press('Enter');
    await sleep(500);
    await command(page, 'View: Scroll Line Up');
    for (let at = index; at <= Math.max(last, index); at++) {
        await page.keyboard.press('Control+L');
    }
    await sleep(800);
}

const vsix = process.env.PC_SCREENSHOT_VSIX ?? path.join(REPO, 'ide', 'vscode', 'partcad.vsix');
fs.mkdirSync(WORK, { recursive: true });
// The editor of the shot before this one may still be letting go of it.
fs.rmSync(EXTENSIONS, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 });
if (vsix !== 'builtin') {
    if (!fs.existsSync(vsix)) {
        throw new Error(`No ${vsix}: run 'npm run vsce-package' in ide/vscode first`);
    }
    installExtension(CODE, PROFILE, EXTENSIONS, vsix);
}

const wanted = process.argv.slice(2);
for (const name of wanted.length ? wanted : Object.keys(SHOTS)) {
    const take = SHOTS[name];
    if (!take) {
        throw new Error(`No screenshot '${name}'; known: ${Object.keys(SHOTS).join(', ')}`);
    }
    console.log(`taking ${name}`);
    await take();
}
