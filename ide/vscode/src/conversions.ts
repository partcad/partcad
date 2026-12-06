//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What an object's type can be changed into -- in the Inspector's Type list and
// in the Explorer's "Convert to" menu -- and what to warn about before it is.
//
// Changing it runs `convert.object`, which is what `pc convert part|sketch|assembly
// <name> -t <type>` sends: the object is written out as a file of the new type
// and its declaration rewritten to name that file. So the types offered are the
// conversion's targets, the CLI's lists: `PART_CONVERT_TARGETS` and the two
// beside it are copies of them, and `tests/partcad_client/test_vscode_conversions.py`
// reads this file and fails when one disagrees with the CLI, when an extension
// below is not the one PartCAD writes the type in, and when the mesh types are
// not PartCAD's.
//
// Two things the daemon would do are not offered, by choice. An ASSY assembly is
// not converted into anything: it is PartCAD's own way of stating an assembly,
// and every other form holds less of it. And an object whose parameters make it
// what it is -- a script, a type a package implements, an alias or an enrich --
// is not converted while it declares any, because the conversion would make one
// fixed shape of their default values. `pc convert` still does both.
//
// The issues are hardcoded tables, one per kind of object, of what can go wrong
// for a pair of source and destination types: each row names the types it is
// about on either side, and a pair is shown every row that names it. Each one
// was seen to happen, or follows from what the format holds; keep it that way,
// because a warning that cries wolf is one nobody reads twice.
//
// Kept free of `vscode` so that it is tested as it is, without a window.
//

import { PART_TYPE_CHOICES } from './partTypes';

/** The kinds of object whose type can be changed by converting it. */
export type ConvertKind = 'part' | 'sketch' | 'assembly';

export function isConvertKind(kind: string | undefined): kind is ConvertKind {
    return kind === 'part' || kind === 'sketch' || kind === 'assembly';
}

