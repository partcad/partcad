//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Where PartCAD keeps its data: the internal state directory.
//
// The sandboxes, the caches, the git clones, the Build vs Buy choices and the
// daemons' sockets all live under one directory, which every PartCAD client
// resolves the same way: `--internal-state-dir` on the command line, else
// `PC_INTERNAL_STATE_DIR`, else `internalStateDir` in `~/.partcad/config.yaml`
// (which `pc system set internal-state-dir` and the installers write), else
// `~/.partcad` itself.
//
// The extension takes part in that at the first step only. `partcad.internalStateDir`,
// when it is set, travels as `--internal-state-dir` on every `pc` and
// `partcad-json-rpc` it runs (`stateDirArgs`) and as `PC_INTERNAL_STATE_DIR` to
// its terminals; when it is empty, the extension passes nothing and asks `pc`
// where the data went (`pc system get internal-state-dir --json`), rather than
// re-implementing the rest of the order here -- a second copy of it is a copy
// that can disagree, and a disagreement is the shop written where `pc bom`
// does not read it.
//
// The answer is asked for once per start of the backend, and kept here for
// whoever needs the directory itself rather than a daemon: the shop, which is
// the client's (see `shops.ts`), and the first-run notice that says where the
// data goes (`dataFolder.ts`).
//

import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';

/** The shop that is always there, as `partcad_utils.shops` names it. */
export const DEFAULT_SHOP = 'default';

/** The variable a terminal's `pc` reads, as `partcad_utils.user_config` names it. */
export const STATE_DIR_ENV = 'PC_INTERNAL_STATE_DIR';

/** The variable a terminal's `pc` reads the shop in use from, as `partcad_utils.user_config` names it. */
export const SHOP_ENV = 'PC_SHOP';

/** The global option every `pc` and `partcad-json-rpc` takes. */
export const STATE_DIR_OPTION = '--internal-state-dir';

/**
 * Where an answer came from: PartCAD's own four (`flag`, `env`, `config`,
 * `default`), or `fallback` when there was no `pc` to ask.
 */
export type StateDirOrigin = 'flag' | 'env' | 'config' | 'default' | 'fallback';

export interface ResolvedStateDir {
    path: string;
    origin: StateDirOrigin;
    /**
     * The shop the commands that build something read, of the ones in that
     * directory: PartCAD's `shop` option. Left out by a `pc` from before
     * there was more than one, which reads `default`.
     */
    shop?: string;
    /** Why the one that option names cannot be a shop, where it cannot: `shop` is then `default`. */
    shopProblem?: string;
}

/**
 * PartCAD's configuration directory, `~/.partcad`, which is also where its data
 * goes when nothing says otherwise.
 *
 * `$HOME` first, as `UserConfig.get_config_dir()` reads it, so that the CLI and
 * the extension agree on a machine where the two differ (a `HOME` pointed
 * somewhere on purpose, which is what every PartCAD test does). What stays here
 * whatever the state directory is: `config.yaml` itself, and the requests
 * `pc ide workspace` leaves for the editor (`workbenchRequest.ts`).
 */
export function partcadHome(home: string = process.env.HOME || os.homedir()): string {
    return path.join(home, '.partcad');
}

/** `partcad.internalStateDir` names a directory relative to nothing in particular. */
export class StateDirNotAbsolute extends Error {
    constructor(public readonly value: string) {
        super(
            `The setting "partcad.internalStateDir" is "${value}", which is not an absolute path. ` +
                'PartCAD was not started with it; set it to an absolute path, or clear it to use the default.',
        );
    }
}

/**
 * The global options that name the internal state directory: none for an empty
 * setting, which leaves the choice to PartCAD.
 *
 * A relative path is refused rather than passed on. Each process would resolve
 * it against its own working directory -- the daemon's, a terminal's, the one
 * `pc lint` runs in -- so one setting would be several directories, and the
 * shop, the caches and the daemons would be split between them.
 */
export function stateDirArgs(value: string | undefined): string[] {
    const stated = (value ?? '').trim();
    if (!stated) {
        return [];
    }
    if (!path.isAbsolute(stated)) {
        throw new StateDirNotAbsolute(stated);
    }
    return [STATE_DIR_OPTION, stated];
}

/**
 * What a terminal is told for a setting: the directory, or nothing for an empty
 * setting or one `stateDirArgs` would refuse.
 */
export function stateDirEnvValue(value: string | undefined): string | undefined {
    const stated = (value ?? '').trim();
    return stated && path.isAbsolute(stated) ? stated : undefined;
}

const ORIGINS: readonly string[] = ['flag', 'env', 'config', 'default'];

