//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What the Inspector's part type offers: the formats a part can be converted
// into, and what to warn about before it is.
//
// Choosing another type there runs `convert.object` -- what `pc convert part
// <name> -t <type>` sends -- which writes the part out as a file of the new type
// and rewrites its declaration to name that file. So the types offered are the
// one the part has and the conversion's targets, the CLI's
// `SUPPORTED_CONVERT_FORMATS`: this is a copy of it, and
// `tests/partcad_client/test_vscode_part_conversions.py` reads this file and
// fails when the two disagree, when an extension below is not the one PartCAD
// writes the type in, and when the mesh types are not PartCAD's.
//
// The issues are a hardcoded table, `CONVERSION_ISSUES`, of what can go wrong
// for a pair of source and destination types: each row names the types it is
// about on either side, and a pair is shown every row that names it. Each one
// was seen to happen, or follows from what the format holds; keep it that way,
// because a warning that cries wolf is one nobody reads twice.
//
// Kept free of `vscode` so that it is tested as it is, without a window.
//

import { PART_TYPE_CHOICES } from './partTypes';

/** One format a part can be converted into. */
export interface ConvertTarget {
    /** The part's `type` afterwards, as `convert.object` takes it in `target_format`. */
    type: string;
    /** What the confirmation calls it. */
    label: string;
    /** The extension of the file the conversion writes, `<name>.<extension>` (`PART_EXTENSION_MAPPING`). */
    extension: string;
}

// One entry per line, as the test reads them.
// prettier-ignore
export const PART_CONVERT_TARGETS: ConvertTarget[] = [
    { type: 'step', label: 'STEP', extension: 'step' },
    { type: 'brep', label: 'BREP', extension: 'brep' },
    { type: 'iges', label: 'IGES', extension: 'iges' },
    { type: 'stl', label: 'STL', extension: 'stl' },
    { type: '3mf', label: '3MF', extension: '3mf' },
    { type: 'obj', label: 'OBJ', extension: 'obj' },
    { type: 'gltf', label: 'glTF', extension: 'json' },
    { type: 'threejs', label: 'three.js JSON', extension: 'json' },
];

// The kinds of part type the issues are written about. The mesh types are held
// to `partcad_client.object_types.PART_TYPE_IS_MESH` by the test, and every type
// named here to be one PartCAD has.
export const SCRIPT_TYPES = ['cadquery', 'build123d', 'sdf', 'scad', 'chili3d'];
export const SOLID_FILE_TYPES = ['step', 'brep', 'iges'];
export const MESH_TYPES = ['stl', '3mf', 'obj', 'gltf', 'threejs', 'usd'];
export const NATIVE_CAD_TYPES = ['fcstd', 'f3d', 'sldprt', 'ipt', 'catpart', 'sat', 'pvz'];
export const MEASURED_TYPES = ['heightmap', 'dem', 'pointcloud', 'e57', 'voxels'];
/** Parts that are another part: converting one makes it a copy of what it points at. */
export const REFERENCE_TYPES = ['alias', 'enrich'];

/** A type a package defines for itself (`//pkg:mytype`, `:mytype`), which PartCAD makes through that package. */
export function isPackageDefined(type: string): boolean {
    return type.includes(':');
}

/** What the confirmation calls a part type: its name in "Add part" or above, or the type as it is written. */
export function partTypeLabel(type: string): string {
    return (
        PART_CONVERT_TARGETS.find((target) => target.type === type)?.label ??
        PART_TYPE_CHOICES.find((choice) => choice.kind === type)?.label ??
        type
    );
}

/**
 * The types the Inspector's dropdown offers a part of type ``current``: that
 * type, selected, and every one it can be converted into.
 *
 * In the order of `PART_CONVERT_TARGETS` when the part already has one of them,
 * and after its own type otherwise -- a script's or an alias's type is not one
 * it can be converted back into, and it is what the part is now.
 */
export function partTypeOptions(current: string): string[] {
    const targets = PART_CONVERT_TARGETS.map((target) => target.type);
    return targets.includes(current) ? targets : [current, ...targets];
}

/** The part as far as whether it can be converted from the Inspector goes. */
export interface ConvertiblePart {
    /** The package that declares it, `//` being the workspace's own. */
    pkg: string;
    type: string | undefined;
    /** The file it is made from (`item_path`), if it has one. */
    file?: string;
}

/**
 * Why ``part`` cannot be converted from the Inspector, or undefined when it can.
 *
 * Two things are required, and both are known before anything is asked: that
 * there is something to convert, and that it is this workspace's to rewrite.
 * A part with no file of its own -- `basic`, `extrude`, `boolean` -- is refused
 * by the conversion ("Source file ... does not exist"). An alias or an enrich
 * has no file either but is converted from the file of what it points at, which
 * is the daemon's to find; it is offered in the workspace's own package (`//`),
 * the one package known to be the user's without a file to go by. Anything
 * else is offered when its file is in the workspace, which is what keeps the
 * Inspector from rewriting a package the workspace imports -- the daemon refuses
 * only a revision, and a dependency's checkout is somebody else's package all
 * the same.
 */
