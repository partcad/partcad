//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// How the extension talks to PartCAD: the standalone `partcad-json-rpc`
// service, over a framed JSON-RPC connection. It connects to the per-workspace
// socket daemon by default (run the launcher, read the printed socket path,
// connect), or over stdio when `partcad.serviceChannel` is "stdio". Either way
// it registers the `partcad.*` commands the extension issues, translating each
// to the CLI-shaped JSON-RPC method, and routes the service's notifications
// back under the `?/partcad/*` names the extension's handlers listen on.
//
// There used to be a second implementation beside this one: a Python language
// server, bundled with its own copy of PartCAD's dependencies, selected by
// `partcad.backend: "python"`. It is gone. It could never have worked off
// Linux/CPython 3.13 anyway -- `bundled/libs` held compiled wheels and the
// ".vsix" is built once -- and everything it did, this does, for every command:
// a `pip install partcad` puts `partcad-json-rpc` on PATH, which
// `resolveServicePath` finds, so a user with their own Python needs no download.
//

import * as cp from 'child_process';
import * as fs from 'fs';
import * as net from 'net';
import * as path from 'path';
import * as vscode from 'vscode';
import { Disposable } from 'vscode';
import { createMessageConnection, MessageConnection } from 'vscode-jsonrpc/node';

import { RequestCancelledError } from './cancellation';
import {
    commandUnknown,
    downloadOf,
    ImageDownload,
    OpenFailed,
    OpenOutcome,
    readOpenAnswer,
    stepOf,
} from './externalOpen';
import { AttachmentMessageReader, AttachmentMessageWriter } from './framing';
import { loadedPackage } from './loadedPackage';
import { askForOneAgain, askForQuotes } from './quotes';
import { withWorkshop, WORKSHOP_METHODS } from './shops';
import { traceError, traceInfo } from './log/logging';
import { runAsTask } from './loginTask';
import { marked, showMarks } from './showMarks';
import { identity, INSTANTIATE_METHOD, pendingSubassemblies, requestParams } from './staging';
import { cliBeside, ensureServiceExecutable, locateCommand, resolveServicePath, ServiceResolution } from './provision';
import { InventoryAnswer, readInventoryAnswer } from './supplyOpen';
import { writeTerminal } from '../terminal';
import { refreshToolsPath } from './terminalPath';
import { utf8Env } from './utf8Env';
import { initInvocation } from './workspaceFolderEnv';
import { getDevelIndexFromSetting, getInternalStateDirFromSetting, getServiceChannelFromSetting } from './settings';
import {
    currentShop,
    fallbackStateDir,
    parseStateDirReport,
    ResolvedStateDir,
    resolvedStateDir,
    setStateDirResolution,
    StateDirNotAbsolute,
    stateDirArgs,
} from './stateDir';
import { checkoutService, debugCheckout, DEBUG_STATUS_METHOD, DebugStatus, needsReplacing } from './debug';

/** The subset of the language client the extension depends on. */
export interface PartcadBackend {
    onNotification(method: string, handler: (params: any) => void): Disposable;
    setTrace(value: any): Promise<void>;
    isRunning(): boolean;
    stop(): Promise<void>;
    /** Terminate the shared daemon (socket channel only); no-op otherwise. */
    stopDaemon?(): Promise<void>;
    /**
     * Called when the service goes away without having been asked to: the
     * daemon was killed, crashed, or restarted itself (it does when
     * `~/.partcad/config.yaml` changes). Not called for `stop()`/`stopDaemon()`.
     */
    onUnexpectedClose?(handler: () => void): Disposable;
    /**
     * Whether the service renders the ANSI log display for this connection.
     *
     * When it does, its output already carries the level prefixes and colours,
     * so anything the extension prints beside it is a duplicate.
     */
    rendersLogs?: boolean;
}

// The extension subscribes and the legacy server published under this prefix.
const NOTIFICATION_PREFIX = '?/partcad/';

/**
 * The flag that says an object's kind to the methods that mirror a command
 * taking one ('pc params -a', 'pc info -w'): '{assembly: true}' and its
 * siblings. A part is said with none, and so is a package, which names no
 * object. A colour, a material or a finish has a flag of 'pc info' alone.
 */
export function kindFlag(kind: unknown): Record<string, boolean> {
    const flags = ['sketch', 'interface', 'assembly', 'scene', 'software', 'color', 'material', 'finish'];
    return typeof kind === 'string' && flags.includes(kind) ? { [kind]: true } : {};
}

/**
 * What the Multibody tab asks 'qual.simulate' for when it runs the simulation
 * selected: that one, of that object, with the plugin and the viewpoint the tab
 * says, its pictures back as bytes.
 */
export function simulateRunRequest(a: any): Record<string, unknown> {
    return {
        package: a.pkg,
        object: a.name,
        assembly: a.kind === 'assembly',
        // A stack of blocks is a scene, and declares 'qual: sim:' too.
        scene: a.kind === 'scene',
        filter: a.scenario,
        // That simulation and no other: 'filter' is a prefix, as '-f'
        // is, and selecting 'dropped' ran 'dropped_in_gazebo' too.
        exact: true,
        // Another simulation plugin than the one it names, when the
        // panel's "Simulated by" says so.
        plugin: a.plugin,
        // Where the pictures are taken from, when the view panel says.
        // eslint-disable-next-line @typescript-eslint/naming-convention
        viewport_origin: a.viewportOrigin,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        viewport_up: a.viewportUp,
        inline: true,
        // Its verdict alone, after the tab watched it: no picture drawn, and
        // no second video of the run it played (review D4).
        ...(a.pictures === false ? { pictures: false } : {}),
    };
}

/**
 * What the Multibody tab asks 'qual.sim.render' for when it draws a picture of
 * a run from another viewpoint: that simulation's run, read back from the
 * cache, drawn as 'pc qual sim render -t <format> --at <at>' draws it - never
 * running it again (docs/design/export-and-render.md, 10.2) - without the
 * credit line, since it is shown inside PartCAD.
 */
export function simulateDrawRequest(a: any): Record<string, unknown> {
    const video = playedCodec(a.draw?.format) !== undefined;
    const request: Record<string, unknown> = {
        package: a.pkg,
        object: a.name,
        assembly: a.kind === 'assembly',
        scene: a.kind === 'scene',
        filter: a.scenario,
        exact: true,
        plugin: a.plugin,
        format: a.draw?.format,
        at: a.draw?.at,
        // The run told of as it happens, on this request's notification stream:
        // each frame, and each piece the video grows by (the feed events).
        live: a.draw?.live === true ? true : undefined,
        // And, said by a client that only watches it grow, that a watch it
        // cancels is stopped at once rather than closed for it (review D2):
        // what the tab stopped watching nobody is waiting to play.
        // eslint-disable-next-line @typescript-eslint/naming-convention
        close_on_cancel: a.draw?.live === true && a.draw?.closeOnCancel === false ? false : undefined,
        // And that it shows the run as it happens: drawn to keep up with it,
        // going to the newest frame where it falls behind - a preview, then,
        // which says so (review G3 of the D re-check).
        // eslint-disable-next-line @typescript-eslint/naming-convention
        keep_up: a.draw?.live === true && a.draw?.keepUp === true ? true : undefined,
        // A video at the size of the pane it is shown in, and no more frames a
        // second than the renderer keeps up with there - a watch, and the
        // video of a run watched (review H5 of the G re-check).
        size: video && typeof a.draw?.size === 'string' ? a.draw.size : undefined,
        fps: video && typeof a.draw?.fps === 'number' ? a.draw.fps : undefined,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        viewport_origin: a.viewportOrigin,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        viewport_up: a.viewportUp,
        // What the tab shows is no file handed out - a picture, or a video
        // played as a preview at the pane's size - and carries no credit line:
        // "Save to ..." writes the type's own file, which does (the review of
        // H6, which took G3's "the video saved is the one watched" back).
        credit: false,
        codec: playedCodec(a.draw?.format),
    };
    return Object.fromEntries(Object.entries(request).filter(([, value]) => value !== undefined && value !== null));
}

/**
 * The codec a video the Digital Thread plays is asked in (review E1 of the N
 * re-check): VP8 for a WebM, which VS Code's webview plays - its player plays
 * VP8 and H.264 and not VP9, which a WebM is written in by default. Only what a
 * tab plays: a video "Save to ..." writes keeps its type's own codec, size and
 * rate, as the command line writes it (the review of H6).
 */
export const PLAYED_CODECS: Record<string, string> = { webm: 'vp8' };

export function playedCodec(format: unknown): string | undefined {
    return typeof format === 'string' ? PLAYED_CODECS[format.toLowerCase()] : undefined;
}

/**
 * What an Analysis tab asks 'cae.render' for when its controls ask for the run
 * drawn otherwise than it was answered - another field, step or mode, range or
 * deformation, or played as a video: that scenario's run, read back from the
 * cache as 'pc cae render' reads it - the implementation and the remesh the tab
 * ran it with, so that it is the same run and is not solved again - and drawn
 * by the file type asked, without the credit line, since it is shown inside
 * PartCAD. Only what the tab says is sent: left out, the type's own defaults
 * decide (docs/design/export-and-render.md, 10.2 item 4).
 */
export function caeDrawRequest(a: any): Record<string, unknown> {
    const draw = a.draw ?? {};
    const request: Record<string, unknown> = {
        package: a.pkg,
        object: a.name,
        analyses: a.analysis ? [a.analysis] : undefined,
        scenario: a.scenario,
        implementation: a.implementation || undefined,
        remesh: a.remesh,
        point: a.point,
        // A run of this one can take hours: what it last answered is drawn, or
        // nothing is, and moving a control never starts a solver.
        stored: a.analysis === 'warpage' ? true : undefined,
        format: draw.format,
        field: draw.field,
        step: draw.step,
        range: draw.range,
        deformation: draw.deformation,
        // Cut as the tab's section sliders cut it, the cut made where the
        // model is made and keeping its scale (review D9).
        section: draw.section,
        // A model carries no credit line, and says so when it is asked for none.
        credit: draw.format === 'glb' ? undefined : false,
        codec: playedCodec(draw.format),
    };
    return Object.fromEntries(Object.entries(request).filter(([, value]) => value !== undefined && value !== null));
}

/**
 * What the Design tab's 2D and Draft tabs ask 'render.inline' for: one object rendered to one file.
 *
 * Out here, and exported, so that what a tab sends is tested as the request it
 * is (review P7): above all that it says 'reproducible: false' unless the
 * caller asked - a tab draws to be looked at, the fast way.
 */
export function renderInlineRequest(a: any): Record<string, unknown> {
    return {
        package: a.pkg,
        object: a.name,
        kind: a.kind,
        format: a.format,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        options_package: a.plugin,
        // False on the Draft tab: every part drawn as itself, never as
        // its 'visual:'. Undefined is left out, and the file type says.
        visuals: a.visuals,
        // The panel beside the drawing: which links of the object to
        // keep, and whether its ports and interfaces are drawn on top of
        // the projection. The same two things 'pc render --filter' and
        // '--with-ports'/'--with-interfaces'/'--with-internals' ask for,
        // under the names that operation reads.
        filter: a.filter,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        with_ports: a.withPorts,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        with_interfaces: a.withInterfaces,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        with_internals: a.withInternals,
        // Which ports, where the panel narrowed it to some of them.
        ports: a.ports,
        // The callout boxes under the panel's tree: 'pc render
        // --with-component-names'/'--with-component-prices'/
        // '--with-materials', and
        // '--without-port-names'/'--without-interface-names' as a
        // false. Undefined is left out of the request, and means the
        // default.
        // eslint-disable-next-line @typescript-eslint/naming-convention
        with_component_names: a.withComponentNames,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        with_component_prices: a.withComponentPrices,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        with_materials: a.withMaterials,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        with_port_names: a.withPortNames,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        with_interface_names: a.withInterfaceNames,
        // The view panel beside it: where the picture is looked at from
        // ('pc render --viewport-origin/--viewport-up'), and what the
        // object is cut to before it is drawn.
        // eslint-disable-next-line @typescript-eslint/naming-convention
        viewport_origin: a.viewportOrigin,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        viewport_up: a.viewportUp,
        section: a.section,
        // The picture options of the 2D tab's panel (section 10.2 of
        // docs/design/export-and-render.md): 'pc design render --style',
        // '--background', '--size' and '--turn'. Each is sent only where
        // the panel says something, and only where the type shown reads
        // it - which is what enables the control.
        style: a.style,
        background: a.background,
        size: a.size,
        turn: a.turn,
        // The Draft tab, for a sketch: one view of its plane rather
        // than the three planes and the perspective of a solid.
        // eslint-disable-next-line @typescript-eslint/naming-convention
        single_view: a.singleView,
        // A tab draws to be looked at, so the fast way: a package's
        // 'reproducible: true' is said for the files it checks in, and
        // reaches a tab's picture otherwise - the exact projection,
        // minutes on an assembly. The request is the top layer, so
        // it says false unless the caller asked (review M1).
        reproducible: a.reproducible ?? false,
    };
}

