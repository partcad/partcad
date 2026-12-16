//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//

/**
 * "View in Digital Thread" on the title bar of an editor holding a package's
 * `partcad.yaml` or an ASSY file: what the file is, shown in the panel, as a
 * click on its row in the PartCAD Explorer shows it.
 *
 * Opening such a file has usually shown its object already -- a click on a row
 * shows the object and opens its file -- but the panel stays on whatever was
 * shown last while the user goes from one editor to another, and this is the
 * way back to the file in front, as "Open Preview" is for a Markdown file.
 * "View", as `pc ide view` is: "Open in" is the Explorer's menu that hands a
 * file to another application (`pc ide open`).
 *
 * A `partcad.yaml` is its package, and an ASSY file is the scene or the
 * assembly its package declares with it as its `path:`. Both are looked up in
 * the Explorer's listings, as the links in those files look up what they name
 * (see `packageConfigNavigation.ts`), and shown by the row's own command, which
 * selects the row as well. Nothing here asks the daemon which object a file is:
 * its `inspect.file` answers for an ASSY file, but shows what it finds without
 * the row and without remembering it as the object on screen (what a restart
 * shows again), and finds nothing for a `partcad.yaml`.
 */

import * as path from 'path';
import * as vscode from 'vscode';

import { ITEM_TYPE_PACKAGE } from './PartcadItem';
import { LinkHost, refusedWhileEditing, showRow } from './packageConfigNavigation';

/** The command the editor's title bar runs, with the file the editor has open. */
export const VIEW_IN_DIGITAL_THREAD = 'partcad.viewInDigitalThread';

/** An object a file is read as: its kind, its package as the Explorer lists it, and its name. */
export interface FileObject {
    kind: string;
    pkg: string;
    name: string;
}

/** What showing a file's object needs from the rest of the extension: the Explorer, and the panel. */
export interface ThreadHost extends Pick<LinkHost, 'editing' | 'packageOfConfig' | 'reveal'> {
    /** `PartcadExplorer.objectsReadFrom`. */
    objectsReadFrom(file: string): Promise<FileObject[]>;
    /** Which of several objects read from one file to show (`chooseObject`); undefined if none. */
    choose(objects: FileObject[], file: string): Promise<FileObject | undefined>;
    /** `PartcadViewer.showPackage`: the Digital Thread alone, for the package the tree has no row for. */
    showPackage(name: string): void;
}

/** Whether ``file`` is a package's `partcad.yaml`, rather than an ASSY file. */
function isPackageConfig(file: string): boolean {
    return path.basename(file) === 'partcad.yaml';
}

/**
 * Show in the Digital Thread what ``file`` is: the package of a `partcad.yaml`,
 * or the scene or assembly read from an ASSY file. The row is selected and its
 * own command run, leaving the editor as it is -- the file is open already, and
 * opening it again in the first column would move it there. The workspace's own
 * package has no row (the tree lists what is in it), so it is shown in the
 * Digital Thread alone, as `partcad.openPackageFolder` shows a package the
 * Explorer does not list.
 */
export async function viewInDigitalThread(host: ThreadHost, file: string): Promise<void> {
    if (refusedWhileEditing(host)) {
        return;
    }
    if (isPackageConfig(file)) {
        const pkg = await host.packageOfConfig(file);
        if (pkg === undefined) {
            void vscode.window.showWarningMessage(`PartCAD: no package PartCAD lists has ${file}.`);
            return;
        }
        const row = await host.reveal(ITEM_TYPE_PACKAGE, '', pkg);
        if (row?.open !== undefined) {
            showRow(row, pkg);
        } else {
            host.showPackage(pkg);
        }
        return;
    }
    const objects = await host.objectsReadFrom(file);
    if (objects.length === 0) {
        void vscode.window.showWarningMessage(`PartCAD lists no assembly or scene read from ${path.basename(file)}.`);
        return;
    }
    const object = objects.length === 1 ? objects[0] : await host.choose(objects, file);
    if (object === undefined) {
        return;
    }
    const row = await host.reveal(object.kind, object.pkg, object.name);
    if (row === undefined) {
        void vscode.window.showWarningMessage(
            `PartCAD does not list the ${object.kind} '${object.name}' in ${object.pkg}.`,
        );
        return;
    }
    showRow(row, `${object.pkg}:${object.name}`);
}

/** Ask which of the objects read from ``file`` to show: the host's `choose`, outside the tests. */
export async function chooseObject(objects: FileObject[], file: string): Promise<FileObject | undefined> {
    const picked = await vscode.window.showQuickPick(
        objects.map((object) => ({ label: object.name, description: `${object.kind} in ${object.pkg}`, object })),
        { placeHolder: `${path.basename(file)} is read as more than one object. Which one should be shown?` },
    );
    return picked?.object;
}
