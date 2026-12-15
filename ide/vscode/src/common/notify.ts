/*
 * PartCAD, 2026
 *
 * Licensed under Apache License, Version 2.0.
 */

/**
 * Saying something to the user once, in a notification that goes away by itself.
 *
 * What this extension shows of work under way and of what came of it is said in
 * two places and no others: in a notification - one that lasts as long as the
 * work does (`withProgress`), or one that is said once and goes away, which is
 * this - and in the banners in the middle of the Digital Thread, for what the
 * panel is waiting for in order to draw (`src/webview/banners.ts`). A message in
 * the status bar, a line that comes and goes beside a button, a readout over a
 * canvas were each a third place, and somebody looking at the other two missed it.
 *
 * VS Code has no notification that goes away after a time of the caller's
 * choosing: an information message stays in the corner for as long as VS Code
 * decides. A progress notification goes when its task ends, so this is one
 * whose task is a wait, with its bar filled at once so that it reads as done
 * rather than as working.
 */

import * as vscode from 'vscode';

/** How long a notification said once stays, in milliseconds, unless told otherwise. */
export const NOTICE_MS = 4000;

/** Say `message` once, in a notification that goes away by itself after `ms` milliseconds. */
export function notifyBriefly(message: string, ms: number = NOTICE_MS): Thenable<void> {
    return vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title: message },
        (progress) => {
            progress.report({ increment: 100 });
            return new Promise<void>((resolve) => setTimeout(resolve, ms));
        },
    );
}