/**
 * What `log.mode` asks for: the service's own rendering of the log display,
 * each piece of it as a JSON string. `text` is the second half: a service that
 * does not know it ignores it and sends base64, which `terminalText` reads too.
 * `events` is the third: beside the drawing, the structured process and action
 * markers and every record of WARNING or worse, as `?/partcad/log`, which the
 * extension's activity model reads (`common/activity.ts`) for the banners of the
 * Digital Thread and the notifications. A service from before ignores it, and
 * then only the extension's own work and messages are shown there.
 */
export const LOG_MODE_PARAMS = { ansi: true, text: true, events: true };

/**
 * What a tab asks 'output.formats' when it enables its controls by what the
 * type it shows reads (docs/design/export-and-render.md, 7.2 and 10.2): the
 * object on screen, and the subject and the verb of the tab - a design's
 * pictures, an analysis's, a simulation's - with what names the run.
 */
export function outputFormatsRequest(a: any): Record<string, unknown> {
    const request: Record<string, unknown> = {
        subject: a.subject,
        verb: a.verb,
        package: a.pkg,
        object: a.name,
        kind: a.kind,
        analyses: a.analyses,
        scenario: a.scenario,
        implementation: a.implementation,
        filter: a.filter,
        exact: a.exact,
        plugin: a.plugin,
    };
    return Object.fromEntries(Object.entries(request).filter(([, value]) => value !== undefined && value !== null));
}

/** The command "Save to ..." asks the daemon through ('saveTo.ts'). */
export const SAVE_REQUEST_COMMAND = 'partcad.saveRequest';

/**
 * The daemon methods "Save to ..." asks, and nothing else: 'partcad.saveRequest'
 * refuses any other, so that the dialog's one command is no way to send the
 * daemon whatever a caller likes.
 */
export const SAVE_METHODS: readonly string[] = [
    'output.formats',
    'design.export',
    'design.render',
    'render.inline',
    'cae.export',
    'cae.render',
    'qual.sim.export',
    'qual.sim.render',
];

/** What names the object of a design. */
const DESIGN_OBJECT = ['package', 'object', 'kind', 'params'];

/** What a render tab shows, as 'render.inline' reads it ('renderInlineRequest'). */
const DESIGN_SHOWN = [
    'viewport_origin',
    'viewport_up',
    'view',
    'turn',
    'section',
    'filter',
    'with_ports',
    'with_interfaces',
    'with_internals',
    'ports',
    'with_component_names',
    'with_component_prices',
    'with_materials',
    'with_port_names',
    'with_interface_names',
    'single_view',
    'visuals',
    'style',
    'background',
    'size',
    'reproducible',
    'credit',
    'ignore_manufacturability',
];

/** What names an analysis's runs - its remesh among it, where the tab says one - and a simulation's. */
const CAE_RUNS = ['package', 'object', 'analyses', 'scenario', 'implementation', 'remesh', 'point'];
const SIM_RUNS = ['package', 'object', 'assembly', 'scene', 'filter', 'exact', 'plugin'];

/** What a picture of a record reads: where it is looked from, what it is cut to, and what of it is drawn. */
const RECORD_SHOWN = ['viewport_origin', 'viewport_up', 'view', 'turn', 'section', 'size', 'credit', 'legend'];

/**
 * The keys each method of "Save to ..." may be sent, and no others (review T11
 * of stage 8 part B1): a list of what the dialog sends, so that nothing naming
 * a place on the daemon's machine - 'output_dir', 'outputDir', 'O', 'prefix',
 * 'append', 'materialize', or one nested in an object - goes however it is
 * spelled, where a list of what may not go always missed one spelling.
 */
/* eslint-disable @typescript-eslint/naming-convention -- the daemon's method names */
export const SAVE_KEYS: Readonly<Record<string, readonly string[]>> = {
    'output.formats': ['subject', 'verb', ...CAE_RUNS, 'kind', 'filter', 'exact', 'plugin'],
    'design.export': [...DESIGN_OBJECT, 'format', 'inline'],
    'design.render': [...DESIGN_OBJECT, 'format', 'inline', ...DESIGN_SHOWN],
    'render.inline': [...DESIGN_OBJECT, 'format', ...DESIGN_SHOWN],
    'cae.export': [...CAE_RUNS, 'format'],
    'cae.render': [...CAE_RUNS, 'format', 'either', ...RECORD_SHOWN, 'field', 'range', 'deformation', 'step'],
    'qual.sim.export': [...SIM_RUNS, 'format', 'at'],
    'qual.sim.render': [...SIM_RUNS, 'format', 'either', ...RECORD_SHOWN, 'at', 'from', 'to'],
};
/* eslint-enable @typescript-eslint/naming-convention */

/** The methods that take 'inline' and answer with a path without it: asked inline whatever the caller said. */
const INLINE_METHODS = ['design.export', 'design.render'];

/**
 * A request of "Save to ..." as 'partcad.saveRequest' sends it, or an error.
 *
 * One of SAVE_METHODS, and the file back as bytes, never written to a place on
 * the daemon's machine - which may be somebody else's (docs/design/
 * export-and-render.md, specification 20): only the keys SAVE_KEYS lists for
 * the method, an object of them, and 'inline' wherever the method takes it.
 */
export function checkedSaveRequest(a: any): { method: string; params: Record<string, unknown> } {
    const method = a?.method;
    if (typeof method !== 'string' || !SAVE_METHODS.includes(method)) {
        throw new Error(`"Save to ..." does not ask '${method}'.`);
    }
    const given = a?.params ?? {};
    if (typeof given !== 'object' || Array.isArray(given)) {
        throw new Error(`"Save to ..." sends '${method}' an object of parameters, not ${JSON.stringify(given)}.`);
    }
    const allowed = SAVE_KEYS[method] ?? [];
    const params: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(given)) {
        if (!allowed.includes(key)) {
            throw new Error(
                `"Save to ..." sends '${method}' no '${key}': the file comes back as bytes, and is written here.`,
            );
        }
        if (value !== undefined) {
            params[key] = value;
        }
    }
    if (INLINE_METHODS.includes(method)) {
        params.inline = true;
    }
    return { method, params };
}

/**
 * The text one `?/partcad/terminal` notification carries.
 *
 * A service that was asked for it sends the text as it is, under `text`;
 * JSON carries any string, terminal control characters included. One from
 * before that sends the base64 of its UTF-8 under `line`, and the editor and
 * the service are installed and updated apart, so both are read. Decoded with
 * `Buffer`, not `atob`: `atob` yields one character per byte, so any non-ASCII
 * in a log line (a path, a description) would come out as mojibake.
 *
 * Anything else is nothing to draw, rather than an exception in a notification
 * handler (`Buffer.from(undefined)` throws).
 */
export function terminalText(params: any): string {
    if (typeof params?.text === 'string') {
        return params.text;
    }
    if (typeof params?.line === 'string') {
        return Buffer.from(params.line, 'base64').toString('utf8');
    }
    return '';
}

/** How this backend reaches the `pc` CLI, and what that CLI may be used for. */
type CliAccess = {
    /** The `pc` beside the service executable, when there is one. */
    cliPath?: string;
    /** Where to run it: `pc` derives the workspace it acts on from its cwd. */
    cwd?: string;
    /**
     * Whether the connected service is the workspace daemon `pc` manages. False
     * for the stdio channel, which owns a private process -- `pc daemon stop`
     * there would stop a daemon this window never connected to. Linting does not
     * care either way: it acts on a file, not on a daemon.
     */
    sharedDaemon?: boolean;
    /**
     * Global options every `pc` this backend runs is given: the internal state
     * directory the service was started with, so that `pc daemon stop` stops the
     * daemon this window connected to rather than one in the default directory,
     * and `pc lint`, `pc init` and `pc ide open` use the caches it uses.
     */
    globalArgs?: string[];
    /** What `pc` said a session of this workspace begins with. */
    session?: SessionStart;
};

/**
 * Whether a connection's close is news: the service going away on its own,
 * rather than this side having asked for it.
 *
 * Tells its handlers once. A connection closes once, but `stop()` disposes it
 * again after a close nobody asked for, and nothing should hear of one close
 * twice -- a second reconnect would replace the first one's backend.
 */
export class CloseWatch {
    private settled = false;
    private readonly handlers: (() => void)[] = [];

    /** This side is about to end the connection; its close is not news. */
    expect(): void {
        this.settled = true;
    }

    onUnexpected(handler: () => void): Disposable {
        this.handlers.push(handler);
        return new Disposable(() => {
            const i = this.handlers.indexOf(handler);
            if (i >= 0) {
                this.handlers.splice(i, 1);
            }
        });
    }

    /** The connection has closed. */
    closed(): void {
        if (this.settled) {
            return;
        }
        this.settled = true;
        traceInfo('PartCAD service: the connection closed without being asked to');
        for (const handler of this.handlers.splice(0)) {
            try {
                handler();
            } catch (e) {
                traceError(`PartCAD: handling the service going away failed: ${e}`);
            }
        }
    }
}

/**
 * The `partcad.*` commands a test has put a stand-in under, which the service
 * connected in the same editor leaves to it (see `standAside`).
 */
const standingIn = new Set<string>();

/**
 * The backends whose commands are registered: the ones a stand-in takes a name
 * from. More than one while a restart overlaps another.
 */
const serving = new Set<JsonRpcBackend>();

/**
 * Let a test register a stand-in under the server command 'name', and give the
 * name back to the service when the returned disposable is disposed.
 *
 * Only a test run asks for it (`activate` offers it only in
 * `vscode.ExtensionMode.Test`). The tests of the Digital Thread's host answer
 * its requests themselves, by registering the `partcad.*` command each request
 * goes through. In the editor that ships, the extension finds the service the
 * IDE carries and registers those same names once it connects, some seconds
 * into the run, and every suite that registered one after that failed in its
 * setup with "command 'partcad.qualReport' already exists": which suites those
 * were was down to how long the ones before them took. A service that connects
 * while a stand-in holds a name leaves that name alone too, until it is given
 * back.
 */
export function standAside(name: string): Disposable {
    standingIn.add(name);
    const yielded = [...serving].filter((backend) => backend.yieldCommand(name));
    return new Disposable(() => {
        standingIn.delete(name);
        yielded.filter((backend) => serving.has(backend)).forEach((backend) => backend.reclaimCommand(name));
    });
}

/** Talks to the standalone `partcad-json-rpc` service over a framed connection. */
class JsonRpcBackend implements PartcadBackend {
    private readonly handlers = new Map<string, ((params: any) => void)[]>();
    /** Each server command this backend answers, and its registration while it is registered (`standAside`). */
    private readonly commands = new Map<string, { fn: (...args: any[]) => Thenable<any>; registration?: Disposable }>();
    private running = false;
    private readonly closeWatch = new CloseWatch();
    /** Whether the service is drawing the log display for us (see `requestRenderedLogs`). */
    public rendersLogs = false;
    private readonly cliPath: string | undefined;
    private readonly cwd: string;
    private readonly sharedDaemon: boolean;
    private readonly globalArgs: string[];
    private readonly session: SessionStart;
    private readonly stopWatching: () => void;

    constructor(
        private readonly connection: MessageConnection,
        // May be asynchronous: the stdio channel's cleanup terminates a process
        // and waits for it to be gone, because the caller that stops a backend
        // before an update is about to replace the files it runs from.
        private readonly cleanup: () => void | Promise<void>,
        private readonly outputChannel: vscode.LogOutputChannel,
        cli: CliAccess = {},
    ) {
        this.cliPath = cli.cliPath;
        this.cwd = cli.cwd ?? process.cwd();
        this.sharedDaemon = cli.sharedDaemon ?? false;
        this.globalArgs = cli.globalArgs ?? [];
        this.session = cli.session ?? NOTHING_SAID;
        // What `pc remote use` writes in a terminal, or a `git pull` brings, changes
        // where this workspace is served and how: asked again, as after a restart.
        this.stopWatching = watchFiles(this.session.files, () => this.fire('doRestart', undefined));
        this.connection.onNotification((method: string, params: any) => this.fire(method, params));
        this.connection.onError((e) => traceError(`PartCAD service connection error: ${JSON.stringify(e)}`));
        this.connection.onClose(() => {
            this.running = false;
            this.stopWatching();
            this.closeWatch.closed();
        });
        this.connection.listen();
        this.running = true;
        this.registerServerCommands();
        this.requestRenderedLogs();
    }

