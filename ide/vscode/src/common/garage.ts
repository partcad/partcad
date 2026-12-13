//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The garage: what this user decided about the objects they build, kept on this
// machine.
//
// So far that is one decision - which lines of an object's Build vs Buy table
// are built and which are bought - in one file per object, in PartCAD's
// internal state directory (`~/.partcad` unless something says otherwise; see
// `stateDir.ts`):
//
//     <internal state dir>/garage/default/bvb/<escaped object name>.json
//     {"object": "//package:name", "choices": {"//package:part": "build", ...}}
//
// Every function below takes that directory, and defaults to the one the
// running backend reported. A caller that may run before the backend has said
// -- the viewer, answering a tab -- asks `resolvedStateDir()` first and passes
// what it gets.
//
// On the client, and never on the daemon. It is a decision about how *this*
// person gets hold of the thing - whether they own a CNC router, whether they
// would rather pay someone - and the daemon may be shared, or somebody else's
// machine altogether. The CLI reads the same files (`partcad_utils.garage`) when
// it asks for assembly instructions, a bill of materials or a quote, which is why the layout is fixed rather
// than private to the extension: the escaping below has to produce the file name
// Python's `urllib.parse.quote(name, safe="")` does, byte for byte.
//
// `default` is the garage: one, for now, and named so that a second - a work
// shop beside a home one - is a directory rather than a migration.
//

import * as fs from 'fs';
import * as path from 'path';

import { internalStateDir } from './stateDir';

export type Choices = Record<string, 'build' | 'buy'>;

/** The directory the Build vs Buy choices are kept in, in an internal state directory. */
export function bvbDirectory(stateDir: string = internalStateDir()): string {
    return path.join(stateDir, 'garage', 'default', 'bvb');
}

/**
 * An object's name as a file name: every byte of its UTF-8 outside
 * `[A-Za-z0-9_.~-]` as `%XX`.
 *
 * `encodeURIComponent` leaves five more characters alone than Python's `quote`
 * does, and `*` among them is not allowed in a Windows file name, so those five
 * are encoded too.
 */
export function escapeName(name: string): string {
    return encodeURIComponent(name).replace(
        /[!'()*]/g,
        (character) => `%${character.charCodeAt(0).toString(16).toUpperCase()}`,
    );
}

/** The file one object's choices are kept in. */
export function bvbPath(object: string, stateDir?: string): string {
    return path.join(bvbDirectory(stateDir), `${escapeName(object)}.json`);
}

/**
 * The choices last saved for an object, or none.
 *
 * A missing file is the ordinary case - nobody has moved a switch yet - and a
 * file that cannot be read or parsed is treated the same way: the defaults are a
 * table the user can work from, and an error over a preference is not.
 */
export function readChoices(object: string, stateDir?: string): Choices {
    try {
        return cleanChoices(JSON.parse(fs.readFileSync(bvbPath(object, stateDir), 'utf8')));
    } catch {
        return {};
    }
}

/** Only what reads as a choice, out of a parsed file: a name, and 'build' or 'buy'. */
function cleanChoices(parsed: unknown): Choices {
    const choices = (parsed as { choices?: unknown })?.choices;
    if (choices === null || typeof choices !== 'object' || Array.isArray(choices)) {
        return {};
    }
    const result: Choices = {};
    for (const [name, value] of Object.entries(choices as Record<string, unknown>)) {
        if (value === 'build' || value === 'buy') {
            result[name] = value;
        }
    }
    return result;
}

/**
 * Every object's saved choices, by the object's name as its file says it.
 *
 * What the Bill of Materials and Buy tabs send with their requests, as `pc bom`
 * and `pc supply quote` do (`partcad_utils.garage.load_all_bvb`): the name the
 * daemon resolves the object to is the key, and it picks. A file that cannot be
 * read is skipped, as one with no choices would be.
 */
export function readAllChoices(stateDir?: string): Record<string, Choices> {
    const directory = bvbDirectory(stateDir);
    const found: Record<string, Choices> = {};
    let entries: string[];
    try {
        entries = fs.readdirSync(directory).sort();
    } catch {
        return found;
    }
    for (const entry of entries) {
        if (!entry.endsWith('.json')) {
            continue;
        }
        try {
            const parsed = JSON.parse(fs.readFileSync(path.join(directory, entry), 'utf8')) as unknown;
            const object = (parsed as { object?: unknown })?.object;
            if (typeof object === 'string') {
                found[object] = cleanChoices(parsed);
            }
        } catch {
            // Not a file of choices: none.
        }
    }
    return found;
}

/**
 * Keep an object's choices, replacing what was kept.
 *
 * Written beside the target and renamed over it, so that a reader - the CLI,
 * another window - never sees half a file.
 */
export function writeChoices(object: string, choices: Choices, stateDir?: string): void {
    const file = bvbPath(object, stateDir);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const temporary = `${file}.${process.pid}.tmp`;
    fs.writeFileSync(temporary, JSON.stringify({ object, choices }, null, 2) + '\n', 'utf8');
    fs.renameSync(temporary, file);
}
