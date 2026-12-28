//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//

/**
 * The objects a `partcad.yaml` names, and where it names each: every object
 * and every dependency it declares, by its own name, and every object a
 * declaration points at -- what an alias is of, what an extrude is drawn from,
 * the interfaces a part implements, the colour a part is in.
 *
 * Read off the text through `outline` (`declarations.ts`), so what the editor
 * holds, saved or not. Each reference comes with the pattern PartCAD would
 * resolve -- a name of this package, or `<package>:<object>` relative to it --
 * and the Explorer's kind of what it names; which package that is relative to
 * is the caller's to know. A key or a value with a template expression
 * (`{{ }}`) or a PartCAD expression (`%...%`) in it names no one object as
 * written, and is left out.
 *
 * Which fields name objects is `RULES`, kept by hand: the schema marks some of
 * them (`object-reference` in `src/partcad_utils/schema/partcad.json`) and not
 * all, and the factories that read the rest each read their own.
 * `configReferences.test.ts` holds the table to the schema both ways it can: a
 * field the schema marks as a reference is one of these, and every field these
 * name is one the schema has.
 *
 * No `vscode` here, so that it can be tested as the text it reads.
 */

import { DEPENDENCIES_SECTION, Field, SECTION_OF, Span, YamlNode, isTemplated, outline } from './declarations';

/** What a reference names, as the Explorer calls it, and how to find it. */
export interface ConfigReference {
    /** The Explorer's item type of what it names: an object's kind, or 'package'. */
    kind: string;
    /** Where it is written: what the link is on. */
    span: Span;
    /**
     * What PartCAD resolves, against the package the file belongs to
     * (`resolveResourcePath`): `<object>`, `:<object>` or `<package>:<object>`,
     * and for a package `<package>:`, its name and nothing after the ':'.
     */
    pattern: string;
    /** Which entry of `RULES` found it. */
    rule: string;
}

/** The section each kind of object is declared in, the other way round. */
const KIND_OF_SECTION: Record<string, string> = Object.fromEntries(
    Object.entries(SECTION_OF).map(([kind, section]) => [section, kind]),
);

/** Whether a key or a value names one object as it is written. */
function literal(text: string): boolean {
    return text !== '' && !isTemplated(text) && !text.includes('%');
}

/**
 * Whether a colour, a material or a finish is named by reference: one written
 * as a word or as numbers (`red`, `"#C91A09"`) is a colour of its own, not a
 * declaration (`object_dependencies._package_of`).
 */
function cmfReference(text: string): boolean {
    return text.includes(':') && !text.startsWith('#');
}

/**
 * A name in the package a declaration's `package:` names (`project:`, its older
 * spelling), as `reference.source_of` and an extrude's sketch put them
 * together: `''` and `this` are the declaring package, and anything else is
 * resolved against it.
 */
export function inPackage(name: string, pkg: string | undefined): string {
    if (pkg === undefined) {
        return name;
    }
    return pkg === '' || pkg === 'this' ? `:${name}` : `${pkg}:${name}`;
}

function child(node: YamlNode | undefined, name: string): YamlNode | undefined {
    return node?.children.find((candidate) => candidate.name === name);
}

/** What a reference rule is handed: one declaration, of one kind, and where to put what it finds. */
interface Context {
    kind: string;
    entry: YamlNode;
    found: (kind: string, at: Field | Span, pattern: string, rule: string) => void;
}

/**
 * Every value, key and item of ``node`` that is a reference to a ``kind``:
 * its value, the keys of its mapping, the items of its list, whichever it has.
 */
function namesIn(node: YamlNode | undefined, kind: string, rule: string, context: Context): void {
    if (node === undefined) {
        return;
    }
    if (node.value !== undefined) {
        context.found(kind, node.value, node.value.value, rule);
    }
    for (const key of node.children) {
        if (!key.templated) {
            context.found(kind, key.nameSpan, key.name, rule);
        }
    }
    for (const item of node.items) {
        context.found(kind, item, item.value, rule);
    }
}

/** The `sketch:` of every instance under ``node``: `<interface>: {<instance>: {sketch: ...}}`. */
function instanceSketches(node: YamlNode | undefined, rule: string, context: Context): void {
    for (const iface of node?.children ?? []) {
        for (const instance of iface.children) {
            const sketch = child(instance, 'sketch')?.value;
            if (sketch !== undefined) {
                context.found('sketch', sketch, sketch.value, rule);
            }
        }
    }
}

