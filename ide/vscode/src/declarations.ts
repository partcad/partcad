//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//

/**
 * Where a `partcad.yaml` declares what: the sections at its top level, the
 * entries in each, and the one-line fields of an entry that the editor points
 * at (`type:`, `path:`).
 *
 * Read off the text a line at a time, not parsed. The file is a Jinja2
 * template that renders to YAML (see docs/notes/vscode/diagnostics.md), so as
 * written it is often not YAML at all, and what is wanted here is a place in
 * what the user wrote -- the editor's buffer, saved or not -- rather than a
 * value. The rules are those of block-style YAML, which is how PartCAD writes
 * the file and how the packages in the index are written: a section is a key
 * at the start of a line, its entries are the keys at the indentation of its
 * first line, and an entry's fields are the keys at the indentation of the
 * first line under it. A tag (`{% ... %}`, `{# ... #}`) is read as the blank
 * it renders to, so a loop or a condition around entries hides none of them.
 *
 * What this does not follow is not found, and the caller falls back on the
 * section or on the file: an entry written in flow style (`{type: step}`), or a
 * name a loop makes (`part_{{ i }}`), which is matched as a pattern instead.
 *
 * No `vscode` here, so that it can be tested as the text it reads.
 */

/** A place on one line: zero-based, the columns `[start, end)`. */
export interface Span {
    line: number;
    start: number;
    end: number;
}

/** A field of an entry that is written on its own line, as `key: value`. */
export interface Field {
    /** The value, unquoted. */
    value: string;
    /** Where the value is written, inside its quotes if it has any. */
    span: Span;
}

/** One entry of a section: an object, a dependency, a colour. */
export interface Declaration {
    /** The key, unquoted: the object's name, unless it is `templated`. */
    name: string;
    /** Where the key is written, quotes included: where the declaration begins. */
    key: Span;
    /** Where the name is written, inside its quotes if it has any. */
    nameSpan: Span;
    /** Whether the key has a template expression in it, and so is no one name as written. */
    templated: boolean;
    /** Its fields written as `key: value` on one line, the first of each name. */
    fields: Record<string, Field>;
    /** All of it, as `outline` reads it. */
    node: YamlNode;
}

/** A section at the top level of the file, with its entries. */
export interface Section {
    name: string;
    key: Span;
    declarations: Declaration[];
}

/**
 * The section of `partcad.yaml` each kind of object is declared in, keyed by
 * the kind as the Explorer calls it: `partcad_utils.object_names.SECTIONS`, and
 * the colours, materials and finishes beside them (`OBJECT_KIND_SECTIONS` in
 * `partcad/project.py`). `tests/partcad_client/test_vscode_declarations.py`
 * holds it to both.
 */
export const SECTION_OF: Record<string, string> = {
    part: 'parts',
    interface: 'interfaces',
    assembly: 'assemblies',
    sketch: 'sketches',
    scene: 'scenes',
    software: 'software',
    color: 'colors',
    material: 'materials',
    finish: 'finishes',
};

/** The section a package lists the packages it depends on in, apart from its subfolders. */
export const DEPENDENCIES_SECTION = 'dependencies';

/** Where something is found, and how sure that is. */
export interface Found {
    span: Span;
    /**
     * `declaration`: the entry with that name. `template`: an entry whose key
     * is a pattern the name matches (`part_{{ i }}`). `section`: no entry, so
     * the section it would be in.
     */
    how: 'declaration' | 'template' | 'section';
}

