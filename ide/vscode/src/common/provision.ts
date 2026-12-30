//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Locates, and if necessary downloads, the standalone `partcad-json-rpc`
// executable that the service backend runs. It reuses the same release-archive
// naming and layout as `install.sh`, so an existing standalone installation is
// picked up rather than downloaded again.
//

import * as cp from 'child_process';
import * as crypto from 'crypto';
import * as fs from 'fs';
import * as http from 'http';
import * as https from 'https';
import * as net from 'net';
import * as os from 'os';
import * as path from 'path';
import * as tls from 'tls';
import * as vscode from 'vscode';

import { activity } from './activity';

// HTTP header names are not camelCase; that is not a code-style choice.
/* eslint-disable @typescript-eslint/naming-convention */

import { traceError, traceInfo } from './log/logging';
import { getServiceDownloadRepositoryFromSetting, getServicePathFromSetting } from './settings';
import { utf8Env } from './utf8Env';

const EXE = process.platform === 'win32' ? 'partcad-json-rpc.exe' : 'partcad-json-rpc';

// What a release says it carries, published beside the archives by
// `dev-tools/release/platforms-manifest.sh`.
const MANIFEST_NAME = 'platforms.json';

/**
 * Set to "1" in a window that cannot answer a dialog -- the extension test run.
 *
 * There are two dialogs in this extension that open on their own: the one a
 * window with no PartCAD always gets, and the first-run question about where
 * the user is (`locale.ts`). A test run is always a window that would get both.
 */
export const NO_PROMPTS_ENV = 'PARTCAD_EXTENSION_NO_PROMPTS';

/**
 * The release manifest: `{version, bundle: {os: {arch: [platform, ...]}}, ide: ...}`,
 * each list ordered newest build first.
 */
interface ReleaseManifest {
    version?: string;
    [kind: string]: unknown;
}

interface HostPlatform {
    os: string;
    arch: string;
    /**
     * The extension `dev-tools/pyinstaller/build.sh` packs the bundle with: xz
     * everywhere but Windows, because the bundle is native code and an unpacked
     * OpenSCAD, on which xz is worth about a quarter of the download over gzip.
     * `extract()` reads the compression out of the archive, so this only names
     * the file.
     */
    ext: 'tar.xz' | 'zip';
}

/** This machine, in the names the manifest uses. */
function hostPlatform(): HostPlatform | undefined {
    let osName: string;
    switch (process.platform) {
        case 'linux':
            osName = 'linux';
            break;
        case 'darwin':
            osName = 'macos';
            break;
        case 'win32':
            osName = 'windows';
            break;
        default:
            return undefined;
    }
    let arch: string;
    switch (process.arch) {
        case 'x64':
            arch = 'x86_64';
            break;
        case 'arm64':
            arch = 'arm64';
            break;
        default:
            return undefined;
    }
    return { os: osName, arch, ext: osName === 'windows' ? 'zip' : 'tar.xz' };
}

/**
 * This machine's OS release as `<name>-<version>`, or undefined when it cannot
 * be established.
 *
 * The same two answers `install.sh` can give: an Ubuntu version out of
 * `/etc/os-release`, or a macOS major version. Everything else is deliberately
 * unknown -- a non-Ubuntu Linux cannot be lined up against a build named after
 * an Ubuntu release, and the Windows builds are named after the runner image,
 * which is not a version this machine has.
 */
