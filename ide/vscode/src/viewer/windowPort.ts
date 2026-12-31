//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The port this window's Digital Thread listens on, told to every PartCAD this
// window starts (#1150).
//
// A window listens on PARTCAD_IDE_PORT (9137) when it is free, and on a free
// loopback port of its own when another window holds it
// (`PartcadViewerServer.start`). Either way, what the window starts has to show
// *there*, and not wherever the protocol's constant points:
//
// * the terminals and tasks, through PARTCAD_IDE_PORT in the window's
//   environment variable collection. A `pc` in them shows in-process to that
//   port, or tells the daemon it (`viewer.port`);
// * the stdio service, through PARTCAD_IDE_PORT in its environment;
// * every connection to a service, the daemon's above all, with `viewer.port`.
//   The daemon serves every window of its workspace and outlives them, so its
//   environment says nothing about which window a request came from: the
//   connection says it instead, and what its requests show goes there.
//
// `pc daemon start` is not given the variable: the daemon would keep the port of
// whichever window started it as its own, and show there for a `pc` that says
// nothing -- one in a shell no window started -- after that window has gone.
//

import * as vscode from 'vscode';

/** The variable both ends read ('listenPort', and `_port()` in `partcad_ide_client/client.py`). */
export const VIEWER_PORT_ENV = 'PARTCAD_IDE_PORT';

/** How a connection says where its window listens; see `transport/connection.py`. */
export const VIEWER_PORT_METHOD = 'viewer.port';

let bound: number | undefined;

/** Say which port this window listens on; undefined for none. */
export function setWindowViewerPort(port: number | undefined): void {
    bound = port;
}

/** The port this window listens on, or undefined while it listens on none. */
export function windowViewerPort(): number | undefined {
    return bound;
}

/** 'env' with PARTCAD_IDE_PORT set to 'port', where there is one; 'env' as it is otherwise. */
export function withViewerPort(
    env: NodeJS.ProcessEnv,
    port: number | undefined = windowViewerPort(),
): NodeJS.ProcessEnv {
    return port === undefined ? env : { ...env, [VIEWER_PORT_ENV]: String(port) };
}

/** What can be asked something: a JSON-RPC connection, as far as `tellViewerPort` needs one. */
export interface Asks {
    sendRequest(method: string, params: unknown): Thenable<unknown>;
}

/**
 * Tell a service's connection where this window listens, for what its requests
 * show to go there; undefined, and nothing said, where it listens nowhere.
 */
export function tellViewerPort(
    connection: Asks,
    port: number | undefined = windowViewerPort(),
): Thenable<unknown> | undefined {
    return port === undefined ? undefined : connection.sendRequest(VIEWER_PORT_METHOD, { port });
}

/**
 * Put the port in this window's terminals, or take it out where there is none.
 *
 * Not persisted: restored into the next window before the extension runs, it
 * would name this window's port, which by then may be another window's or
 * nobody's.
 */
export function advertiseViewerPort(
    collection: vscode.GlobalEnvironmentVariableCollection,
    port: number | undefined = windowViewerPort(),
): void {
    collection.persistent = false;
    if (port === undefined) {
        collection.delete(VIEWER_PORT_ENV);
    } else {
        collection.replace(VIEWER_PORT_ENV, String(port), { applyAtProcessCreation: true });
    }
}