    /**
     * Ask the service to render its log display for us, and send the bytes.
     *
     * The colours and the multi-line progress footer are a state machine
     * (`partcad_utils.logging_ansi_terminal`) that the CLI runs on its own side.
     * This extension cannot: it is TypeScript, and a second implementation of
     * that footer is a second thing to keep correct. So the service runs it
     * instead, once per connection, and sends what it drew -- which arrives on
     * `?/partcad/terminal` and goes into the pty verbatim (`terminalText`).
     *
     * From then on this connection gets `?/partcad/log` events only for what it
     * cannot read back out of the bytes -- the process and action markers, and
     * the warnings and errors, which the activity model shows -- and the plain
     * records not at all: the service sends the rest one way, not both. The
     * handler printing them stays as the fallback for a service too old to know
     * this request.
     *
     * Not awaited: requests go out in order on one connection and the daemon
     * serialises them, so this is settled before the first thing that logs.
     */
    private requestRenderedLogs(): void {
        this.connection.sendRequest('log.mode', LOG_MODE_PARAMS).then(
            () => {
                this.rendersLogs = true;
                traceInfo('PartCAD service: rendering the log display service-side');
            },
            (e) => {
                // A service that predates `log.mode` answers "method not found".
                // Nothing is broken: the plain `?/partcad/log` rendering stands.
                traceInfo(`PartCAD service: no service-side log rendering (${e}); using plain log lines`);
            },
        );
    }

    private fire(event: string, params: any): void {
        for (const handler of this.handlers.get(event) ?? []) {
            try {
                handler(params);
            } catch (e) {
                traceError(`PartCAD notification handler for '${event}' failed: ${e}`);
            }
        }
    }

    onNotification(method: string, handler: (params: any) => void): Disposable {
        // The extension subscribes with the legacy "?/partcad/<event>" names;
        // the service emits bare "<event>" names.
        const event = method.startsWith(NOTIFICATION_PREFIX) ? method.slice(NOTIFICATION_PREFIX.length) : method;
        const list = this.handlers.get(event) ?? [];
        list.push(handler);
        this.handlers.set(event, list);
        return new Disposable(() => {
            const current = this.handlers.get(event);
            if (current) {
                const i = current.indexOf(handler);
                if (i >= 0) {
                    current.splice(i, 1);
                }
            }
        });
    }

    async setTrace(_value: any): Promise<void> {
        // The service has no LSP trace level; logging verbosity is a launch flag.
    }

    isRunning(): boolean {
        return this.running;
    }

    onUnexpectedClose(handler: () => void): Disposable {
        return this.closeWatch.onUnexpected(handler);
    }

    async stop(): Promise<void> {
        // Close only this client's connection; the shared daemon keeps running so
        // other windows/CLI invocations for the workspace stay served.
        this.closeWatch.expect();
        this.running = false;
        this.stopWatching();
        this.commands.forEach((command) => command.registration?.dispose());
        this.commands.clear();
        serving.delete(this);
        try {
            this.connection.dispose();
        } catch {
            // ignore
        }
        await this.cleanup();
    }

    async stopDaemon(): Promise<void> {
        // Through the CLI, not over this connection: `pc daemon stop` is the one
        // implementation of "stop the daemon serving this workspace", and it
        // waits for the process to be gone rather than for the acknowledgement.
        // Falls back to asking over the wire if `pc` is not reachable, which
        // still gets the daemon to exit -- just without the wait.
        //
        // The daemon exiting closes this connection, and whoever asked for that
        // is about to reconnect: it is not the service going away on its own.
        this.closeWatch.expect();
        if (this.sharedDaemon) {
            try {
                await runCli(this.cliPath, [...this.globalArgs, 'daemon', 'stop'], this.cwd, this.outputChannel);
                return;
            } catch (e) {
                traceInfo(`PartCAD: 'pc daemon stop' unavailable (${e}); asking the daemon directly`);
            }
        }
        try {
            await this.connection.sendRequest('daemon.stop', {});
        } catch {
            // The daemon closes the connection as it exits; ignore.
        }
    }

    /** Where the service runs from and whether a debugger is attached; undefined if it cannot say. */
    async debugStatus(): Promise<DebugStatus | undefined> {
        try {
            return await this.connection.sendRequest(DEBUG_STATUS_METHOD, {});
        } catch (e) {
            traceInfo(`PartCAD service: no ${DEBUG_STATUS_METHOD} (${e})`);
            return undefined;
        }
    }

    /**
     * Make a request, and everything staging it takes.
     *
     * `token`, when given, is cancelled by whoever no longer wants the answer
     * (see `cancellation.ts`): the request is then cancelled on the service, and
     * no further step of staging it is asked for.
     */
    private async send(method: string, params: any, token?: vscode.CancellationToken): Promise<any> {
        if (WORKSHOP_METHODS.has(method)) {
            // Whose tools it is made with, and what is bought: kept on this
            // machine, and sent with what depends on them (see 'shops.ts').
            params = withWorkshop(method, params, (await resolvedStateDir()).path);
        }
        return this.sendStaged(method, params, new Set<string>(), token);
    }

    /**
     * Make a request that asks suppliers for quotes, with those the shop in use keeps, and keep what comes of it.
     *
     * On this machine, like the rest of a shop (see 'quotes.ts'): a supplier that has quoted is not
     * asked again, and one that was still at it goes on from there. 'how' is what is asked for otherwise.
     */
    private async quoted(method: string, params: any, a: any): Promise<any> {
        const { path: stateDir } = await resolvedStateDir();
        return askForQuotes(
            (sent) => this.send(method, sent, a.cancellation),
            params,
            { shop: currentShop(), stateDir, workspace: loadedPackage() },
            [`${params.package}:${params.object}`],
            a.quotes,
        );
    }

    /**
     * Make one request, building whatever the service says it needs first.
     *
     * An assembly the service would have to build sub-assemblies for comes back
     * as an error naming them, with no work done (see `staging.ts`). Each is
     * then asked for in a request of its own -- keeping the result on the
     * service, since the extension has no use for the geometry -- and the
     * original request is made again. Every request is one assembly's work,
     * however deep the tree is.
     *
     * Recursive, because a staging request is an assembly request and can be
     * answered the same way; `staged` is shared down the recursion so an
     * assembly two others place is built once. It is also what stops this
     * looping: an entry named a second time, having already been built, is
     * reported rather than asked for again.
     */
    private async sendStaged(
        method: string,
        params: any,
        staged: Set<string>,
        token?: vscode.CancellationToken,
    ): Promise<any> {
        for (;;) {
            if (token?.isCancellationRequested) {
                // Between two steps of staging: the one that was running has
                // been answered, and nothing more is asked for.
                throw new RequestCancelledError();
            }
            try {
                // Only with a token when there is one: `sendRequest` takes a
                // trailing token if it is one, and anything else -- `undefined`
                // included -- as one more parameter.
                return await (token === undefined
                    ? this.connection.sendRequest(method, params)
                    : this.connection.sendRequest(method, params, token));
            } catch (e: any) {
                const askedFor = pendingSubassemblies(e?.code, e?.data);
                if (askedFor.length === 0) {
                    throw e; // an ordinary error: the caller's to see
                }
                const pending = askedFor.filter((item) => !staged.has(identity(item)));
                if (pending.length === 0) {
                    // Everything it names has been built already, at its own
                    // request. Asking again would be the same exchange forever,
                    // so this ends here -- saying that rather than repeating
                    // the service's "build these first", which is exactly what
                    // this end just did.
                    throw new Error(
                        'The PartCAD service asked again for sub-assemblies it has already been told to build: ' +
                            askedFor.map(identity).join(', '),
                    );
                }
                for (const item of pending) {
                    staged.add(identity(item));
                    traceInfo(`PartCAD: building ${identity(item)} before ${method}`);
                    await this.sendStaged(INSTANTIATE_METHOD, requestParams(item, params?.context), staged, token);
                }
            }
        }
    }

    /**
     * Create a package with `pc init`, in a process of its own, then have the daemon load it.
     *
     * Not the daemon's `init` method. Creating a package is the client's work:
     * it writes files on this machine -- beside the package, and into the folder
     * this window has open -- and a daemon can be on somebody else's. And `pc
     * init` is what a terminal runs, so the editor gets what a terminal gets: the
     * package, the "Render" command, and the agents' skills, MCP servers and
     * `AGENTS.md` section, in the folder `PARTCAD_WORKSPACE_FOLDER` names. A
     * refusal -- a `partcad.yaml` that is there already -- is reported the way the
     * daemon reports one, so the Explorer leaves its loading state.
     */
    private async initPackage(packagePath: string): Promise<void> {
        const init = initInvocation(packagePath, this.cwd);
        let failure: string | undefined;
        try {
            await runCli(this.cliPath, [...this.globalArgs, ...init.args], init.directory, this.outputChannel, {
                ...process.env,
                ...init.env,
            });
        } catch (e) {
            failure = `${e}`;
        }
        if (failure === undefined && !fs.existsSync(path.join(init.directory, 'partcad.yaml'))) {
            failure = `'pc init' created no partcad.yaml in ${init.directory}`;
        }
        if (failure !== undefined) {
            traceError(`PartCAD: ${failure}`);
            this.fire('error', `Failed to create a package in ${init.directory}: ${failure}`);
            this.fire('packageLoadFailed', undefined);
            return;
        }
        await this.loadPackage(packagePath || init.directory);
    }

    /**
     * Have the service load a package, which is how a session of this window begins.
     *
     * It brings the configuration `pc` resolved for this workspace: the service reads
     * none of a workspace's own files, and which of them outranks which is `pc`'s to know.
     */
    private loadPackage(directory: string): Promise<any> {
        return this.send('package.load', sessionParams({ path: directory }, this.session));
    }

    /**
     * Check one file with `pc lint --file`, in a process of its own.
     *
     * The buffer travels on stdin so what is checked is what is on screen, not
     * what was last saved. `flavor`, when the caller knows it, says whether the
     * file is an assembly or a scene; without it `pc lint` decides. Reported
     * back in the shape the LSP backend's command returns, so the caller cannot
     * tell the two backends apart.
     */
    private async lintFile(arg: {
        path?: string;
        text?: string;
        flavor?: string;
        includePaths?: string[];
        extraParams?: string[];
    }): Promise<{ path: string; diagnostics: any[] }> {
        const path = arg?.path ?? '';
        const args = [
            ...this.globalArgs,
            // A global option rather than one of 'lint's: it is the one every
            // `pc` command takes to override an object's parameters, and the
            // checker reads the overrides it leaves, as PartCAD does.
            ...(arg?.extraParams ?? []).flatMap((param) => ['--extra-param', param]),
            'lint',
            '--file',
            path,
            ...(arg?.text === undefined ? [] : ['--stdin']),
            // Which schema to check against. Omitted when the caller does not
            // know, and then `pc lint` works it out from the `partcad.yaml`
            // files around the file -- see `PartcadLint.flavorOf`.
            ...(arg?.flavor === undefined ? [] : ['--schema', arg.flavor]),
            ...(arg?.includePaths ?? []).flatMap((directory) => ['--include-path', directory]),
        ];
        const stdout = await runCli(this.cliPath, [...args, '--json'], this.cwd, this.outputChannel, undefined, {
            stdin: arg?.text,
            // Findings are reported in the JSON; a non-zero exit only repeats
            // that this file has errors, and rejecting on it would throw the
            // findings away.
            allowFailure: true,
        });
        const parsed = JSON.parse(stdout);
        const file = (parsed?.files ?? [])[0];
        return { path, diagnostics: file?.diagnostics ?? [] };
    }

