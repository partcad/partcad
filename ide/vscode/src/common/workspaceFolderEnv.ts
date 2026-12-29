//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Which folder this window has open, told to `pc init`.
//
// `pc init` writes the agents' MCP configuration, the skills and the "Render"
// command into the folder an editor opens, because that is the only place an
// editor or agent reads them from -- and it has no way of its own to know which
// folder that is. The git repository's root is a guess, and wrong whenever the
// window opened a folder of repositories, or a folder inside one. The extension
// knows, so it says:
//
// * to the terminals of each workspace folder, as `PARTCAD_WORKSPACE_FOLDER`,
//   through a collection scoped to that folder. VS Code applies a scoped
//   collection to a terminal whose starting directory is in the folder (or,
//   when it has none, the last active folder), so in a multi-root workspace each
//   folder's terminals get their own. A terminal keeps the value wherever it
//   `cd`s to, which is why `pc init` uses it only for a package inside it
//   (`partcad.launch_config.choose_editor_folder`);
// * to the `pc init` that "Init package" runs (`initInvocation`): the folder the
//   new package is in. Creating a package is the client's work -- it writes
//   files on this machine, beside the package and into the folder this window
//   has open -- so it is `pc init`, run here like `pc lint --file`, and the
//   daemon is only asked to load what was created.
//
// Unlike the PATH in `terminalPath.ts` this does not depend on
// `partcad.addToolsToTerminalPath`: it states a fact about the window, and
// whichever `pc` a terminal runs -- the extension's, or one the user installed
// -- is told it.
//
// The same collections carry `PC_INTERNAL_STATE_DIR` where
// `partcad.internalStateDir` is set, for the same reason and per folder for the
// same reason again: the setting may be given per workspace folder, and a `pc`
// typed into a folder's terminal has to reach the daemon, the caches and the
// shop the editor uses for that folder. Nothing is set where the setting is
// empty, which leaves the terminal's `pc` to PartCAD's own default -- the one
// the editor's backend gets too. And `PC_SHOP`, where `partcad.shop` says which
// shop this window works in ("My Shops" sets it): what is chosen there is what
// `pc manuf`, `pc cae` and `pc design cam` in its terminals work with as well.
//

import * as path from 'path';
import * as vscode from 'vscode';

import { getInternalStateDirFromSetting, getShopFromSetting } from './settings';
import { aliasProblem } from './shops';
import { SHOP_ENV, STATE_DIR_ENV, stateDirEnvValue } from './stateDir';

/**
 * The variable. Kept in step with `WORKSPACE_FOLDER_ENV` in
 * `src/partcad_utils/agent_config.py`, which is what reads it.
 */
export const WORKSPACE_FOLDER_ENV = 'PARTCAD_WORKSPACE_FOLDER';

/** What a folder's terminals are told: its path on disk, or nothing for a folder that is not on disk. */
export function workspaceFolderValue(folder: { uri: { scheme: string; fsPath: string } }): string | undefined {
    return folder.uri.scheme === 'file' ? folder.uri.fsPath : undefined;
}

/** `partcad.internalStateDir` as a folder's terminals read it: the folder's own value, or the window's. */
export function stateDirSettingOf(folder: vscode.WorkspaceFolder): string {
    return getInternalStateDirFromSetting('partcad', folder.uri);
}

/** `partcad.shop` as a folder's terminals read it: an alias a shop can have, or nothing. */
export function shopSettingOf(folder: vscode.WorkspaceFolder): string | undefined {
    const alias = getShopFromSetting('partcad', folder.uri);
    return alias === undefined || aliasProblem(alias) ? undefined : alias;
}

/**
 * Set the variables on the terminals of each folder in `added`, and take them
 * off those of each folder in `removed`.
 *
 * `getScoped` returns a collection of its own for each folder, which another
 * folder's does not touch. The window-wide collection's `clear()` would: with no
 * scope it empties every scope, which is why `refreshToolsPath` deletes the
 * variables it owns instead.
 *
 * `stateDirOf` and `shopOf` are `stateDirSettingOf` and `shopSettingOf`,
 * parameters so that a test need not write settings.
 */
