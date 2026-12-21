//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Run before the first suite (`mocha.require` in '.vscode-test.js'): activate
// the extension, so that a stand-in a test registers for a `partcad.*` command
// is one the extension knows of whenever its service connects (see
// 'suite/standIn.ts').
//
// The sample workspace names nothing the extension activates on, so it was
// activated by whichever suite first opened the Digital Thread or asked for it,
// and its service connected some seconds after that: a stand-in registered
// before then held a name the service then failed to register.
//

import * as vscode from 'vscode';

export async function mochaGlobalSetup(): Promise<void> {
    await vscode.extensions.getExtension('partcad.partcad-official')?.activate();
}