export function whyNotConvertible(part: ConvertiblePart, isInWorkspace: (file: string) => boolean): string | undefined {
    if (!part.type) {
        return 'The part declares no type to convert from.';
    }
    if (REFERENCE_TYPES.includes(part.type)) {
        return part.pkg === '//'
            ? undefined
            : `Only an ${part.type} declared in this workspace's own package can be converted here.`;
    }
    if (part.file === undefined) {
        return `A '${part.type}' part has no file of its own to convert.`;
    }
    if (!isInWorkspace(part.file)) {
        return 'Its file is not in this workspace: it belongs to a package the workspace imports.';
    }
    return undefined;
}

/** A conversion the user has asked for, as far as what to warn about goes. */
export interface Conversion {
    /** The part's name. */
    name: string;
    /** Its type now. */
    from: string;
    /** The type it is to become, one of `PART_CONVERT_TARGETS`. */
    to: string;
    /** The file it is made from now (`item_path`), if it has one. */
    file?: string;
    /** The names of the parameters it declares. */
    parameters?: string[];
}

/** The types one side of a row of `CONVERSION_ISSUES` is about. */
type TypeSet = 'any' | readonly string[] | { except: readonly string[] } | ((type: string) => boolean);

/** One row of `CONVERSION_ISSUES`. */
export interface ConversionIssue {
    /** The source types it is about. */
    from: TypeSet;
    /** The destination types it is about. */
    to: TypeSet;
    /** Only where this holds as well. */
    when?: (conversion: Conversion) => boolean;
    /**
     * What to say. `{name}`, `{from}`, `{to}`, `{file}` (the current file's
     * name), `{output}` (the file written), `{parameters}` and `{parameter}`
     * (the first of them) are filled in.
     */
    issue: string;
}

/**
 * What can go wrong converting a part from one type to another, the worst first.
 *
 * Hardcoded, on purpose: these are statements about formats and about what the
 * conversion does, not something PartCAD can be asked. The ones about three.js,
 * OBJ, parameters, aliases, the declaration and the files are what a conversion
 * was seen to do (see the test of this table for each).
 */
export const CONVERSION_ISSUES: ConversionIssue[] = [
    // What breaks the part outright.
    {
        from: 'any',
        to: ['threejs'],
        issue:
            "PartCAD cannot read a three.js JSON file back: no part type reads one, so '{name}' fails to load " +
            'once it is converted, and so does everything that uses it.',
    },
    {
        from: 'any',
        to: ['obj'],
        issue:
            "PartCAD reads an OBJ file back as loose faces rather than a solid, so '{name}' stops being a solid, " +
            'and whatever needs one (its volume and mass, booleans, manufacturing) may fail or be wrong.',
    },

    // What stops being followed.
    {
        from: SCRIPT_TYPES,
        to: 'any',
        issue:
            "The script stops being run: '{name}' becomes a fixed shape, made once from {file} as it is now, " +
            'and later edits to the script no longer change it.',
    },
    {
        from: { except: [...SOLID_FILE_TYPES, ...MESH_TYPES] },
        to: 'any',
        when: (conversion) => (conversion.parameters ?? []).length > 0,
        issue:
            'Its parameters ({parameters}) stay declared but no longer change anything: the shape is made at ' +
            "their default values, and whatever asks for other values (an alias with 'with:', an assembly naming " +
            "'{name};{parameter}=...') gets that same shape.",
    },
    {
        from: REFERENCE_TYPES,
        to: 'any',
        issue:
            "'{name}' stops following the part it points at: it becomes a copy of that part as it is now, and " +
            'later changes to it are no longer picked up here.',
    },
    {
        from: REFERENCE_TYPES,
        to: 'any',
        issue:
            'A copy of the file that part is made from is written into this package, and stays there beside the ' +
            "converted file. If that part has no file of its own (a 'basic' or an 'extrude' part), the " +
            'conversion fails.',
    },
    {
        from: NATIVE_CAD_TYPES,
        to: 'any',
        issue:
            'The link to the {from} document is lost: what is saved in {file} later is no longer picked up. Only ' +
            "the solid PartCAD reads out of it is kept, as it always was: none of the document's features, " +
            'sketches or constraints.',
    },
    {
        from: MEASURED_TYPES,
        to: 'any',
        issue:
            "{file} is no longer read: '{name}' keeps the solid PartCAD made from the measurements, at the " +
            'resolution it was made at, and the settings it was made with stay in the declaration unused.',
    },
    {
        from: ['kicad'],
        to: 'any',
        issue:
            "'{name}' stops following the KiCad board: changes to the board no longer reach it, and " +
            "'Open in > KiCad' is no longer offered for it.",
    },
    {
        from: isPackageDefined,
        to: 'any',
        issue:
            "The package that implements '{from}' no longer makes '{name}', and the settings it read from the " +
            'declaration stay there unused.',
    },

    // What the new format cannot hold.
    {
        from: { except: MESH_TYPES },
        to: MESH_TYPES,
        issue:
            'Curved surfaces become flat triangles: arcs, cylinders and fillets are only as exact as the ' +
            'tessellation, and the file is usually larger.',
    },
    {
        from: { except: MESH_TYPES },
        to: MESH_TYPES,
        issue:
            'Its faces and edges are lost as such: whatever selects one (a comment on a face, a CadQuery or ' +
            "build123d selector) no longer finds what it names, and a STEP or IGES exported from '{name}' is made " +
            'of triangles.',
    },
    {
        from: MESH_TYPES,
        to: SOLID_FILE_TYPES,
        issue:
            'The triangles do not become curved surfaces again: the solid is made of one flat face per ' +
            'triangle, which is large and slow to work with, and a mesh that is not closed does not make a ' +
            'valid solid.',
    },
    {
        from: 'any',
        to: ['stl'],
        issue: 'An STL file holds triangles and nothing else: colours, materials and names are lost.',
    },
    {
        from: 'any',
        to: ['brep'],
        issue:
            "BREP is OpenCASCADE's own format: few applications outside those built on OpenCASCADE (FreeCAD, " +
            'CadQuery, build123d) open it, and it holds no colours or names.',
    },
    {
        from: 'any',
        to: ['iges'],
        issue:
            'IGES is an older exchange format: many applications read it back as loose surfaces rather than a ' +
            'solid, and colours and names may not survive.',
    },
    {
        from: 'any',
        to: ['gltf'],
        issue:
            "It is written as '{output}', with its buffers in '{name}.bin', rather than as the '.gltf' or " +
            "'.glb' that glTF files usually are.",
    },

    // What happens to the package, whatever the formats.
    {
        from: 'any',
        to: 'any',
        issue:
            "A file called '{output}' is written into the package (beside its current file, where it has one), " +
            'replacing any file of that name already there.',
    },
    {
        from: { except: REFERENCE_TYPES },
        to: 'any',
        when: (conversion) => conversion.file !== undefined,
        issue: 'Nothing reads {file} any more: it is left where it is, and deleting it is up to you.',
    },
    {
        from: 'any',
        to: 'any',
        issue:
            "Its declaration in 'partcad.yaml' is written again from what PartCAD read: comments written " +
            "inside it are lost, and defaults PartCAD filled in (such as 'manufacturable: true') are written out.",
    },
    {
        from: 'any',
        to: { except: MESH_TYPES },
        issue: "Comments pinned to a face or an edge by number ('face:12') may point at a different one afterwards.",
    },
];