/** One format an object can be converted into. */
export interface ConvertTarget {
    /** The object's `type` afterwards, as `convert.object` takes it in `target_format`. */
    type: string;
    /** What the confirmation and the menu call it. */
    label: string;
    /** The extension of the file the conversion writes, `<name>.<extension>`. */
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

// prettier-ignore
export const SKETCH_CONVERT_TARGETS: ConvertTarget[] = [
    { type: 'svg', label: 'SVG', extension: 'svg' },
    { type: 'dxf', label: 'DXF', extension: 'dxf' },
];

// prettier-ignore
export const ASSEMBLY_CONVERT_TARGETS: ConvertTarget[] = [
    { type: 'assy', label: 'ASSY', extension: 'assy' },
    { type: 'urdf', label: 'URDF', extension: 'urdf' },
];

export const CONVERT_TARGETS: Record<ConvertKind, ConvertTarget[]> = {
    part: PART_CONVERT_TARGETS,
    sketch: SKETCH_CONVERT_TARGETS,
    assembly: ASSEMBLY_CONVERT_TARGETS,
};

// The kinds of part type the issues are written about. The mesh types are held
// to `partcad_client.object_types.PART_TYPE_IS_MESH` by the test, and every type
// named here to be one PartCAD has.
export const SCRIPT_TYPES = ['cadquery', 'build123d', 'sdf', 'scad', 'chili3d'];
export const SOLID_FILE_TYPES = ['step', 'brep', 'iges'];
export const MESH_TYPES = ['stl', '3mf', 'obj', 'gltf', 'threejs', 'usd'];
export const NATIVE_CAD_TYPES = ['fcstd', 'f3d', 'sldprt', 'ipt', 'catpart', 'sat', 'pvz'];
export const MEASURED_TYPES = ['heightmap', 'dem', 'pointcloud', 'e57', 'voxels'];
/** Objects that are another object: converting one makes it a copy of what it points at. */
export const REFERENCE_TYPES = ['alias', 'enrich'];

// The same for sketches, held to `partcad_client.object_types.SKETCH_TYPE_EXTENSION`.
export const SKETCH_FILE_TYPES = ['svg', 'dxf'];
export const SKETCH_SCRIPT_TYPES = ['cadquery', 'build123d'];

/**
 * The assembly types a conversion is offered from: URDF, into ASSY. The daemon
 * converts an ASSY assembly into URDF as well, which is deliberately not offered
 * here (see the top of this file).
 */
export const ASSEMBLY_SOURCE_TYPES = ['urdf'];

/**
 * The types whose parameters make the object what it is, of each kind: one of
 * them that declares any is not offered a conversion. A `basic` sketch is among
 * them because its outline can be written in its parameters (`circle: "%d / 2%"`).
 */
const PARAMETRIC_TYPES: Record<ConvertKind, string[]> = {
    part: [...SCRIPT_TYPES, ...REFERENCE_TYPES],
    sketch: ['basic', ...SKETCH_SCRIPT_TYPES, ...REFERENCE_TYPES],
    assembly: [...REFERENCE_TYPES],
};

/** A type a package defines for itself (`//pkg:mytype`, `:mytype`), which PartCAD makes through that package. */
export function isPackageDefined(type: string): boolean {
    return type.includes(':');
}

/** What the confirmation calls a type: its name as a target, in "Add part", or the type as it is written. */
export function typeLabel(type: string): string {
    for (const targets of Object.values(CONVERT_TARGETS)) {
        const found = targets.find((target) => target.type === type);
        if (found) {
            return found.label;
        }
    }
    return PART_TYPE_CHOICES.find((choice) => choice.kind === type)?.label ?? type;
}

/** The types an object of ``kind`` and of type ``from`` can be converted into, in the order of its targets. */
export function convertTargets(kind: ConvertKind, from: string): string[] {
    if (kind === 'assembly' && !ASSEMBLY_SOURCE_TYPES.includes(from)) {
        return [];
    }
    return CONVERT_TARGETS[kind].map((target) => target.type).filter((type) => type !== from);
}

/**
 * Every type the editor converts some object into: what the Explorer's
 * "Convert to" menu has an entry for. All of a part's and a sketch's targets,
 * and of an assembly's only what a URDF one becomes.
 */
export const OFFERED_TARGETS: string[] = [
    ...new Set([
        ...PART_CONVERT_TARGETS.map((target) => target.type),
        ...SKETCH_CONVERT_TARGETS.map((target) => target.type),
        ...ASSEMBLY_SOURCE_TYPES.flatMap((from) => convertTargets('assembly', from)),
    ]),
];

/**
 * The types the Inspector's list offers an object of type ``current``: that
 * type, selected, and every one it can be converted into.
 *
 * In the order of its targets when it already is one of them, and after its
 * own type otherwise -- a script's or an alias's type is not one it can be
 * converted back into, and it is what the object is now.
 */
export function typeOptions(kind: ConvertKind, current: string): string[] {
    const targets = CONVERT_TARGETS[kind].map((target) => target.type);
    return targets.includes(current) ? targets : [current, ...targets];
}

/** The object as far as whether it can be converted from the editor goes. */
export interface ConvertibleObject {
    kind: ConvertKind;
    /** The package that declares it, `//` being the workspace's own. */
    pkg: string;
    type: string | undefined;
    /** The file it is made from (`item_path`), if it has one. */
    file?: string;
    /** The names of the parameters it declares. */
    parameters?: string[];
}

/**
 * Why ``object`` is not offered a conversion, or undefined when it is.
 *
 * All of it is known before anything is asked. That it is a type there is a
 * conversion from: a URDF assembly and no other. That its parameters do not
 * make it what it is (see `PARAMETRIC_TYPES`). That there is something to
 * convert: a part with no file of its own -- `basic`, `extrude`, `boolean` --
 * is refused by the conversion ("Source file ... does not exist"), while a
 * sketch without one is drawn by PartCAD and converted from that drawing. And
 * that it is this workspace's to rewrite: an object with a file is offered when
 * that file is in the workspace, which is what keeps the editor from rewriting
 * a package the workspace imports -- the daemon refuses only a revision, and a
 * dependency's checkout is somebody else's package all the same. One without a
 * file -- an alias, an enrich, a `basic` sketch -- is offered in the
 * workspace's own package (`//`), the one package known to be the user's
 * without a file to go by.
 */
export function whyNotConvertible(
    object: ConvertibleObject,
    isInWorkspace: (file: string) => boolean,
): string | undefined {
    const { kind, type } = object;
    if (!type) {
        return `The ${kind} declares no type to convert from.`;
    }
    if (convertTargets(kind, type).length === 0) {
        return type === 'assy'
            ? "An ASSY assembly is PartCAD's own way of stating one, and is not converted into anything else here."
            : `Only a URDF assembly is converted here: ${article(type)} '${type}' one is not.`;
    }
    const parameters = object.parameters ?? [];
    if (parameters.length > 0 && (PARAMETRIC_TYPES[kind].includes(type) || isPackageDefined(type))) {
        return (
            `Its parameters (${parameters.join(', ')}) make it what it is: converted, it would be one fixed ` +
            `shape made at their default values, so it is not offered here ('pc convert ${kind}' still does it).`
        );
    }
    if (REFERENCE_TYPES.includes(type) || (object.file === undefined && kind === 'sketch')) {
        return object.pkg === '//'
            ? undefined
            : `Only ${article(type)} ${type} ${kind} declared in this workspace's own package is converted here.`;
    }
    if (object.file === undefined) {
        return `${article(type, true)} '${type}' ${kind} has no file of its own to convert.`;
    }
    if (!isInWorkspace(object.file)) {
        return 'Its file is not in this workspace: it belongs to a package the workspace imports.';
    }
    return undefined;
}

/** An object as the Explorer lists it and hands it to the Inspector. */
export interface ListedObject {
    pkg: string;
    itemPath?: string;
    config?: {
        type?: string;
        // eslint-disable-next-line @typescript-eslint/naming-convention
        item_path?: string;
        parameters?: Record<string, unknown>;
    };
}

/** What `whyNotConvertible` is asked about an object the Explorer lists. */
export function asConvertible(kind: ConvertKind, object: ListedObject): ConvertibleObject {
    return {
        kind,
        pkg: object.pkg,
        type: object.config?.type,
        // 'item_path' rather than 'itemPath': the tree sets the latter only for
        // the files this editor edits, and a STEP part has a file to convert too.
        file: object.config?.item_path ?? object.itemPath,
        parameters: Object.keys(object.config?.parameters ?? {}),
    };
}

/**
 * What the Explorer's "Convert to" menu reads off a row: `;convertTo:<type>`
 * for every type the object is offered a conversion into, after the value the
 * rest of the menus compare (see `PartcadItem`). Empty when it is offered none.
 */
export const CONVERT_TO_TOKEN = ';convertTo:';

export function convertToTokens(
    kind: ConvertKind,
    object: ListedObject,
    isInWorkspace: (file: string) => boolean,
): string {
    const convertible = asConvertible(kind, object);
    if (!convertible.type || whyNotConvertible(convertible, isInWorkspace) !== undefined) {
        return '';
    }
    return convertTargets(kind, convertible.type)
        .map((type) => CONVERT_TO_TOKEN + type)
        .join('');
}

function article(word: string, capital = false): string {
    const an = /^[aeiou]/i.test(word) ? 'an' : 'a';
    return capital ? an[0].toUpperCase() + an.substring(1) : an;
}

/** A conversion the user has asked for, as far as what to warn about goes. */
export interface Conversion {
    kind: ConvertKind;
    /** The object's name. */
    name: string;
    /** Its type now. */
    from: string;
    /** The type it is to become, one of `convertTargets`. */
    to: string;
    /** The file it is made from now (`item_path`), if it has one. */
    file?: string;
}

/** The types one side of a row of the issues is about. */
type TypeSet = 'any' | readonly string[] | { except: readonly string[] } | ((type: string) => boolean);

/** One row of the issues of a kind of object. */
export interface ConversionIssue {
    /** The source types it is about. */
    from: TypeSet;
    /** The destination types it is about. */
    to: TypeSet;
    /** Only where this holds as well. */
    when?: (conversion: Conversion) => boolean;
    /**
     * What to say. `{name}`, `{kind}`, `{from}`, `{to}`, `{file}` (the current
     * file's name) and `{output}` (the file written) are filled in.
     */
    issue: string;
}

const hasFile = (conversion: Conversion) => conversion.file !== undefined;

/**
 * What can go wrong converting a part from one type to another, the worst first.
 *
 * Hardcoded, on purpose: these are statements about formats and about what the
 * conversion does, not something PartCAD can be asked. The ones about a script,
 * an alias, the files and the declaration are what `pc convert part` was seen to
 * do on a scratch package (see the test of this table for each).
 */
export const PART_CONVERSION_ISSUES: ConversionIssue[] = [
    // What stops being followed.
    {
        from: SCRIPT_TYPES,
        to: 'any',
        issue:
            "The script stops being run: '{name}' becomes a fixed shape, made once from {file} as it is now, " +
            'and later edits to the script no longer change it.',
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
        to: ['stl', 'obj', 'threejs'],
        issue: 'PartCAD writes {to} as triangles and nothing else: colours, materials and names are lost.',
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
        when: hasFile,
        issue: 'Nothing reads {file} any more: it is left where it is, and deleting it is up to you.',
    },
    {
        from: 'any',
        to: { except: MESH_TYPES },
        issue: "Comments pinned to a face or an edge by number ('face:12') may point at a different one afterwards.",
    },
];

/**
 * What can go wrong converting a sketch, the worst first.
 *
 * A sketch is converted by drawing it -- what PartCAD reads of it, at its own
 * size, through the exact projection -- into the new file, and its declaration
 * keeps only what it says of the sketch itself (`DESCRIBING_KEYS` in
 * `partcad.actions.sketch.convert`). Each row was seen on a scratch package.
 */
export const SKETCH_CONVERSION_ISSUES: ConversionIssue[] = [
    // What stops being followed.
    {
        from: SKETCH_SCRIPT_TYPES,
        to: 'any',
        issue:
            "The script stops being run: '{name}' becomes a fixed drawing, made once from {file} as it is now, " +
            'and later edits to the script no longer change it.',
    },
    {
        from: ['basic'],
        to: 'any',
        issue:
            "'{name}' stops being drawn from the outline its declaration states: that outline is drawn into " +
            "'{output}', and taken out of the declaration.",
    },
    {
        from: REFERENCE_TYPES,
        to: 'any',
        issue:
            "'{name}' stops following the sketch it points at: it becomes a copy of that sketch as it is now, " +
            "and later changes to it are no longer picked up here. If that sketch has no file of its own (a 'basic' " +
            'one), the conversion fails.',
    },
    {
        from: isPackageDefined,
        to: 'any',
        issue: "The package that implements '{from}' no longer makes '{name}'.",
    },

    // What the new format cannot hold.
    {
        from: 'any',
        to: ['svg'],
        issue:
            'An SVG file has no origin: PartCAD reads one with the lower left corner of its page at the origin, ' +
            "so '{name}' moves off the place it was drawn at, and so does whatever is placed by it.",
    },
    {
        from: 'any',
        to: ['dxf'],
        issue:
            'PartCAD writes a DXF file in straight lines: every arc, circle and curve becomes a chain of short ' +
            'segments.',
    },
    {
        from: SKETCH_FILE_TYPES,
        to: 'any',
        issue:
            '{file} is drawn again rather than copied: only the outline PartCAD reads of it is kept, and its ' +
            'text, dimensions, hatching, colours and line styles are not.',
    },

    // What happens to the package, whatever the formats.
    {
        from: 'any',
        to: 'any',
        issue: "A file called '{output}' is written into the package, replacing any file of that name already there.",
    },
    {
        from: { except: REFERENCE_TYPES },
        to: 'any',
        when: hasFile,
        issue: 'Nothing reads {file} any more: it is left where it is, and deleting it is up to you.',
    },
    {
        from: 'any',
        to: 'any',
        issue:
            "In 'partcad.yaml', the settings only its old type reads are taken out of its declaration (a DXF's " +
            "layers and units, an SVG's reading options, a basic sketch's outline); what it says of the sketch itself -- " +
            'its description, comments and requirements -- stays as written.',
    },
    {
        from: 'any',
        to: 'any',
        issue: "Comments pinned to an edge by number ('edge:3') may point at a different one afterwards.",
    },
];

/**
 * What can go wrong converting an assembly: from URDF into ASSY, the one
 * conversion offered (see `ASSEMBLY_SOURCE_TYPES`).
 *
 * What the conversion does is in `partcad.actions.assembly.convert.urdf_to_assy`,
 * and what it keeps and loses in "Reading one" and the table after it in
 * `docs/source/digital_thread/lifecycle/simulation.rst`.
 */
export const ASSEMBLY_CONVERSION_ISSUES: ConversionIssue[] = [
    {
        from: ['urdf'],
        to: ['assy'],
        issue:
            '{file} stops being read: it and the meshes it names are left where they are, and later changes to ' +
            "them no longer reach '{name}'.",
    },
    {
        from: ['urdf'],
        to: ['assy'],
        issue:
            "Every link becomes an 'stl' part of this package, '{name}/<link>', written as '{name}/<link>.stl': " +
            'its shapes become triangles, a box or a cylinder of the URDF too, and a part or a file of that name ' +
            'already there is replaced.',
    },
    {
        from: ['urdf'],
        to: ['assy'],
        issue:
            "Every joint becomes a pair of interfaces of this package, which '{output}' connects the parts " +
            'through; a chain of joints through a link with no geometry is folded into the last of them.',
    },
    {
        from: ['urdf'],
        to: ['assy'],
        issue: "What an assembly cannot hold is lost: transmissions, sensors and 'ros2_control' blocks.",
    },
    {
        from: ['urdf'],
        to: ['assy'],
        issue:
            "In 'partcad.yaml', its declaration keeps its description and requirements and names '{output}'; " +
            'any other setting of the URDF assembly is taken out of it.',
    },
];

export const CONVERSION_ISSUES: Record<ConvertKind, ConversionIssue[]> = {
    part: PART_CONVERSION_ISSUES,
    sketch: SKETCH_CONVERSION_ISSUES,
    assembly: ASSEMBLY_CONVERSION_ISSUES,
};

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

/** The file a conversion of the ``kind`` called ``name`` into ``to`` writes. */
export function conversionOutput(kind: ConvertKind, name: string, to: string): string {
    const extension = CONVERT_TARGETS[kind].find((target) => target.type === to)?.extension ?? to;
    return `${name}.${extension}`;
}

/** The rows of the issues of its kind the conversion is one of, the worst first. */
export function conversionRows(conversion: Conversion): ConversionIssue[] {
    return CONVERSION_ISSUES[conversion.kind].filter(
        (row) =>
            matches(row.from, conversion.from) &&
            matches(row.to, conversion.to) &&
            (row.when === undefined || row.when(conversion)),
    );
}

/** What each of `conversionRows` says of the conversion, filled in. */
export function conversionIssues(conversion: Conversion): string[] {
    const values: Record<string, string> = {
        name: conversion.name,
        kind: conversion.kind,
        from: typeLabel(conversion.from),
        to: typeLabel(conversion.to),
        file: conversion.file === undefined ? 'its file' : `'${fileName(conversion.file)}'`,
        output: conversionOutput(conversion.kind, conversion.name, conversion.to),
    };
    return conversionRows(conversion).map((row) => {
        const issue = row.issue.replace(/\{(\w+)\}/g, (placeholder, key: string) => values[key] ?? placeholder);
        // A row that starts with a placeholder starts with whatever fills it.
        return issue.charAt(0).toUpperCase() + issue.substring(1);
    });
}

/** The question asked before converting: a one-line question, and the issues as its detail. */
export function conversionQuestion(conversion: Conversion): { message: string; detail: string } {
    const issues = conversionIssues(conversion);
    const message = `Convert '${conversion.name}' from ${typeLabel(conversion.from)} to ${typeLabel(conversion.to)}?`;
    const detail = [
        'Potential issues:',
        ...issues.map((issue) => `• ${issue}`),
        `Nothing is deleted: under version control, restoring 'partcad.yaml' takes the ${conversion.kind} back.`,
    ].join('\n\n');
    return { message, detail };
}