    /**
     * Open one file in a third-party application with `pc adhoc ide open`.
     *
     * Never over this connection, and there is no RPC method for it: the daemon
     * can be remote, where the window would open on somebody else's screen and
     * the path would name a file nobody has. So it is the CLI, run here, on this
     * machine, with this machine's display -- the same rule as `pc lint --file`.
     *
     * Whether a container may be used is the user's setting rather than
     * something worked out here: PartCAD decides how to run the application, and
     * this only says what it is allowed to do.
     *
     * `pc ide open` may make a daemon call of its own on the way -- an application
     * that reads meshes has to be handed one, and converting a solid into one is
     * CAD work. That is its connection, not this one, and it is a conversion
     * rather than an opening: the window still belongs to the machine the
     * command ran on.
     *
     * `onStep` is told each thing `pc ide open` says it is doing, as it does it
     * -- which route it took above all, the application installed here or a
     * container -- and a failure is thrown as an `OpenFailed` carrying all of
     * it (see `externalOpen.ts`). `onDownload` is told how far the download of
     * a container's image has got, while it runs.
     *
     * A PartCAD from before `pc adhoc ide open` opened a file with `pc ide
     * open`, and says it has no such command before it does anything else; it
     * is then asked again in that spelling (`commandUnknown`).
     */
    private async openExternal(arg: {
        path?: string;
        tool?: string;
        type?: string;
        kind?: string;
        origin?: string;
        signal?: AbortSignal;
        onStep?: (step: string) => void;
        onDownload?: (download: ImageDownload) => void;
    }): Promise<OpenOutcome> {
        const config = vscode.workspace.getConfiguration('partcad');
        const image = (config.get<string>('open.dockerImage') ?? '').trim();
        const options = [
            '--with',
            arg?.tool ?? 'freecad',
            // What the object was declared as. It matters for an application
            // that reads meshes only -- Blender -- where a file that is not one
            // has to be converted first, and a file name does not always say
            // which type it holds. `pc ide open` decides what to do with it.
            ...(arg?.type ? ['--type', arg.type] : []),
            // 'sketch' for a sketch, which is converted between sketch formats
            // -- into a DXF, for an application that opens drawings.
            ...(arg?.kind ? ['--kind', arg.kind] : []),
            // Where an SVG sketch's (0, 0) is, as its declaration says, so that
            // the application is handed it - and the edit converted back - at
            // the coordinates it has in PartCAD.
            ...(arg?.origin ? ['--origin', arg.origin] : []),
            ...((config.get<boolean>('open.useDocker') ?? true) ? ['--use-docker'] : []),
            ...(image ? ['--docker-image', image] : []),
            arg?.path ?? '',
            '--json',
        ];
        const steps: string[] = [];
        const open = (command: string[]) =>
            runCliCapturing(
                this.cliPath,
                [...this.globalArgs, ...command, ...options],
                this.cwd,
                this.outputChannel,
                undefined,
                {
                    // The reason for a failure is in the JSON -- which X server to
                    // install, how to allow a container -- and it is the whole answer.
                    // Rejecting on the exit code would throw it away and leave the user
                    // with "the command failed".
                    allowFailure: true,
                    signal: arg?.signal,
                    onStderrLine: (line) => {
                        const step = stepOf(line);
                        if (step !== undefined) {
                            steps.push(step);
                            arg?.onStep?.(step);
                            return;
                        }
                        const download = downloadOf(line);
                        if (download !== undefined) {
                            arg?.onDownload?.(download);
                        }
                    },
                },
            );
        let run = await open(['adhoc', 'ide', 'open']);
        if (commandUnknown(run) && !arg?.signal?.aborted) {
            run = await open(['ide', 'open']);
        }
        try {
            return readOpenAnswer({ ...run, steps });
        } catch (e) {
            if (e instanceof OpenFailed) {
                // In the log as well as on screen: a notification is gone once
                // it is dismissed, and this is what somebody asks for afterwards.
                const failure = e.failure;
                this.outputChannel.error(
                    [`pc adhoc ide open ${arg?.path ?? ''} failed: ${failure.error}`, failure.attempted ?? '']
                        .filter((line) => line)
                        .join('\n'),
                );
            }
            throw e;
        }
    }

    /**
     * Open a supplier's inventory on an object with `pc supply open`: see `readInventoryAnswer` for what comes back.
     *
     * `root` is the package this window has loaded, which the names are of.
     */
    private async openInventory(arg: { provider: string; object: string; root?: string }): Promise<InventoryAnswer> {
        if (!this.cliPath) {
            // A service with no `pc` beside it: nothing here can open a page.
            return { outcome: 'unsupported' };
        }
        const run = await runCliCapturing(
            this.cliPath,
            [
                ...this.globalArgs,
                ...(arg.root ? ['-p', arg.root] : []),
                ...['supply', 'open', '--json', '--provider', arg.provider, arg.object],
            ],
            this.cwd,
            this.outputChannel,
            undefined,
            // The reason for a failure is in the JSON, as for `pc ide open`.
            { allowFailure: true },
        );
        return readInventoryAnswer(run);
    }

    /** `pc login` for a plugin, in a terminal the user can read; whether it logged in. */
    private async login(arg: { plugin: string; root?: string }): Promise<boolean> {
        if (!this.cliPath) {
            throw new Error('there is no `pc` beside the PartCAD service to log in with');
        }
        return runAsTask(
            `Log in to ${arg.plugin}`,
            this.cliPath,
            [...this.globalArgs, ...(arg.root ? ['-p', arg.root] : []), 'login', arg.plugin],
            { cwd: this.cwd },
        );
    }

    /** Take this backend's registration of 'name' away, for a stand-in to be registered under it; whether it had one. */
    yieldCommand(name: string): boolean {
        const command = this.commands.get(name);
        if (command?.registration === undefined) {
            return false;
        }
        command.registration.dispose();
        command.registration = undefined;
        return true;
    }

    /** Register 'name' again, once the stand-in that held it is gone. */
    reclaimCommand(name: string): void {
        const command = this.commands.get(name);
        if (command && command.registration === undefined) {
            command.registration = vscode.commands.registerCommand(name, command.fn);
        }
    }

    /**
     * Register the `partcad.*` commands the extension invokes, mapping each to
     * the CLI-shaped JSON-RPC method with translated parameters. This replaces
     * what the LanguageClient's ExecuteCommandFeature did for the LSP backend.
     */
    private registerServerCommands(): void {
        try {
            this.registerEachServerCommand();
        } catch (e) {
            // A name another backend still holds - a restart that overlapped
            // another. This one is never used, so it keeps none of the names
            // it did get, which would otherwise answer from its connection.
            this.commands.forEach((command) => command.registration?.dispose());
            this.commands.clear();
            throw e;
        }
        serving.add(this);
    }

