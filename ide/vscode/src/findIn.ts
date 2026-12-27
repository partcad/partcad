//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// "Find in..." on an object that names a vendor and an SKU: which suppliers it
// can be looked for at, and whether the one picked has it.
//
// The daemon answers both: `supply.find.list`, which is `pc supply find --list`
// and names who would be asked without asking anybody, and `supply.find` with
// the one picked. The suppliers are listed when the menu is used and for that
// object alone: working them out
// loads the packages that sell the object, which is nothing to do for every row
// of a tree. That is also why this is a list the editor puts up and not a
// submenu, whose entries VS Code reads from `package.json` once for every row.
//

import * as vscode from 'vscode';

import { activity } from './common/activity';
import { isCancellation } from './common/cancellation';
import { traceError } from './common/log/logging';

/** What of a row says what to order it by, as its package declares it. */
export interface Orderable {
    vendor?: unknown;
    sku?: unknown;
}

/**
 * What the "Find in..." entry reads off a row, after the value the other menus
 * compare (see `PartcadItem`): on the rows whose object declares a vendor and
 * an SKU, which is what a store finds it by.
 */
export const FIND_IN_TOKEN = ';findIn';

/** A field as YAML gave it -- an SKU of digits alone is a number there -- or '' for one that says nothing. */
function said(value: unknown): string {
    return typeof value === 'string' || typeof value === 'number' ? `${value}`.trim() : '';
}

/**
 * What to order an object by, "<vendor> <SKU>", or undefined where it does not
 * declare both.
 *
 * Its own declaration and nothing else: an object bought by an alias's SKU, or
 * an alias of one that is sold, says so only once the packages naming it are
 * loaded, which is what drawing a row must not do.
 */
export function orderedBy(config: Orderable | undefined): string | undefined {
    const [vendor, sku] = [said(config?.vendor), said(config?.sku)];
    return vendor && sku ? `${vendor} ${sku}` : undefined;
}

/** An object of the Explorer's to look for. */
export interface ObjectToFind {
    name: string;
    pkg: string;
    config?: Orderable;
}

/** One supplier in the list: its name, and the package it is declared in beside it. */
export interface SupplierItem extends vscode.QuickPickItem {
    /** The name the daemon knows it by, with its parameters where the package gives it any. */
    supplier: string;
}

/** The editor, as far as finding an object uses it. */
export interface FindInUi {
    /**
     * Put up a list called ``title``, busy until ``suppliers`` have arrived;
     * undefined when it is closed, and when there turn out to be none to list.
     */
    pick(title: string, suppliers: Promise<SupplierItem[]>): Promise<SupplierItem | undefined>;
    info(message: string): void;
    warn(message: string): void;
    error(message: string): void;
    /** Do ``task`` with the user told that ``title`` is what is being done. */
    progress<T>(title: string, task: () => Thenable<T>): Thenable<T>;
    /** Run a command, `vscode.commands.executeCommand`. */
    run(command: string, ...args: unknown[]): Thenable<unknown>;
}

function pickSupplier(title: string, suppliers: Promise<SupplierItem[]>): Promise<SupplierItem | undefined> {
    const picker = vscode.window.createQuickPick<SupplierItem>();
    picker.title = title;
    picker.placeholder = 'Looking up who it can be looked for at...';
    picker.matchOnDescription = true;
    picker.busy = true;
    return new Promise<SupplierItem | undefined>((resolve, reject) => {
        picker.onDidAccept(() => {
            // Nothing is selected while the list is still being looked up.
            if (picker.selectedItems.length > 0) {
                resolve(picker.selectedItems[0]);
            }
        });
        picker.onDidHide(() => resolve(undefined));
        suppliers.then((items) => {
            if (items.length === 0) {
                resolve(undefined);
                return;
            }
            picker.items = items;
            picker.placeholder = 'Select the supplier to look for it at';
            picker.busy = false;
        }, reject);
        picker.show();
    }).finally(() => picker.dispose());
}

