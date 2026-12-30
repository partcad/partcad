//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// When a feature has to hold, as rows of a form.
//
// A feature's 'conditions:' is a mapping in the vocabulary of the scenarios of a
// kind: '{kind: fea, fix: wall, load: {shelf: ">=20 N"}}'. The Requirements tab
// asks for it a row per condition - which one, on which interface where it is
// about one, and what it has to be - so that nobody types YAML into a form.
//
// Which conditions there are is the daemon's to say ('condition_fields', which is
// 'partcad.scenario_conditions.KEYS'), and what each value means is too: a row's
// value is sent as it was typed. A condition written in more detail than a row
// has - an amount per instance of an interface, a medium with its velocity - is
// kept in the value of its row, as YAML writes it on one line, and comes back as
// it was.
//

import { ConditionField, RequirementsData } from './messages';
import { flow, isMapping, typedText } from './yamlText';

/** A condition a row may be about. */
export interface ConditionChoice {
    /** The condition ('load'), a member of one ('stream.speed'), or the size of a vector ('gravity|size'). */
    id: string;
    label: string;
    /** Whether it is of an interface, and so needs one named. */
    onInterface: boolean;
    /** What is typed for it: a value, three of them, or - for an interface that is only held - which instances. */
    typed: 'value' | 'vector' | 'instances';
    unit: string;
}

/** One row: 'what' is the choice, 'at' the interface, and 'value' or 'value.x', 'value.y' and 'value.z' the rest. */
export type ConditionRow = Record<string, string>;

/** The conditions as the form holds them: the kind of scenario, empty for any, and a row for each. */
export interface Conditions {
    kind: string;
    rows: ConditionRow[];
}

/** What is wrong with a form, and the field it is said beside. */
export interface FormError {
    field: string;
    text: string;
}

const SIZE = '|size';
const AXES = ['x', 'y', 'z'];

/** The conditions a scenario of 'kind' is asked under; of every kind, where none is named. */
function fieldsOf(data: RequirementsData, kind: string): Record<string, ConditionField> {
    const kinds = data.condition_fields ?? {};
    if (kind !== '') {
        return kinds[kind] ?? {};
    }
    const all: Record<string, ConditionField> = {};
    for (const fields of Object.values(kinds)) {
        for (const [name, field] of Object.entries(fields)) {
            all[name] ??= field;
        }
    }
    return all;
}

/** The kinds of scenario a feature may ask for. */
export function conditionKinds(data: RequirementsData): string[] {
    return Object.keys(data.condition_fields ?? {});
}

/** The conditions a row may be about, for a kind of scenario. */
export function conditionChoices(data: RequirementsData, kind: string): ConditionChoice[] {
    const choices: ConditionChoice[] = [];
    for (const [name, { how, unit = '', members }] of Object.entries(fieldsOf(data, kind))) {
        const choice = { id: name, label: name, onInterface: false, typed: 'value' as const, unit };
        if (how === 'set') {
            choices.push({ ...choice, onInterface: true, typed: 'instances' });
        } else if (how === 'values') {
            choices.push({ ...choice, onInterface: true });
        } else if (how === 'vector') {
            choices.push({ ...choice, typed: 'vector' }, { ...choice, id: name + SIZE, label: `${name}, its size` });
        } else if (members !== undefined) {
            for (const [member, of] of Object.entries(members)) {
                choices.push({ ...choice, id: `${name}.${member}`, label: `${name} ${member}`, unit: of });
            }
        } else {
            choices.push(choice);
        }
    }
    return choices;
}

/** The choice a row is of. One the kind does not have is still a value: the daemon says that it has none. */
export function choiceOf(data: RequirementsData, kind: string, id: string): ConditionChoice {
    return (
        conditionChoices(data, kind).find((choice) => choice.id === id) ??
        // Of another kind, whose row keeps its fields when the kind is changed under it.
        conditionChoices(data, '').find((choice) => choice.id === id) ?? {
            id,
            label: id,
            onInterface: false,
            typed: 'value',
            unit: '',
        }
    );
}