/** A reference rule: the kinds of declaration it reads, and the schema fields it reads, as JSON pointers. */
export interface Rule {
    name: string;
    /** The kinds of declaration it applies to (`SECTION_OF`'s), or 'package' for the file's own top level. */
    kinds: string[];
    /** Where the schema has what it reads: `<section>.<field>[.<field>...]`, `*` for any key. */
    fields: string[];
    read: (context: Context) => void;
}

/** Which fields of a declaration name another object: see the module's comment. */
export const RULES: Rule[] = [
    {
        // What an alias or an enrich is of: `source:` in the package `package:`
        // names, or, with no `source:`, the object of its own name there.
        name: 'source',
        kinds: ['part', 'assembly', 'sketch', 'scene', 'color', 'material', 'finish'],
        fields: [
            'parts.*.source',
            'parts.*.package',
            'assemblies.*.source',
            'assemblies.*.package',
            'sketches.*.source',
            'sketches.*.package',
            'scenes.*.source',
            'scenes.*.package',
            'colors.*.source',
            'materials.*.source',
            'finishes.*.source',
        ],
        read: ({ kind, entry, found }) => {
            const source = child(entry, 'source')?.value;
            const pkg = (child(entry, 'package') ?? child(entry, 'project'))?.value;
            const type = child(entry, 'type')?.value?.value;
            if (source !== undefined) {
                found(kind, source, inPackage(source.value, pkg?.value), 'source');
            } else if (pkg !== undefined && (type === 'alias' || type === 'enrich')) {
                found(kind, pkg, inPackage(entry.name, pkg.value), 'source');
            }
        },
    },
    {
        // What an extrude, a sweep or a scene of walls is drawn from, in the
        // package `package:` names when nothing else takes it.
        name: 'sketch',
        kinds: ['part', 'scene'],
        fields: ['parts.*.sketch', 'scenes.*.sketch'],
        read: ({ entry, found }) => {
            const sketch = child(entry, 'sketch')?.value;
            const pkg =
                child(entry, 'source') === undefined ? (child(entry, 'package') ?? child(entry, 'project')) : undefined;
            if (sketch !== undefined) {
                found('sketch', sketch, inPackage(sketch.value, pkg?.value?.value), 'sketch');
            }
        },
    },
    {
        // The part a picture of this one draws in its place.
        name: 'visual',
        kinds: ['part'],
        fields: ['parts.*.visual'],
        read: ({ entry, found }) => {
            const visual = child(entry, 'visual')?.value;
            if (visual !== undefined) {
                found('part', visual, visual.value, 'visual');
            }
        },
    },
    {
        // What a scene's world is made of: the material it is filled with, stated
        // bare or beside its velocity, the one above its surface, and its ground's.
        name: 'medium',
        kinds: ['scene'],
        fields: ['scenes.*.medium', 'scenes.*.medium.material', 'scenes.*.surface.above', 'scenes.*.ground.material'],
        read: ({ entry, found }) => {
            const medium = child(entry, 'medium');
            const named: [YamlNode | undefined, string][] = [
                [medium, 'medium'],
                [child(medium, 'material'), 'medium'],
                [child(child(entry, 'surface'), 'above'), 'surface'],
                [child(child(entry, 'ground'), 'material'), 'ground'],
            ];
            for (const [node, role] of named) {
                const material = node?.value;
                if (material !== undefined && cmfReference(material.value)) {
                    found('material', material, material.value, role);
                }
            }
        },
    },
    {
        // The colour a material claims for its natural surface.
        name: 'material color',
        kinds: ['material'],
        fields: ['materials.*.color'],
        read: ({ entry, found }) => {
            const color = child(entry, 'color')?.value;
            if (color !== undefined && cmfReference(color.value)) {
                found('color', color, color.value, 'material color');
            }
        },
    },
    {
        // The colour, the material and the finish an object is in: its
        // parameters of those names, short form or `default:`, and the values
        // an enrich gives them.
        name: 'cmf',
        kinds: ['part', 'assembly', 'scene'],
        fields: ['parts.*.parameters', 'parts.*.with', 'assemblies.*.parameters', 'scenes.*.parameters'],
        read: ({ entry, found }) => {
            for (const cmf of ['color', 'material', 'finish']) {
                const parameter = child(child(entry, 'parameters'), cmf);
                const values = [
                    parameter?.value ?? child(parameter, 'default')?.value,
                    child(child(entry, 'with'), cmf)?.value,
                ];
                for (const value of values) {
                    if (value !== undefined && cmfReference(value.value)) {
                        found(cmf, value, value.value, 'cmf');
                    }
                }
            }
        },
    },
    {
        // The interfaces an object implements, and the boundary an instance of
        // one is drawn with.
        name: 'implements',
        kinds: ['part', 'assembly', 'sketch'],
        fields: ['parts.*.implements', 'assemblies.*.implements'],
        read: (context) => {
            const implemented = child(context.entry, 'implements');
            namesIn(implemented, 'interface', 'implements', context);
            instanceSketches(implemented, 'implements', context);
        },
    },
    {
        // The interfaces an interface inherits, and the boundary an inherited
        // instance is drawn with.
        name: 'inherits',
        kinds: ['interface'],
        fields: ['interfaces.*.inherits'],
        read: (context) => {
            const inherited = child(context.entry, 'inherits');
            namesIn(inherited, 'interface', 'inherits', context);
            instanceSketches(inherited, 'inherits', context);
        },
    },
    {
        // The interface this one is another name for: `alias:`, or the
        // reference an interface is declared as outright.
        name: 'interface alias',
        kinds: ['interface'],
        fields: ['interfaces.*.alias'],
        read: ({ entry, found }) => {
            const alias = child(entry, 'alias')?.value ?? entry.value;
            if (alias !== undefined) {
                found('interface', alias, alias.value, 'interface alias');
            }
        },
    },
    {
        // The interfaces an interface can be connected to.
        name: 'mates',
        kinds: ['interface'],
        fields: ['interfaces.*.mates'],
        read: (context) => namesIn(child(context.entry, 'mates'), 'interface', 'mates', context),
    },
    {
        // The sketch a port is drawn with.
        name: 'port sketch',
        kinds: ['part', 'assembly', 'sketch', 'interface'],
        fields: ['parts.*.ports', 'assemblies.*.ports', 'interfaces.*.ports'],
        read: ({ entry, found }) => {
            for (const port of child(entry, 'ports')?.children ?? []) {
                const sketch = child(port, 'sketch')?.value;
                if (sketch !== undefined) {
                    found('sketch', sketch, sketch.value, 'port sketch');
                }
            }
        },
    },
];

