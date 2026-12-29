//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//

/**
 * The objects an ASSY file places: every node's `part:`, `assembly:` or
 * `scene:`, with the `package:` the node names it in, if it does.
 *
 * Read off the text a line at a time, as `declarations.ts` reads a
 * `partcad.yaml` and for the same reasons: the file is a Jinja2 template, and
 * what is wanted is where each reference is written in the editor's buffer. A
 * node is the mapping a `- ` starts (or the file's own top-level mapping), and
 * its keys are the ones at the column its first key is at, until a line starts
 * left of that column; the mapping under one of its keys (`connect:`) is not a
 * node, and a block scalar's lines are nobody's keys. A reference
 * whose value, or whose node's `package:`, is a template expression names no
 * one object as written, and is left out.
 *
 * No `vscode` here, so that it can be tested as the text it reads.
 */

import { Span, Field, blankAt, isTemplated, keyAt, maskTags, startsBlock, valueAt } from './declarations';

/** The keys a node names the object it places with. */
export const REFERENCE_KINDS = ['part', 'assembly', 'scene'] as const;

export type ReferenceKind = (typeof REFERENCE_KINDS)[number];

/** One object an ASSY file places, as it is written. */
export interface AssyReference {
    kind: ReferenceKind;
    /** The value as written: an object of the file's package, or `<package>:<object>`. */
    value: string;
    /** Where the value is written, inside its quotes if it has any. */
    span: Span;
    /** The node's `package:`, if it has one. */
    package?: string;
}

/**
 * The name of the object a node places, as `AssyFactory.node_object_name` puts
 * it together before resolving it: `<package>:<object>` where the node says
 * `package:`, and `:<object>` -- this package -- where the value names none.
 */
export function referencePattern(reference: Pick<AssyReference, 'value' | 'package'>): string {
    if (reference.package !== undefined) {
        return `${reference.package}:${reference.value}`;
    }
    return reference.value.includes(':') ? reference.value : `:${reference.value}`;
}

interface Node {
    column: number;
    /**
     * Whether it is a node at all: the file's own mapping, or one a `- `
     * starts. The mapping under a key -- a `connect:` -- is a node's field.
     */
    places: boolean;
    reference?: { kind: ReferenceKind; field: Field };
    package?: Field;
}

/** The objects the ASSY file ``text`` places, in the order they are written. */
export function assyReferences(text: string): AssyReference[] {
    const nodes: Node[] = [];
    const open: Node[] = [];
    let blockAbove: number | undefined;

    maskTags(text)
        .split(/\r\n|\r|\n/)
        .forEach((line, number) => {
            let indent = 0;
            while (line[indent] === ' ') {
                indent++;
            }
            const blank = line.trim() === '';
            if (blockAbove !== undefined) {
                if (blank || indent > blockAbove) {
                    return;
                }
                blockAbove = undefined;
            }
            if (blank || line[indent] === '#' || line[indent] === '\t') {
                return;
            }
            // Every node whose keys are right of where this line starts has ended.
            while (open.length > 0 && open[open.length - 1].column > indent) {
                open.pop();
            }
            // Past the '- ' that starts a node, if this line has one.
            let column = indent;
            while (line[column] === '-' && blankAt(line, column + 1)) {
                column++;
                while (line[column] === ' ') {
                    column++;
                }
            }
            const key = keyAt(line, column);
            if (key === undefined) {
                return;
            }
            let node = open[open.length - 1];
            if (column > indent || node === undefined || node.column !== column) {
                node = { column, places: column > indent || column === 0 };
                nodes.push(node);
                open.push(node);
            }
            if (startsBlock(line, key.rest)) {
                blockAbove = column;
                return;
            }
            const field = valueAt(line, key.rest, number);
            if (field === undefined) {
                return;
            }
            if (!node.places) {
                return;
            }
            if ((REFERENCE_KINDS as readonly string[]).includes(key.name) && node.reference === undefined) {
                node.reference = { kind: key.name as ReferenceKind, field };
            } else if (key.name === 'package' && node.package === undefined) {
                node.package = field;
            }
        });

    const references: AssyReference[] = [];
    for (const node of nodes) {
        const reference = node.reference;
        if (
            reference === undefined ||
            isTemplated(reference.field.value) ||
            (node.package !== undefined && isTemplated(node.package.value))
        ) {
            continue;
        }
        references.push({
            kind: reference.kind,
            value: reference.field.value,
            span: reference.field.span,
            ...(node.package !== undefined ? { package: node.package.value } : {}),
        });
    }
    return references;
}
