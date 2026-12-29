//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Where a link of a package's document leads on this machine.
//
// The Contents tab draws the document 'pc design render' writes of a package, and a
// link in it to a file of the package is relative to where that document is
// written -- a directory the daemon names, which is this machine's whenever the
// workspace is local. Kept apart from 'PartcadViewer.ts', which needs 'vscode',
// so that the suite can drive it without an editor.
//

import * as path from 'path';

/**
 * The file a link of a package's document names: the link resolved against the
 * directory the document is written in. Undefined for one that is not a
 * relative path -- an absolute one, or one with a scheme -- which no document
 * 'pc design render' writes links to a file of its package with.
 */
export function linkedFile(directory: string, link: string): string | undefined {
    if (!directory || !link || path.isAbsolute(link) || path.win32.isAbsolute(link)) {
        return undefined;
    }
    if (/^[a-z][a-z0-9+.-]*:/i.test(link)) {
        return undefined;
    }
    return path.resolve(directory, link);
}