/** The rules the file's own top level is read with: what is not in any declaration. */
export const PACKAGE_RULES: Rule[] = [
    {
        // The assembly a package is pictured by, in the package `package:` names,
        // and that package.
        name: 'cover',
        kinds: ['package'],
        fields: ['cover.assembly', 'cover.package'],
        read: ({ entry, found }) => {
            const assembly = child(entry, 'assembly')?.value;
            const pkg = child(entry, 'package')?.value;
            if (assembly !== undefined) {
                found('assembly', assembly, inPackage(assembly.value, pkg?.value), 'cover');
            }
            if (pkg !== undefined) {
                found('package', pkg, `${pkg.value}:`, 'cover');
            }
        },
    },
    {
        // Matings declared apart from both interfaces: each source, then what it mates with.
        name: 'mates',
        kinds: ['package'],
        fields: ['mates'],
        read: (context) => {
            for (const source of context.entry.children) {
                if (!source.templated) {
                    context.found('interface', source.nameSpan, source.name, 'mates');
                }
                namesIn(source, 'interface', 'mates', context);
            }
        },
    },
];

/**
 * Every object a `partcad.yaml` names, in the order it is written: each object
 * and dependency it declares, by its name (rule 'declaration' and
 * 'dependency'), and each reference `RULES` and `PACKAGE_RULES` find.
 */
export function configReferences(text: string): ConfigReference[] {
    const references: ConfigReference[] = [];
    const found = (kind: string, at: Field | Span, pattern: string, rule: string) => {
        if (literal(pattern)) {
            references.push({ kind, span: 'span' in at ? at.span : at, pattern, rule });
        }
    };
    for (const top of outline(text)) {
        const kind = KIND_OF_SECTION[top.name];
        if (kind !== undefined) {
            for (const entry of top.children) {
                // A name a template makes is no one object, but what the
                // declaration points at may still be written as it is.
                if (!entry.templated) {
                    found(kind, entry.nameSpan, `:${entry.name}`, 'declaration');
                }
                const context: Context = { kind, entry, found };
                RULES.filter((rule) => rule.kinds.includes(kind)).forEach((rule) => rule.read(context));
            }
        } else if (top.name === DEPENDENCIES_SECTION) {
            for (const entry of top.children) {
                if (!entry.templated) {
                    found('package', entry.nameSpan, `${entry.name}:`, 'dependency');
                }
            }
        } else {
            const rule = PACKAGE_RULES.find((candidate) => candidate.name === top.name);
            rule?.read({ kind: 'package', entry: top, found });
        }
    }
    return references.sort((a, b) => a.span.line - b.span.line || a.span.start - b.span.start);
}
