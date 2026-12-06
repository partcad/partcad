//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Changing a part's type from the Inspector: asked, converted, and the part
// read again as it now is.
//
// What can go wrong for each pair of types is `partConversions.ts`'s; this is
// the sequence around it. The conversion is the daemon's `convert.object`, which
// rewrites the package's `partcad.yaml` and reloads it, so the package's
// contents are asked for again afterwards -- the Explorer's row and the
// Inspector's view are both made from them, and both are out of date the moment
// the answer comes back.
//

import * as vscode from 'vscode';

import { traceError } from './common/log/logging';
import { conversionQuestion, partTypeLabel } from './partConversions';

/** A part as the Explorer hands it to the Inspector. */
export interface PartToConvert {
    name: string;
    pkg: string;
    itemPath?: string;
    config?: {
        type?: string;
        // eslint-disable-next-line @typescript-eslint/naming-convention
        item_path?: string;
        parameters?: Record<string, unknown>;
    };
}

/** What a conversion needs to know from the rest of the extension. */
export interface ConvertPartContext {
    /** The object open in another application right now, if one is (`PartcadExplorer.editing`). */
    editing(): string | undefined;
    /** The part as the Explorer lists it once its package has been read again. */
    find(pkg: string, name: string): PartToConvert | undefined;
    /** How it talks to the user and to the backend: the editor's own unless a test says otherwise. */
    ui?: ConvertPartUi;
}

/** The editor, as far as a conversion uses it. */
export interface ConvertPartUi {
    /** Ask, modally, whether to go ahead; true for yes. */
    confirm(message: string, detail: string): Thenable<boolean>;
    warn(message: string): Thenable<unknown>;
    error(message: string): Thenable<unknown>;
    /** Run ``task`` under a notification saying ``title``. */
    progress(title: string, task: () => Thenable<unknown>): Thenable<unknown>;
    /** Run a command, `vscode.commands.executeCommand`. */
    run(command: string, ...args: unknown[]): Thenable<unknown>;
}

/** The button that goes ahead: the dialog adds its own Cancel. */
export const CONVERT = 'Convert';

const EDITOR_UI: ConvertPartUi = {
    confirm: async (message, detail) =>
        (await vscode.window.showWarningMessage(message, { modal: true, detail }, CONVERT)) === CONVERT,
    warn: (message) => vscode.window.showWarningMessage(message),
    error: (message) => vscode.window.showErrorMessage(message),
    progress: (title, task) =>
        vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title, cancellable: false }, task),
    run: (command, ...args) => vscode.commands.executeCommand(command, ...args),
};

/**
 * Convert ``part`` into the type ``to``, once the user has said yes to what can go wrong.
 *
 * Returns the part as it is afterwards, to be inspected again, or undefined
 * when nothing was converted -- declined, refused, or failed -- and the
 * Inspector should go back to showing the type it had.
 */
export async function convertPart(
    part: PartToConvert,
    to: string,
    context: ConvertPartContext,
): Promise<PartToConvert | undefined> {
    const ui = context.ui ?? EDITOR_UI;
    const from = part.config?.type;
    if (!from || from === to) {
        return undefined;
    }
    // The part may be the very object open there, and what is saved in that
    // application is written back over its source when it closes.
    const editing = context.editing();
    if (editing !== undefined) {
        await ui.warn(
            `'${editing}' is still open in another application. Close it there before converting '${part.name}'.`,
        );
        return undefined;
    }

    const { message, detail } = conversionQuestion({
        name: part.name,
        from,
        to,
        file: part.config?.item_path ?? part.itemPath,
        parameters: Object.keys(part.config?.parameters ?? {}),
    });
    if (!(await ui.confirm(message, detail))) {
        return undefined;
    }

    let failure: string | undefined;
    try {
        await ui.progress(`Converting ${part.name} to ${partTypeLabel(to)}`, () =>
            ui.run('partcad.convertObject', { kind: 'part', pkg: part.pkg, name: part.name, target: to }),
        );
    } catch (e) {
        failure = e instanceof Error ? e.message : `${e}`;
        traceError(`PartCAD: converting ${part.pkg}:${part.name} to ${to} failed: ${failure}`);
    }
    // Read again whether or not it worked: a conversion that fails part-way may
    // already have rewritten the declaration.
    await ui.run('partcad.loadPackageContents', part.pkg);
    if (failure !== undefined) {
        // In the message itself: a notification shows no 'detail'.
        await ui.error(`Could not convert '${part.name}' to ${partTypeLabel(to)}: ${failure}`);
        return undefined;
    }
    // Not found only if the package lost the part in the meantime; the type is
    // then the one thing known to have changed.
    return context.find(part.pkg, part.name) ?? { ...part, config: { ...part.config, type: to } };
}