    private registerEachServerCommand(): void {
        const reg = (name: string, fn: (...args: any[]) => Thenable<any>) => {
            this.commands.set(name, {
                fn,
                registration: standingIn.has(name) ? undefined : vscode.commands.registerCommand(name, fn),
            });
        };

        // `a.cancellation`, here and below, is the token a caller that may
        // supersede the request passes along with it: an inspection when a newer
        // selection replaces the one being rendered, the Digital Thread when the
        // object or the tab moves on (see `cancellation.ts`). Commands are run
        // in this process, so it arrives as the object it is.
        //
        // `a.mark`, on the requests that show something, is what the daemon puts
        // on each show the request makes, so that the Digital Thread can drop one
        // it has moved on from (see `showMarks.ts`). Given by whoever asks, as it
        // asks: by the time a command runs, something newer may have been asked for.
        const inspect = (method: string) => (a: any) =>
            this.send(method, marked({ package: a.pkg, name: a.name, params: a.params }, a.mark), a.cancellation);
        reg('partcad.showPart', inspect('inspect.part'));
        reg('partcad.showSketch', inspect('inspect.sketch'));
        reg('partcad.showInterface', inspect('inspect.interface'));
        reg('partcad.showAssembly', inspect('inspect.assembly'));
        reg('partcad.showScene', inspect('inspect.scene'));
        // The Digital Thread's section sliders, on the 3D tab: the object on
        // screen shown again, cut by a box ('inspect.object' with 'section'),
        // which the daemon sends over the viewer protocol like any show. The
        // name is the one it was shown under, parameter values and all, and the
        // kind is said rather than looked up, as the panel knows it.
        //
        // And how it is drawn: the 3D tab's "Extra details" box ('extra_details'),
        // and the CAM tab's drawing of what the part's machine makes with the
        // settings it is trying ('cam'). Each is sent only when the panel says:
        // left out, the daemon draws the object as the box starts out for it.
        reg('partcad.showSection', (a) =>
            this.send(
                'inspect.object',
                marked(
                    {
                        package: a.pkg,
                        object: a.name,
                        ...(a.kind && a.kind !== 'part' ? { [a.kind]: true } : {}),
                        section: a.section ?? null,
                        // eslint-disable-next-line @typescript-eslint/naming-convention
                        ...(typeof a.extraDetails === 'boolean' ? { extra_details: a.extraDetails } : {}),
                        ...(a.cam ? { cam: a.cam } : {}),
                    },
                    a.mark,
                ),
                a.cancellation,
            ),
        );
        // The 3D tab's Explode slider: how far each item of an assembly moves when
        // it is pulled apart ('assembly.explode'). The items are on the stage
        // already, and are moved there: nothing is shown again.
        reg('partcad.explodeOffsets', (a) =>
            this.send('assembly.explode', { package: a.pkg, object: a.name }, a.cancellation),
        );
        // The Digital Thread's CAM tab: what a part's machine is and every setting
        // it takes ('cam.settings', a read of the declaration and the schema), and
        // its Save, which writes them into the part's 'partcad.yaml' and makes the
        // part's materialized file again where it has one ('cam.save').
        reg('partcad.camSettings', (a) =>
            this.send('cam.settings', { package: a.pkg, object: a.name }, a.cancellation),
        );
        reg('partcad.camSave', (a) =>
            this.send(
                'cam.save',
                { package: a.pkg, object: a.name, machine: a.machine, settings: a.settings ?? {} },
                a.cancellation,
            ),
        );
        // The Digital Thread's comments: the threads the objects the 3D view
        // draws carry, with where each about a face or an edge is ('comment.list',
        // 'pc comment list'); which face or edge a click on a part landed on
        // ('comment.locate'); and writing one ('comment.add', 'pc comment add'),
        // signed with the name the viewer read from git on this machine.
        reg('partcad.commentList', (a) =>
            this.send(
                'comment.list',
                { package: a.pkg, objects: a.objects, anchors: a.anchors === true },
                a.cancellation,
            ),
        );
        reg('partcad.commentLocate', (a) =>
            this.send(
                'comment.locate',
                { package: a.pkg, object: a.object, kind: a.kind, point: a.point, tolerance: a.tolerance },
                a.cancellation,
            ),
        );
        reg('partcad.commentAdd', (a) =>
            this.send(
                'comment.add',
                {
                    package: a.pkg,
                    object: a.object,
                    kind: a.kind ?? undefined,
                    thread: a.thread,
                    answering: a.answering,
                    ref: a.ref,
                    name: a.name,
                    text: a.text,
                    attachments: a.attachments,
                },
                a.cancellation,
            ),
        );
        // What the Digital Thread's tabs beside the 3D one are filled from. Each
        // is the CLI's own operation -- 'pc bom', the assembly instruction book
        // 'pc render -t html' writes, 'pc supply quote' -- asked for as data
        // rather than as a file, because the panel has to draw it.
        reg('partcad.bom', (a) =>
            this.send(
                'bom',
                {
                    package: a.pkg,
                    object: a.name,
                    params: a.params,
                    // eslint-disable-next-line @typescript-eslint/naming-convention
                    stop_at_purchasable: a.stopAtPurchasable,
                    // The Build vs Buy choices, kept on this machine (see 'shops.ts').
                    bvb: a.bvb,
                },
                a.cancellation,
            ),
        );
        reg('partcad.assemblyGuide', (a) =>
            this.send(
                'assembly.guide',
                {
                    package: a.pkg,
                    object: a.name,
                    // eslint-disable-next-line @typescript-eslint/naming-convention
                    ignore_manufacturability: a.ignoreManufacturability,
                    // 'pc instructions -r' and '-b', and what the user chose to build
                    // and to buy - which the daemon is told rather than reads, since
                    // it is kept on this machine (see 'shops.ts').
                    // Not 'recursive': on a request naming an object, that is a walk
                    // over the packages below it, and the daemon refuses it.
                    subassemblies: a.recursive,
                    // eslint-disable-next-line @typescript-eslint/naming-convention
                    build_parts: a.buildParts,
                    choices: a.choices,
                    // When given, the document comes back written in it as well, for
                    // Save: the daemon may be on another machine.
                    format: a.format,
                    // Each picture as its bytes, not as a data URI: the panel makes a
                    // Blob URL of them. A daemon from before this sends data URIs,
                    // which the panel shows as it always did.
                    // eslint-disable-next-line @typescript-eslint/naming-convention
                    image_bytes: true,
                },
                a.cancellation,
            ),
        );
        // The Manufacturing tabs. The tree is what an object is made of and what
        // each part of it declares about being built and bought - no geometry,
        // so it is cheap enough to ask on every show. The details are the
        // thumbnails and measurements of its lines, a few at a time. The plan is
        // the order it is built in, and with 'document' the pages of the
        // instruction book it points into.
        reg('partcad.manufacturingTree', (a) =>
            this.send('manufacturing.tree', { package: a.pkg, object: a.name, kind: a.kind }, a.cancellation),
        );
        // The Design tab's CMF tab: what each item of an object is in, or what a
        // colour, a material or a finish is - which only 'kind' can say, since a
        // declaration's name is no object's.
        reg('partcad.cmfInfo', (a) =>
            this.send('cmf.info', { package: a.pkg, object: a.name, kind: a.kind }, a.cancellation),
        );
        reg('partcad.manufacturingDetails', (a) =>
            this.send(
                'manufacturing.details',
                { objects: a.objects, width: a.width, height: a.height },
                a.cancellation,
            ),
        );
        reg('partcad.manufacturingPlan', (a) =>
            this.send(
                'manufacturing.plan',
                {
                    package: a.pkg,
                    object: a.name,
                    kind: a.kind,
                    choices: a.choices,
                    subassemblies: a.recursive,
                    document: a.document,
                    // eslint-disable-next-line @typescript-eslint/naming-convention
                    ignore_manufacturability: a.ignoreManufacturability,
                    // As for 'assembly.guide' above.
                    // eslint-disable-next-line @typescript-eslint/naming-convention
                    image_bytes: true,
                },
                a.cancellation,
            ),
        );
        // A package's Contents tab: the document 'pc design render' writes of it, as its
        // 'render:' section has it, with its pictures as bytes ('render.readme').
        reg('partcad.packageContents', (a) => this.send('render.readme', { package: a.pkg }, a.cancellation));
        // The Requirements tab: what the object is required to be, and with
        // 'verify' whether the model is it ('pc qual test -f requirements').
        reg('partcad.requirements', (a) =>
            this.send(
                'requirements.check',
                // A package is asked about as a package: it names no object.
                {
                    package: a.pkg,
                    object: a.kind === 'package' ? undefined : a.name,
                    kind: a.kind,
                    verify: a.verify,
                    ...(a.run === undefined ? {} : { run: a.run }),
                    ...(a.only === undefined ? {} : { only: a.only }),
                },
                a.cancellation,
            ),
        );
        // The Requirements tab's forms: one requirement written into the
        // object's 'partcad.yaml' or taken out of it -- 'pc req add' and 'pc req
        // remove', by the same daemon methods, so that the tab cannot write what
        // the command line would refuse.
        reg('partcad.requirementsEdit', (a) => {
            const { op, ...edit } = a.edit ?? {};
            return this.send(
                op === 'remove' ? 'requirements.remove' : 'requirements.add',
                { package: a.pkg, object: a.name, kind: a.kind, ...edit },
                a.cancellation,
            );
        });
        // The object header of the Digital Thread ('webview/objectHeader.ts').
        // What the object on screen is, as its declaration says it - what the
        // header and its Details drawer are drawn from, and with 'images' the
        // top of the Requirements tab. A package names no object; a colour, a
        // material or a finish is found by its kind alone.
        reg('partcad.describeObject', (a) =>
            this.send(
                'describe.object',
                {
                    package: a.pkg,
                    object: a.kind === 'package' ? undefined : a.name,
                    kind: a.kind,
                    ...(a.images ? { images: true } : {}),
                },
                a.cancellation,
            ),
        );
        // The Requirements tab's Description and Images: 'desc:' and 'images:'
        // written into the declaration, as a requirement is written.
        reg('partcad.describeEdit', (a) =>
            this.send(
                'describe.edit',
                { package: a.pkg, object: a.kind === 'package' ? undefined : a.name, kind: a.kind, ...(a.edit ?? {}) },
                a.cancellation,
            ),
        );
        // The Parameters drawer: what the object declares - type, default,
        // bounds, enum, desc, as 'pc params --json' prints them - and the
        // values the one named is built with. The kind is said as 'pc params'
        // says it, with a flag, and a part with none.
        reg('partcad.objectParams', (a) =>
            this.send(
                'params.object',
                { package: a.pkg, object: a.name, json: true, ...kindFlag(a.kind) },
                a.cancellation,
            ),
        );
        // The Details drawer: what 'pc info' says of the object as it is shown,
        // answered as data rather than logged ('data'). A package names no
        // object, and is 'pc info -P <package>'.
        reg('partcad.objectInfo', (a) =>
            this.send(
                'info.object',
                {
                    package: a.pkg,
                    object: a.kind === 'package' ? undefined : a.name,
                    data: true,
                    ...kindFlag(a.kind),
                },
                a.cancellation,
            ),
        );
        // The Operations tabs, a command per 'ops.*' method of the daemon (see
        // 'partcad_utils.ops_views'), each asked about the package 'pkg' names
        // - '<package>@<sha>' or '<package>@STAGED' for one at a state - or one
        // object of it. Revisions: the revisions, two states compared, what is
        // staged and what is not, staging it and a new revision of it.
        // Dependencies: what it depends on, and declaring, removing and
        // updating a package's. Used By: what uses it. Impact: what a change
        // reaches. A package names no object. A change is sent without a
        // token: once asked for, nothing takes it back.
        const operationsParams = (a: any) => ({
            package: a.pkg,
            object: a.kind === 'package' ? undefined : a.name,
            kind: a.kind,
        });
        reg('partcad.opsRevList', (a) =>
            this.send('ops.rev.list', { ...operationsParams(a), limit: a.limit, after: a.after }, a.cancellation),
        );
        reg('partcad.opsRevDiff', (a) =>
            this.send('ops.rev.diff', { ...operationsParams(a), from: a.from, to: a.to }, a.cancellation),
        );
        reg('partcad.opsRevStatus', (a) => this.send('ops.rev.status', operationsParams(a), a.cancellation));
        reg('partcad.opsRevStage', (a) => this.send('ops.rev.stage', operationsParams(a)));
        reg('partcad.opsRevNew', (a) =>
            this.send('ops.rev.new', {
                ...operationsParams(a),
                message: a.message,
                // Who the user is to git on this machine, which the caller read:
                // never the daemon's, which may be somebody else's.
                author: a.author,
                // eslint-disable-next-line @typescript-eslint/naming-convention
                expect_index: a.expectIndex ?? undefined,
                // What the user agreed to once a first attempt was refused.
                // eslint-disable-next-line @typescript-eslint/naming-convention
                include_others: a.includeOthers,
                yes: a.yes,
                // eslint-disable-next-line @typescript-eslint/naming-convention
                skip_checks: a.skipChecks,
            }),
        );
        reg('partcad.opsDepsList', (a) => this.send('ops.deps.list', operationsParams(a), a.cancellation));
        reg('partcad.opsDepsAdd', (a) =>
            this.send('ops.deps.add', {
                ...operationsParams(a),
                // The dependency's own name, which 'name' cannot carry: that
                // is the subject's.
                name: a.dependency,
                location: a.location,
                track: a.track,
            }),
        );
        reg('partcad.opsDepsRemove', (a) =>
            this.send('ops.deps.remove', { ...operationsParams(a), name: a.dependency }),
        );
        reg('partcad.opsDepsUpdate', (a) =>
            this.send('ops.deps.update', { ...operationsParams(a), names: a.names, all: a.all }),
        );
        reg('partcad.opsUsedBy', (a) =>
            this.send('ops.used_by', { ...operationsParams(a), load: a.load }, a.cancellation),
        );
        reg('partcad.opsImpact', (a) =>
            this.send(
                'ops.impact',
                { ...operationsParams(a), from: a.from, to: a.to, load: a.load, measure: a.measure, test: a.test },
                a.cancellation,
            ),
        );
        // The Qualification tabs: every test of the subtypes asked for 'pc qual
        // test' runs on one object, and with 'verify' how each came out.
        reg('partcad.qualReport', (a) =>
            this.send(
                'qual.report',
                { package: a.pkg, object: a.name, kind: a.kind, verify: a.verify, subtypes: a.subtypes },
                a.cancellation,
            ),
        );
        reg('partcad.supplyQuote', (a) =>
            this.quoted(
                'supply.quote',
                // As for 'bom' above: what the user builds is not quoted.
                { package: a.pkg, object: a.name, qos: a.qos, recursive: a.recursive, bvb: a.bvb },
                a,
            ),
        );
        // One quote of a shop asked for again, as the Quotes view shows it: gone on
        // with or retried, and with 'refresh' asked for as if it never had been.
        reg('partcad.supplyQuoteAgain', async (a) => {
            const { path: stateDir } = await resolvedStateDir();
            return askForOneAgain(
                (params) => this.send('supply.quote.request', params, a.cancellation),
                a.quote,
                { shop: a.shop, stateDir },
                a.refresh === true,
            );
        });
        // "Find in..." (see 'findIn.ts'): 'pc supply find --list', who would be
        // asked and nobody asked, and 'pc supply find --provider', whether that
        // one has it. The first is a method of its own, so that a daemon from
        // before it refuses it instead of asking them all. What nobody has is an
        // answer here and not an error ('ignore_missing'), and no Build vs Buy
        // choice is sent: the object is looked for as it is sold, whatever the
        // user decided to build.
        reg('partcad.supplyFindList', (a) =>
            this.send('supply.find.list', { objects: a.objects, json: true }, a.cancellation),
        );
        reg('partcad.supplyFind', (a) =>
            this.send(
                'supply.find',
                {
                    objects: a.objects,
                    provider: a.provider,
                    // eslint-disable-next-line @typescript-eslint/naming-convention -- the daemon's spelling.
                    ignore_missing: true,
                    json: true,
                },
                a.cancellation,
            ),
        );
        // And opening it there: 'pc supply open' and 'pc login', run here rather
        // than sent over this connection. The page opens in a browser on this
        // machine, which the daemon's need not be, and what 'pc login' saves is
        // read by a 'pc' that starts after it, not by the context this
        // connection has had since it was made.
        reg('partcad.supplyOpen', (a) => this.openInventory(a));
        reg('partcad.login', (a) => this.login(a));
        // The Analysis tabs - FEA, which lists the static, dynamic and thermal
        // scenarios, CFD and Warpage. What a part declares for each analysis is
        // configuration, read on every show to decide which apply: the
        // scenarios of every analysis, one request.
        reg('partcad.caeList', (a) => this.send('cae.list', { package: a.pkg, object: a.name }, a.cancellation));
        // Running one is one command for all of them, as one operation backs
        // every 'pc cae <analysis>' (fea, dynamic, thermal, cfd, warpage): which one is
        // asked for is an argument, not a method, and so is the scenario of it
        // ('pc cae <analysis> -f <name>'; left out, every scenario is run).
        reg('partcad.cae', (a) =>
            this.send(
                'cae.analyze',
                {
                    package: a.pkg,
                    object: a.name,
                    analysis: a.analysis,
                    scenario: a.scenario,
                    implementation: a.implementation,
                    // What the part is remade as before it is meshed: a remesh
                    // plugin's full name, or false for none; left out (undefined
                    // is not sent), the scenario's own 'remesh:'.
                    remesh: a.remesh,
                    // The point of a sweep whose model comes back; every point is answered.
                    point: a.point,
                    // 'warpage' alone: only what this run last answered.
                    stored: a.stored === true ? true : undefined,
                    // The panel has no file system in reach, so the model comes back
                    // as bytes rather than as a path on the daemon's machine.
                    inline: a.inline === true,
                    // Cut to the analysis tab's section, from the result the daemon
                    // already has; left out for the whole result.
                    section: a.section ?? undefined,
                    // The findings are drawn by the panel, so the daemon need not
                    // also print the table it prints for the CLI.
                    json: true,
                },
                a.cancellation,
            ),
        );
        reg('partcad.caeDefaults', () => this.send('cae.defaults', {}));
        // A run drawn again by an Analysis tab's controls - its field, step,
        // range or deformation, or played - from what the run left: 'pc cae
        // render', never solving it again.
        reg('partcad.caeDraw', (a) => this.send('cae.render', caeDrawRequest(a), a.cancellation));
        // The Qualification group's Multibody tab. What an object declares under
        // 'qual: sim:' is configuration, read on every show to decide whether the
        // tab applies; running one is 'pc qual test --simulation -f <name>', with the pictures
        // the plugin took of the scene sent back as bytes rather than as paths.
        reg('partcad.simulateList', (a) =>
            this.send('qual.simulations', { package: a.pkg, object: a.name, kind: a.kind }, a.cancellation),
        );
        reg('partcad.simulateRun', (a) => this.send('qual.simulate', simulateRunRequest(a), a.cancellation));
        reg('partcad.simulateDraw', (a) => this.send('qual.sim.render', simulateDrawRequest(a), a.cancellation));
        // The Design tab's 2D and Draft tabs: one object rendered to one file,
        // which comes back as bytes, since the daemon may be on another machine.
        // 'plugin' is the package that implements the file type, as 'pc render
        // -e' names one; left out, PartCAD's own renderers draw it.
        reg('partcad.renderInline', (a) => this.send('render.inline', renderInlineRequest(a), a.cancellation));
        reg('partcad.outputFormats', (a) => this.send('output.formats', outputFormatsRequest(a), a.cancellation));
        // "Save to ...": the file types of what is saved, and the file, as bytes
        // ('saveTo.ts'). One of SAVE_METHODS, and nothing written on the daemon's side.
        reg(SAVE_REQUEST_COMMAND, (a) => {
            const { method, params } = checkedSaveRequest(a);
            return this.send(method, params, a.cancellation);
        });
        reg('partcad.renderFormats', (a) => this.send('render.formats', { package: a.package }));
        // What each component of an object costs, for the 3D view's "Component
        // prices" callouts: the Buy tab's quote, shared out over the components
        // ('partcad.component_prices'). The quote goes out to the suppliers, so it
        // can be cancelled like a tab's request.
        reg('partcad.componentPrices', (a) =>
            this.quoted('supply.prices', { package: a.pkg, object: a.name, kind: a.kind }, a),
        );
        // Where each material of an object is, cluster by cluster, for the 3D
        // view's "Materials" callouts: worked out in a sandbox from the object's
        // tree ('cmf.clusters'), as close as the user configuration says one
        // cluster is, and cut to the section the view is cut to. It can take a
        // while on a large object, so it can be cancelled like a tab's request.
        // "My Shops" (see 'PartcadShops.ts'): which objects at hand are tools, and
        // what one says it is. Which of them are in a shop is kept on this machine.
        reg('partcad.toolFind', () => this.send('tool.find', {}));
        reg('partcad.toolInfo', (object) => this.send('tool.info', { object }));
        reg('partcad.materialClusters', (a) =>
            this.send(
                'cmf.clusters',
                {
                    package: a.pkg,
                    object: a.name,
                    kind: a.kind,
                    section: a.section,
                },
                a.cancellation,
            ),
        );
        // The Explorer's "Export..." saves through "Save to ..." ('saveTo.ts', and
        // 'partcad.saveRequest' above): the file comes back as bytes. Nothing asks
        // 'export.part|assembly|scene' with a path on the daemon's machine any more.
        // 'pc convert part|sketch|assembly <name> -t <type>': the object written
        // out as a file of another type, and its declaration rewritten to name
        // it. What the Details drawer's Type list and the Explorer's "Convert to"
        // menu run once the user has confirmed it (see 'convertObject.ts').
        reg('partcad.convertObject', (a) =>
            this.send('convert.object', {
                kind: a.kind,
                // eslint-disable-next-line @typescript-eslint/naming-convention
                object_name: a.name,
                package: a.pkg,
                // eslint-disable-next-line @typescript-eslint/naming-convention
                target_format: a.target,
            }),
        );
        // Refused where the package declares the name already, unless
        // `replace` (see `common/declare.ts`, which asks the user).
        reg('partcad.addPartReal', (a) =>
            this.send('add.part', {
                kind: a.kind,
                path: a.path,
                package: a.packageName,
                config: a.config,
                replace: a.replace === true,
            }),
        );
        reg('partcad.addAssemblyReal', (a) =>
            this.send('add.assembly', {
                kind: a.kind,
                path: a.path,
                package: a.packageName,
                replace: a.replace === true,
            }),
        );
        reg('partcad.addSceneReal', (a) =>
            this.send('add.scene', { kind: a.kind, path: a.path, package: a.packageName, replace: a.replace === true }),
        );
        reg('partcad.packagePath', (a) => this.send('package.path', { package: a.packageName, callback: a.callback }));
        // What a file defines, shown: something else to be on screen, so it
        // begins a mark of its own, here where it is asked for (`showMarks.ts`).
        reg('partcad.inspectFile', (path) =>
            this.send('inspect.file', marked({ path: typeof path === 'string' ? path : '' }, showMarks.begin())),
        );
        // Through the CLI, not over this connection. Checking an ASSY file is
        // the client's own work on the client's own file -- usually one the
        // editor has not saved -- so it never goes to the daemon, and it keeps
        // answering when the daemon is down or the package will not load
        // because of the very file being typed into.
        reg('partcad.lintFile', (a) => this.lintFile(typeof a === 'string' ? { path: a } : a));
        // Through the CLI for the same reason, and a stronger one: a daemon can
        // be remote, and "open this in FreeCAD" is meaningless anywhere but on
        // the machine sitting in front of the user.
        reg('partcad.openExternal', (a) => this.openExternal(typeof a === 'string' ? { path: a } : a));
        reg('partcad.testReal', (a) => this.send('test', { package: a.packageName, object: a.objectName }));
        reg('partcad.getStats', () => this.send('info', {}));
        reg('partcad.activate', () => this.send('activate', {}));
        // `pc init`, run here like `pc lint --file`; the daemon only loads what
        // it created (see `initPackage`).
        reg('partcad.initPackage', (p) => this.initPackage(typeof p === 'string' ? p : ''));
        reg('partcad.loadPackage', (p) => this.loadPackage(typeof p === 'string' ? p : ''));
        reg('partcad.refresh', () => this.send('package.refresh', {}));
        // The package's own dependencies, not the PartCAD tool: the operation
        // runs against the session's loaded context, which 'package.load'
        // established from the workspace's `partcad.packagePath`.
        reg('partcad.installPackageReal', () => this.send('install', {}));
        reg('partcad.loadPackageContents', (name) =>
            this.send('list.all', { name: typeof name === 'string' ? name : '//' }),
        );
        // Bootstrapping the Python module is meaningless for the frozen service:
        // it already carries PartCAD. Report success so the extension's install
        // flow advances straight to activation.
        reg('partcad.install', async () => this.fire('installed', undefined));
        reg('partcad.reinstall', async () => this.fire('installed', undefined));
    }
}

