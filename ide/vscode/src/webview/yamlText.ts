//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// A value of 'partcad.yaml' as the text of a form's field, so that the daemon
// reads the field back as the same value ('requirements.add' with 'text', which
// goes through 'config_yaml.scalar'). Writing only: what a field says is read by
// the daemon and never here.
//

/** Whether a value is a mapping rather than a list or a value of its own. */
export function isMapping(value: unknown): value is Record<string, unknown> {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

/** A value inside another on one line. */
function nested(value: unknown): string {
    return isMapping(value) || Array.isArray(value) ? flow(value) : flowItem(value);
}

/** A value as its field holds it: no value is an empty field. */
export function text(value: unknown): string {
    if (value === null || value === undefined) {
        return '';
    }
    return String(value);
}

// Text the daemon would read back as something else -- a number, a boolean,
// no value, a date -- typed into a field on its own (PyYAML's YAML 1.1, see
// 'config_yaml.scalar'). Broader than YAML is, on purpose: a string quoted
// that did not need it reads back as the same string.
const READS_AS_OTHER = /^(?:~|null|true|false|yes|no|on|off|[-+]?\.?\d.*|[-+]?\.inf|\.nan)$/i;

/**
 * Text YAML reads as structure rather than as a string: an item of a list ('- oak'), a key ('? x', 'foo:'), a
 * document marker ('---', '...'), an indicator no word starts with (',', ']', '}'), or a line break.
 */
const READS_AS_STRUCTURE = /^(?:[-?:](?:\s|$)|---(?:\s|$)|\.\.\.(?:\s|$)|[,\]}])|:$|[\r\n]/;

/** A string value as a field holds it so that it is read back as that string: quoted where it would not be. */
export function typedText(value: unknown): string {
    if (typeof value !== 'string') {
        return text(value);
    }
    const quoted =
        value === '' ||
        value.trim() !== value ||
        READS_AS_OTHER.test(value) ||
        READS_AS_STRUCTURE.test(value) ||
        /^['"[{&*!|%@`#]/.test(value) ||
        /: | #/.test(value);
    return quoted ? JSON.stringify(value) : value;
}

/** An item of a list written on one line, quoted unless it is a word YAML reads as that word there too. */
function flowItem(value: unknown): string {
    if (value === null || value === undefined) {
        return 'null';
    }
    if (typeof value !== 'string') {
        return text(value);
    }
    return /^[A-Za-z_][\w./-]*(?: [\w./-]+)*$/.test(value) && !READS_AS_OTHER.test(value)
        ? value
        : JSON.stringify(value);
}

/**
 * A value of a form as YAML writes it on one line, to be read back as the same value: '[10, ">0"]' for a list
 * (a comparison in one is quoted, or the list is not one), and a string that reads as something else quoted.
 */
export function flow(value: unknown): string {
    if (isMapping(value)) {
        const entries = Object.entries(value).map(([key, item]) => `${flowItem(key)}: ${nested(item)}`);
        return `{${entries.join(', ')}}`;
    }
    if (Array.isArray(value)) {
        return `[${value.map(nested).join(', ')}]`;
    }
    return typedText(value);
}

/** An 'enum' as its field holds it: 'plain, oak', or a list as YAML writes one where an item has a comma in it. */
export function enumText(values: unknown[]): string {
    return values.some((item) => typeof item === 'string' && item.includes(','))
        ? flow(values)
        : values.map(typedText).join(', ');
}