/**
 * The answer in `pc system get internal-state-dir --json`'s output, or undefined.
 *
 * A JSON object, `{"path": ..., "origin": ...}`, which `pc` prints indented over
 * several lines. It is looked for from the last line that opens one backwards,
 * each candidate running from that line to the end of the output (or to an
 * earlier line that closes it), so that anything printed before it is passed
 * over rather than misread, and the last answer wins.
 */
export function parseStateDirReport(stdout: string): ResolvedStateDir | undefined {
    const lines = stdout.split(/\r?\n/);
    for (let start = lines.length - 1; start >= 0; start--) {
        if (!lines[start].trim().startsWith('{')) {
            continue;
        }
        for (let end = lines.length; end > start; end--) {
            if (!lines[end - 1].trim().endsWith('}')) {
                continue;
            }
            const answer = stateDirIn(lines.slice(start, end).join('\n'));
            if (answer) {
                return answer;
            }
        }
    }
    return undefined;
}

function stateDirIn(text: string): ResolvedStateDir | undefined {
    let parsed: { path?: unknown; origin?: unknown; shop?: unknown; shopProblem?: unknown };
    try {
        parsed = JSON.parse(text);
    } catch {
        return undefined;
    }
    if (typeof parsed?.path !== 'string' || !path.isAbsolute(parsed.path)) {
        return undefined;
    }
    const origin = typeof parsed.origin === 'string' && ORIGINS.includes(parsed.origin) ? parsed.origin : 'config';
    return {
        path: parsed.path,
        origin: origin as StateDirOrigin,
        ...(typeof parsed.shop === 'string' ? { shop: parsed.shop } : {}),
        ...(typeof parsed.shopProblem === 'string' ? { shopProblem: parsed.shopProblem } : {}),
    };
}

/** What the extension falls back to when there is no `pc` to ask. */
export function fallbackStateDir(): ResolvedStateDir {
    return { path: partcadHome(), origin: 'fallback' };
}

let pending: Promise<ResolvedStateDir> | undefined;
let known: ResolvedStateDir | undefined;
let chosenShop: string | undefined;
const listeners = new Set<() => void>();

/** Be told whenever the directory, or the shop in use in it, can be another one. Returns what stops it. */
export function onStateDirChanged(listener: () => void): { dispose: () => void } {
    listeners.add(listener);
    return { dispose: () => void listeners.delete(listener) };
}

function changed(): void {
    for (const listener of listeners) {
        listener();
    }
}

/**
 * The shop this window works in: `partcad.shop`, or undefined where nothing
 * sets it, which leaves the choice to PartCAD's own `shop` option.
 */
export function chooseShop(alias: string | undefined): void {
    if (alias !== chosenShop) {
        chosenShop = alias;
        changed();
    }
}

/**
 * The answer the backend that is starting will have: called by `restartBackend`,
 * once per start, with the question already asked.
 */
export function setStateDirResolution(resolution: Promise<ResolvedStateDir> | undefined): void {
    pending = resolution;
    known = undefined;
    void resolution?.then(
        (answer) => {
            // Only if no later start has asked again in the meantime.
            if (pending === resolution) {
                known = answer;
                changed();
            }
        },
        () => undefined,
    );
}

/** The internal state directory, once the backend has said; `~/.partcad` until then. */
export function internalStateDir(): string {
    return (known ?? fallbackStateDir()).path;
}

/**
 * The alias of the shop in use: the one this window was told to work in, else
 * the one PartCAD's configuration names, once the backend has said, else
 * `default`, which there always is.
 */
export function currentShop(): string {
    return chosenShop ?? known?.shop ?? DEFAULT_SHOP;
}

/**
 * The internal state directory, waiting for the backend that is starting to
 * say where it is. What a reader of the shop uses, so that a choice made in
 * the first seconds of a window is not written to `~/.partcad` while PartCAD
 * reads it from somewhere else.
 */
export async function resolvedStateDir(): Promise<ResolvedStateDir> {
    if (pending === undefined) {
        return known ?? fallbackStateDir();
    }
    try {
        return await pending;
    } catch {
        return fallbackStateDir();
    }
}

/**
 * The bytes free to this user on the file system `directory` is on -- or will
 * be on, for one not created yet: its nearest ancestor that exists is asked.
 * Undefined where the platform cannot say.
 */
export async function freeBytes(directory: string): Promise<number | undefined> {
    let probe = path.resolve(directory);
    for (;;) {
        try {
            const stats = await fs.promises.statfs(probe);
            return Number(stats.bavail) * Number(stats.bsize);
        } catch (e: any) {
            const parent = path.dirname(probe);
            if (e?.code !== 'ENOENT' || parent === probe) {
                return undefined;
            }
            probe = parent;
        }
    }
}

/** A number of bytes as gigabytes, the unit a disk is thought of in. */
export function gigabytes(bytes: number): string {
    const gb = bytes / 1024 ** 3;
    return gb < 10 ? gb.toFixed(1) : `${Math.round(gb)}`;
}
