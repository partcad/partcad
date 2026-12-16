//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What a file a run of an analysis or a simulation kept is written as, and
// whether a name the daemon sent may be written at all: the twin of
// `src/partcad_utils/exported_names.py`, which `pc cae export`, `pc qual sim
// export` and the MCP tools write by. "Save to ..." writes what the daemon
// hands back under the place chosen, by the same names, so that a file saved
// from a tab is the file the command line writes; and it refuses a name that
// is absolute, climbs out with '..', or that Windows cannot hold, as they do.
//
// `exportedNames.test.ts` holds this copy to cases the Python one answers.
//

export const SEPARATOR = '/';

// What Windows takes as a device whatever the extension ('con.txt' is the console).
const RESERVED = new Set(
    ['CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$']
        .concat([...'123456789¹²³'].map((c) => `COM${c}`))
        .concat([...'123456789¹²³'].map((c) => `LPT${c}`)),
);
// What Windows refuses in a name besides a control character.
const REFUSED_CHARACTERS = '\\:<>"|?*';
// The longest a part may be, in bytes of UTF-8.
export const PART_BYTES = 255;
// Control characters, invisible format characters and the line and paragraph separators.
const REFUSED = /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u;

/** What is wrong with 'part' as one part of a name, or undefined for nothing. */
export function partProblem(part: unknown): string | undefined {
    if (typeof part !== 'string') {
        return 'it is not text';
    }
    if (part === '') {
        return 'it has an empty part';
    }
    if (part === '.' || part === '..') {
        return `it has a '${part}' part`;
    }
    for (const character of part) {
        if (REFUSED_CHARACTERS.includes(character)) {
            return `it holds a '${character}'`;
        }
        if (REFUSED.test(character)) {
            const code = character.codePointAt(0) ?? 0;
            return `it holds the control character U+${code.toString(16).toUpperCase().padStart(4, '0')}`;
        }
    }
    const last = part[part.length - 1];
    if (last === '.' || last === ' ') {
        return `a part of it ends in '${last}'`;
    }
    if (RESERVED.has(part.split('.', 1)[0].replace(/ +$/, '').toUpperCase())) {
        return `'${part}' is a device on Windows`;
    }
    if (Buffer.byteLength(part, 'utf8') > PART_BYTES) {
        return `a part of it is longer than the ${PART_BYTES} bytes a file's name may be`;
    }
    return undefined;
}

/** What is wrong with 'name' as a relative name ('onePart': a single part, no '/'), or undefined for nothing. */
export function problem(name: unknown, onePart = false): string | undefined {
    if (typeof name !== 'string') {
        return 'it is not text';
    }
    if (name === '') {
        return 'it is empty';
    }
    // Absolute on any machine the daemon or the editor may be on: rooted, a
    // drive and its root ('C:/', 'C:\\') or a share ('\\\\server'). 'a:b' is not
    // - its part holds a ':', which is refused as that, as Python refuses it.
    if (name.startsWith(SEPARATOR) || /^[A-Za-z]:[\\/]/.test(name) || name.startsWith('\\\\')) {
        return 'it is absolute';
    }
    const parts = name.split(SEPARATOR);
    if (onePart && parts.length > 1) {
        return "it holds a '/'";
    }
    for (const part of parts) {
        const reason = partProblem(part);
        if (reason !== undefined) {
            return reason;
        }
    }
    return undefined;
}

/**
 * One file kept as 'kind' and called 'name', beside the run's other files.
 *
 * '<stem>.<kind>' where the file's extension is the type - 'job.inp' kept as
 * 'inp' is 'bracket.fea.loaded.inp' - and '<stem>.<kind>.<extension>' where it
 * is another, so that two types sharing an extension are two files.
 */
export function single(stem: string, kind: string, name: string): string {
    const bare = name.replace(/^\.+/, '');
    const extension = bare.includes('.') ? name.slice(name.lastIndexOf('.') + 1) : '';
    let composed = `${stem}.${kind}`;
    if (extension && extension !== kind) {
        composed = `${composed}.${extension}`;
    }
    return composed;
}

/** A file 'name' of several kept as 'kind', or of a directory kept whole: under '<stem>.<kind>/'. */
export function whole(stem: string, kind: string, name: string): string {
    return `${stem}.${kind}${SEPARATOR}${name}`;
}