function matches(set: TypeSet, type: string): boolean {
    if (set === 'any') {
        return true;
    }
    if (typeof set === 'function') {
        return set(type);
    }
    if ('except' in set) {
        return !set.except.includes(type);
    }
    return set.includes(type);
}

/** The last part of a path, whichever separator wrote it: the daemon may be on another system than this one. */
function fileName(file: string): string {
    return file.split(/[\\/]/).pop() || file;
}

/** The file a conversion into ``to`` writes for the part ``name``. */
export function conversionOutput(name: string, to: string): string {
    const extension = PART_CONVERT_TARGETS.find((target) => target.type === to)?.extension ?? to;
    return `${name}.${extension}`;
}

/** The rows of `CONVERSION_ISSUES` the conversion is one of, the worst first. */
export function conversionRows(conversion: Conversion): ConversionIssue[] {
    return CONVERSION_ISSUES.filter(
        (row) =>
            matches(row.from, conversion.from) &&
            matches(row.to, conversion.to) &&
            (row.when === undefined || row.when(conversion)),
    );
}

/** What each of `conversionRows` says of the conversion, filled in. */
export function conversionIssues(conversion: Conversion): string[] {
    const parameters = conversion.parameters ?? [];
    const values: Record<string, string> = {
        name: conversion.name,
        from: partTypeLabel(conversion.from),
        to: partTypeLabel(conversion.to),
        file: conversion.file === undefined ? 'its file' : `'${fileName(conversion.file)}'`,
        output: conversionOutput(conversion.name, conversion.to),
        parameters: parameters.join(', '),
        parameter: parameters[0] ?? '',
    };
    return conversionRows(conversion).map((row) =>
        row.issue.replace(/\{(\w+)\}/g, (placeholder, key: string) => values[key] ?? placeholder),
    );
}

/** The question asked before converting: a one-line question, and the issues as its detail. */
export function conversionQuestion(conversion: Conversion): { message: string; detail: string } {
    const issues = conversionIssues(conversion);
    const message = `Convert '${conversion.name}' from ${partTypeLabel(conversion.from)} to ${partTypeLabel(conversion.to)}?`;
    const detail = [
        'Potential issues:',
        ...issues.map((issue) => `• ${issue}`),
        "Nothing is deleted: under version control, restoring 'partcad.yaml' takes the part back.",
    ].join('\n\n');
    return { message, detail };
}