/**
 * The options the service is started with, `pc daemon start` and
 * `partcad-json-rpc --stdio` alike.
 *
 * `stateDir` is `partcad.internalStateDir` as read for the workspace folder the
 * service runs in: a folder may give itself a directory, and with it a daemon,
 * of its own. Throws `StateDirNotAbsolute` for one that is not an absolute path
 * -- starting without it would put the daemon, the caches and the shop
 * somewhere the user did not ask for, and say nothing.
 *
 * Exported for the test suite.
 */
export function serviceArgs(serverId: string, develIndex: boolean | undefined, stateDir: string): string[] {
    const config = vscode.workspace.getConfiguration(serverId);
    const args: string[] = [];
    const verbosity = config.get<string>('verbosity') ?? 'info';
    if (verbosity === 'debug') {
        args.push('--verbose');
    } else if (verbosity === 'error') {
        args.push('--quiet');
    }
    // No AI provider keys: the generative-AI feature was retired, the settings
    // are gone from package.json, and the service no longer accepts the flags --
    // passing them (from a stale user settings.json) would fail its argument
    // parsing and the service would not start.
    const sandbox = config.get<string>('pythonSandbox');
    if (sandbox) {
        args.push('--python-sandbox', sandbox);
    }
    if ((config.get<string>('forceUpdate') ?? 'false') === 'true') {
        args.push('--force-update');
    }
    // The daemon reads this once, at launch. Toggling the setting restarts the
    // backend (checkIfConfigurationChanged lists it), so the running daemon
    // always reflects the current value.
    if (develIndex === true) {
        args.push('--devel-index');
    }
    args.push(...stateDirArgs(stateDir));
    return args;
}

/** The environment the service is launched with. */
function serviceEnv(develIndex: boolean | undefined): NodeJS.ProcessEnv {
    const env = { ...process.env };
    // '--devel-index' is a flag, so it can ask for the development index but
    // never against it: a 'PC_DEVEL_INDEX=true' inherited from whatever started
    // VS Code would outrank an extension setting of false. The environment can
    // spell out both answers, so the setting travels through it either way --
    // when there is one. With none, the variable is left as it was, and PartCAD
    // decides (see getDevelIndexFromSetting).
    if (develIndex !== undefined) {
        env.PC_DEVEL_INDEX = develIndex ? 'true' : 'false';
    }
    return env;
}

/**
 * Run a `pc` subcommand and resolve with its stdout.
 *
 * `--no-ansi` because the progress renderer would otherwise interleave control
 * characters into the very line this parses; it also routes logging to stderr,
 * leaving stdout to the command's own output.
 */
/**
 * `pc` ran and exited with a failure. `exitCode` is its exit status when it
 * exited (execFile's `code`), and something else -- a string such as `ENOENT`
 * -- when it never ran.
 */
export class CliFailed extends Error {
    constructor(
        message: string,
        public readonly exitCode: number | string | null | undefined,
        public readonly stderr: string,
    ) {
        super(message);
    }
}

export function runCli(
    cliPath: string | undefined,
    args: string[],
    cwd: string,
    outputChannel: vscode.LogOutputChannel,
    env?: NodeJS.ProcessEnv,
    options?: { stdin?: string; allowFailure?: boolean; signal?: AbortSignal },
): Promise<string> {
    return runCliCapturing(cliPath, args, cwd, outputChannel, env, options).then((run) => run.stdout);
}

/** How a `pc` run ended: what it printed, and its exit status (or why it never ran). */
interface CliRun {
    stdout: string;
    stderr: string;
    /** The exit status, or an error code such as `ENOENT` when it never ran; null for a clean exit. */
    status: number | string | null;
}

/**
 * `runCli`, keeping standard error and the exit status for a caller that reports them.
 *
 * `onStderrLine` is called with each line of standard error as it arrives, for
 * a command that says what it is doing while it runs (`pc ide open`).
 */
function runCliCapturing(
    cliPath: string | undefined,
    args: string[],
    cwd: string,
    outputChannel: vscode.LogOutputChannel,
    env?: NodeJS.ProcessEnv,
    options?: {
        stdin?: string;
        allowFailure?: boolean;
        signal?: AbortSignal;
        onStderrLine?: (line: string) => void;
    },
): Promise<CliRun> {
    return new Promise((resolve, reject) => {
        if (!cliPath) {
            reject(new Error('no `pc` executable beside the PartCAD service'));
            return;
        }
        // No timeout: `pc ide open` runs for as long as somebody is editing. The
        // signal is what stops it -- which stops the waiting and leaves the
        // application open, since `pc ide open` starts it in a session of its own.
        const proc = cp.execFile(
            cliPath,
            ['--no-ansi', ...args],
            { cwd, env: utf8Env(env), signal: options?.signal, maxBuffer: 16 * 1024 * 1024 },
            (err, stdout, stderr) => {
                if (stderr) {
                    outputChannel.append(stderr);
                }
                if (options?.signal?.aborted) {
                    reject(new Error('stopped waiting'));
                    return;
                }
                if (err && !options?.allowFailure) {
                    reject(new CliFailed(`pc ${args.join(' ')} failed: ${err.message}: ${stderr}`, err.code, stderr));
                    return;
                }
                resolve({ stdout, stderr, status: err ? (err.code ?? err.signal ?? null) : null });
            },
        );
        const onLine = options?.onStderrLine;
        if (onLine && proc.stderr) {
            // Beside execFile's own buffering, which the callback above still gets whole.
            let partial = '';
            proc.stderr.setEncoding('utf8');
            proc.stderr.on('data', (chunk: string) => {
                const lines = (partial + chunk).split(/\r?\n/);
                partial = lines.pop() ?? '';
                for (const line of lines) {
                    onLine(line);
                }
            });
            proc.stderr.on('end', () => {
                if (partial) {
                    onLine(partial);
                }
            });
        }
        // Always closed, with the content when there is any. `pc` never prompts,
        // so a child left holding an open stdin would only ever be one that
        // cannot tell "nothing yet" from "nothing at all".
        proc.stdin?.end(options?.stdin ?? '');
    });
}

/**
 * This installation has no daemon to connect to, whatever the setting says.
 *
 * Not the same thing as a daemon that failed to start: it means `pc` answered
 * the question and the answer was "not here". The caller runs a service of its
 * own over stdio instead, which is what the user gets either way -- the daemon
 * only makes it warm and shared.
 */
class NoDaemonChannel extends Error {}

/**
 * The internal state directory is one no daemon can serve from: a socket path
 * in it would be too long, or this user's directory in it is not theirs alone.
 * Like `NoDaemonChannel`, a reason to run a service over stdio -- with the same
 * directory -- rather than none at all; unlike it, a setting the user can fix.
 */
class NoDaemonHere extends NoDaemonChannel {
    constructor(
        message: string,
        public readonly session: SessionStart,
    ) {
        super(message);
    }
}

/**
 * The exit status of `pc daemon start` when no daemon can serve from the
 * internal state directory (`partcad_utils.workspace.ENDPOINT_EXIT_STATUS`).
 */
export const NO_DAEMON_HERE_EXIT_STATUS = 3;

/**
 * Why `pc daemon start` said no daemon can serve from here, or undefined for
 * any other failure -- which is reported, not worked around.
 *
 * Exported for the test suite, for the reason `daemonEndpointIn` is.
 */
export function noDaemonHereReason(e: unknown): string | undefined {
    if (!(e instanceof CliFailed) || e.exitCode !== NO_DAEMON_HERE_EXIT_STATUS) {
        return undefined;
    }
    const said = e.stderr
        .split(/\r?\n/)
        .map((line) => line.trim().replace(/^Error:\s*/, ''))
        .filter((line) => line.length > 0);
    return said[said.length - 1] ?? 'no PartCAD daemon can serve from the internal state directory';
}

/**
 * The endpoint in `pc daemon start`'s output, or undefined if it printed none.
 *
 * It prints one line: an absolute path to a Unix socket, or a `\\.\pipe\...`
 * name on Windows. A `pc` with no daemon for this platform answers with a
 * sentence saying so instead -- on stdout, with a zero exit status -- and
 * "the first non-empty line" handed that sentence to `net.connect`, which
 * reported ENOENT about a filename made of English and left the window with no
 * backend at all. So what is printed has to look like an endpoint before it is
 * treated as one; anything else means no daemon channel here.
 *
 * Exported for the test suite: this is the parse that decides whether a
 * platform has a daemon, and it cannot be exercised from a machine that has one.
 */