const EDITOR_UI: FindInUi = {
    pick: pickSupplier,
    // Through the logging layer's levels, as every message of the extension's
    // is ('common/activity.ts').
    info: (message) => activity.info(message),
    warn: (message) => activity.warning(message),
    error: (message) => activity.error(message),
    progress: (title, task) => activity.action(title, '', async () => task()),
    run: (command, ...args) => vscode.commands.executeCommand(command, ...args),
};

/** A supplier as the list shows it: its name, and its package beside it. */
export function supplierItem(supplier: string): SupplierItem {
    // The package ends at the first ':': the parameters after the name may hold one.
    const colon = supplier.indexOf(':');
    return colon < 0
        ? { label: supplier, supplier }
        : { label: supplier.substring(colon + 1), description: supplier.substring(0, colon), supplier };
}

/**
 * The suppliers `supply.find` answered with, each once, whichever line of the
 * answer they are on: an object bought as itself is one line, and naming it by
 * anything but its own name would be reading the daemon's spelling of a line.
 */
function suppliersOf(answer: unknown): string[] {
    if (typeof answer !== 'object' || answer === null) {
        // What it could not do it has logged, which is a message of its own.
        throw new Error('PartCAD did not say (the PartCAD output says why)');
    }
    // A line nobody has may be `{}` rather than a list (`Context.find_part_suppliers`).
    return [...new Set(Object.values(answer).filter(Array.isArray).flat() as string[])];
}

/** What JSON-RPC answers a method it does not have with. */
const METHOD_NOT_FOUND = -32601;

function reasonOf(error: unknown): string {
    if ((error as { code?: unknown } | undefined)?.code === METHOD_NOT_FOUND) {
        return 'the PartCAD running here is from before it could list them. Update it, or restart it if it has been.';
    }
    return error instanceof Error ? error.message : `${error}`;
}

/**
 * List the suppliers ``object`` can be looked for at, and look for it at the one picked.
 *
 * The list is asked for here, once the user wants it, and the request is
 * cancelled when the list is closed before it is answered. ``given`` replaces
 * what of the editor a test stands in for.
 */
export async function findIn(object: ObjectToFind, given: Partial<FindInUi> = {}): Promise<void> {
    const ui: FindInUi = { ...EDITOR_UI, ...given };
    const objects = [`${object.pkg}:${object.name}`];
    const order = orderedBy(object.config);
    const title = order === undefined ? `Find ${object.name} in...` : `Find ${object.name} (${order}) in...`;

    const lookup = new vscode.CancellationTokenSource();
    let listed: string[] | undefined;
    let picked: SupplierItem | undefined;
    try {
        const suppliers = Promise.resolve(
            ui.run('partcad.supplyFindList', { objects, cancellation: lookup.token }),
        ).then((answer) => (listed = suppliersOf(answer)).map(supplierItem));
        picked = await ui.pick(title, suppliers);
    } catch (e) {
        if (!isCancellation(e)) {
            traceError(`PartCAD: looking up the suppliers of ${objects[0]} failed: ${reasonOf(e)}`);
            ui.error(`Could not look up who '${object.name}' can be looked for at: ${reasonOf(e)}`);
        }
        return;
    } finally {
        lookup.cancel();
        lookup.dispose();
    }
    if (listed?.length === 0) {
        ui.warn(
            `There is no supplier to look for '${object.name}' at. ` +
                `Name the ones that sell it under 'suppliers:' in the 'partcad.yaml' of ${object.pkg}.`,
        );
        return;
    }
    if (picked === undefined) {
        return;
    }

    const { supplier } = picked;
    // With its package: every store plugin may well be called 'store'.
    const label = picked.description === undefined ? picked.label : `${picked.label} (${picked.description})`;
    try {
        const answer = await ui.progress(`Looking for ${object.name} at ${label}`, () =>
            ui.run('partcad.supplyFind', { objects, provider: supplier }),
        );
        ui.info(
            suppliersOf(answer).length > 0
                ? `${label} has '${object.name}'.`
                : `${label} does not have '${object.name}'.`,
        );
    } catch (e) {
        traceError(`PartCAD: looking for ${objects[0]} at ${supplier} failed: ${reasonOf(e)}`);
        ui.error(`Could not look for '${object.name}' at ${label}: ${reasonOf(e)}`);
    }
}
