//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Where PartCAD keeps its data, said once and changed on request.
//
// The sandboxes and caches PartCAD builds parts with grow to tens of gigabytes,
// and by default they go to `~/.partcad` -- which on many machines is a home
// directory on a small disk, or under a quota. Nothing about that is visible
// until the disk fills. So the first time this installation starts a PartCAD
// that is using that default -- nobody chose it: not `partcad.internalStateDir`,
// not `PC_INTERNAL_STATE_DIR`, not an installer or `pc system set
// internal-state-dir` -- the user is told where the data goes and how much room
// there is, and offered somewhere else.
//
// Somewhere else is the default for every PartCAD client of this user, the CLI
// and other windows included, rather than a setting of this extension's: data
// the editor put on a big disk and a terminal's `pc` put back in `~/.partcad`
// would be two copies of everything, and two daemons per workspace. So choosing
// runs `pc system set internal-state-dir`, which writes the configuration,
// stops the daemons in the old folder and copies the garage across; then the
// backend starts again, in the new one. "PartCAD: Change Data Folder..." runs
// the same steps any time later.
//

import * as path from 'path';
import * as vscode from 'vscode';

import { traceError } from './common/log/logging';
import { getInternalStateDirFromSetting } from './common/settings';
import { freeBytes, gigabytes, resolvedStateDir } from './common/stateDir';

/** The `globalState` key saying the notice has been shown on this installation. */
export const DATA_FOLDER_OFFERED_KEY = 'partcad.dataFolderOffered';

export const KEEP = 'Keep';
export const CHOOSE_FOLDER = 'Choose Folder…';
const OPEN_SETTING = 'Open Setting';

/** What the notice says: the folder, the room left on its disk where that is known, and why it matters. */
export function dataFolderNotice(directory: string, free: number | undefined): string {
    const room = free === undefined ? '' : ` (${gigabytes(free)} GB free)`;
    return `PartCAD keeps sandboxes and caches in ${directory}${room}; they can grow to tens of GB.`;
}

/**
 * Whether to show the notice: nothing chose the folder, it has not been shown
 * on this installation, and `partcad.showNotifications` lets an information
 * message through. Not shown is not "shown": with notifications turned back on,
 * it is.
 */
export function offersDataFolder(state: {
    stated: string;
    origin: string;
    offered: boolean;
    notifications: string;
}): boolean {
    return !state.stated && state.origin === 'default' && !state.offered && state.notifications === 'always';
}

/**
 * The one line of a failed `pc` worth showing in a notification: its last
 * error, without the time and logger the log line carries. The rest is in the
 * output channel already.
 */
export function failureOf(error: unknown): string {
    const text = `${(error as { message?: unknown })?.message ?? error}`;
    const lines = text
        .split(/\r?\n/)
        .map((line) => line.trim().replace(/^\d{4}-\d\d-\d\dT\S+\s+/, ''))
        .filter((line) => line && !line.startsWith('DONE:'));
    const line = [...lines].reverse().find((l) => /^(ERROR:|Error:)/.test(l)) ?? lines[lines.length - 1] ?? text;
    return line.replace(/^ERROR:(?:[\w.]+:)?\s*/, '').replace(/^Error:\s*/, '');
}

/** What changing the folder needs from the window it is changed in. */
export interface DataFolderSteps {
    /**
     * Let go of the service: `pc system set internal-state-dir` stops the
     * daemons in the old folder, and this window's connection closing then is
     * expected rather than something to reconnect after.
     */
    stop(): Promise<void>;
    /** `pc system set internal-state-dir <directory>`, resolving with what it printed. */
    set(directory: string): Promise<string>;
    /** Start the backend again, which then uses the new folder. */
    restart(): Promise<void>;
}

/**
 * Ask for a folder, make it the default, and start again in it.
 *
 * The backend is started again whatever `pc` answered: it was let go of before
 * asking, and a refusal leaves the old folder in place, which is where it
 * starts.
 */
export async function changeDataFolder(serverId: string, steps: DataFolderSteps): Promise<void> {
    const current = (await resolvedStateDir()).path;
    const picked = await vscode.window.showOpenDialog({
        canSelectFiles: false,
        canSelectFolders: true,
        canSelectMany: false,
        defaultUri: vscode.Uri.file(path.dirname(current)),
        openLabel: 'Keep PartCAD Data Here',
        title: `Where PartCAD keeps sandboxes, caches and its daemons (now ${current})`,
    });
    const directory = picked?.[0]?.fsPath;
    if (!directory) {
        return;
    }
    await steps.stop();
    try {
        const said = (await steps.set(directory)).split(/\r?\n/).join(' ').trim();
        const done = said || `PartCAD keeps its data in ${directory} from now on.`;
        const stated = getInternalStateDirFromSetting(serverId, vscode.workspace.workspaceFolders?.[0]?.uri);
        if (stated) {
            // The default moved, and this window does not follow it: its
            // setting outranks every default. Said, rather than left for the
            // user to find out from where the next cache goes.
            void vscode.window
                .showInformationMessage(
                    `${done} This window goes on using ${stated}, which the setting ` +
                        '"partcad.internalStateDir" names; clear it to use the new default.',
                    OPEN_SETTING,
                )
                .then((answer) => {
                    if (answer === OPEN_SETTING) {
                        void vscode.commands.executeCommand(
                            'workbench.action.openSettings',
                            'partcad.internalStateDir',
                        );
                    }
                });
        } else {
            void vscode.window.showInformationMessage(done);
        }
    } catch (e) {
        traceError(`PartCAD: changing the data folder to ${directory} failed: ${e}`);
        void vscode.window.showErrorMessage(`PartCAD could not keep its data in ${directory}: ${failureOf(e)}`);
    } finally {
        await steps.restart();
    }
}

/** Whether a notice is on its way already: two backend starts in a row would otherwise both offer. */
let offering = false;

/**
 * Show the notice, if this is the time: once per installation, after a backend
 * start that found PartCAD using its default folder.
 */
export async function offerDataFolder(
    context: vscode.ExtensionContext,
    serverId: string,
    change: () => Promise<void>,
): Promise<void> {
    if (offering || context.globalState.get<boolean>(DATA_FOLDER_OFFERED_KEY)) {
        return;
    }
    offering = true;
    try {
        const answer = await resolvedStateDir();
        const config = vscode.workspace.getConfiguration(serverId);
        const show = offersDataFolder({
            stated: getInternalStateDirFromSetting(serverId, vscode.workspace.workspaceFolders?.[0]?.uri),
            origin: answer.origin,
            offered: context.globalState.get<boolean>(DATA_FOLDER_OFFERED_KEY) === true,
            notifications: config.get<string>('showNotifications') ?? 'always',
        });
        if (!show) {
            return;
        }
        await context.globalState.update(DATA_FOLDER_OFFERED_KEY, true);
        const notice = dataFolderNotice(answer.path, await freeBytes(answer.path));
        if ((await vscode.window.showInformationMessage(notice, KEEP, CHOOSE_FOLDER)) === CHOOSE_FOLDER) {
            await change();
        }
    } finally {
        offering = false;
    }
}
