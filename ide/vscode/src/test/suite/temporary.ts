//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Removing a temporary directory a test opened files from.
//

import * as fs from 'fs';

/**
 * Remove ``directory``, and everything in it, as far as the system lets it.
 *
 * On Windows a file the editor has just closed can still be held for a moment
 * -- a watcher, the document it had open -- and removing the directory then
 * fails with ENOTEMPTY or EPERM. It is tried again for a while, and what is
 * left after that is left in the system's temporary directory: a test is about
 * what it asserted, not about how soon Windows lets go of a file.
 */
export function removeTemporary(directory: string): void {
    try {
        fs.rmSync(directory, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
    } catch {
        // Still held: see above.
    }
}
