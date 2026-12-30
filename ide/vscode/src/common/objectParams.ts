//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// An object's parameters as the Digital Thread's header and its Parameters
// drawer read them: what each field shows, which values differ from their
// defaults, and how the object is spelled with them.
//
// The declarations are the daemon's ('params.object', what 'pc params --json'
// prints) and so are the values an object is built with (the show's 'params').
// Nothing here says what a value *means*: a value typed into a field is sent as
// typed and read by the daemon. What is here is only how a value is written in
// a field, so that "differs from the default" is a comparison of two texts.
//
// Imported by the extension host and by the webview, so it imports nothing.
//

/** One declared parameter, as 'params.object' answers it. */
export interface ParameterDeclaration {
    name: string;
    type?: string;
    default?: unknown;
    min?: number;
    max?: number;
    enum?: unknown[];
    desc?: string;
}

/** The control a parameter is set with, chosen by its declaration alone. */
export type ParameterControl = 'checkbox' | 'segmented' | 'select' | 'slider' | 'number' | 'decimal' | 'text' | 'array';

/** How many values of an enum, and how long each at most, still fit a segmented choice. */
export const SEGMENTED_MAX_VALUES = 4;
export const SEGMENTED_MAX_LENGTH = 8;

/**
 * A value as its field holds it.
 *
 * A float that is a whole number keeps its '.0', as the object's name spells a
 * float; a flag is 'true' or 'false'; a list is
 * its items joined by commas, as a name holds one.
 */
export function valueText(type: string | undefined, value: unknown): string {
    if (value === undefined || value === null) {
        return '';
    }
    if (Array.isArray(value)) {
        return value.map((item) => valueText(undefined, item)).join(',');
    }
    if (typeof value === 'boolean') {
        return value ? 'true' : 'false';
    }
    if (type === 'bool') {
        return value === 'true' || value === true || value === 1 ? 'true' : 'false';
    }
    if (type === 'float') {
        const number = typeof value === 'number' ? value : Number(String(value).trim());
        if (String(value).trim() !== '' && Number.isFinite(number)) {
            return Number.isInteger(number) ? number.toFixed(1) : String(number);
        }
    }
    return String(value);
}

/** Which control a declaration is set with. */
export function controlOf(declaration: ParameterDeclaration): ParameterControl {
    const type = declaration.type;
    if (type === 'array') {
        return 'array';
    }
    if (type === 'bool') {
        return 'checkbox';
    }
    if (Array.isArray(declaration.enum) && declaration.enum.length > 0) {
        const short = declaration.enum.every((value) => valueText(type, value).length <= SEGMENTED_MAX_LENGTH);
        return declaration.enum.length <= SEGMENTED_MAX_VALUES && short ? 'segmented' : 'select';
    }
    if (type === 'int' || type === 'float') {
        if (typeof declaration.min === 'number' && typeof declaration.max === 'number') {
            return 'slider';
        }
        return type === 'int' ? 'number' : 'decimal';
    }
    return 'text';
}

/** The muted line under a parameter's name: its type and, where it has them, its bounds or how many values it lists. */
export function typeLine(declaration: ParameterDeclaration): string {
    const said = [declaration.type ?? 'string'];
    const { min, max } = declaration;
    if (typeof min === 'number' && typeof max === 'number') {
        said.push(`${min} – ${max}`);
    } else if (typeof min === 'number') {
        said.push(`≥ ${min}`);
    } else if (typeof max === 'number') {
        said.push(`≤ ${max}`);
    }
    if (Array.isArray(declaration.enum) && declaration.enum.length > 0) {
        said.push(`one of ${declaration.enum.length}`);
    }
    return said.join(' · ');
}

/** The text of each declared parameter's default. */
export function defaultTexts(declared: readonly ParameterDeclaration[]): Record<string, string> {
    const texts: Record<string, string> = {};
    for (const each of declared) {
        texts[each.name] = valueText(each.type, each.default);
    }
    return texts;
}

/**
 * The text of each declared parameter's value: what 'values' gives it, and its
 * default where it gives none. An array is never among what is set here, so it
 * is left out.
 */
