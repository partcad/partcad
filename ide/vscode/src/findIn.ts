//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// "Find in..." on an object that names a vendor and an SKU: which suppliers it
// can be looked for at, and the inventory of the one picked, opened on it.
//
// Who there is to pick from is `supply.find.list`, which is `pc supply find
// --list` and names who would be asked without asking anybody. They are listed
// when the menu is used and for that object alone: working them out loads the
// packages that sell the object, which is nothing to do for every row of a
// tree. That is also why this is a list the editor puts up and not a submenu,
// whose entries VS Code reads from `package.json` once for every row.
//
// The one picked is opened by `pc supply open`, in the browser `pc login` signs
// in with, after a `pc login` where the supplier wants one. A supplier need not
// have an inventory to open. One that has none is asked whether it has the
// object, which is `supply.find` with that supplier alone.
//

import * as vscode from 'vscode';

import { activity } from './common/activity';
import { isCancellation } from './common/cancellation';
import { traceError } from './common/log/logging';
import { InventoryAnswer } from './common/supplyOpen';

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
    /** The configuration of the package the window has loaded, which `pc` is run for. */
    root?: string;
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
    /** Say ``message`` with a button called ``action``, and answer whether it was pressed. */
    offer(message: string, action: string): Thenable<boolean>;
    /** Open ``url`` the way the editor opens a link. */
    openLink(url: string): Thenable<unknown>;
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
    offer: async (message, action) => (await vscode.window.showWarningMessage(message, action)) === action,
    openLink: (url) => vscode.env.openExternal(vscode.Uri.parse(url, true)),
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

const LOG_IN = 'Log In';
const OPEN_LINK = 'Open Link';

/**
 * Open the inventory of ``supplier`` on ``object``, once the user has logged in to it where it wants that.
 *
 * Answers whether there is nothing more to do, which is not so for a supplier
 * with no inventory to open. ``label`` is what the user calls it.
 */
async function openAt(ui: FindInUi, object: ObjectToFind, supplier: string, label: string): Promise<boolean> {
    const root = object.root;
    const open = () =>
        ui.progress(`Opening ${object.name} at ${label}`, () =>
            ui.run('partcad.supplyOpen', { provider: supplier, object: `${object.pkg}:${object.name}`, root }),
        ) as Thenable<InventoryAnswer>;

    let answer = await open();
    if (answer.outcome === 'login') {
        if (!(await ui.offer(`${label} wants you to log in first: ${answer.message}`, LOG_IN))) {
            return true;
        }
        if (!(await ui.run('partcad.login', { plugin: answer.provider || supplier, root }))) {
            ui.error(`You are not logged in to ${label}: the terminal it was done in says why.`);
            return true;
        }
        answer = await open();
    }
    switch (answer.outcome) {
        case 'unsupported':
            return false;
        case 'opened':
            ui.info(
                `Opened '${object.name}' at ${label} in ${answer.browser || 'the browser'}.` +
                    (answer.message ? ` ${answer.message}` : ''),
            );
            return true;
        case 'said':
            ui.info(`${label}: ${answer.message}`);
            return true;
        case 'login':
            // Logged in, and it is not satisfied: asking again would only go round.
            ui.error(`${label} does not take the login: ${answer.message}`);
            return true;
        case 'failed': {
            traceError(`PartCAD: opening ${object.pkg}:${object.name} at ${supplier} failed: ${answer.error}`);
            const message = `Could not open '${object.name}' at ${label}: ${answer.error}`;
            if (answer.url === undefined) {
                ui.error(message);
            } else if (await ui.offer(message, OPEN_LINK)) {
                // PartCAD has no browser where it runs, which a window on
                // another machine is: the editor's own way is the one left.
                await ui.openLink(answer.url);
            }
            return true;
        }
    }
}

/**
 * List the suppliers ``object`` can be looked for at, and open the inventory of the one picked on it.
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
        if (await openAt(ui, object, supplier, label)) {
            return;
        }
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
