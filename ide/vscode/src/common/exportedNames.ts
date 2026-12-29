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
    // Absolute on any machine the daemon or the editor may be on, one answer
    // on every platform as Python's '_absolute' gives it: rooted ('/x',
    // '\\x'), a drive and its root ('C:/', 'C:\\') or a share ('\\\\server').
    // 'C:x' is not - its part holds a ':', which is refused as that.
    if (name.startsWith(SEPARATOR) || name.startsWith('\\') || /^[A-Za-z]:[\\/]/.test(name)) {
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
 * What a type of a kept file is, as the schema of 'keeps:' writes it: Python's
 * 'KIND_PATTERN', which composes a name with the run's stem - 'answer.extension'
 * from a daemon is held to it before it names anything written.
 */
const KIND_PATTERN =
    /^(?!\.\.?$)(?!.*\.$)(?!.{256})(?!(?:[cC][oO][nN]|[pP][rR][nN]|[aA][uU][xX]|[nN][uU][lL]|[cC][oO][mM][1-9]|[lL][pP][tT][1-9])(?:\.|$))[a-zA-Z0-9_.-]+$/;

/** What is wrong with 'kind' as the type of a kept file ('inp', 'case'), or undefined for nothing. */
export function kindProblem(kind: unknown): string | undefined {
    const reason = problem(kind, true);
    if (reason === undefined && !KIND_PATTERN.test(kind as string)) {
        return "a type is letters, digits, '_', '-' and '.' alone";
    }
    return reason;
}

/**
 * What a file system may take 'name' for: one file whatever its case or its
 * Unicode form. Upper case and then lower, by Unicode's full mappings, as
 * Python's 'key' does - 'STRASSE' and 'straße' are one name on both sides.
 */
export function key(name: string): string {
    // Twice: the capital sharp s, 'ẞ', is 'ß' in lower case and 'SS' only in
    // upper, so 'ẞ.x' came to 'ß.x' and 'ß.x' to 'ss.x' (the review of T, U7).
    return name.normalize('NFC').toUpperCase().toLowerCase().toUpperCase().toLowerCase().normalize('NFC');
}

/**
 * What makes the names of one answer collide, or undefined: one named twice,
 * two that a file system takes for one, or one that is a file and a directory
 * both. Python's 'collision', in its words.
 */
export function collision(names: string[]): string | undefined {
    const seen = new Map<string, string>();
    for (const name of names) {
        const found = seen.get(key(name));
        if (found !== undefined) {
            return found === name
                ? `it names '${name}' twice`
                : `it names '${found}' and '${name}', which are one file where case is not told apart`;
        }
        seen.set(key(name), name);
    }
    for (const name of names) {
        const parts = key(name).split(SEPARATOR);
        for (let end = 1; end < parts.length; end++) {
            const directory = parts.slice(0, end).join(SEPARATOR);
            if (seen.has(directory)) {
                return `it names '${seen.get(directory)}' both as a file and as a directory`;
            }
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
 *
 * Python's 'single' takes 'avoid' as well: the model 'pc cae export' writes
 * beside the package, which a kept '.glb' must not be written over. "Save to
 * ..." writes only what the answer holds, into the place the user chose, and
 * no model beside it, so there is nothing for a name to avoid here.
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
