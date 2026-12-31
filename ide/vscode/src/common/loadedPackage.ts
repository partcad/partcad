//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Which package this window works in: the directory of the root package the
// backend loaded.
//
// '//:part' is a part of whichever package that is, so what is kept of a request
// that names one - a quote (see `quotes.ts`) - says which it was, and is asked for
// again from there and from nowhere else.
//

import * as fs from 'fs';
import * as path from 'path';

import { pathKey } from './paths';

let directory: string | undefined;
const listeners = new Set<() => void>();

/** The backend loaded a package, by the path of its `partcad.yaml`, or has none. */
export function setLoadedPackage(configPath: string | undefined): void {
    directory = configPath ? path.dirname(configPath) : undefined;
    // The same one again too: a backend that was started again has it now, and had nothing before.
    listeners.forEach((listener) => listener());
}

export function loadedPackage(): string | undefined {
    return directory;
}

/** Be told whenever one was loaded, or could not be. Returns what stops it. */
export function onPackageLoaded(listener: () => void): { dispose: () => void } {
    listeners.add(listener);
    return { dispose: () => void listeners.delete(listener) };
}

/** A path with every link in it followed, where it can be. */
function real(value: string): string {
    try {
        return fs.realpathSync.native(value);
    } catch {
        return value;
    }
}

/** Whether two directories are the same one: a terminal and an editor can come to it by different links. */
export function sameDirectory(one: string, other: string): boolean {
    return pathKey(one) === pathKey(other) || pathKey(real(one)) === pathKey(real(other));
}