/** What a feature's 'conditions:' says, as rows; undefined for one that is no mapping, which rows cannot hold. */
export function rowsOf(data: RequirementsData, raw: unknown): Conditions | undefined {
    if (raw === undefined || raw === null) {
        return { kind: '', rows: [] };
    }
    if (!isMapping(raw) || (raw.kind !== undefined && raw.kind !== null && typeof raw.kind !== 'string')) {
        return undefined;
    }
    const kind = typeof raw.kind === 'string' ? raw.kind : '';
    const fields = { ...fieldsOf(data, ''), ...fieldsOf(data, kind) };
    const rows: ConditionRow[] = [];
    for (const [name, value] of Object.entries(raw)) {
        const how = fields[name]?.how;
        if (name === 'kind' || value === null || value === undefined) {
            continue;
        }
        if (how === 'set' && (typeof value === 'string' || Array.isArray(value))) {
            for (const at of Array.isArray(value) ? value : [value]) {
                rows.push({ what: name, at: String(at), value: '' });
            }
        } else if ((how === 'set' || how === 'values') && isMapping(value)) {
            for (const [at, said] of Object.entries(value)) {
                // An amount that is null requires nothing; an interface held with no instances is every one of them.
                if (how === 'set' || (said !== null && said !== undefined)) {
                    rows.push({ what: name, at, value: flow(said) });
                }
            }
        } else if (how === 'vector' && Array.isArray(value) && value.length === 3) {
            const row: ConditionRow = { what: name };
            AXES.forEach((axis, index) => (row[`value.${axis}`] = flow(value[index])));
            rows.push(row);
        } else if (fields[name]?.members !== undefined && isMapping(value)) {
            for (const [member, said] of Object.entries(value)) {
                if (said !== null && said !== undefined) {
                    rows.push({ what: `${name}.${member}`, value: flow(said) });
                }
            }
        } else {
            rows.push({ what: how === 'vector' ? name + SIZE : name, value: flow(value) });
        }
    }
    return { kind, rows };
}

/**
 * The 'conditions:' the rows say, every value as it was typed; null where they
 * say nothing, and what is missing from which row otherwise.
 */
export function conditionsFrom(
    data: RequirementsData,
    { kind, rows }: Conditions,
): { conditions: Record<string, unknown> | null } | FormError {
    const conditions: Record<string, unknown> = kind === '' ? {} : { kind };
    // The interfaces held, by condition: written as names where no instance of any is said.
    const held = new Map<string, Map<string, string>>();
    for (const [index, row] of rows.entries()) {
        const problem = (field: string, text: string): FormError => ({ field: `conditions.${index}.${field}`, text });
        const choice = choiceOf(data, kind, row.what);
        const at = (row.at ?? '').trim();
        const value = (row.value ?? '').trim();
        if (choice.onInterface && at === '') {
            return problem('at', 'Say which interface: the name is empty.');
        }
        if (choice.typed === 'instances') {
            const names = held.get(choice.id) ?? new Map<string, string>();
            if (names.has(at)) {
                return problem('at', `'${at}' is said twice.`);
            }
            held.set(choice.id, names.set(at, value));
            continue;
        }
        const axes = AXES.map((axis) => (row[`value.${axis}`] ?? '').trim());
        if (choice.typed === 'vector' ? axes.every((axis) => axis === '') : value === '') {
            const field = choice.typed === 'vector' ? 'value.x' : 'value';
            return problem(field, `Say what the ${choice.label} has to be, or take the condition out.`);
        }
        const [name, member] = choice.onInterface
            ? [choice.id, at]
            : (choice.id.replace(SIZE, '').split('.', 2) as [string, string | undefined]);
        if (member === undefined) {
            if (name in conditions) {
                return problem('what', `The ${name} is said twice.`);
            }
            conditions[name] = choice.typed === 'vector' ? axes : value;
            continue;
        }
        const members = (conditions[name] ??= {}) as Record<string, unknown>;
        if (!isMapping(members) || member in members) {
            return problem(choice.onInterface ? 'at' : 'what', `The ${name} of '${member}' is said twice.`);
        }
        members[member] = value;
    }
    for (const [name, interfaces] of held) {
        const names = Array.from(interfaces.keys(), typedText);
        conditions[name] = Array.from(interfaces.values()).some((instances) => instances !== '')
            ? Object.fromEntries(Array.from(interfaces, ([at, instances]) => [at, instances || null]))
            : names.length === 1
              ? names[0]
              : names;
    }
    return { conditions: Object.keys(conditions).length > 0 ? conditions : null };
}
