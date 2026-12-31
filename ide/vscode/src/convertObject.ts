//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Changing a part's, a sketch's or an assembly's type -- from the Type list of
// the Digital Thread's Details drawer or the Explorer's "Convert to" menu: asked, converted, and the
// object read again as it now is.
//
// What can go wrong for each pair of types is `conversions.ts`'s; this is the
// sequence around it. The conversion is the daemon's `convert.object`, which
// rewrites the package's `partcad.yaml` and reloads it, so the package's
// contents are asked for again afterwards -- the Explorer's row and what
// is inspected are both made from them, and both are out of date the moment
// the answer comes back.
//

import * as vscode from 'vscode';

import { activity } from './common/activity';

import { traceError } from './common/log/logging';
import { ConvertKind, conversionQuestion, convertTargets, typeLabel } from './conversions';

/** An object as the Explorer hands it to an inspection, with its kind. */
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
    /** The object being edited in another application right now, if one is (`PartcadExplorer.editing`). */
    editing(): string | undefined;
    /** The object as the Explorer lists it once its package has been read again. */
    find(kind: ConvertKind, pkg: string, name: string): ObjectToConvert | undefined;
    /**
     * Why ``object`` is not offered a conversion (`whyNotConvertible`), or
     * undefined when it is. When given, it is asked again of the object as
     * the package declares it now, read again before anything is asked: what
     * offered the conversion was the object as it was when the list was drawn,
     * and parameters added to `partcad.yaml` since would make a script what it
     * is.
     */
    whyNot?(object: ObjectToConvert): string | undefined;
    /**
     * How many listings of ``pkg`` the Explorer has been handed
     * (`PartcadExplorer.listed`), or undefined when it cannot say. A read of
     * the package that leaves it unchanged listed nothing: the daemon reports a
     * package it cannot load and answers the read all the same, and what
     * ``find`` has then is the row from before.
     */
    listed?(pkg: string): number | undefined;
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
    // Through the logging layer's levels and its work, as every message and
    // every piece of work of the extension's is: a banner of the Digital Thread
    // while it is on screen, a notification while it is not ('common/activity.ts').
    warn: async (message) => activity.warning(message),
    error: async (message) => activity.error(message),
    progress: (title, task) => activity.action(title, '', task),
    run: (command, ...args) => vscode.commands.executeCommand(command, ...args),
};

/**
 * Convert ``object`` into the type ``to``, once the user has said yes to what can go wrong.
 *
 * Returns the object as it is afterwards, to be inspected again, or undefined
 * when nothing was converted -- declined, refused, or failed -- and the
 * Details drawer's list should go back to the type it had.
 *
 * A type its kind does not convert into from the one it has is no conversion
 * at all, whoever asks: the menu and the list only offer the ones that are, and
 * this is what holds an ASSY assembly to never being converted from here.
 */
export async function convertObject(
    asked: ObjectToConvert,
    to: string,
    context: ConvertObjectContext,
): Promise<ObjectToConvert | undefined> {
    const ui = context.ui ?? EDITOR_UI;
    let object = asked;
    if (!object.config?.type || !convertTargets(object.kind, object.config.type).includes(to)) {
        return undefined;
    }
    // The object may be the very one open there, and what is saved in that
    // application is written back over its source when it closes.
    const editing = context.editing();
    if (editing !== undefined) {
        await ui.warn(
            `'${editing}' is still being edited in another application. Close it there before converting '${object.name}'.`,
        );
        return undefined;
    }
    if (context.whyNot !== undefined) {
        const now = await declaredNow(object, context, ui);
        if (now === undefined) {
            return undefined;
        }
        const type = now.config?.type;
        const reason =
            type && convertTargets(object.kind, type).includes(to)
                ? context.whyNot(now)
                : `its type is '${type ?? 'none'}' now, which is not converted into ${typeLabel(to)} here.`;
        if (reason !== undefined) {
            await ui.warn(`'${object.name}' is not converted: ${reason}`);
            return undefined;
        }
        object = now;
    }
    const from = object.config?.type as string;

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
    // already have written files, and the package is the daemon's to say. A
    // read that fails is said after the conversion's own failure, not instead.
    const unread = await readAgain(object.pkg, context, ui);
    if (unread !== undefined) {
        traceError(`PartCAD: reading ${object.pkg} again after converting ${object.name} failed: ${unread}`);
    }
    if (failure !== undefined) {
        // In the message itself: a notification shows no 'detail'.
        await ui.error(`Could not convert '${object.name}' to ${typeLabel(to)}: ${failure}`);
        return undefined;
    }
    // The type is the one thing known to have changed when the package was not
    // listed again -- the row the Explorer has is the one from before the
    // conversion -- or when it was and no longer declares the object. Its file
    // is not known: the conversion wrote the object to a file of its own, and
    // the one the row names, which an inspection would open beside the viewer,
    // is the file it was converted from.
    // eslint-disable-next-line @typescript-eslint/naming-convention -- `item_path` is the daemon's spelling of the field.
    const changed = { ...object, itemPath: undefined, config: { ...object.config, type: to, item_path: undefined } };
    if (unread !== undefined) {
        await ui.error(
            `Converted '${object.name}' to ${typeLabel(to)}, but could not read ${object.pkg} again: ${unread}`,
        );
        return changed;
    }
    return context.find(object.kind, object.pkg, object.name) ?? changed;
}

/**
 * Have the Explorer list ``pkg`` again: undefined when it did, and otherwise
 * why not -- the read failed, or it answered without a listing.
 */
async function readAgain(pkg: string, context: ConvertObjectContext, ui: ConvertObjectUi): Promise<string | undefined> {
    const before = context.listed?.(pkg);
    try {
        await ui.run('partcad.loadPackageContents', pkg);
    } catch (e) {
        return e instanceof Error ? e.message : `${e}`;
    }
    if (before !== undefined && context.listed?.(pkg) === before) {
        return 'it did not load (the PartCAD output says why)';
    }
    return undefined;
}

/**
 * ``object`` as its package declares it now: the package read again, and the
 * object found in it. Undefined, with the user told why, when it cannot be
 * read or no longer declares it.
 */
async function declaredNow(
    object: ObjectToConvert,
    context: ConvertObjectContext,
    ui: ConvertObjectUi,
): Promise<ObjectToConvert | undefined> {
    const unread = await readAgain(object.pkg, context, ui);
    if (unread !== undefined) {
        await ui.error(`Could not convert '${object.name}': ${object.pkg} could not be read again: ${unread}`);
        return undefined;
    }
    const now = context.find(object.kind, object.pkg, object.name);
    if (now === undefined) {
        await ui.warn(`'${object.name}' is not converted: ${object.pkg} no longer declares it.`);
    }
    return now;
}
