//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Drive a throwaway VS Code over the DevTools protocol, and take pictures of it.
//
// Everything a screenshot needs is done the way a person would do it - the
// command palette, a click on a row of the PartCAD Explorer, keys typed into the
// terminal - so that what is captured is what a user sees. See
// docs/notes/screenshots.md for why each choice below was made.

import { spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { chromium } from 'playwright-core';

export { sleep };

// The window, in CSS pixels, and how many device pixels each of them is. Twice
// the size of a 1792 x 1064 window is what the screenshots this replaced were
// (a Retina MacBook's), and what keeps text sharp when a page scales one down.
export const WIDTH = 1792;
export const HEIGHT = 1064;
export const SCALE = 2;

// The Digital Thread's port for this VS Code, so that what PartCAD shows reaches
// this window and not a VS Code of your own (see 'PARTCAD_IDE_PORT').
// Both ports can be moved, so that two runs on one machine -- a second display,
// a second checkout -- do not answer each other's windows.
export const IDE_PORT = process.env.PC_SCREENSHOT_IDE_PORT ?? '9238';

const DEVTOOLS_PORT = Number(process.env.PC_SCREENSHOT_DEVTOOLS_PORT ?? 9339);

/**
 * Start VS Code on 'folder' and connect to it.
 *
 * 'profile' is a directory of its own for this one run: VS Code's user data
 * there is created from 'settings' every time, so nothing a previous run left
 * open - an editor, a panel's size - leaks into this one.
 */
export async function launch({ code, profile, extensions, settings, folder, env = {} }) {
    fs.rmSync(profile, { recursive: true, force: true });
    fs.mkdirSync(path.join(profile, 'User'), { recursive: true });
    fs.writeFileSync(path.join(profile, 'User', 'settings.json'), JSON.stringify(settings, null, 2));
    const args = [
        `--user-data-dir=${profile}`,
        `--extensions-dir=${extensions}`,
        `--remote-debugging-port=${DEVTOOLS_PORT}`,
        `--force-device-scale-factor=${SCALE}`,
        // A VS Code downloaded for testing has no setuid sandbox helper; its own
        // test runner starts it this way too.
        '--no-sandbox',
        // Keep drawing while another window covers this one, as it will
        // while a run goes on on somebody's desktop: a window Chromium thinks
        // nobody can see produces no frames, and a screenshot waits for one.
        '--disable-backgrounding-occluded-windows',
        '--disable-renderer-backgrounding',
        '--disable-background-timer-throttling',
        '--disable-workspace-trust',
        '--skip-release-notes',
        '--skip-welcome',
        '--disable-telemetry',
        '--new-window',
        folder,
        ...(process.env.PC_SCREENSHOT_CODE_ARGS ?? '').split(/\s+/).filter(Boolean),
    ];
    const child = spawn(code, args, {
        env: { ...process.env, PARTCAD_IDE_PORT: IDE_PORT, ...env },
        stdio: 'ignore',
        detached: true,
    });
    child.unref();

    let browser;
    for (let i = 0; i < 120 && !browser; i++) {
        try {
            browser = await chromium.connectOverCDP(`http://127.0.0.1:${DEVTOOLS_PORT}`);
        } catch {
            await sleep(500);
        }
    }
    if (!browser) {
        throw new Error('VS Code did not open its DevTools port');
    }
    let page;
    for (let i = 0; i < 120 && !page; i++) {
        for (const context of browser.contexts()) {
            for (const candidate of context.pages()) {
                if (candidate.url().includes('workbench')) {
                    page = candidate;
                }
            }
        }
        if (!page) {
            await sleep(500);
        }
    }
    if (!page) {
        throw new Error('VS Code opened no window');
    }
    await page.waitForSelector('.monaco-workbench', { timeout: 60000 });
    // The window's real size is whatever the desktop gave it; the picture is
    // drawn at this one instead, whatever the screen.
    const cdp = await page.context().newCDPSession(page);
    await cdp.send('Emulation.setDeviceMetricsOverride', {
        width: WIDTH,
        height: HEIGHT,
        deviceScaleFactor: SCALE,
        mobile: false,
    });
    // A window where nothing moves stops producing frames, and a screenshot is
    // a wait for the next one: every capture after the first then times out.
    // The Digital Thread redraws all the time and hides this; a window without
    // it does not. So one pixel in the corner is redrawn on every frame, at an
    // opacity no picture can show.
    await page.evaluate(() => {
        const dot = document.createElement('div');
        dot.style.cssText =
            'position:fixed;right:0;bottom:0;width:1px;height:1px;pointer-events:none;z-index:100000;background:#000';
        document.body.appendChild(dot);
        let odd = false;
        const tick = () => {
            odd = !odd;
            dot.style.opacity = odd ? '0.01' : '0.02';
            requestAnimationFrame(tick);
        };
        tick();
    });
    return {
        page,
        async close() {
            await browser.close().catch(() => {});
            // Not asked to quit: a window with a terminal running in it asks
            // whether to end that first, and nobody is there to answer.
            try {
                process.kill(-child.pid, 'SIGKILL');
            } catch {
                // already gone
            }
            await sleep(2000);
        },
    };
}

/**
 * The command line half of a VS Code: 'bin/code' beside the binary, which runs
 * the same program as a CLI rather than opening a window.
 */
export function cli(code) {
    return path.join(path.dirname(code), 'bin', 'code');
}

/** Install a '.vsix' into an extensions directory, with the VS Code that will load it. */
export function installExtension(code, profile, extensions, vsix) {
    const result = spawnSync(
        cli(code),
        [`--user-data-dir=${profile}`, `--extensions-dir=${extensions}`, '--install-extension', vsix, '--force'],
        { encoding: 'utf8', timeout: 300000 },
    );
    if (result.status !== 0) {
        throw new Error(`could not install ${vsix}: ${result.stderr}`);
    }
}

/** Run a command by the title the command palette shows for it. */
export async function command(page, title) {
    await page.keyboard.press('Control+Shift+P');
    await page.waitForSelector('.quick-input-widget input', { state: 'visible', timeout: 10000 });
    await page.keyboard.type(title, { delay: 10 });
    await sleep(500);
    await page.keyboard.press('Enter');
    await sleep(800);
}

/** Type a line into the terminal and run it. */
export async function terminal(page, line) {
    await command(page, 'Terminal: Focus Terminal');
    await sleep(500);
    await page.keyboard.type(line, { delay: 5 });
    await page.keyboard.press('Enter');
}

/** The bounding box of a part of the workbench: 'sidebar', 'editor', 'panel', ... */
export async function part(page, name) {
    return await page.locator(`[id="workbench.parts.${name}"]`).boundingBox();
}

/** Drag the vertical sash nearest to 'x' over to 'toX'. */
async function dragVerticalSash(page, x, toX, minY = 0) {
    const sashes = await page.$$eval('.monaco-sash.vertical', (els) =>
        els.map((e) => {
            const r = e.getBoundingClientRect();
            return { x: r.left + r.width / 2, y: r.top + r.height / 2, ok: r.width > 0 && r.height > 50 };
        }),
    );
    const sash = sashes
        .filter((s) => s.ok && s.y >= minY)
        .sort((a, b) => Math.abs(a.x - x) - Math.abs(b.x - x))[0];
    await page.mouse.move(sash.x, sash.y);
    await page.mouse.down();
    await page.mouse.move(toX, sash.y, { steps: 10 });
    await page.mouse.up();
    await sleep(500);
}

/**
 * Lay the window out: the side bar 'sidebar' wide, the first editor group
 * 'editor' wide (the Digital Thread beside it takes the rest), and the panel
 * 'panel' high - all in CSS pixels.
 */
export async function layout(page, { sidebar, editor, panel } = {}) {
    if (sidebar !== undefined) {
        const box = await part(page, 'sidebar');
        await dragVerticalSash(page, box.x + box.width, box.x + sidebar);
    }
    if (editor !== undefined) {
        const groups = await page.$$eval('.editor-group-container', (els) =>
            els.map((e) => e.getBoundingClientRect().toJSON()).sort((a, b) => a.x - b.x),
        );
        if (groups.length > 1) {
            await dragVerticalSash(page, groups[0].x + groups[0].width, groups[0].x + editor, groups[0].y);
        }
    }
    if (panel !== undefined) {
        const box = await part(page, 'panel');
        const sashes = await page.$$eval('.monaco-sash.horizontal', (els) =>
            els.map((e) => e.getBoundingClientRect().toJSON()),
        );
        const sash = sashes
            .filter((s) => s.width > 200)
            .sort((a, b) => Math.abs(a.y - box.y) - Math.abs(b.y - box.y))[0];
        const x = sash.x + sash.width / 2;
        await page.mouse.move(x, sash.y + sash.height / 2);
        await page.mouse.down();
        await page.mouse.move(x, box.y + box.height - panel, { steps: 10 });
        await page.mouse.up();
        await sleep(500);
    }
}

/** Show the PartCAD side bar, with these of its panes expanded. */
export async function partcadView(page, expand = []) {
    // The command rather than a click on the activity bar: a click on the view
    // that is already showing hides the side bar instead.
    await command(page, 'View: Show PartCAD');
    await sleep(1500);
    for (const name of expand) {
        const header = page.locator(`.pane-header[aria-label^="${name}"]`).first();
        if ((await header.getAttribute('aria-expanded')) !== 'true') {
            await header.click();
            await sleep(1000);
        }
    }
}

/** Give the side bar's pane 'name' 'height' CSS pixels, by dragging the sash above it. */
export async function paneHeight(page, name, height) {
    const header = await page.locator(`.pane-header[aria-label^="${name}"]`).first().boundingBox();
    const sidebar = await part(page, 'sidebar');
    const sashes = await page.$$eval('.monaco-sash.horizontal', (els) => els.map((e) => e.getBoundingClientRect().toJSON()));
    const sash = sashes
        .filter((s) => s.x >= sidebar.x - 2 && s.x + s.width <= sidebar.x + sidebar.width + 2 && s.width > 50)
        .sort((a, b) => Math.abs(a.y - header.y) - Math.abs(b.y - header.y))[0];
    const x = sash.x + sash.width / 2;
    await page.mouse.move(x, sash.y + sash.height / 2);
    await page.mouse.down();
    await page.mouse.move(x, sidebar.y + sidebar.height - height - header.height, { steps: 10 });
    await page.mouse.up();
    await sleep(500);
}

const ROWS = '.pane-body .monaco-list-row';

/**
 * The PartCAD Explorer row that reads 'text' at depth 'level' (1 is the top).
 *
 * Matched on what the row shows, not on its accessible name: an object's
 * accessible name is its description, which is long and changes.
 */
async function findRow(page, text, level) {
    for (const row of await page.$$(ROWS)) {
        if (level !== undefined && (await row.getAttribute('aria-level')) !== String(level)) {
            continue;
        }
        const label = await row.$('.label-name, .monaco-highlighted-label');
        if (label && (await label.textContent()).trim() === text) {
            return row;
        }
    }
    return undefined;
}

/**
 * Wait for an Explorer row to appear, and return it.
 *
 * The Explorer only puts the rows on screen in the page, so a row further down
 * is looked for by scrolling down to it - and a row that is not there yet, by
 * scrolling back up and waiting for the package to finish loading.
 */
export async function row(page, text, level, timeout = 240000) {
    const deadline = Date.now() + timeout;
    const explorer = page.locator('.pane-header[aria-label^="Explorer"] + .pane-body').first();
    for (;;) {
        for (let scrolls = 0; scrolls < 40; scrolls++) {
            const found = await findRow(page, text, level);
            if (found) {
                await found.scrollIntoViewIfNeeded();
                return found;
            }
            const box = await explorer.boundingBox();
            await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
            await page.mouse.wheel(0, box.height / 2);
            await sleep(200);
        }
        const box = await explorer.boundingBox();
        await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
        await page.mouse.wheel(0, -100000);
        if (Date.now() > deadline) {
            throw new Error(`no Explorer row '${text}' at level ${level}`);
        }
        await sleep(1000);
    }
}

/** Expand Explorer rows, one per level, each waiting for the one before it to load. */
export async function expand(page, texts) {
    for (let i = 0; i < texts.length; i++) {
        const found = await row(page, texts[i], i + 1);
        if ((await found.getAttribute('aria-expanded')) !== 'true') {
            await (await found.$('.monaco-tl-twistie')).click();
            await sleep(1500);
        }
    }
}

/** Select an Explorer row: PartCAD shows what it is in the Digital Thread. */
export async function select(page, text, level) {
    await (await row(page, text, level)).click();
    await sleep(1500);
}

/** Click one of the actions a row offers on hover ('Edit', ...). */
export async function rowAction(page, text, level, action) {
    const found = await row(page, text, level);
    await found.hover();
    await sleep(300);
    await (await found.$(`.action-label[aria-label="${action}"]`)).click();
    await sleep(1500);
}

/** The webview frame with an element matching 'selector' in it. */
export async function webviewFrame(page, selector, timeout = 60000) {
    const deadline = Date.now() + timeout;
    while (Date.now() < deadline) {
        for (const frame of page.frames()) {
            try {
                if (await frame.$(selector)) {
                    return frame;
                }
            } catch {
                // a frame that went away while it was being asked
            }
        }
        await sleep(500);
    }
    throw new Error(`no webview has ${selector}`);
}

/** The Digital Thread. */
export async function viewer(page) {
    return await webviewFrame(page, '#viewer');
}

/**
 * Stop the 3D view turning on its own, so that every show is framed the same way.
 *
 * Set rather than clicked: the box is in the view panel, which starts folded
 * away - as a reader first sees it, and as the pictures show it - and a box
 * that is not on screen is not one Playwright will click.
 */
export async function stopTurning(page) {
    await (await viewer(page)).locator('#animate-checkbox').evaluate((box) => {
        if (box.checked) {
            box.checked = false;
            box.dispatchEvent(new Event('change', { bubbles: true }));
        }
    });
}

/**
 * Wait until the 3D view has drawn 'name' - what its object tree calls the
 * object at its root, the same text the Explorer shows.
 *
 * The name and not only the line that says the geometry is loading (a '.working'
 * line in the stage, which a banner says: 'banners.ts' in the extension), nor
 * only the overlay: both are already out of the way from the show before, for
 * the moment it takes the next one to arrive.
 */
export async function shown(page, name, timeout = 600000) {
    const frame = await viewer(page);
    const deadline = Date.now() + timeout;
    // Polled from here rather than with 'waitForFunction', which evaluates a
    // string in the page - and the webview's content security policy forbids
    // that.
    for (;;) {
        const done = await frame.evaluate((expected) => {
            const overlay = document.getElementById('overlay');
            const root = document.querySelector('#tree .tree-name');
            return (
                overlay !== null &&
                getComputedStyle(overlay).display === 'none' &&
                document.querySelector('#viewer .working') === null &&
                root !== null &&
                root.textContent.trim() === expected
            );
        }, name);
        if (done) {
            break;
        }
        if (Date.now() > deadline) {
            throw new Error(`the Digital Thread never showed '${name}'`);
        }
        await sleep(1000);
    }
    await sleep(3000);
}

/**
 * Show the Explorer row 'text' in the Digital Thread, from where the first show
 * puts the camera, and still.
 *
 * The 3D view turns on its own until its "Animate" box is cleared, and that box
 * is not there until something has been shown. And a show after the first keeps
 * whatever angle the turn had reached and fits the camera to the object over a
 * second. So: show it, clear the box, and press the view panel's Reset, which
 * puts the camera at the opening view, fitted, at once - the same framing on
 * every run, whatever was shown before.
 */
export async function showStill(page, text, level) {
    await select(page, text, level);
    await shown(page, text);
    await stopTurning(page);
    await resetView(page);
}

/**
 * Put the 3D view's camera at the opening view, as its view panel's Reset does.
 *
 * Clicked from inside the page rather than by Playwright, for the reason the
 * Animate box is set ('stopTurning'): the panel starts folded away.
 */
export async function resetView(page) {
    await (await viewer(page)).locator('#view-reset-button').evaluate((button) => button.click());
    await sleep(500);
}

/**
 * Open tabs of the Digital Thread, by the ids their buttons carry.
 *
 * The strip is `button.tab[data-tab=<id>]` (`Tabs.setTabs` in
 * `ide/vscode/src/webview/tabs.ts`), and there are two levels of it: the panel's
 * own strip of five groups, and the strip a group opens underneath itself - and a
 * third inside FEA and CFD, whose strip is of studies. So a group, a tab of that
 * group and a study are an argument each -- `tab(page, 'analysis',
 * 'analysis-fea', 'analysis-fea-static')`.
 *
 * A strip holding one tab is hidden, since one tab is not a choice, so a group
 * with a single applicable tab is opened by naming the group alone. A disabled
 * tab -- `Operations`, `Process Emulation` -- refuses the click rather than
 * taking it, so asking for one throws here instead of quietly photographing
 * whatever stayed open.
 *
 * `settle` is how long to wait after the last one: a tab that runs something
 * when it is opened (`Qualification`, which runs the tests) needs longer than one
 * that only draws.
 */
export async function tab(page, ...ids) {
    let settle = 4000;
    if (typeof ids[ids.length - 1] === 'number') {
        settle = ids.pop();
    }
    const frame = await viewer(page);
    for (const id of ids) {
        const button = frame.locator(`button.tab[data-tab="${id}"]`);
        await button.waitFor({ state: 'visible', timeout: 120000 });
        if ((await button.getAttribute('aria-disabled')) === 'true') {
            throw new Error(`the '${id}' tab is disabled, so there is nothing to show in it`);
        }
        await button.click();
        await sleep(2000);
    }
    await sleep(settle);
}

/**
 * Open one of the two drawers under the Digital Thread's object header -
 * 'parameters' or 'details' - by its toggle, as a person would, and leave it
 * open if it already is. The header has to be drawn, which it is once anything
 * is shown; a toggle that does not apply to the object is disabled, and that is
 * an error here, since there would be nothing to picture.
 */
export async function drawer(page, name) {
    const frame = await viewer(page);
    const toggle = frame.locator(`#object-toggle-${name}`);
    await toggle.waitFor({ state: 'visible', timeout: 120000 });
    // Disabled until the daemon has said what the object declares: wait for that.
    const deadline = Date.now() + 120000;
    while ((await toggle.isDisabled()) && Date.now() < deadline) {
        await sleep(500);
    }
    if (await toggle.isDisabled()) {
        throw new Error(`the '${name}' drawer does not apply: ${await toggle.getAttribute('title')}`);
    }
    if ((await toggle.getAttribute('aria-expanded')) !== 'true') {
        await toggle.click();
    }
    await sleep(1500);
}

/**
 * Switch one line of the Build vs Buy tab to Build (or back to Buy), as a person
 * would, by its switch. 'name' is the line's object, as the switch's label
 * gives it ('//pkg:part'). The tab has to be open.
 *
 * Says whether it moved the switch: one already where it was asked to be is
 * left alone. The choice is saved, as any choice made in the tab is, in the
 * shop of whoever takes the picture (see 'partcad_utils.shops').
 */
export async function bvbChoose(page, name, build = true) {
    const frame = await viewer(page);
    const input = frame.locator(`.bvb input.switch[aria-label^="${name}: "]`);
    await input.waitFor({ state: 'visible', timeout: 120000 });
    if ((await input.isChecked()) === build) {
        return false;
    }
    await input.setChecked(build);
    await sleep(2000);
    return true;
}

/**
 * Bring the view panel out, or fold it away.
 *
 * It is the panel down the right of every tab that shows the object - the
 * orientation gizmo, the axis views, the sections and the viewpoint - and it
 * starts folded, which is how a reader first meets it and how every other
 * picture shows it ('SidePanel' in 'ide/vscode/src/webview/sidePanel.ts').
 *
 * Every pane that can show the object has one of these, so the page holds eight
 * identical buttons and only the pane on screen has a visible one. Folded or
 * not is one answer for the whole side rather than one per tab ('setExpanded'),
 * so clicking the visible one answers for all of them.
 */
export async function viewPanel(page, out = true) {
    const frame = await viewer(page);
    const button = frame.locator('.side-panel-right > button.side-panel-toggle:visible').first();
    await button.waitFor({ state: 'visible', timeout: 120000 });
    if (((await button.getAttribute('aria-expanded')) === 'true') !== out) {
        await button.click();
        await sleep(2500);
    }
}

/**
 * Wait until something other than a spinner is in the tab that is open.
 *
 * A tab that asks the daemon for something -- the checks, an analysis -- draws a
 * placeholder first, and a picture taken then is a picture of the placeholder.
 *
 * Every pane of the panel is in the page at once and all but one is hidden, so
 * a class a pane shares with another ('table.grid' is the bill of materials and
 * also the Build vs Buy table) matches something that is never going to be
 * visible. Each alternative is therefore asked for visibly, and the first one
 * that is on screen is what this waits for.
 */
export async function filled(page, selector, timeout = 900000) {
    const frame = await viewer(page);
    const visible = selector
        .split(',')
        .map((one) => `${one.trim()}:visible`)
        .join(', ');
    await frame.locator(visible).first().waitFor({ state: 'visible', timeout });
    await sleep(2000);
}

/**
 * Wait until every video on screen in the Digital Thread knows how long it is.
 *
 * A video's controls read "0:00 / 0:00" until its metadata has loaded, and a
 * headless editor takes its time over that: the Simulation pictures were all
 * taken of that poster (review D12), of a file ten seconds long. So a picture
 * with a video in it waits for 'loadedmetadata' - a 'readyState' of at least
 * HAVE_METADATA and a finite 'duration' - and a video that never gets there in
 * 'timeout' is an error, not a picture of its poster.
 */
export async function videoMetadata(page, timeout = 120000) {
    const frame = await viewer(page);
    // Asked again and again rather than with 'waitForFunction', which the
    // webview's Content Security Policy refuses: it evaluates a string.
    const deadline = Date.now() + timeout;
    for (;;) {
        const ready = await frame.evaluate(() =>
            [...document.querySelectorAll('video')]
                .filter((video) => video.offsetParent !== null)
                .every((video) => video.readyState >= 1 && Number.isFinite(video.duration) && video.duration > 0),
        );
        if (ready) {
            break;
        }
        if (Date.now() > deadline) {
            const states = await frame.evaluate(() =>
                [...document.querySelectorAll('video')]
                    .filter((video) => video.offsetParent !== null)
                    .map((video) =>
                        JSON.stringify({
                            readyState: video.readyState,
                            networkState: video.networkState,
                            duration: String(video.duration),
                            error: video.error ? `${video.error.code} ${video.error.message}` : null,
                            src: video.currentSrc.slice(0, 12),
                            mse:
                                typeof MediaSource === 'undefined'
                                    ? 'none'
                                    : ['vp9', 'vp8', 'vp09.00.10.08', 'vp09.00.41.08', 'vp9.0', 'av01.0.08M.08'].map(
                                          (codec) =>
                                              `${codec}:${MediaSource.isTypeSupported(`video/webm; codecs="${codec}"`)}`,
                                      ),
                        }),
                    ),
            );
            throw new Error(`a video on screen did not load its metadata in ${timeout / 1000} s: ${states.join(', ')}`);
        }
        await sleep(250);
    }
    await sleep(500);
}

/** Where the 3D view is drawn, on the page. */
/**
 * Hide the 3D view's floating "Save to ..." button, for a picture cut to what is
 * drawn (see 'trimmed'): it is a picture of geometry, and the button is not
 * what it shows - every picture of the whole tab keeps it.
 */
export async function hideSave(page) {
    await (await viewer(page)).evaluate(() => {
        for (const button of document.querySelectorAll('.view-save')) {
            button.style.visibility = 'hidden';
        }
    });
}

export async function canvas(page) {
    return await (await viewer(page)).locator('#viewer').boundingBox();
}

/**
 * Turn the 3D view's camera by dragging across it.
 *
 * The 3D view's orbit control turns the camera by a full circle for a drag as
 * long as the view is high, sideways for 'left' and up or down for 'up' -
 * both in degrees here. The camera a show starts from looks from (0.6, 0.5,
 * 0.8) in the view's Y-up frame: 36.9 degrees round from +Z and 63.4 down from
 * +Y. So '{ left: 36.9, up: 63.4 }' is looking straight down PartCAD's -Z, with
 * +Y at the top of the picture - a plan view; turning further up than straight
 * down stops there.
 */
export async function orbit(page, { left = 0, up = 0 }) {
    const box = await canvas(page);
    const x = box.x + box.width / 2;
    const y = box.y + box.height / 2;
    await page.mouse.move(x, y);
    await page.mouse.down();
    const steps = 30;
    for (let i = 1; i <= steps; i++) {
        await page.mouse.move(x + ((left / 360) * box.height * i) / steps, y + ((up / 360) * box.height * i) / steps);
        await sleep(16);
    }
    await page.mouse.up();
    // The orbit control eases into where it was dragged to.
    await sleep(3000);
}

/** Set a range input of a webview to 'value', as dragging its thumb would. */
export async function slide(frame, selector, value) {
    await frame.locator(selector).evaluate((input, v) => {
        input.value = String(v);
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.dispatchEvent(new Event('change', { bubbles: true }));
    }, value);
    await sleep(1000);
}

/** Wait until the Digital Thread says of nothing that it is being worked on: its "Processing" is over the middle of it. */
async function idle(page, timeout = 180000) {
    const deadline = Date.now() + timeout;
    const working = () => document.querySelector('#activity-banners .activity-banner:is(.process, .action)') !== null;
    while (Date.now() < deadline) {
        const said = await Promise.all(page.frames().map((frame) => frame.evaluate(working).catch(() => false)));
        if (!said.includes(true)) {
            return;
        }
        await sleep(500);
    }
    throw new Error('the Digital Thread went on working');
}

/** Dismiss every notification and every banner of the Digital Thread's, and move the pointer where it hovers nothing. */
export async function tidy(page) {
    await idle(page);
    await command(page, 'Notifications: Clear All Notifications');
    for (const frame of page.frames()) {
        // What a warning or an error of PartCAD's is said as while the panel is on screen ('banners.ts').
        await frame
            .evaluate(() => document.querySelectorAll('#activity-banners button').forEach((button) => button.click()))
            .catch(() => undefined);
    }
    const panel = await part(page, 'panel');
    if (panel) {
        await page.mouse.move(panel.x + panel.width * 0.8, panel.y + panel.height * 0.6);
    } else {
        await page.mouse.move(WIDTH - 10, HEIGHT / 2);
    }
    await sleep(1500);
}

/** Take the picture: the whole window, or 'clip' of it (CSS pixels). */
export async function shot(page, file, clip) {
    await page.screenshot({ path: file, clip, animations: 'disabled', caret: 'initial', timeout: 120000 });
    console.log(`wrote ${file}`);
}

/**
 * 'clip' narrowed to what is drawn in it, with 'margin' CSS pixels round it.
 *
 * The 3D view frames the whole of what it shows with room to spare, and a
 * port's axes are much longer than its boundary is wide: a picture of the
 * view as it is is mostly background. So the region is captured once, the
 * picture is read back in the window itself - where an <img> can decode a PNG
 * without anything installed for it - and everything that is the background
 * colour of its corner is cut off.
 */
export async function trimmed(page, clip, margin = 24) {
    const png = await page.screenshot({ clip, animations: 'disabled' });
    const box = await page.evaluate(async (data) => {
        const image = new Image();
        image.src = `data:image/png;base64,${data}`;
        await image.decode();
        const surface = new OffscreenCanvas(image.width, image.height);
        const context = surface.getContext('2d');
        context.drawImage(image, 0, 0);
        const { data: pixels, width, height } = context.getImageData(0, 0, image.width, image.height);
        const at = (x, y) => (y * width + x) * 4;
        const background = [pixels[0], pixels[1], pixels[2]];
        let left = width, top = height, right = -1, bottom = -1;
        for (let y = 0; y < height; y++) {
            for (let x = 0; x < width; x++) {
                const i = at(x, y);
                const differs =
                    Math.abs(pixels[i] - background[0]) + Math.abs(pixels[i + 1] - background[1]) + Math.abs(pixels[i + 2] - background[2]) > 24;
                if (differs) {
                    left = Math.min(left, x);
                    right = Math.max(right, x);
                    top = Math.min(top, y);
                    bottom = Math.max(bottom, y);
                }
            }
        }
        return right < 0 ? null : { left, top, right, bottom, width, height };
    }, png.toString('base64'));
    if (box === null) {
        return clip;
    }
    // Device pixels back to CSS pixels.
    const scale = box.width / clip.width;
    const x = Math.max(clip.x, clip.x + box.left / scale - margin);
    const y = Math.max(clip.y, clip.y + box.top / scale - margin);
    const right = Math.min(clip.x + clip.width, clip.x + (box.right + 1) / scale + margin);
    const bottom = Math.min(clip.y + clip.height, clip.y + (box.bottom + 1) / scale + margin);
    return { x, y, width: right - x, height: bottom - y };
}

/**
 * Move the 3D view's camera 'factor' times closer to what it looks at, with the
 * mouse wheel. Each notch of the orbit control's wheel is 1/0.95 closer.
 */
export async function zoom(page, factor) {
    const box = await canvas(page);
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    const notches = Math.round(Math.log(factor) / Math.log(1 / 0.95));
    for (let i = 0; i < notches; i++) {
        await page.mouse.wheel(0, -100);
        await sleep(30);
    }
    await sleep(2000);
}

/**
 * Open a file anywhere on disk, by typing its path into VS Code's own open
 * dialog ('files.simpleDialog.enable', which the settings turn on - the
 * desktop's dialog is out of reach of the DevTools protocol).
 */
export async function openFile(page, file) {
    await command(page, 'File: Open File...');
    await page.waitForSelector('.quick-input-widget input', { state: 'visible', timeout: 10000 });
    await page.keyboard.press('Control+A');
    await page.keyboard.type(file, { delay: 5 });
    await sleep(500);
    await page.keyboard.press('Enter');
    await sleep(2000);
}

/**
 * Wait until the terminal on screen shows text matching 'pattern'.
 *
 * Read off the terminal's DOM, which is only there with its GPU renderer off
 * ('terminal.integrated.gpuAcceleration', which the settings turn off).
 */
export async function terminalShows(page, pattern, timeout = 600000) {
    const deadline = Date.now() + timeout;
    for (;;) {
        const text = await page.$$eval('.terminal-wrapper.active .xterm-rows, .xterm-rows', (els) =>
            els.map((e) => e.textContent).join('\n'),
        );
        if (pattern.test(text)) {
            return;
        }
        if (Date.now() > deadline) {
            throw new Error(`the terminal never showed ${pattern}`);
        }
        await sleep(2000);
    }
}