const TAGS = /\{%[\s\S]*?%\}|\{#[\s\S]*?#\}/g;
const EXPRESSION = /\{\{[\s\S]*?\}\}/g;

/** `text` with every `{% ... %}` and `{# ... #}` blanked out, line breaks and columns kept. */
export function maskTags(text: string): string {
    return text.replace(TAGS, (tag) => tag.replace(/[^\r\n]/g, ' '));
}

/** Whether a line ends at `index` or a blank follows there: what ends a key or a plain value. */
export function blankAt(line: string, index: number): boolean {
    return index >= line.length || line[index] === ' ' || line[index] === '\t';
}

/** Where the quote opening at `start` closes; -1 if it does not on this line. */
function closingQuote(line: string, start: number): number {
    const quote = line[start];
    for (let index = start + 1; index < line.length; index++) {
        if (quote === '"' && line[index] === '\\') {
            index++;
        } else if (line[index] === quote) {
            if (quote === "'" && line[index + 1] === "'") {
                index++;
            } else {
                return index;
            }
        }
    }
    return -1;
}

/** A quoted scalar's value. */
function unquote(quoted: string): string {
    if (quoted.startsWith("'")) {
        return quoted.slice(1, -1).replace(/''/g, "'");
    }
    try {
        return JSON.parse(quoted);
    } catch {
        return quoted.slice(1, -1);
    }
}

/** The characters a plain scalar cannot start with, apart from `{{`, which a template expression does. */
const NOT_PLAIN = new Set(['[', ']', '{', '}', ',', '&', '*', '!', '|', '>', '%', '@', '`', '#', '?']);

export interface KeyAt {
    name: string;
    /** Where the key is written, quotes included. */
    start: number;
    end: number;
    /** Where the name is written, inside its quotes. */
    nameStart: number;
    nameEnd: number;
    /** Just after the ':'. */
    rest: number;
}

/** The mapping key written at `start` of `line`, if one is. */
export function keyAt(line: string, start: number): KeyAt | undefined {
    const first = line[start];
    if (first === '"' || first === "'") {
        const closing = closingQuote(line, start);
        if (closing < 0) {
            return undefined;
        }
        let colon = closing + 1;
        while (line[colon] === ' ' || line[colon] === '\t') {
            colon++;
        }
        if (line[colon] !== ':' || !blankAt(line, colon + 1)) {
            return undefined;
        }
        return {
            name: unquote(line.slice(start, closing + 1)),
            start,
            end: closing + 1,
            nameStart: start + 1,
            nameEnd: closing,
            rest: colon + 1,
        };
    }
    if (first === undefined || (first === '-' && blankAt(line, start + 1))) {
        return undefined;
    }
    if (NOT_PLAIN.has(first) && !line.startsWith('{{', start)) {
        return undefined;
    }
    for (let index = start; index < line.length; index++) {
        if (line[index] === '#' && blankAt(line, index - 1)) {
            return undefined;
        }
        if (line[index] === ':' && blankAt(line, index + 1)) {
            let end = index;
            while (end > start && blankAt(line, end - 1)) {
                end--;
            }
            if (end === start) {
                return undefined;
            }
            return { name: line.slice(start, end), start, end, nameStart: start, nameEnd: end, rest: index + 1 };
        }
    }
    return undefined;
}

/** The scalar written after a key's ':' on the same line, if one is; nothing for a block, a flow collection or an alias. */
export function valueAt(line: string, from: number, number: number): Field | undefined {
    let start = from;
    while (line[start] === ' ' || line[start] === '\t') {
        start++;
    }
    const first = line[start];
    if (first === undefined) {
        return undefined;
    }
    if (first === '"' || first === "'") {
        const closing = closingQuote(line, start);
        if (closing < 0) {
            return undefined;
        }
        return {
            value: unquote(line.slice(start, closing + 1)),
            span: { line: number, start: start + 1, end: closing },
        };
    }
    if (NOT_PLAIN.has(first) && !line.startsWith('{{', start)) {
        return undefined;
    }
    let end = line.length;
    for (let index = start; index < line.length; index++) {
        if (line[index] === '#' && blankAt(line, index - 1)) {
            end = index;
            break;
        }
    }
    while (end > start && blankAt(line, end - 1)) {
        end--;
    }
    return end > start ? { value: line.slice(start, end), span: { line: number, start, end } } : undefined;
}

/** Whether a key or a value has a template expression in it. */
export function isTemplated(text: string): boolean {
    return /\{\{[\s\S]*?\}\}/.test(text);
}

/** One key of a block mapping, with what its value holds as far as the editor needs it. */
export interface YamlNode {
    /** The key, unquoted. */
    name: string;
    /** Where the key is written, quotes included. */
    key: Span;
    /** Where the name is written, inside its quotes if it has any. */
    nameSpan: Span;
    /** Whether the key has a template expression in it. */
    templated: boolean;
    /** Its value, when that is a scalar written on the key's own line. */
    value?: Field;
    /** The keys of the mapping that is its value: the lines under it, or a `{...}` on its line. */
    children: YamlNode[];
    /** The scalars of the sequence that is its value: `- x` lines under it, or a `[...]` on its line. */
    items: Field[];
}

/** Whether a value starts a block scalar, whose lines follow it, more indented. */
export function startsBlock(line: string, from: number): boolean {
    return /^[ \t]*[|>][-+0-9]*[ \t]*(#.*)?$/.test(line.slice(from));
}

/**
 * A flow collection written whole on one line from ``from`` -- `{a: x, b: y}`
 * or `[x, y]` -- as keys or as items; undefined for anything else, or for one
 * that nests another or runs onto the next line.
 */
function flowAt(line: string, from: number, number: number): { keys?: YamlNode[]; items?: Field[] } | undefined {
    let open = from;
    while (line[open] === ' ' || line[open] === '\t') {
        open++;
    }
    const opening = line[open];
    if ((opening !== '{' && opening !== '[') || line.startsWith('{{', open)) {
        return undefined;
    }
    const closing = opening === '{' ? '}' : ']';
    // The elements, split at the commas outside quotes.
    const elements: [number, number][] = [];
    let start = open + 1;
    let quote: string | undefined;
    let closed = false;
    for (let index = open + 1; index < line.length; index++) {
        const character = line[index];
        if (quote !== undefined) {
            if (character === quote) {
                quote = undefined;
            }
        } else if (character === '"' || character === "'") {
            quote = character;
        } else if (character === '{' || character === '[') {
            return undefined;
        } else if (character === ',' || character === closing) {
            elements.push([start, index]);
            start = index + 1;
            if (character === closing) {
                closed = true;
                const rest = line.slice(index + 1).trim();
                if (rest !== '' && !rest.startsWith('#')) {
                    return undefined;
                }
                break;
            }
        } else if (character === '}' || character === ']') {
            return undefined;
        }
    }
    if (!closed) {
        return undefined;
    }
    const fields: Field[] = [];
    const keys: YamlNode[] = [];
    for (const [from, to] of elements) {
        const element = line.slice(0, to);
        let at = from;
        while (element[at] === ' ') {
            at++;
        }
        if (at >= to) {
            continue;
        }
        if (opening === '[') {
            const field = valueAt(element, at, number);
            if (field !== undefined) {
                fields.push(field);
            }
            continue;
        }
        // A key alone ('{a, b}') is a key with no value.
        const key = keyAt(element + ': ', at);
        if (key === undefined || key.nameEnd > to) {
            continue;
        }
        keys.push({
            name: key.name,
            key: { line: number, start: key.start, end: key.end },
            nameSpan: { line: number, start: key.nameStart, end: key.nameEnd },
            templated: isTemplated(key.name),
            value: key.rest < to ? valueAt(element, key.rest, number) : undefined,
            children: [],
            items: [],
        });
    }
    return opening === '{' ? { keys } : { items: fields };
}

/**
 * The block mappings of a `partcad.yaml`, as a tree of their keys: the keys at
 * the top level, each with the keys and the items of its value.
 *
 * A key belongs to the nearest key above it that is indented less. A sequence
 * item that is a scalar is an item of its key, and one that is a mapping
 * (`- part: x`) is passed over with everything under it, as is a block
 * scalar's text and a line that is no key -- none of them is a place anything
 * here points into. A key written twice is two nodes.
 */
export function outline(text: string): YamlNode[] {
    const roots: YamlNode[] = [];
    const stack: { indent: number; node: YamlNode }[] = [];
    let skipAbove: number | undefined;

    maskTags(text)
        .split(/\r\n|\r|\n/)
        .forEach((line, number) => {
            let indent = 0;
            while (line[indent] === ' ') {
                indent++;
            }
            const blank = line.trim() === '';
            if (skipAbove !== undefined) {
                if (blank || indent > skipAbove) {
                    return;
                }
                skipAbove = undefined;
            }
            if (blank || line[indent] === '#' || line[indent] === '\t') {
                // Blank, a comment, or a tag that renders to nothing: none of
                // them ends a mapping.
                return;
            }
            const item = line[indent] === '-' && blankAt(line, indent + 1);
            const top = stack[stack.length - 1];
            // A sequence may be written at its key's own indentation.
            const sequenceOfTop =
                item &&
                top !== undefined &&
                top.indent === indent &&
                top.node.value === undefined &&
                top.node.children.length === 0;
            if (!sequenceOfTop) {
                while (stack.length > 0 && stack[stack.length - 1].indent >= indent) {
                    stack.pop();
                }
            }
            if (item) {
                skipAbove = indent;
                let at = indent + 1;
                while (line[at] === ' ') {
                    at++;
                }
                const owner = stack[stack.length - 1]?.node;
                if (owner !== undefined && keyAt(line, at) === undefined) {
                    const field = valueAt(line, at, number);
                    if (field !== undefined) {
                        owner.items.push(field);
                    }
                }
                return;
            }
            const key = keyAt(line, indent);
            if (key === undefined) {
                skipAbove = indent;
                return;
            }
            const node: YamlNode = {
                name: key.name,
                key: { line: number, start: key.start, end: key.end },
                nameSpan: { line: number, start: key.nameStart, end: key.nameEnd },
                templated: isTemplated(key.name),
                children: [],
                items: [],
            };
            (stack.length > 0 ? stack[stack.length - 1].node.children : roots).push(node);
            if (startsBlock(line, key.rest)) {
                skipAbove = indent;
                return;
            }
            const flow = flowAt(line, key.rest, number);
            if (flow !== undefined) {
                node.children = flow.keys ?? [];
                node.items = flow.items ?? [];
            } else {
                node.value = valueAt(line, key.rest, number);
            }
            stack.push({ indent, node });
        });
    return roots;
}

/** An entry of a section, as `sectionsOf` lists it. */
function asDeclaration(node: YamlNode): Declaration {
    const fields: Record<string, Field> = {};
    for (const child of node.children) {
        if (child.value !== undefined && !(child.name in fields)) {
            fields[child.name] = child.value;
        }
    }
    return {
        name: node.name,
        key: node.key,
        nameSpan: node.nameSpan,
        templated: node.templated,
        fields,
        node,
    };
}

/**
 * The sections of a `partcad.yaml`, by name, each with its entries in the order
 * they are written. A section written twice -- once in each branch of an
 * `{% if %}` -- is one section with the entries of both.
 */
export function sectionsOf(text: string): Map<string, Section> {
    const sections = new Map<string, Section>();
    for (const top of outline(text)) {
        let section = sections.get(top.name);
        if (section === undefined) {
            section = { name: top.name, key: top.key, declarations: [] };
            sections.set(top.name, section);
        }
        section.declarations.push(...top.children.map(asDeclaration));
    }
    return sections;
}

/** How many characters of a templated key are written as they are, outside its expressions. */
function literalLength(template: string): number {
    return template.replace(EXPRESSION, '').length;
}

/** Whether ``name`` is one of the names a templated key renders to, reading each expression as any text. */
export function templateMatches(template: string, name: string): boolean {
    const pattern = template
        .split(EXPRESSION)
        .map((literal) => literal.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
        .join('.+?');
    return new RegExp(`^${pattern}$`, 's').test(name);
}

/**
 * Where ``name`` is declared in the section ``sectionName`` of ``text``.
 *
 * Its own entry if there is one; otherwise the most specific templated entry
 * whose key the name matches, since that is the declaration a loop made it
 * from; otherwise the section itself, which is where it would be. Undefined
 * when the file has no such section.
 */
export function findDeclaration(text: string, sectionName: string, name: string): Found | undefined {
    const section = sectionsOf(text).get(sectionName);
    if (section === undefined) {
        return undefined;
    }
    const exact = section.declarations.find((declaration) => !declaration.templated && declaration.name === name);
    if (exact !== undefined) {
        return { span: exact.key, how: 'declaration' };
    }
    let best: Declaration | undefined;
    for (const declaration of section.declarations) {
        if (
            declaration.templated &&
            templateMatches(declaration.name, name) &&
            (best === undefined || literalLength(declaration.name) > literalLength(best.name))
        ) {
            best = declaration;
        }
    }
    if (best !== undefined) {
        return { span: best.key, how: 'template' };
    }
    return { span: section.key, how: 'section' };
}

/**
 * Where the key that `within` leads to is written in the declaration of `name`
 * -- `['manufacturing', 'fff']` -- or, where not all of it is there, the last of
 * those keys that is; the declaration itself when none is. Undefined when the
 * section declares no such name.
 */
export function spanWithin(text: string, sectionName: string, name: string, within: string[]): Span | undefined {
    const declaration = sectionsOf(text)
        .get(sectionName)
        ?.declarations.find((candidate) => !candidate.templated && candidate.name === name);
    if (declaration === undefined) {
        return undefined;
    }
    let node = declaration.node;
    for (const key of within) {
        const child = node.children.find((candidate) => candidate.name === key);
        if (child === undefined) {
            break;
        }
        node = child;
    }
    return node.key;
}