export function daemonEndpointIn(stdout: string): string | undefined {
    return stdout
        .split(/\r?\n/)
        .map((line) => line.trim())
        .find((line) => /^\\\\[.?]\\pipe\\./.test(line) || (line.length > 0 && path.isAbsolute(line)));
}

/**
 * The name of the PartCAD server an endpoint leads to, or undefined for a daemon
 * of this machine.
 *
 * In a workspace given to a server (`pc remote use`), `pc daemon start` prints an
 * endpoint of this machine that leads there, named `remote-<name>`
 * (`partcad_client.daemon.forwarder_endpoint`). It is spoken to as a daemon is; the
 * name is only for saying where the work is done.
 *
 * Exported for the test suite.
 */
export function remoteNameIn(endpoint: string): string | undefined {
    return /[\\/](?:[^\\/]*-)??remote-([^\\/]+?)(?:\.socket)?$/.exec(endpoint)?.[1];
}

/** What `pc` says a session of this workspace begins with, beside where its service is. */
export interface SessionStart {
    /** Where the service answers; undefined where there is none to share. */
    endpoint?: string;
    /**
     * The configuration of the workspace, as `pc` resolved it: sent as it is, looked into
     * by nobody here, and never logged, since it can have credentials in it.
     */
    userConfig?: Record<string, unknown>;
    /** The workspace's own files it is from, there or not. */
    files: string[];
    /** What the user is to be told, once: that the repository has a server serve this workspace. */
    notice?: string;
}

/** What a `pc` from before it could be asked says. */
const NOTHING_SAID: SessionStart = { files: [] };

/** `pc`'s exit status for an option it does not know. */
const USAGE_EXIT_STATUS = 2;

/**
 * What `pc daemon start --json` printed, or undefined for what is no such answer.
 *
 * Exported for the test suite.
 */
export function sessionStartIn(stdout: string): SessionStart | undefined {
    let said: any;
    try {
        said = JSON.parse(stdout);
    } catch {
        return undefined;
    }
    if (typeof said !== 'object' || said === null || Array.isArray(said)) {
        return undefined;
    }
    const config = said.userConfig;
    return {
        endpoint: typeof said.endpoint === 'string' ? daemonEndpointIn(said.endpoint) : undefined,
        userConfig: typeof config === 'object' && config !== null && !Array.isArray(config) ? config : undefined,
        files: Array.isArray(said.files) ? said.files.filter((file: unknown) => typeof file === 'string') : [],
        notice: typeof said.notice === 'string' ? said.notice : undefined,
    };
}

/** `params` with the configuration the session begins with, where `pc` said one. Exported for the test suite. */
export function sessionParams(params: Record<string, unknown>, session: SessionStart): Record<string, unknown> {
    return session.userConfig === undefined ? params : { ...params, userConfig: session.userConfig };
}

/** How often the files of a workspace are looked at. */
const WATCH_INTERVAL_MS = 1000;

/**
 * Call `changed` once, as one of `files` is written, made or removed; what stops looking.
 *
 * Looked at rather than watched: a file that is not there yet cannot be, and one that is
 * replaced by renaming another over it is lost to a watch. Exported for the test suite.
 */
export function watchFiles(files: string[], changed: () => void, interval = WATCH_INTERVAL_MS): () => void {
    let watching = true;
    const stop = () => {
        watching = false;
        files.forEach((file) => fs.unwatchFile(file, look));
    };
    const look = (now: fs.Stats, before: fs.Stats) => {
        if (watching && (now.mtimeMs !== before.mtimeMs || now.size !== before.size || now.ino !== before.ino)) {
            stop();
            changed();
        }
    };
    files.forEach((file) => fs.watchFile(file, { interval, persistent: false }, look));
    return stop;
}

/** Say what `pc` has to tell the user of this workspace, where it has anything. */
function tellNotice(session: SessionStart): void {
    if (session.notice !== undefined) {
        writeTerminal(`WARNING: ${session.notice}\r\n`);
        void vscode.window.showWarningMessage(session.notice);
    }
}

/**
 * Ask the CLI where this workspace's daemon is, starting one if none is running, and what
 * a session of it begins with.
 *
 * Deliberately not reimplemented here. Which socket serves which workspace, and
 * whether anything is answering on it, is `partcad_client` -- a second
 * copy of those rules in TypeScript is a copy that can disagree, and a
 * disagreement means the extension quietly starting a daemon of its own beside
 * the one `pc` is using. The same goes for what the workspace is configured with.
 */
async function daemonStart(
    cliPath: string | undefined,
    args: string[],
    cwd: string,
    env: NodeJS.ProcessEnv,
    outputChannel: vscode.LogOutputChannel,
): Promise<SessionStart & { endpoint: string }> {
    const start = [...args, 'daemon', 'start'];
    const options = { allowFailure: true };
    let run = await runCliCapturing(cliPath, [...start, '--json'], cwd, outputChannel, env, options);
    let said = sessionStartIn(run.stdout);
    if (run.status === USAGE_EXIT_STATUS) {
        // A `pc` from before `--json`, beside a daemon that reads what there is itself.
        run = await runCliCapturing(cliPath, start, cwd, outputChannel, env, options);
        said = { ...NOTHING_SAID, endpoint: daemonEndpointIn(run.stdout) };
    }
    if (run.status !== null) {
        const failed = new CliFailed(`pc ${start.join(' ')} failed: ${run.stderr}`, run.status, run.stderr);
        const reason = noDaemonHereReason(failed);
        if (reason !== undefined) {
            throw new NoDaemonHere(reason, said ?? NOTHING_SAID);
        }
        throw failed;
    }
    if (said?.endpoint === undefined) {
        // Not what it did print: that can have a credential in it.
        throw new NoDaemonChannel('`pc daemon start` printed no endpoint');
    }
    return { ...said, endpoint: said.endpoint };
}

/** What a session of a service of this window's own begins with: `pc` is asked, and starts nothing. */
async function sessionConfig(
    cliPath: string | undefined,
    args: string[],
    cwd: string,
    env: NodeJS.ProcessEnv,
    outputChannel: vscode.LogOutputChannel,
): Promise<SessionStart> {
    if (!cliPath) {
        return NOTHING_SAID;
    }
    const asked = [...args, 'daemon', 'start', '--only-config', '--json'];
    const run = await runCliCapturing(cliPath, asked, cwd, outputChannel, env, { allowFailure: true });
    return (run.status === null ? sessionStartIn(run.stdout) : undefined) ?? NOTHING_SAID;
}

/** How long to keep trying an endpoint `pc` has said is being served. */
const CONNECT_TIMEOUT_MS = 10000;
const CONNECT_RETRY_MS = 100;

/** Connect failures worth trying again: the endpoint is not there *yet*. */
const CONNECT_RETRY_CODES = ['ENOENT', 'ECONNREFUSED', 'EBUSY', 'EAGAIN'];

/**
 * Connect to the daemon's endpoint, retrying while it is not there yet.
 *
 * `pc daemon start` waits for the daemon to answer before printing where it is,
 * so the first attempt normally succeeds and this costs nothing. It is for the
 * moment either side of that -- and for the difference between the two
 * transports: a POSIX daemon binds and listens before it prints, so a client
 * that arrives early simply queues, while a Windows daemon is a separate
 * process whose named pipe does not exist until it is ready, and connecting to
 * a pipe that is not there fails outright rather than waiting.
 */
async function connectEndpoint(endpoint: string): Promise<net.Socket> {
    const deadline = Date.now() + CONNECT_TIMEOUT_MS;
    for (;;) {
        try {
            return await new Promise<net.Socket>((resolve, reject) => {
                const socket = net.connect(endpoint);
                socket.once('connect', () => resolve(socket));
                socket.once('error', (e) => {
                    socket.destroy();
                    reject(e);
                });
            });
        } catch (e: any) {
            if (!CONNECT_RETRY_CODES.includes(e?.code) || Date.now() >= deadline) {
                throw e;
            }
            await new Promise((resolve) => setTimeout(resolve, CONNECT_RETRY_MS));
        }
    }
}

async function connectSocket(
    execPath: string,
    args: string[],
    globalArgs: string[],
    cwd: string,
    env: NodeJS.ProcessEnv,
    outputChannel: vscode.LogOutputChannel,
): Promise<JsonRpcBackend> {
    const cliPath = cliBeside(execPath);
    if (!cliPath) {
        // Where the daemon is, and whether one is running, is `pc`'s to answer
        // -- the extension deliberately keeps no second copy of those rules. No
        // `pc` is therefore not a broken daemon but no daemon channel at all,
        // and the service beside it still serves this window perfectly well
        // over stdio.
        throw new NoDaemonChannel(`there is no \`pc\` beside ${execPath} to ask where the daemon is`);
    }
    const session = await daemonStart(cliPath, args, cwd, env, outputChannel);
    const socketPath = session.endpoint;
    tellNotice(session);
    traceInfo(`PartCAD service: connecting to daemon at ${socketPath}`);
    const remote = remoteNameIn(socketPath);
    if (remote !== undefined) {
        // The one thing the window says of it: what is shown is that server's copy
        // of the workspace, and an edit made here is not in it until it is synced.
        writeTerminal(
            `INFO: This workspace is served by the PartCAD server '${remote}': PartCAD reads the files there, ` +
                `not the ones open here ("pc remote status" says more).\r\n`,
        );
    }
    const socket = await connectEndpoint(socketPath);
    // vscode-jsonrpc's framing, with the files a message carries read as bytes
    // rather than as base64 (see 'framing.ts').
    const connection = createMessageConnection(
        new AttachmentMessageReader(socket),
        new AttachmentMessageWriter(socket),
    );
    return new JsonRpcBackend(
        connection,
        () => {
            socket.destroy();
        },
        outputChannel,
        { cliPath, cwd, sharedDaemon: true, globalArgs, session },
    );
}

/** How long to wait for a terminated service process to actually be gone. */
const TERMINATE_TIMEOUT_MS = 5000;

/**
 * Stop the private service process, and everything it started.
 *
 * `kill()` signals the process itself, which is the whole story on POSIX: the
 * service and the sandboxed runtimes it launched share a process group and go
 * down together. Windows has no such group -- the children of a terminated
 * process keep running, and they keep the bundle directory open, which is the
 * one thing that makes replacing it fail there -- so the tree is taken down by
 * pid instead. `taskkill` is part of Windows; a machine without it, or a
 * process that has already exited, falls through to `kill()`.
 */
async function terminate(proc: cp.ChildProcess): Promise<void> {
    if (proc.exitCode !== null || proc.signalCode !== null) {
        return;
    }
    let timer: ReturnType<typeof setTimeout> | undefined;
    const exited = new Promise<void>((resolve) => {
        proc.once('exit', () => resolve());
        // Waiting is not the same as waiting forever: a service wedged in a
        // signal handler must not hold up the window's shutdown.
        timer = setTimeout(resolve, TERMINATE_TIMEOUT_MS);
    });
    let killed = false;
    if (process.platform === 'win32' && proc.pid !== undefined) {
        killed = await new Promise<boolean>((resolve) => {
            cp.execFile('taskkill', ['/pid', String(proc.pid), '/t', '/f'], (err) => resolve(!err));
        });
    }
    if (!killed) {
        try {
            proc.kill();
        } catch {
            // Already gone.
        }
    }
    await exited;
    if (timer !== undefined) {
        clearTimeout(timer);
    }
}

function connectStdio(
    execPath: string,
    args: string[],
    globalArgs: string[],
    cwd: string,
    env: NodeJS.ProcessEnv,
    outputChannel: vscode.LogOutputChannel,
    session: SessionStart,
): JsonRpcBackend {
    traceInfo(`PartCAD service: launching ${execPath} --stdio`);
    const proc = cp.spawn(execPath, ['--stdio', ...args], {
        cwd,
        env: utf8Env(env),
    }) as cp.ChildProcessWithoutNullStreams;
    proc.stderr.on('data', (d: Buffer) => outputChannel.append(d.toString()));
    // Without an 'error' listener, a failed launch (ENOENT/EACCES) is emitted
    // asynchronously as an uncaught exception in the extension host rather than
    // a logged failure. 'exit' covers the service dying after a successful spawn.
    proc.on('error', (err: Error) => {
        traceError(`PartCAD service: failed to launch ${execPath}: ${err.message}`);
        outputChannel.appendLine(`PartCAD service failed to launch: ${err.message}`);
    });
    proc.on('exit', (code: number | null, signal: NodeJS.Signals | null) => {
        traceInfo(`PartCAD service exited (code=${code}, signal=${signal})`);
    });
    const connection = createMessageConnection(
        new AttachmentMessageReader(proc.stdout),
        new AttachmentMessageWriter(proc.stdin),
    );
    return new JsonRpcBackend(
        connection,
        () => terminate(proc),
        outputChannel,
        // A private service process, so `pc daemon stop` must not be used on it
        // -- but `pc lint --file` still is: it acts on a file, not on a daemon.
        { cliPath: cliBeside(execPath), cwd, globalArgs, session },
    );
}