export function valueTexts(
    declared: readonly ParameterDeclaration[],
    values: Readonly<Record<string, unknown>> | undefined,
): Record<string, string> {
    const texts: Record<string, string> = {};
    for (const each of declared) {
        const given = values !== undefined && Object.prototype.hasOwnProperty.call(values, each.name);
        texts[each.name] = valueText(each.type, given ? values[each.name] : each.default);
    }
    return texts;
}

/**
 * Whether two texts of a parameter's value are one value: the same text, or -
 * of a number - two spellings of one number ('5' and '5.0'). What is compared,
 * never what is sent: a value goes to the daemon as it was typed.
 */
export function sameValue(type: string | undefined, a: string | undefined, b: string | undefined): boolean {
    if (a === b) {
        return true;
    }
    if (a === undefined || b === undefined || (type !== 'float' && type !== 'int')) {
        return false;
    }
    const [x, y] = [a.trim(), b.trim()];
    return x !== '' && y !== '' && Number.isFinite(Number(x)) && Number(x) === Number(y);
}

/**
 * The parameters whose value in 'texts' is not their default, in the order
 * declared: name to its text. An array among them: it is not set in a field,
 * and the one the object was shown with is still what it is built with.
 */
export function differing(
    declared: readonly ParameterDeclaration[],
    texts: Readonly<Record<string, string>>,
): Record<string, string> {
    const defaults = defaultTexts(declared);
    const changed: Record<string, string> = {};
    for (const each of declared) {
        if (texts[each.name] !== undefined && !sameValue(each.type, texts[each.name], defaults[each.name])) {
            changed[each.name] = texts[each.name];
        }
    }
    return changed;
}

/** 'differing', of the parameters a field sets: every one but an array. */
export function differingFields(
    declared: readonly ParameterDeclaration[],
    texts: Readonly<Record<string, string>>,
): Record<string, string> {
    return differing(
        declared.filter((each) => each.type !== 'array'),
        texts,
    );
}

/**
 * What a show of the object with these values is asked with: each value as
 * typed, a flag as the boolean it is. Only what differs from its default, so
 * that the instance asked for is the one a name spelled by hand would be.
 *
 * An array is not set in a field, so it is sent as the list the object was
 * shown with ('applied'), where that is not its default: left out, the object
 * would be built again with the default, and nothing here could put it back.
 */
export function assignments(
    declared: readonly ParameterDeclaration[],
    texts: Readonly<Record<string, string>>,
    applied?: Readonly<Record<string, unknown>>,
): Record<string, string | boolean | unknown[]> {
    const sent: Record<string, string | boolean | unknown[]> = {};
    for (const [name, text] of Object.entries(differingFields(declared, texts))) {
        sent[name] = declared.find((each) => each.name === name)?.type === 'bool' ? text === 'true' : text;
    }
    // Compared as the lists they are and not as their texts: ['a,b'] and
    // ['a', 'b'] are written alike and are not the same list.
    for (const each of declared) {
        const shown = applied?.[each.name];
        if (each.type === 'array' && Array.isArray(shown) && JSON.stringify(shown) !== JSON.stringify(each.default)) {
            sent[each.name] = shown;
        }
    }
    return sent;
}

/** The name an object is declared under: 'bracket' of the instance 'bracket;length=10'. */
export function declaredName(name: string): string {
    const at = name.indexOf(';');
    return at < 0 ? name : name.slice(0, at);
}

/**
 * The object as 'pc' takes it, parameters included: '//pkg:name;thickness=6.5'.
 *
 * 'changed' is what differs from the defaults ('differing'); its names are
 * sorted, as PartCAD sorts them in an instance's name. Left out - the daemon
 * has not said what the object declares - the name is kept as it was shown. A
 * package is its own name, and an object with no package is its name alone.
 */
export function objectReference(
    kind: string | null | undefined,
    pkg: string | null | undefined,
    name: string | null | undefined,
    changed?: Readonly<Record<string, string>>,
): string {
    if (kind === 'package') {
        return name ?? pkg ?? '';
    }
    if (changed === undefined) {
        // What differs is not known yet: the name as it was shown, values and
        // all, rather than the default instance of it.
        return `${pkg ? `${pkg}:` : ''}${name ?? ''}`;
    }
    const bare = declaredName(name ?? '');
    const values = Object.keys(changed)
        .sort()
        .map((key) => `${key}=${changed[key]}`)
        .join(',');
    return `${pkg ? `${pkg}:` : ''}${bare}${values ? `;${values}` : ''}`;
}
