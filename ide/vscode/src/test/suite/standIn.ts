//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// A stand-in for a `partcad.*` command, for a test that answers what the
// extension asks the service itself.
//
// Registering one is `vscode.commands.registerCommand`, except where the
// service is connected in the same editor and has registered that name too: the
// editor that ships carries one, and the extension connects to it about fifteen
// seconds into a run (`bundledIde` in `.vscode-test.js`). There the extension
// lets go of the name for as long as the stand-in holds it, and takes it back
// afterwards (`standAside` in 'common/backend.ts'). Without that, every suite
// registering a stand-in after the service connected failed in its setup with
// "command 'partcad.qualReport' already exists".
//

import * as vscode from 'vscode';

import type { TestingApi } from '../../extension';

const EXTENSION_ID = 'partcad.partcad-official';

/** Register 'handler' under the command 'name' until the returned disposable is disposed. */
export function standIn(name: string, handler: (...args: any[]) => any): vscode.Disposable {
    const extension = vscode.extensions.getExtension<TestingApi | undefined>(EXTENSION_ID);
    // Not active is no service: nothing has the name to give up. (The sample
    // workspace has a 'partcad.yaml', so the extension is active before the
    // first suite runs, and the service connects only once it is.)
    const aside = extension?.isActive ? extension.exports?.standAside(name) : undefined;
    let registration: vscode.Disposable;
    try {
        registration = vscode.commands.registerCommand(name, handler);
    } catch (e) {
        aside?.dispose();
        throw e;
    }
    // The stand-in goes first, so that the name is free when the service takes it back.
    return new vscode.Disposable(() => {
        registration.dispose();
        aside?.dispose();
    });
}