/**
 * Tell the user, in the `PartCAD` terminal view, that there is no backend.
 *
 * It lists where `resolveServicePath` looked, because the common way to arrive
 * here with PartCAD *installed* is a Python environment the extension host
 * cannot see: `pip install partcad` puts `partcad-json-rpc` in the environment's
 * `bin`/`Scripts`, and that directory is on PATH only inside an activated shell.
 * The extension host inherits the PATH of whatever launched VS Code -- a desktop
 * launcher, the Dock, an unactivated shell -- so the last of the five lookups
 * misses an installation the user can run by hand in the integrated terminal.
 * Naming `partcad.servicePath` beside the list is the fix that always works.
 */
function reportNoService(context: vscode.ExtensionContext, serverId: string): void {
    const searched: string[] = [];
    resolveServicePath(context, serverId, searched);

    const lines = [
        'ERROR: No PartCAD service (partcad-json-rpc) is available.',
        'ERROR: Until there is one, this window has no package tree, no viewer and no checking.',
        'ERROR: Looked for it in:',
        ...searched.map((where) => `ERROR:   - ${where}`),
        'ERROR: Run "Restart PartCAD" to be asked again, and either download it or choose',
        'ERROR: "Find installed PartCAD" and point at the environment it is installed in.',
        'ERROR: If it is already installed and was not found, VS Code very likely cannot see that',
        'ERROR: environment: the PATH above is the one VS Code was started with, not the one an',
        `ERROR: activated terminal has. \`${locateCommand()} partcad-json-rpc\` in a terminal where PartCAD`,
        'ERROR: works prints the path to point at (or to put in the "partcad.servicePath" setting).',
    ];
    writeTerminal(
        lines.map((line) => `${line}\r\n`).join(''),
        'No PartCAD service is available, so this window has no package tree, no viewer and no checking.',
    );
}

/**
 * Whether this extension host has asked a daemon about the debugger yet.
 *
 * Once only: after that, every daemon this host reaches is one it started
 * itself, with `PC_DEBUGPY` in its environment -- or one the user restarted on
 * purpose.
 */
let debugChecked = false;

/**
 * Connect to the workspace daemon, first replacing it with one attached to the
 * debugger when this is a debug session and the daemon is this checkout's (see
 * `debug.ts`).
 */
async function connectDaemon(
    checkout: string | undefined,
    execPath: string,
    args: string[],
    globalArgs: string[],
    cwd: string,
    env: NodeJS.ProcessEnv,
    outputChannel: vscode.LogOutputChannel,
): Promise<JsonRpcBackend> {
    const backend = await connectSocket(execPath, args, globalArgs, cwd, env, outputChannel);
    if (!checkout || debugChecked) {
        return backend;
    }
    debugChecked = true;
    const status = await backend.debugStatus();
    if (!needsReplacing(status, checkout)) {
        traceInfo(
            status?.debugger
                ? `PartCAD: daemon ${status.pid} is attached to the debugger`
                : `PartCAD: daemon ${status?.pid ?? '?'} runs ${status?.source ?? 'an unknown build'}, ` +
                      `not ${checkout}; leaving it alone, so its Python is not debugged`,
        );
        return backend;
    }
    traceInfo(`PartCAD: daemon ${status?.pid} is not attached to the debugger; replacing it`);
    try {
        await backend.stopDaemon();
        await backend.stop();
        const replacement = await connectSocket(execPath, args, globalArgs, cwd, env, outputChannel);
        // Checked, not assumed: the old daemon may not have gone (a stop whose
        // answer was lost closes only the connection), or the new one may not
        // have reached the listener. Either way the window keeps a working
        // PartCAD - a debug session that cannot attach is still one to use -
        // and the next connection asks again.
        const replaced = await replacement.debugStatus();
        if (replaced?.debugger !== true) {
            debugChecked = false;
            traceError(
                `PartCAD: daemon ${replaced?.pid ?? '?'} is not attached to the debugger either; ` +
                    'its Python is not debugged. "Restart PartCAD" tries again.',
            );
        }
        return replacement;
    } catch (e) {
        // Asked again on the next connection - "Restart PartCAD" - rather than
        // leaving the rest of the session on a daemon nobody can debug.
        debugChecked = false;
        throw e;
    }
}

/**
 * The `pc` the last start of the backend found, and the directory it ran it in:
 * for what is asked of this machine's PartCAD rather than of a daemon.
 */
let localCli: { cliPath: string | undefined; cwd: string } | undefined;

/**
 * Where the backend that is starting keeps its data (see `stateDir.ts`).
 *
 * The setting, when there is one: it is passed as `--internal-state-dir`, which
 * outranks everything else, and what is asked is which shop there is in use.
 * Otherwise `pc` says,
 * with the environment the service starts with -- a `PC_INTERNAL_STATE_DIR`
 * VS Code inherited is one the daemon inherits too. Only a `pc` that cannot
 * answer (none beside the service, or one from before the question existed)
 * leaves `~/.partcad`, which is where such a PartCAD keeps everything anyway.
 */
async function askStateDir(
    cliPath: string | undefined,
    stated: string,
    cwd: string,
    env: NodeJS.ProcessEnv,
    outputChannel: vscode.LogOutputChannel,
): Promise<ResolvedStateDir> {
    const said: ResolvedStateDir | undefined = stated ? { path: stated, origin: 'flag' } : undefined;
    try {
        const stdout = await runCli(
            cliPath,
            [...stateDirArgs(stated), 'system', 'get', 'internal-state-dir', '--json'],
            cwd,
            outputChannel,
            env,
        );
        const answer = parseStateDirReport(stdout);
        if (answer) {
            traceInfo(`PartCAD keeps its data in ${answer.path} (${answer.origin})`);
            // Where the setting says, whatever 'pc' makes of it; which shop there is 'pc''s to say.
            return said ? { ...said, ...(answer.shop ? { shop: answer.shop } : {}) } : answer;
        }
        throw new Error(`it printed ${JSON.stringify(stdout.trim())}`);
    } catch (e) {
        if (said) {
            return said;
        }
        const fallback = fallbackStateDir();
        traceError(`PartCAD: could not ask \`pc\` where its data is (${e}); using ${fallback.path}`);
        return fallback;
    }
}

/**
 * Make `directory` the internal state directory of every PartCAD client of this
 * user: `pc system set internal-state-dir`, which writes it to
 * `~/.partcad/config.yaml`, stops the daemons in the old one and copies the
 * shop across. Resolves with what it printed.
 *
 * Without `--internal-state-dir`, even where the setting gives one: this is
 * the default being changed, and the old directory is the default's, whatever
 * this window was started with.
 */
export async function setDefaultStateDir(directory: string, outputChannel: vscode.LogOutputChannel): Promise<string> {
    if (!localCli?.cliPath) {
        throw new Error('there is no `pc` beside the PartCAD service to change it with');
    }
    return (
        await runCli(localCli.cliPath, ['system', 'set', 'internal-state-dir', directory], localCli.cwd, outputChannel)
    ).trim();
}

/**
 * (Re)start the configured backend. Returns undefined if it could not start;
 * when the user declines the service download, the backend setting is switched
 * to "python" (which re-triggers startup through the configuration-change path).
 */
export async function restartBackend(
    serverId: string,
    _serverName: string,
    outputChannel: vscode.LogOutputChannel,
    context: vscode.ExtensionContext,
    existing: PartcadBackend | undefined,
): Promise<PartcadBackend | undefined> {
    if (existing) {
        try {
            await existing.stop();
        } catch (e) {
            traceError(`Failed to stop the previous backend: ${e}`);
        }
    }
    // Being debugged from a checkout: its own service, so that its breakpoints
    // are the code that runs. Anything else falls through to the usual search.
    const checkout = debugCheckout(context);
    const checkoutExec = checkout ? checkoutService(checkout) : undefined;
    if (checkout) {
        traceInfo(
            checkoutExec
                ? `PartCAD: debugging; using the checkout's service ${checkoutExec}`
                : `PartCAD: debugging, but ${checkout} has no .venv service; run \`poetry install\` there`,
        );
    }
    const resolution: ServiceResolution = checkoutExec
        ? { kind: 'ready', execPath: checkoutExec }
        : await ensureServiceExecutable(context, serverId);
    // The tools directory only exists once something is installed, and this is
    // where a first install happens: `ensureServiceExecutable` downloads the
    // bundle when there is none. Activation already ran and found nothing, so
    // without this a user who accepts the download prompt gets a working PartCAD
    // and a terminal with no `pc` in it until the next window. Refresh here, not
    // only after `updateServiceBundle`, which covers upgrades and not first
    // installs.
    refreshToolsPath(context, serverId);
    // What the Explorer's welcome view says when there is nothing to connect to.
    // Set from here because this is the only place that can tell "no service" apart
    // from "a service that has not answered yet", and the two used to look the
    // same in that view: it said "being initialized" indefinitely.
    await vscode.commands.executeCommand('setContext', 'partcad.serviceMissing', resolution.kind === 'none');
    if (resolution.kind === 'restarting') {
        // "Find installed PartCAD": the chosen environment went into
        // `partcad.servicePath`, and that change reaches the configuration
        // handler, which restarts. Standing down here is what keeps that the
        // only start -- nothing serialises two of them.
        traceInfo('PartCAD: service path set to a local Python environment; the configuration change restarts.');
        return undefined;
    }
    if (resolution.kind === 'none') {
        // Declining used to fall back to the Python backend. There is nothing to
        // fall back to now, and nothing to invent: the user has told us not to
        // download and not to point at an installation, so the honest outcome is
        // no backend and a message saying how to supply one.
        //
        // Said in the terminal view as well as the log. Without a backend the
        // window is inert -- no package tree, no viewer, no lint -- and the
        // output channel this used to go to alone is not open by default, so the
        // failure looked like nothing happening at all.
        traceInfo('PartCAD: no PartCAD service available; install one with `pip install partcad`.');
        reportNoService(context, serverId);
        return undefined;
    }
    const execPath = resolution.execPath;
    const folder = vscode.workspace.workspaceFolders?.[0];
    const cwd = folder?.uri.fsPath ?? process.cwd();
    const develIndex = getDevelIndexFromSetting(serverId, context.extensionMode !== vscode.ExtensionMode.Production);
    const env = serviceEnv(develIndex);
    const cliPath = cliBeside(execPath);
    localCli = { cliPath, cwd };
    const statedStateDir = getInternalStateDirFromSetting(serverId, folder?.uri);
    let args: string[];
    let globalArgs: string[];
    try {
        args = serviceArgs(serverId, develIndex, statedStateDir);
        globalArgs = stateDirArgs(statedStateDir);
    } catch (e) {
        if (!(e instanceof StateDirNotAbsolute)) {
            throw e;
        }
        setStateDirResolution(Promise.resolve(fallbackStateDir()));
        traceError(`PartCAD: ${e.message}`);
        writeTerminal(`ERROR: ${e.message}\r\n`, e.message);
        return undefined;
    }
    setStateDirResolution(askStateDir(cliPath, statedStateDir, cwd, env, outputChannel));
    try {
        if (getServiceChannelFromSetting(serverId) === 'stdio') {
            const session = await sessionConfig(cliPath, args, cwd, env, outputChannel);
            return connectStdio(execPath, args, globalArgs, cwd, env, outputChannel, session);
        }
        return await connectDaemon(checkout, execPath, args, globalArgs, cwd, env, outputChannel);
    } catch (e) {
        if (e instanceof NoDaemonChannel) {
            // The installation has no daemon for this platform. That is a
            // reason to run the service a different way, not a reason to leave
            // the window with no PartCAD in it: everything works over stdio,
            // just per-window and cold. Said out loud, because a user who set
            // `partcad.serviceChannel` to "socket" is entitled to know they did
            // not get it.
            traceInfo(`PartCAD: ${e.message}; running a dedicated service over stdio instead`);
            writeTerminal(
                (e instanceof NoDaemonHere
                    ? 'WARNING: No PartCAD daemon can serve from the data folder, so this window runs a service of ' +
                      'its own, which keeps nothing warm. Choose another folder with "PartCAD: Change Data Folder" ' +
                      'to have one.\r\n'
                    : `WARNING: This PartCAD has no daemon to share, so this window runs a service of its own.\r\n`) +
                    `WARNING: ${e.message}\r\n`,
            );
            const session = e instanceof NoDaemonHere ? e.session : NOTHING_SAID;
            return connectStdio(execPath, args, globalArgs, cwd, env, outputChannel, session);
        }
        // Invisible for the same reason as the case above: this leaves the
        // window with no backend, and the output channel is not open.
        traceError(`Failed to start the PartCAD service: ${e}`);
        writeTerminal(
            `ERROR: Failed to start the PartCAD service at ${execPath}\r\n` +
                `ERROR: ${e}\r\n` +
                'ERROR: Run "Restart PartCAD" to try again.\r\n',
            'The PartCAD service failed to start.',
        );
        return undefined;
    }
}
