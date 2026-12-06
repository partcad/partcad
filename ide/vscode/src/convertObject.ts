//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Changing a part's, a sketch's or an assembly's type -- from the Inspector's
// Type list or the Explorer's "Convert to" menu: asked, converted, and the
// object read again as it now is.
//
// What can go wrong for each pair of types is `conversions.ts`'s; this is the
// sequence around it. The conversion is the daemon's `convert.object`, which
// rewrites the package's `partcad.yaml` and reloads it, so the package's
// contents are asked for again afterwards -- the Explorer's row and the
// Inspector's view are both made from them, and both are out of date the moment
// the answer comes back.
//

import * as vscode from 'vscode';

import { traceError } from './common/log/logging';
import { ConvertKind, conversionQuestion, convertTargets, typeLabel } from './conversions';

/** An object as the Explorer hands it to the Inspector, with its kind. */
export interface ObjectToConvert {
    kind: ConvertKind;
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
export interface ConvertObjectContext {
    /** The object open in another application right now, if one is (`PartcadExplorer.editing`). */
    editing(): string | undefined;
    /** The object as the Explorer lists it once its package has been read again. */
    find(kind: ConvertKind, pkg: string, name: string): ObjectToConvert | undefined;
    /** How it talks to the user and to the backend: the editor's own unless a test says otherwise. */
    ui?: ConvertObjectUi;
}

/** The editor, as far as a conversion uses it. */
export interface ConvertObjectUi {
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

const EDITOR_UI: ConvertObjectUi = {
    confirm: async (message, detail) =>
        (await vscode.window.showWarningMessage(message, { modal: true, detail }, CONVERT)) === CONVERT,
    warn: (message) => vscode.window.showWarningMessage(message),
    error: (message) => vscode.window.showErrorMessage(message),
    progress: (title, task) =>
        vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title, cancellable: false }, task),
    run: (command, ...args) => vscode.commands.executeCommand(command, ...args),
};

/**
 * Convert ``object`` into the type ``to``, once the user has said yes to what can go wrong.
 *
 * Returns the object as it is afterwards, to be inspected again, or undefined
 * when nothing was converted -- declined, refused, or failed -- and the
 * Inspector should go back to showing the type it had.
 *
 * A type its kind does not convert into from the one it has is no conversion
 * at all, whoever asks: the menu and the list only offer the ones that are, and
 * this is what holds an ASSY assembly to never being converted from here.
 */
export async function convertObject(
    object: ObjectToConvert,
    to: string,
    context: ConvertObjectContext,
): Promise<ObjectToConvert | undefined> {
    const ui = context.ui ?? EDITOR_UI;
    const from = object.config?.type;
    if (!from || !convertTargets(object.kind, from).includes(to)) {
        return undefined;
    }
    // The object may be the very one open there, and what is saved in that
    // application is written back over its source when it closes.
    const editing = context.editing();
    if (editing !== undefined) {
        await ui.warn(
            `'${editing}' is still open in another application. Close it there before converting '${object.name}'.`,
        );
        return undefined;
    }

    const { message, detail } = conversionQuestion({
        kind: object.kind,
        name: object.name,
        from,
        to,
        file: object.config?.item_path ?? object.itemPath,
    });
    if (!(await ui.confirm(message, detail))) {
        return undefined;
    }

    let failure: string | undefined;
    try {
        await ui.progress(`Converting ${object.name} to ${typeLabel(to)}`, () =>
            ui.run('partcad.convertObject', { kind: object.kind, pkg: object.pkg, name: object.name, target: to }),
        );
    } catch (e) {
        failure = e instanceof Error ? e.message : `${e}`;
        traceError(`PartCAD: converting ${object.pkg}:${object.name} to ${to} failed: ${failure}`);
    }
    // Read again whether or not it worked: a conversion that fails part-way may
    // already have written files, and the package is the daemon's to say.
    await ui.run('partcad.loadPackageContents', object.pkg);
    if (failure !== undefined) {
        // In the message itself: a notification shows no 'detail'.
        await ui.error(`Could not convert '${object.name}' to ${typeLabel(to)}: ${failure}`);
        return undefined;
    }
    // Not found only if the package lost the object in the meantime; the type
    // is then the one thing known to have changed.
    return context.find(object.kind, object.pkg, object.name) ?? { ...object, config: { ...object.config, type: to } };
}