export function advertiseWorkspaceFolders(
    collection: vscode.GlobalEnvironmentVariableCollection,
    added: readonly vscode.WorkspaceFolder[],
    removed: readonly vscode.WorkspaceFolder[] = [],
    stateDirOf: (folder: vscode.WorkspaceFolder) => string = stateDirSettingOf,
    shopOf: (folder: vscode.WorkspaceFolder) => string | undefined = shopSettingOf,
): void {
    for (const folder of removed) {
        collection.getScoped({ workspaceFolder: folder }).clear();
    }
    for (const folder of added) {
        const scoped = collection.getScoped({ workspaceFolder: folder });
        const value = workspaceFolderValue(folder);
        if (value === undefined) {
            scoped.delete(WORKSPACE_FOLDER_ENV);
        } else {
            scoped.replace(WORKSPACE_FOLDER_ENV, value, { applyAtProcessCreation: true });
        }
        // A relative setting is not passed on: the backend refuses to start
        // with one and says why, and a terminal handed it would resolve it
        // against wherever it happened to be.
        const stateDir = stateDirEnvValue(stateDirOf(folder));
        if (stateDir === undefined) {
            scoped.delete(STATE_DIR_ENV);
        } else {
            scoped.replace(STATE_DIR_ENV, stateDir, { applyAtProcessCreation: true });
        }
        const shop = shopOf(folder);
        if (shop === undefined) {
            scoped.delete(SHOP_ENV);
        } else {
            scoped.replace(SHOP_ENV, shop, { applyAtProcessCreation: true });
        }
        scoped.description =
            [
                ...(value === undefined ? [] : ['Tells `pc init` which folder this window has open']),
                ...(stateDir === undefined ? [] : [`Tells \`pc\` to keep PartCAD's data in ${stateDir}`]),
                ...(shop === undefined ? [] : [`Tells \`pc\` to work in the shop '${shop}'`]),
            ].join('; ') || undefined;
    }
}

/**
 * Advertise every workspace folder now, each one added or removed later, and
 * all of them again when `partcad.internalStateDir` or `partcad.shop` changes.
 */
export function registerWorkspaceFolderVariable(context: vscode.ExtensionContext): void {
    const collection = context.environmentVariableCollection;
    advertiseWorkspaceFolders(collection, vscode.workspace.workspaceFolders ?? []);
    context.subscriptions.push(
        vscode.workspace.onDidChangeWorkspaceFolders((event) =>
            advertiseWorkspaceFolders(collection, event.added, event.removed),
        ),
        vscode.workspace.onDidChangeConfiguration((event) => {
            if (event.affectsConfiguration('partcad.internalStateDir') || event.affectsConfiguration('partcad.shop')) {
                advertiseWorkspaceFolders(collection, vscode.workspace.workspaceFolders ?? []);
            }
        }),
    );
}

/** The workspace folder holding `fsPath`, as "Init package" tells `pc init`; undefined when none does. */
export function workspaceFolderOf(fsPath: string): string | undefined {
    if (!fsPath) {
        return undefined;
    }
    const folder = vscode.workspace.getWorkspaceFolder(vscode.Uri.file(fsPath));
    return folder ? workspaceFolderValue(folder) : undefined;
}

/** What "Init package" runs: `pc -p <directory> init`, with the folder the package is in. */
export interface InitInvocation {
    /** The directory the package is created in, and `pc init` is run in. */
    directory: string;
    /** The arguments after `pc --no-ansi`. */
    args: string[];
    /** What to add to the environment: `PARTCAD_WORKSPACE_FOLDER`, where the directory is in a workspace folder. */
    env: Record<string, string>;
}

/**
 * How to create a package at `packagePath` -- a directory, or the `partcad.yaml`
 * to create in one -- with `pc init`.
 *
 * `-p` names the directory rather than the file, because `pc` takes `-p` to be a
 * path that exists. `folderOf` is `workspaceFolderOf`, a parameter so that a
 * test need not have the folder open.
 */
export function initInvocation(
    packagePath: string,
    fallback: string,
    folderOf: (fsPath: string) => string | undefined = workspaceFolderOf,
): InitInvocation {
    const target = packagePath || fallback;
    const directory = /\.ya?ml$/i.test(target) ? path.dirname(target) : target;
    const folder = folderOf(directory);
    return {
        directory,
        args: ['-p', directory, 'init'],
        env: folder ? { [WORKSPACE_FOLDER_ENV]: folder } : {},
    };
}