function hostRelease(): string | undefined {
    if (process.platform === 'linux') {
        try {
            const text = fs.readFileSync('/etc/os-release', 'utf8');
            const fields = new Map<string, string>();
            for (const line of text.split('\n')) {
                const separator = line.indexOf('=');
                if (separator > 0) {
                    fields.set(
                        line.slice(0, separator).trim(),
                        line
                            .slice(separator + 1)
                            .trim()
                            .replace(/^["']|["']$/g, ''),
                    );
                }
            }
            const version = fields.get('VERSION_ID');
            return fields.get('ID') === 'ubuntu' && version ? `ubuntu-${version}` : undefined;
        } catch {
            return undefined;
        }
    }
    if (process.platform === 'darwin') {
        try {
            // The major version is the compatibility boundary; the point release
            // is not, which is why the builds are `macos-15` and not `macos-15.3`.
            const product = cp.execFileSync('sw_vers', ['-productVersion'], { encoding: 'utf8' }).trim();
            const major = product.split('.')[0];
            return major ? `macos-${major}` : undefined;
        } catch {
            return undefined;
        }
    }
    return undefined;
}

/** A comparable version. Non-digits are dropped, missing fields count as 0. */
function versionFields(value: string): number[] {
    return value.split('.').map((field) => {
        const digits = field.replace(/\D/g, '');
        return digits ? Number(digits) : 0;
    });
}

/** True when `left <= right`, padding the shorter one with zeroes. */
function versionLe(left: number[], right: number[]): boolean {
    for (let i = 0; i < Math.max(left.length, right.length); i++) {
        const difference = (left[i] ?? 0) - (right[i] ?? 0);
        if (difference !== 0) {
            return difference < 0;
        }
    }
    return true;
}

/** `["ubuntu", [24, 4]]` for `"ubuntu-24.04"`; undefined without a version. */
function splitRelease(value: string): [string, number[]] | undefined {
    const separator = value.indexOf('-');
    if (separator <= 0 || separator === value.length - 1) {
        return undefined;
    }
    return [value.slice(0, separator), versionFields(value.slice(separator + 1))];
}

/**
 * The OS release a build was frozen on, from its platform id.
 *
 * `ubuntu-24.04-x86_64` is `["ubuntu", [24, 4]]`; `linux-x86_64` -- an IDE
 * archive, built once per operating system rather than per OS version -- has no
 * release and is undefined.
 */
function platformRelease(platformId: string): [string, number[]] | undefined {
    const separator = platformId.lastIndexOf('-');
    return separator > 0 ? splitRelease(platformId.slice(0, separator)) : undefined;
}

/**
 * The builds in `manifest` worth trying on this machine, best first.
 *
 * `manifest[kind][os][arch]` is what the release actually published, newest
 * build first. This applies the policy `install.sh` applies to its own
 * hardcoded lists, and for the same reason: a frozen bundle needs the C library
 * of the machine that froze it or newer, so a build newer than this machine is
 * dropped rather than offered and left to fail at first start. A machine whose
 * release cannot be established -- Windows, a non-Ubuntu Linux -- gets the list
 * backwards instead, oldest and therefore most portable build first. An OS
 * older than every build is still offered the oldest one, as the only candidate
 * with a chance.
 */
export function selectPlatforms(
    manifest: ReleaseManifest,
    kind: string,
    osName: string,
    arch: string,
    release: string | undefined,
): string[] {
    const byOs = (manifest?.[kind] ?? {}) as Record<string, Record<string, unknown>>;
    const raw = byOs?.[osName]?.[arch];
    const published = (Array.isArray(raw) ? raw : []).filter(
        (entry): entry is string => typeof entry === 'string' && !!entry,
    );
    if (published.length === 0) {
        return [];
    }
    const host = release ? splitRelease(release) : undefined;
    const releases = published.map((entry) => platformRelease(entry));
    if (!host || !releases.some((found) => found && found[0] === host[0])) {
        return [...published].reverse();
    }
    const usable = published.filter((_entry, index) => {
        const found = releases[index];
        return !!found && found[0] === host[0] && versionLe(found[1], host[1]);
    });
    return usable.length > 0 ? usable : [published[published.length - 1]];
}

/**
 * Errors Windows raises while something else has a file open for a moment.
 *
 * Removing or renaming a directory fails there while any file in it is open,
 * and something has one open more often than the code that wrote it expects:
 * the virus scanner reading an executable that was just extracted, the search
 * indexer, a file browser with the folder selected. It clears in milliseconds.
 */
const BUSY_CODES = ['EPERM', 'EACCES', 'EBUSY', 'ENOTEMPTY'];

/** Retries: 100ms, 200ms, 400ms, 800ms -- about a second and a half in all. */
const BUSY_RETRIES = 4;

/**
 * Run a filesystem operation, retrying briefly while Windows says it is busy.
 *
 * A refusal that outlives the retries is a real one -- a service still running
 * out of the directory -- and is raised as it was: this turns a failed install
 * into a slightly slower one, and must not turn a broken one into a hang.
 */
async function whenNotBusy<T>(operation: () => Promise<T>): Promise<T> {
    for (let attempt = 0; ; attempt++) {
        try {
            return await operation();
        } catch (e: any) {
            if (attempt >= BUSY_RETRIES || !BUSY_CODES.includes(e?.code)) {
                throw e;
            }
            await new Promise((resolve) => setTimeout(resolve, 100 * 2 ** attempt));
        }
    }
}

function isFile(p: string): boolean {
    try {
        return !!p && fs.existsSync(p) && fs.statSync(p).isFile();
    } catch {
        return false;
    }
}

/**
 * The directories on PATH.
 *
 * Windows quotes an entry that contains a space -- `"C:\Program Files\..."` --
 * and the quotes are part of what the variable holds rather than of the
 * directory's name, so joining a filename onto one produces a path that cannot
 * exist. Nothing on POSIX puts them there, and no directory is really named
 * with a quote at each end, so stripping a matched pair is safe everywhere.
 *
 * Exported for the test suite.
 */
export function pathEntries(): string[] {
    return (process.env.PATH ?? '')
        .split(path.delimiter)
        .map((entry) => entry.trim().replace(/^"(.*)"$/, '$1'))
        .filter((entry) => entry.length > 0);
}

function whichOnPath(exe: string): string | undefined {
    for (const dir of pathEntries()) {
        const candidate = path.join(dir, exe);
        if (isFile(candidate)) {
            return candidate;
        }
    }
    return undefined;
}

/**
 * The `pc` executable beside a resolved `partcad-json-rpc`, if there is one.
 *
 * The extension defers to the CLI for everything about daemons -- where they
 * are, whether they are alive, stopping them, and updating the installation
 * under them -- so this is how it finds the CLI to defer to.
 */
export function cliBeside(execPath: string): string | undefined {
    const candidate = path.join(path.dirname(execPath), process.platform === 'win32' ? 'pc.exe' : 'pc');
    return isFile(candidate) ? candidate : undefined;
}

function cachedBundleRoot(context: vscode.ExtensionContext): string {
    return path.join(context.globalStorageUri.fsPath, 'partcad-bundle');
}

/**
 * Where this extension's downloads went under the identities it used to have.
 *
 * `globalStorageUri` is named after the extension's identity, so every change to
 * that identity renames the directory. There have been two: the publisher moved
 * from `OpenVMP` to `PartCAD`, and then the extension name moved from `partcad`
 * to `partcad-official` (the marketplace refuses a name another publisher
 * already has, and the transition shim on the old entry is what holds
 * `partcad`). The current root is `globalStorage/partcad.partcad-official/`, and
 * bundles downloaded before either move sit next door under
 * `globalStorage/partcad.partcad/` and `globalStorage/openvmp.partcad/`. Without
 * this an upgrade across a move tells a user whose PartCAD is sitting right
 * there that none was found, and downloads a second copy of it.
 *
 * Newest identity first, although only the first hit is used: they are searched
 * after the current root either way. Read-only, and deliberately not the
 * download target: `downloadLatest` and `pc upgrade` install into the current
 * root, so the old directories are superseded rather than kept in step. Same
 * reasoning as the flat layout `newestBundleIn` still accepts -- an installation
 * that predates a change keeps working, and loses nothing by not being the place
 * new ones go.
 */
function legacyBundleRoots(context: vscode.ExtensionContext): string[] {
    const storage = path.dirname(context.globalStorageUri.fsPath);
    return ['partcad.partcad', 'openvmp.partcad'].map((identity) => path.join(storage, identity, 'partcad-bundle'));
}

/**
 * Where a standalone installation may already be, this platform's answers first.
 *
 * On POSIX these are `install.sh`'s: `$XDG_DATA_HOME/partcad`, defaulting to
 * `~/.local/share/partcad`. `install.sh` does not run on Windows and nothing
 * else writes there, so naming those on Windows only told a user the extension
 * had searched somewhere nothing installs to -- `resolveServicePath` reports
 * every place it looked, and a list of POSIX paths on Windows reads as noise.
 * `%LOCALAPPDATA%\PartCAD` is where a per-user installation belongs there.
 *
 * The extension's own download directory comes after those either way: an
 * installation the user chose outranks one this downloaded for them. And
 * `legacyBundleRoots` comes last, for the same reason they are not the download
 * target -- what is there predates a change of identity, so anything in the
 * current root supersedes it.
 */
function installRoots(context: vscode.ExtensionContext): string[] {
    if (process.platform === 'win32') {
        const localAppData = process.env.LOCALAPPDATA;
        return [
            ...(localAppData ? [path.join(localAppData, 'PartCAD')] : []),
            cachedBundleRoot(context),
            ...legacyBundleRoots(context),
        ];
    }
    const xdgData = process.env.XDG_DATA_HOME || path.join(os.homedir(), '.local', 'share');
    return [path.join(xdgData, 'partcad'), cachedBundleRoot(context), ...legacyBundleRoots(context)];
}

/** Compare two version strings numerically, oldest first. */
function compareVersions(a: string, b: string): number {
    const parts = (v: string) => (v.match(/\d+/g) ?? []).map(Number);
    const [left, right] = [parts(a), parts(b)];
    for (let i = 0; i < Math.max(left.length, right.length); i++) {
        const diff = (left[i] ?? 0) - (right[i] ?? 0);
        if (diff !== 0) {
            return diff;
        }
    }
    return a < b ? -1 : a > b ? 1 : 0;
}

/**
 * The newest bundle installed under `root`, or undefined if there is none.
 *
 * A bundle lives in a directory named after its version -- the layout both
 * `install.sh` and `pc upgrade` produce, and the reason an upgrade can be
 * installed beside the running copy instead of over it. `<root>/partcad/` is the
 * flat layout older versions of this extension downloaded into; it is still
 * accepted so an existing installation keeps working, and it sorts oldest so a
 * versioned bundle always wins.
 */
function newestBundleIn(root: string): string | undefined {
    let entries: string[];
    try {
        entries = fs.readdirSync(root);
    } catch {
        return undefined;
    }
    const found = entries
        .filter((name) => name !== 'partcad' && isFile(path.join(root, name, EXE)))
        .sort(compareVersions);
    const newest = found[found.length - 1];
    if (newest) {
        return path.join(root, newest, EXE);
    }
    const legacy = path.join(root, 'partcad', EXE);
    return isFile(legacy) ? legacy : undefined;
}

/**
 * Return the path to a usable `partcad-json-rpc`, or undefined if none is
 * present. Checked in order: the explicit setting, the newest bundle at this
 * platform's installation location (see `installRoots`), the newest bundle
 * previously downloaded into the extension's storage, the same under the storage
 * directory this extension had before it changed publisher, the launcher symlink
 * in `~/.local/bin` where there is one, then PATH.
 *
 * `searched` collects a description of each place as it is tried, so that the
 * "no service available" report can say where it looked without keeping a
 * second copy of this list -- one that would drift the first time a location is
 * added here.
 */
export function resolveServicePath(
    context: vscode.ExtensionContext,
    serverId: string,
    searched?: string[],
): string | undefined {
    const configured = getServicePathFromSetting(serverId);
    searched?.push(
        configured
            ? `the "partcad.servicePath" setting (${configured})`
            : 'the "partcad.servicePath" setting (not set)',
    );
    if (configured && isFile(configured)) {
        return configured;
    }

    for (const root of installRoots(context)) {
        searched?.push(root);
        const found = newestBundleIn(root);
        if (found) {
            return found;
        }
    }

    // The launcher symlink `install.sh` puts on PATH. POSIX only: it is a
    // symlink, made by a script that does not run on Windows.
    if (process.platform !== 'win32') {
        const linked = path.join(os.homedir(), '.local', 'bin', EXE);
        searched?.push(linked);
        if (isFile(linked)) {
            return linked;
        }
    }

    // Worth spelling out in the report: this is the PATH of the process VS Code
    // was started from, which is not the PATH of an integrated terminal and does
    // not contain an activated Python virtual environment unless VS Code itself
    // was launched from one.
    searched?.push(`PATH as VS Code inherited it (${pathEntries().length} entries)`);
    return whichOnPath(EXE);
}

/**
 * What came of looking for a service, and what the caller should do about it.
 *
 * `restarting` exists because "Find installed PartCAD" answers the question by writing
 * `partcad.servicePath`, and that setting is one of the ones
 * `checkIfConfigurationChanged` watches -- so the write itself starts a restart.
 * Returning a path here as well would leave two starts racing, neither of them
 * guarded, so the caller stands down and lets the configuration change drive the
 * single one.
 */
export type ServiceResolution = { kind: 'ready'; execPath: string } | { kind: 'restarting' } | { kind: 'none' };

/**
 * How to ask a shell where an executable is, on this platform.
 *
 * `which` is not a command on Windows, so telling a Windows user to run it
 * leaves them with no way to find the path the message is asking for.
 */
export function locateCommand(): string {
    return process.platform === 'win32' ? 'where.exe' : 'which';
}

/**
 * Where a `partcad-json-rpc` might be inside a directory the user picked.
 *
 * They are asked for the environment's `bin` (`Scripts` on Windows), because
 * that is the directory that holds `pc` and `partcad` beside the service and so
 * the one `cliBeside` and the terminal PATH both want. Picking the environment
 * root instead is the obvious near-miss, so accept it rather than making them
 * guess which directory was meant.
 */
export function serviceUnder(dir: string): string | undefined {
    for (const candidate of [path.join(dir, EXE), path.join(dir, 'bin', EXE), path.join(dir, 'Scripts', EXE)]) {
        if (isFile(candidate)) {
            return candidate;
        }
    }
    return undefined;
}

/**
 * Ask for the Python environment that already has PartCAD in it, and remember it.
 *
 * There is no interpreter to interrogate: the extension does not ask
 * `ms-python.python` what is selected, and a `partcad-json-rpc` inside a virtual
 * environment is not on the PATH the extension host inherited unless VS Code was
 * launched from that environment. So the user points at it once and the answer
 * is kept in `partcad.servicePath`, which `resolveServicePath` consults first.
 *
 * The setting is `machine`-scoped, so `Global` is the only target it can be
 * written to -- an environment is a property of this machine, not of a workspace.
 */
async function useLocalPython(serverId: string): Promise<ServiceResolution> {
    const picked = await vscode.window.showOpenDialog({
        canSelectFiles: false,
        canSelectFolders: true,
        canSelectMany: false,
        openLabel: 'Use this environment',
        title: `Select the directory holding ${EXE} (a Python environment's "bin", or "Scripts" on Windows)`,
    });
    const dir = picked?.[0]?.fsPath;
    if (!dir) {
        return { kind: 'none' };
    }

    const exe = serviceUnder(dir);
    if (!exe) {
        traceError(`PartCAD: no ${EXE} in ${dir}`);
        await vscode.window.showErrorMessage(
            `No ${EXE} in ${dir}. Pick the directory a "pip install partcad" put it in -- the ` +
                `environment's "bin" ("Scripts" on Windows), or the environment's root directory. ` +
                `"${locateCommand()} ${EXE}" in a terminal where PartCAD works prints the path.`,
            { modal: true },
        );
        return { kind: 'none' };
    }

    traceInfo(`PartCAD: using the local Python installation at ${exe}`);
    await vscode.workspace.getConfiguration(serverId).update('servicePath', exe, vscode.ConfigurationTarget.Global);
    return { kind: 'restarting' };
}

/**
 * Ensure a `partcad-json-rpc` executable is available, asking the user only when
 * there is none.
 *
 * The dialog appears if and only if nothing was found: an installation that
 * `resolveServicePath` can see is simply used, with no question asked. When
 * there is none there are exactly two ways forward -- download the standalone
 * bundle, or point at a local Python environment that already has PartCAD --
 * and both are offered. There is no third, silent option: the button used to
 * say "Use Python instead" and select a `python` backend that had already been
 * deleted, so choosing it produced no backend at all.
 */
export async function ensureServiceExecutable(
    context: vscode.ExtensionContext,
    serverId: string,
): Promise<ServiceResolution> {
    const existing = resolveServicePath(context, serverId);
    if (existing) {
        traceInfo(`PartCAD: using service executable at ${existing}`);
        return { kind: 'ready', execPath: existing };
    }

    if (process.env[NO_PROMPTS_ENV] === '1') {
        // Nobody is going to answer. The extension test suite activates the
        // extension on a machine with no PartCAD installed -- exactly the case
        // this dialog is for -- and a modal dialog in a headless run is a window
        // that stays open until the run gives up on it. Set by the test runner
        // and by nothing else; a user never reaches this.
        traceInfo('PartCAD: no installation found, and this window cannot be asked about it.');
        return { kind: 'none' };
    }

    const choice = await vscode.window.showInformationMessage(
        'No PartCAD installation was found. Download the standalone PartCAD -- a one-time download of ' +
            'roughly 60 MB compressed, which needs no Python of your own -- or use a local Python ' +
            'environment that already has PartCAD in it, which you will be asked to point at.',
        { modal: true },
        'Download',
        'Find installed PartCAD',
    );
    if (choice === 'Find installed PartCAD') {
        return useLocalPython(serverId);
    }
    if (choice !== 'Download') {
        return { kind: 'none' };
    }

    // A process of the extension's own, each stage it reports an action in it
    // ('common/activity.ts'): a notification while the Digital Thread is not on
    // screen, which it is not yet, with no PartCAD to show anything.
    const downloaded = await activity.process('Download', 'PartCAD', async () => {
        const stages = activity.stages('PartCAD');
        try {
            return await downloadAndExtract(context, serverId, stages);
        } catch (e: any) {
            traceError(`PartCAD service download failed: ${e?.stack ?? e}`);
            activity.error(`Failed to download PartCAD: ${e?.message ?? e}`);
            return undefined;
        } finally {
            stages.end();
        }
    });
    return downloaded ? { kind: 'ready', execPath: downloaded } : { kind: 'none' };
}

/**
 * Update the standalone installation to the latest release.
 *
 * The extension implements none of this: it runs `pc upgrade` from the bundle it
 * is already using, which is the same command a user would type in a terminal.
 * (`pc update` is a different thing -- it refetches a package's imports.)
 * `pc` decides whether anything is newer, stops every daemon
 * running on the machine and waits for them, installs the new version beside the
 * old one, and leaves no superseded bundle behind. The extension's part is to
 * show what is happening and to hand back the executable to reconnect to -- a
 * different path once a new version is in.
 *
 * Returns `updated: false` when the installation was already current -- not a
 * failure, and the reason the caller can reconnect to the same executable.
 */
export async function updateServiceBundle(
    context: vscode.ExtensionContext,
    serverId: string,
    outputChannel: vscode.LogOutputChannel,
): Promise<{ updated: boolean; execPath?: string }> {
    const execPath = resolveServicePath(context, serverId);
    if (!execPath) {
        // Nothing installed yet: an update of nothing is an install, and that is
        // the one flow that has to ask before spending 60MB of somebody's link.
        // "Find installed PartCAD" answers by writing `partcad.servicePath`, whose
        // change reconnects the backend on its own -- so there is nothing to
        // hand back here, and nothing to report as a failed update either.
        const resolution = await ensureServiceExecutable(context, serverId);
        return {
            updated: resolution.kind === 'ready',
            execPath: resolution.kind === 'ready' ? resolution.execPath : undefined,
        };
    }

    const cli = cliBeside(execPath);
    if (cli) {
        // The `pc` this runs is the one installed, which is older than whatever
        // it is about to install and may be older than the `pc` that writes
        // UTF-8 to a pipe by itself (see `utf8Env`).
        const env = utf8Env();
        const repo = getServiceDownloadRepositoryFromSetting(serverId);
        if (repo) {
            // The same override install.sh and `pc upgrade` read.
            env.PARTCAD_REPOSITORY = repo;
        }
        // The workspace folder, because `pc` derives the daemon it stops from
        // its working directory -- the same way this extension's own connection
        // does. Run it anywhere else and it stops a daemon nobody was using
        // while the one holding these files stays up.
        const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? process.cwd();
        try {
            await activity.process('Update', 'PartCAD', () =>
                runStreaming(cli, ['--no-ansi', 'upgrade'], outputChannel, { cwd, env }),
            );
            // Whether anything was installed is a question about the filesystem,
            // not about the command's output: an update lands in a directory
            // named after the new version, so the resolved path moves.
            const updatedPath = resolveServicePath(context, serverId);
            return { updated: !!updatedPath && updatedPath !== execPath, execPath: updatedPath ?? execPath };
        } catch (e) {
            // A bundle older than `pc upgrade` rejects the command outright --
            // and that is exactly the installation with the most to gain from
            // being upgraded. Fall through to downloading the release.
            traceInfo(`PartCAD: 'pc upgrade' failed (${e}); downloading the release instead`);
        }
    }

    // No `pc` beside the service (a bare wheel install of the service alone), or
    // one too old to know `pc upgrade`. Download the release here, the way
    // the first install does. No prompt: the user asked for this, and consented
    // to the download size when they installed what is being replaced.
    const downloaded = await downloadLatest(context, serverId);
    return { updated: !!downloaded, execPath: downloaded ?? execPath };
}

/** Download and install the latest release, without asking first. */
function downloadLatest(context: vscode.ExtensionContext, serverId: string): Thenable<string | undefined> {
    return activity.process('Update', 'PartCAD', async () => {
        const stages = activity.stages('PartCAD');
        try {
            return await downloadAndExtract(context, serverId, stages);
        } catch (e: any) {
            traceError(`PartCAD service download failed: ${e?.stack ?? e}`);
            activity.error(`Failed to update PartCAD: ${e?.message ?? e}`);
            return undefined;
        } finally {
            stages.end();
        }
    });
}

/** Run a command, streaming both its streams to the channel, and return stdout. */
function runStreaming(
    cmd: string,
    args: string[],
    outputChannel: vscode.LogOutputChannel,
    options?: cp.SpawnOptions,
): Promise<string> {
    return new Promise((resolve, reject) => {
        outputChannel.appendLine(`> ${cmd} ${args.join(' ')}`);
        const proc = cp.spawn(cmd, args, options ?? {});
        let stdout = '';
        // Decoded as a stream rather than chunk by chunk: a character UTF-8 writes
        // as several bytes can be split between two chunks, and each half decoded
        // on its own is a replacement character.
        proc.stdout?.setEncoding('utf8');
        proc.stderr?.setEncoding('utf8');
        proc.stdout?.on('data', (d: string) => {
            stdout += d;
            outputChannel.append(d);
        });
        proc.stderr?.on('data', (d: string) => outputChannel.append(d));
        proc.on('error', reject);
        proc.on('close', (code) =>
            code === 0 ? resolve(stdout) : reject(new Error(`${path.basename(cmd)} exited with ${code}`)),
        );
    });
}

async function downloadAndExtract(
    context: vscode.ExtensionContext,
    serverId: string,
    progress: vscode.Progress<{ message?: string }>,
): Promise<string | undefined> {
    const host = hostPlatform();
    if (!host) {
        throw new Error(`unsupported platform ${process.platform}/${process.arch}`);
    }
    const repo = getServiceDownloadRepositoryFromSetting(serverId);

    progress.report({ message: 'resolving the latest release...' });
    const version = await latestRelease(repo);
    const base = `https://github.com/${repo}/releases/download/${version}`;

    // Which bundles a release carries is a property of the release, not of this
    // machine: they are named after the OS version they were frozen on, and that
    // set changes as builders come and go. So the release says, and this reads
    // it, rather than guessing a name that may not exist.
    const manifest = await fetchManifest(base);
    const candidates = selectPlatforms(manifest, 'bundle', host.os, host.arch, hostRelease());
    if (candidates.length === 0) {
        throw new Error(`release ${version} publishes no PartCAD bundle for ${host.os}/${host.arch}`);
    }

    // Unpacked beside any bundle already there, under a directory named after
    // its version: the same layout `install.sh` and `pc upgrade` produce, so all
    // three install and find each other's bundles. Staged first, because a
    // failed download must not take the working installation with it.
    const root = cachedBundleRoot(context);
    const staging = path.join(root, `.staging-${version}`);
    await fs.promises.rm(staging, { recursive: true, force: true });
    await fs.promises.mkdir(staging, { recursive: true });

    const { url, archivePath } = await downloadFirstPublished(base, version, candidates, host.ext, staging, progress);

    // The HTTPS transfer is already authenticated; the checksum only guards
    // against a corrupted download, so an *unavailable* checksum is a warning.
    // A checksum that is available and does not match is fatal -- it must not
    // be swallowed here, or a corrupted bundle would be extracted and executed.
    let expected: string | undefined;
    try {
        const sumPath = `${archivePath}.sha256`;
        await downloadFile(`${url}.sha256`, sumPath);
        expected = (await fs.promises.readFile(sumPath, 'utf8')).trim().split(/\s+/)[0];
    } catch (e) {
        traceInfo(`PartCAD: checksum verification skipped: ${e}`);
    }
    if (expected) {
        const actual = await sha256(archivePath);
        if (expected !== actual) {
            await fs.promises.rm(archivePath, { force: true });
            throw new Error('checksum mismatch, the download is corrupted');
        }
        traceInfo('PartCAD: download checksum verified');
    }

    progress.report({ message: 'extracting...' });
    await extract(archivePath, staging, host.ext);
    await fs.promises.rm(archivePath, { force: true });

    const unpacked = path.join(staging, 'partcad');
    if (!isFile(path.join(unpacked, EXE))) {
        await fs.promises.rm(staging, { recursive: true, force: true });
        throw new Error('the service executable was not found in the downloaded bundle');
    }
    const target = path.join(root, version);
    await whenNotBusy(() => fs.promises.rm(target, { recursive: true, force: true }));
    await whenNotBusy(() => fs.promises.rename(unpacked, target));
    await fs.promises.rm(staging, { recursive: true, force: true }).catch(() => undefined);

    const exe = path.join(target, EXE);
    if (process.platform !== 'win32') {
        await fs.promises.chmod(exe, 0o755).catch(() => undefined);
    }
    await pruneBundles(root, target);
    traceInfo(`PartCAD: installed service executable at ${exe}`);
    return exe;
}

/**
 * Remove every bundle under `root` except `keep`. A bundle is ~180MB unpacked,
 * so leaving the superseded ones behind is not an option; failing to remove one
 * (a file still open on Windows) is, and is only logged.
 *
 * Callers stop the backend first -- the shared daemon *and* the private stdio
 * process, which is the one that matters here: `root` is the extension's own
 * storage, so the only thing running from these bundles is a service this
 * window started, and on Windows a directory holding a running executable
 * cannot be removed at all. A service in another window is stopped by its own
 * reconnect, and `whenNotBusy` covers the moment in between.
 */
async function pruneBundles(root: string, keep: string): Promise<void> {
    let entries: string[];
    try {
        entries = await fs.promises.readdir(root);
    } catch {
        return;
    }
    for (const name of entries) {
        const entry = path.join(root, name);
        if (entry === keep || !isFile(path.join(entry, EXE))) {
            continue;
        }
        try {
            await whenNotBusy(() => fs.promises.rm(entry, { recursive: true, force: true }));
            traceInfo(`PartCAD: removed the previous bundle at ${entry}`);
        } catch (e) {
            traceInfo(`PartCAD: could not remove the previous bundle at ${entry}: ${e}`);
        }
    }
}

/**
 * Download the first candidate the release actually has, into `staging`.
 *
 * The manifest says what was published, so the first candidate is normally the
 * one that arrives. It can still be absent -- a builder that failed after the
 * manifest was written -- and every later candidate is a bundle this machine can
 * run too, so a missing one moves on the way `install.sh` does.
 */
async function downloadFirstPublished(
    base: string,
    version: string,
    candidates: string[],
    ext: string,
    staging: string,
    progress: vscode.Progress<{ message?: string }>,
): Promise<{ url: string; archivePath: string }> {
    for (let i = 0; i < candidates.length; i++) {
        const archive = `partcad-${version}-${candidates[i]}.${ext}`;
        const url = `${base}/${archive}`;
        const archivePath = path.join(staging, archive);
        progress.report({ message: `downloading ${archive}...` });
        try {
            await downloadFile(url, archivePath);
            return { url, archivePath };
        } catch (e: any) {
            if (e?.status === 404 && i < candidates.length - 1) {
                traceInfo(`PartCAD: ${url} is not published, trying the next build`);
                continue;
            }
            throw e;
        }
    }
    throw new Error(`no build of ${version} for this machine. Tried: ${candidates.join(', ')}`);
}

/**
 * The release manifest published beside the archives.
 *
 * A release made before the manifest existed cannot be resolved: there is no
 * host-only way back to a name like `ubuntu-24.04-x86_64`, and guessing one is
 * how this broke in the first place. Say so instead.
 */
async function fetchManifest(base: string): Promise<ReleaseManifest> {
    const url = `${base}/${MANIFEST_NAME}`;
    let body: Buffer;
    try {
        body = await httpsGet(url);
    } catch (e: any) {
        throw new Error(
            `${url} is not published, so there is no way to tell which PartCAD bundles this release ` +
                `carries. Install one with install.sh, or use a release that publishes ${MANIFEST_NAME} (${e?.message ?? e}).`,
        );
    }
    let manifest: unknown;
    try {
        manifest = JSON.parse(body.toString());
    } catch (e: any) {
        throw new Error(`${url} is not valid JSON: ${e?.message ?? e}`);
    }
    if (!manifest || typeof manifest !== 'object') {
        throw new Error(`${url} does not contain a release manifest`);
    }
    return manifest as ReleaseManifest;
}

/** An HTTP response that was not a success, carrying its status for the caller. */
class HttpError extends Error {
    constructor(
        readonly status: number,
        url: string,
    ) {
        super(`HTTP ${status} for ${url}`);
    }
}

async function latestRelease(repo: string): Promise<string> {
    const body = await httpsGet(`https://api.github.com/repos/${repo}/releases/latest`, {
        Accept: 'application/vnd.github+json',
    });
    const tag = JSON.parse(body.toString()).tag_name;
    if (!tag) {
        throw new Error(`could not determine the latest release of ${repo}`);
    }
    return tag;
}

/**
 * The proxy to reach GitHub through, if this machine has one.
 *
 * VS Code's own setting first: a user behind a corporate proxy has already told
 * the editor about it, and should not have to tell the extension separately.
 * Then the environment variable every other tool reads, for a machine
 * configured at the shell rather than in the editor. `https.get` consults
 * neither on its own, which is why downloading the bundle used to fail with a
 * bare connection error on a network where `pc` itself installs fine.
 */
function proxyFor(): URL | undefined {
    const configured = vscode.workspace.getConfiguration('http').get<string>('proxy')?.trim();
    const proxy = configured || process.env.HTTPS_PROXY || process.env.https_proxy;
    if (!proxy) {
        return undefined;
    }
    try {
        return new URL(proxy);
    } catch {
        // A proxy setting with no scheme in it ("proxy.corp:3128") is a
        // configuration mistake, not a reason to fail the download: without a
        // proxy this reaches GitHub directly on most networks, and with a
        // broken one it reaches nothing at all.
        traceError(`PartCAD: ignoring an unusable proxy setting: ${proxy}`);
        return undefined;
    }
}

/**
 * A socket to `target`, tunnelled through `proxy` with HTTP CONNECT.
 *
 * The TLS is still end to end: the proxy is asked for a raw tunnel and the
 * caller wraps its own TLS around it, so nothing is decrypted on the way and no
 * certificate check is relaxed. Credentials in the proxy URL travel as Basic
 * proxy authorization, which is what they are for.
 */
function tunnel(target: URL, proxy: URL): Promise<net.Socket> {
    return new Promise((resolve, reject) => {
        const authority = `${target.hostname}:${target.port || 443}`;
        const headers: Record<string, string> = { host: authority };
        if (proxy.username) {
            const credentials = `${decodeURIComponent(proxy.username)}:${decodeURIComponent(proxy.password)}`;
            headers['Proxy-Authorization'] = `Basic ${Buffer.from(credentials).toString('base64')}`;
        }
        const request = http.request({
            host: proxy.hostname,
            port: Number(proxy.port || (proxy.protocol === 'https:' ? 443 : 80)),
            method: 'CONNECT',
            path: authority,
            headers,
        });
        request.once('connect', (response: http.IncomingMessage, socket: net.Socket) => {
            if (response.statusCode !== 200) {
                socket.destroy();
                reject(
                    new Error(
                        `the proxy at ${proxy.origin} refused a tunnel to ${authority} (HTTP ${response.statusCode})`,
                    ),
                );
                return;
            }
            resolve(socket);
        });
        request.once('error', reject);
        request.end();
    });
}

/** Redirects to follow before deciding something is looping. */
const MAX_REDIRECTS = 5;

/**
 * GET a URL, following redirects and honouring the configured proxy, and hand
 * the caller the response to read however it wants to.
 *
 * One implementation for both readers below: they differ in what they do with
 * the body -- buffer it, or write it to a file -- and in nothing else, and the
 * redirect and proxy handling is what neither of them should be carrying twice.
 */
async function openUrl(
    url: string,
    headers: Record<string, string> = {},
    redirects = 0,
): Promise<http.IncomingMessage> {
    if (redirects > MAX_REDIRECTS) {
        throw new Error(`too many redirects for ${url}`);
    }
    const target = new URL(url);
    const options: https.RequestOptions = {
        host: target.hostname,
        port: target.port || 443,
        path: `${target.pathname}${target.search}`,
        headers: { 'User-Agent': 'partcad-vscode', ...headers },
    };
    const proxy = proxyFor();
    if (proxy) {
        const socket = await tunnel(target, proxy);
        // The TLS is put on the tunnelled socket here rather than by an agent
        // that would open its own connection. `servername` has to be said out
        // loud for the same reason: there is no hostname to infer it from once
        // the socket is already open.
        options.agent = false;
        options.createConnection = () => tls.connect({ socket, servername: target.hostname });
    }

    const response = await new Promise<http.IncomingMessage>((resolve, reject) => {
        https.get(options, resolve).on('error', reject);
    });
    const status = response.statusCode ?? 0;
    if (status >= 300 && status < 400 && response.headers.location) {
        response.resume();
        // Resolved against the URL it came from: a redirect may be relative.
        return openUrl(new URL(response.headers.location, url).toString(), headers, redirects + 1);
    }
    if (status !== 200) {
        response.resume();
        throw new HttpError(status, url);
    }
    return response;
}

/** GET a URL and return the whole body. For the small ones: manifests, tags. */
async function httpsGet(url: string, headers: Record<string, string> = {}): Promise<Buffer> {
    const response = await openUrl(url, headers);
    return new Promise((resolve, reject) => {
        const chunks: Buffer[] = [];
        response.on('data', (c) => chunks.push(c));
        response.on('end', () => resolve(Buffer.concat(chunks)));
        response.on('error', reject);
    });
}

/** GET a URL straight to a file, without holding the body in memory. */
async function downloadFile(url: string, dest: string): Promise<void> {
    const response = await openUrl(url);
    return new Promise((resolve, reject) => {
        const file = fs.createWriteStream(dest);
        response.on('error', reject);
        response.pipe(file);
        file.on('finish', () => file.close((err) => (err ? reject(err) : resolve())));
        file.on('error', reject);
    });
}

function sha256(file: string): Promise<string> {
    return new Promise((resolve, reject) => {
        const hash = crypto.createHash('sha256');
        const stream = fs.createReadStream(file);
        stream.on('data', (d) => hash.update(d));
        stream.on('end', () => resolve(hash.digest('hex')));
        stream.on('error', reject);
    });
}

function run(cmd: string, args: string[], cwd: string): Promise<void> {
    return new Promise((resolve, reject) => {
        const proc = cp.spawn(cmd, args, { cwd });
        let stderr = '';
        proc.stderr?.on('data', (d) => (stderr += d.toString()));
        proc.on('error', reject);
        proc.on('close', (code) =>
            code === 0 ? resolve() : reject(new Error(`${cmd} exited with ${code}: ${stderr}`)),
        );
    });
}

/** A string as a PowerShell single-quoted literal. */
function powershellLiteral(value: string): string {
    return `'${value.replace(/'/g, "''")}'`;
}

async function extract(archivePath: string, dest: string, ext: 'tar.xz' | 'zip'): Promise<void> {
    if (ext === 'zip') {
        if (process.platform === 'win32') {
            try {
                // Windows 10 1803 and later ship bsdtar as `tar`, which unpacks
                // zip archives.
                await run('tar', ['-xf', archivePath, '-C', dest], dest);
            } catch (e) {
                // An older Windows, or one whose PATH has lost System32.
                // PowerShell is on every Windows that runs VS Code and unpacks
                // a zip on its own, so the download is not wasted over a
                // missing archiver -- and the failure, if this fails too, names
                // something the user has heard of.
                traceInfo(`PartCAD: 'tar' did not unpack the bundle (${e}); using PowerShell`);
                await run(
                    'powershell',
                    [
                        '-NoProfile',
                        '-NonInteractive',
                        '-Command',
                        `Expand-Archive -LiteralPath ${powershellLiteral(archivePath)} ` +
                            `-DestinationPath ${powershellLiteral(dest)} -Force`,
                    ],
                    dest,
                );
            }
        } else {
            await run('unzip', ['-q', '-o', archivePath, '-d', dest], dest);
        }
    } else {
        // `-xf`, not `-xzf`: tar reads the compression from the archive, which
        // is what lets this stay right whichever way the bundle was packed.
        await run('tar', ['-xf', archivePath, '-C', dest], dest);
    }
}
