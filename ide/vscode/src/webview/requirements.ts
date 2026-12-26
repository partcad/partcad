//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The "Requirements" tab.
//
// What an object was required to be, and how far the model is it. Two halves,
// because a requirement is one of two kinds of thing:
//
//   - what PartCAD can measure - the parameters the design has to declare and
//     use, the ports, the interfaces, the physical properties (its dimensions
//     among them), how closely the volume, the displacement and the mass match
//     another object's, what buying one may cost, and the yes-or-no 'has_'
//     requirements - listed with a mark beside each:
//     green where 'pc req test' finds the model meets it, red where it does
//     not;
//   - the features, which are prose, in a table: what each is, and what it is
//     validated by - the 'qual: sim:' entries that name it, the analysis
//     scenarios that name it (an entry of a part's 'fea:', 'dynamic:',
//     'thermal:' or 'cfd:', or its 'warpage:'), and an LLM reading the evidence
//     through the '/pc:qual-test' skill.
//
// And every one of them can be changed here: added (the strip of kinds over the
// lists), edited and removed (the buttons on its row). That is 'pc req add' and
// 'pc req remove' - the same daemon methods, 'requirements.add' and
// 'requirements.remove' - so the tab cannot write what the command line would
// refuse, and a refusal is said here in the daemon's words. A form's fields are
// sent as typed ('text'), and the daemon reads each as the same text in
// 'partcad.yaml' is read: '5' is the number, '>5' the comparison, and no YAML
// quoting is needed in a field. A value may be a constraint on the object's
// parameters ('<=%width / 4%'), which the daemon works out as it checks it. An
// object whose requirements are not its own to change - an alias, a template -
// says why instead of offering the buttons.
//
// None of the verdicts is worked out here. The daemon's 'requirements.check'
// answers with what 'partcad.requirements' decided, which is the code 'pc req
// test' runs; this file only draws the answer, and turns a form into a request.
//

import { reportMessage } from './banners';
import { el, empty, Waiting, waitingLine, working } from './dom';
import {
    RequirementAddress,
    RequirementCheck,
    RequirementEdit,
    RequirementFeature,
    RequirementKind,
    RequirementsData,
    analysisName,
    isAnalysis,
} from './messages';

/**
 * What the "LLM" banner says when pointed at.
 *
 * Cursor's spelling of the skill rather than Claude Code's ('/pc:qual-test'),
 * because it is the one both editors' users can read as a name: the IDE does not
 * know which agent is open beside it.
 */
export const LLM_HINT = 'Validate using /pc-qual-test';

/** The sections PartCAD measures, in the order they are listed, and their headings. */
export const SECTIONS: [string, string][] = [
    // What the object has to take: declared, as required, and used by the design.
    ['parameters', 'Parameters'],
    ['ports', 'Ports'],
    ['interfaces', 'Interfaces'],
    ['physics', 'Physics'],
    ['match', 'Matches'],
    ['price', 'Price'],
    // The yes-or-no requirements: has_color, ..., has_private_dependencies.
    ['has', 'Specified'],
];

/** Where a check of any other section - a requirement that could not be read, a dangling 'feature:' - is listed. */
export const PROBLEMS = 'Problems';

/** What the check of a feature that states conditions requires, as the daemon words it. */
const ENSURED = 'ensured by a scenario';

/** The kinds of requirement, in the order the strip offers them, and what each is called there. */
export const KINDS: [RequirementKind, string][] = [
    ['feature', 'Feature'],
    ['param', 'Parameter'],
    ['port', 'Port'],
    ['interface', 'Interface'],
    ['physics', 'Physics'],
    ['match', 'Match'],
    ['price', 'Price'],
    ['has', 'Specified'],
];

/** The yes-or-no requirements, for a daemon that does not list them. */
export const HAS_NAMES = ['color', 'material', 'finish', 'weight', 'dependencies', 'private_dependencies'];

export type Mark = 'pass' | 'fail' | 'pending';

/**
 * What a check's mark is.
 *
 * 'pending' while the verdicts are not in - a requirement nobody has measured
 * yet is neither met nor unmet, and drawing it red or green would say it is.
 */
export function markOf(check: RequirementCheck): Mark {
    if (check.passed === true) {
        return 'pass';
    }
    if (check.passed === false) {
        return 'fail';
    }
    return 'pending';
}

/** The checks, by the heading they are listed under: the measured sections first, then everything else. */
export function groupChecks(checks: RequirementCheck[]): { heading: string; checks: RequirementCheck[] }[] {
    const groups: { heading: string; checks: RequirementCheck[] }[] = [];
    for (const [section, heading] of SECTIONS) {
        const inSection = checks.filter((check) => check.section === section);
        if (inSection.length > 0) {
            groups.push({ heading, checks: inSection });
        }
    }
    const known = new Set(SECTIONS.map(([section]) => section));
    // Whether a feature that says when it has to hold is ensured is said where
    // the feature is ('featureTable'); one that cannot be read is a problem.
    const others = checks.filter((check) => !known.has(check.section) && !isEnsuredCheck(check));
    if (others.length > 0) {
        groups.push({ heading: PROBLEMS, checks: others });
    }
    return groups;
}

export interface Banner {
    label: string;
    title: string;
    kind: 'simulation' | 'analysis' | 'test' | 'llm' | 'ensured' | 'not-ensured' | 'pending';
    /** The scenario it is about, whose tab a click opens. */
    opens?: { analysis: string; name: string };
}

/**
 * Whether a feature that says when it has to hold is ensured, as the first
 * banner of its row; undefined for one that is a sentence.
 */
export function ensuredBanner(feature: RequirementFeature): Banner | undefined {
    if (!feature.conditions && !feature.expect) {
        return undefined;
    }
    const found = feature.ensured;
    if (!found) {
        return { label: 'not checked yet', title: 'Held to the scenarios that name it (pc req test)', kind: 'pending' };
    }
    if (found.verdict === 'ensured' && found.by) {
        return { label: `ensured by ${found.by.name}`, title: found.detail, kind: 'ensured', opens: found.by };
    }
    if (found.verdict === 'not-run') {
        return { label: 'not run yet', title: found.detail, kind: 'pending' };
    }
    const label = found.verdict === 'not-known' ? 'not known' : 'not ensured';
    return { label, title: found.detail, kind: 'not-ensured' };
}

/**
 * The next feature to be judged by running a scenario of it, once everything
 * that takes no run has been said: undefined where there is none left. Never one
 * whose scenario is said to be slow ('timeout:'): looking at a tab is not asking
 * for an hour of a solver, so that one has a button.
 */
export function nextToRun(data: RequirementsData, asked: ReadonlySet<string>): string | undefined {
    return data.features.find(
        ({ name, ensured }) => ensured?.verdict === 'not-run' && ensured.slow !== true && !asked.has(name),
    )?.name;
}

/** What is known of the requirements with the answer on some of the features laid over it. */
export function withFeatures(data: RequirementsData, features: RequirementFeature[]): RequirementsData {
    const found = new Map(features.filter(({ ensured }) => ensured).map((feature) => [feature.name, feature.ensured]));
    return {
        ...data,
        features: data.features.map((feature) =>
            found.has(feature.name) ? { ...feature, ensured: found.get(feature.name) } : feature,
        ),
        requirements: data.requirements.map((check) => {
            const ensured = isEnsuredCheck(check) ? found.get(check.name) : undefined;
            if (!ensured) {
                return check;
            }
            const known = ensured.verdict === 'ensured' || ensured.verdict === 'not-ensured';
            return { ...check, passed: known ? ensured.verdict === 'ensured' : null, detail: ensured.detail };
        }),
    };
}

/** Whether a check is of a feature a scenario is to ensure, which is said where the feature is. */
function isEnsuredCheck(check: RequirementCheck): boolean {
    return check.section === 'features' && check.requirement === ENSURED;
}

/**
 * What a feature is validated by: each simulation that names it, then each
 * analysis scenario that does, then the LLM.
 *
 * An analysis scenario is labelled with the analysis as well as its name -
 * "Static FEA: loaded" - because scenarios are named within an analysis, and a
 * part's static and thermal analyses can both have one called 'loaded'. The
 * label is the study it is listed as ('analysisName'), and the
 * tooltip is the command that runs it.
 *
 * The LLM banner is on every feature that is a sentence, the ones a simulation
 * or an analysis stands behind included: each demonstrates the claim it was
 * written for, and whether that is the whole of the feature is a judgement it
 * cannot make. One that says when it has to hold is a judgement PartCAD makes,
 * and leads with it ('ensuredBanner').
 */
export function bannersOf(feature: RequirementFeature): Banner[] {
    const banners: Banner[] = (feature.simulations ?? []).map((name) => ({
        label: name,
        title: `Demonstrated by the simulation '${name}' (pc cae multibody -f ${name})`,
        kind: 'simulation',
        opens: { analysis: 'multibody', name },
    }));
    const ensured = ensuredBanner(feature);
    if (ensured !== undefined) {
        banners.unshift(ensured);
    }
    for (const { analysis, name, validation, domain } of feature.analyses ?? []) {
        // An analysis this extension does not know yet - from a newer PartCAD -
        // is still a banner, under the id it was sent with.
        const label = isAnalysis(analysis) ? analysisName(analysis, domain) : analysis;
        // The limit the scenario holds the part to, where it states one: the
        // number this feature is held to, beside the feature.
        const held = validation ? `, held to: ${validation.split(/\s+/).join(' ')}` : '';
        if (analysis === 'warpage') {
            // It has no scenarios to name: it is of how the part is printed, of which there is one.
            banners.push({
                label,
                title: 'Demonstrated by the Warpage analysis (pc cae warpage)',
                kind: 'analysis',
            });
            continue;
        }
        banners.push({
            label: `${label}: ${name}`,
            title: `Demonstrated by the ${label} scenario '${name}' (pc cae ${analysis} -f ${name})${held}`,
            kind: 'analysis',
            opens: { analysis, name },
        });
    }
    for (const { subtype, name } of feature.tests ?? []) {
        banners.push({
            label: name,
            title: `Demonstrated by the test '${name}' (pc qual test --${subtype} -f ${name})`,
            kind: 'test',
        });
    }
    if (ensured !== undefined) {
        // PartCAD's to judge: whether a scenario ensures it is the verdict.
        return banners;
    }
    banners.push({ label: 'LLM', title: LLM_HINT, kind: 'llm' });
    return banners;
}

/**
 * What the tab says first about a package, whatever it requires and whether or
 * not that is known yet: what a package's requirements are about. Its section
 * holds features and what its parts have, and a reader looking at the package
 * rather than at one of its objects is otherwise left to guess where those apply.
 */
export const PACKAGE_INTRO = 'Package requirements apply to all objects contained in the package.';

/** The paragraph the tab opens with for a kind of subject, or undefined for one that needs none. */
export function introOf(kind: string | null | undefined): string | undefined {
    return kind === 'package' ? PACKAGE_INTRO : undefined;
}

/** One line saying how it stands, over the lists. */
export function summary(data: RequirementsData, checking: boolean): string {
    const said = verdictLine(data, checking);
    const left = data.feature_counts?.no_conditions ?? 0;
    if (data.requirements.length === 0 || !data.verified || left === 0) {
        return said;
    }
    return `${said} ${left === 1 ? 'One feature states no conditions, and is' : `${left} features state no conditions, and are`} for a reader to judge.`;
}

function verdictLine(data: RequirementsData, checking: boolean): string {
    const measured = data.requirements;
    if (measured.length === 0) {
        return data.features.length > 0
            ? 'Nothing here is for PartCAD to measure: every feature is validated by a simulation or an analysis, or by reading the evidence.'
            : 'No requirements are declared.';
    }
    if (!data.verified) {
        return checking ? 'Checking the model against what is required…' : 'Not checked yet.';
    }
    const met = measured.filter((check) => check.passed === true).length;
    if (met === measured.length) {
        return met === 1 ? 'The requirement is met.' : `All ${met} requirements are met.`;
    }
    const open = measured.filter((check) => check.passed === null || check.passed === undefined).length;
    const said = `${met} of ${measured.length} requirements are met.`;
    return open === 0 ? said : `${said} ${open === 1 ? 'One has' : `${open} have`} no verdict yet.`;
}

// --- editing -------------------------------------------------------------------

/** Whether the requirements can be changed here: the daemon says null when they can, and why not otherwise. */
export function canEdit(data: RequirementsData): boolean {
    return data.editable === null;
}

/** One field of a form: what it is called, and how it is typed in. */
export interface FieldSpec {
    key: string;
    label: string;
    kind: 'text' | 'textarea' | 'select';
    options?: string[];
    placeholder?: string;
    /** Named by the row being edited, so not to be changed by editing it. */
    fixed?: boolean;
}

const AXES = ['x', 'y', 'z'];

/** The fields of a location: one per axis of the position and of the direction, and the angle. */
function locationFields(): FieldSpec[] {
    return [
        ...AXES.map((axis) => ({
            key: `position.${axis}`,
            label: `Position ${axis.toUpperCase()}`,
            kind: 'text' as const,
            placeholder: 'mm, e.g. 0 or >=5',
        })),
        ...AXES.map((axis) => ({
            key: `direction.${axis}`,
            label: `Faces ${axis.toUpperCase()}`,
            kind: 'text' as const,
            placeholder: 'e.g. 0, 0, -1 is facing down',
        })),
        { key: 'angle', label: 'Angle', kind: 'text', placeholder: 'degrees about that direction' },
    ];
}

/** What a physical property requirement may name, as the select offers it: a member of a mapping as 'inertia.ixx'. */
export function physicsChoices(data: RequirementsData): string[] {
    const choices: string[] = [];
    for (const [field, kind] of Object.entries(data.physics_fields ?? {})) {
        if (Array.isArray(kind)) {
            choices.push(...kind.map((member) => `${field}.${member}`));
        } else {
            choices.push(field);
        }
    }
    return choices;
}

/** Whether a physical property is a vector, and so has a value per axis. */
export function isVector(data: RequirementsData, field: string): boolean {
    return (data.physics_fields ?? {})[field] === 'vector';
}

/** What the name of a parameter requirement suggests: the parameters the object declares, if it declares any. */
export function parameterPlaceholder(data: RequirementsData): string {
    const declared = data.parameter_names ?? [];
    return declared.length > 0 ? `e.g. ${declared.slice(0, 4).join(', ')}` : 'e.g. width';
}

/** The fields of the form for one kind of requirement; 'editing' fixes the ones that name it. */
export function formFields(kind: RequirementKind, data: RequirementsData, editing: boolean): FieldSpec[] {
    const named = (label: string, placeholderText?: string): FieldSpec => ({
        key: 'name',
        label,
        kind: 'text',
        placeholder: placeholderText,
        fixed: editing,
    });
    switch (kind) {
        case 'feature':
            return [
                named('Name', 'e.g. mount'),
                { key: 'desc', label: 'Description', kind: 'textarea', placeholder: 'What it has to have or do' },
                {
                    key: 'conditions',
                    label: 'Conditions',
                    kind: 'textarea',
                    placeholder: 'When it has to hold, if it is about behaviour: {kind: fea, load: {shelf: ">=200 N"}}',
                },
                {
                    key: 'expect',
                    label: 'Expected',
                    kind: 'textarea',
                    placeholder: 'What has to be measured then, e.g. peak_displacement <= 1',
                },
            ];
        case 'param':
            return [
                named('Parameter', parameterPlaceholder(data)),
                { key: 'desc', label: 'Description', kind: 'text', placeholder: 'What it is for (not checked)' },
                { key: 'type', label: 'Type', kind: 'text', placeholder: 'e.g. float, or int,float' },
                { key: 'min', label: 'Min', kind: 'text', placeholder: 'e.g. 10 exactly, or <=10' },
                { key: 'max', label: 'Max', kind: 'text', placeholder: 'e.g. 100 exactly, or >=100' },
                { key: 'default', label: 'Default', kind: 'text', placeholder: 'e.g. 50, or [10, 20] for an array' },
                { key: 'enum', label: 'Enum', kind: 'text', placeholder: 'the values it takes, e.g. plain, oak' },
                {
                    key: 'value',
                    label: 'Value',
                    kind: 'text',
                    placeholder: 'as built, e.g. <=%width / 4%',
                },
            ];
        case 'port':
            return [named('Port'), ...locationFields(), { key: 'sketch', label: 'Boundary sketch', kind: 'text' }];
        case 'interface':
            return [
                named('Interface', 'e.g. //pub/std/metric/m3:m3-hole'),
                {
                    key: 'instance',
                    label: 'Instance',
                    kind: 'text',
                    placeholder: 'empty: any instance',
                    fixed: editing,
                },
                ...locationFields(),
            ];
        case 'physics': {
            const choices = physicsChoices(data);
            return [
                choices.length > 0
                    ? { key: 'name', label: 'Property', kind: 'select', options: choices, fixed: editing }
                    : named('Property', 'e.g. mass'),
                { key: 'value', label: 'Value', kind: 'text', placeholder: 'e.g. >0,<=0.05' },
                ...AXES.map((axis) => ({
                    key: `vector.${axis}`,
                    label: `Vector ${axis.toUpperCase()}`,
                    kind: 'text' as const,
                    placeholder: 'for a vector property',
                })),
            ];
        }
        case 'match':
            return [
                named('Object', 'e.g. :bracket-v1'),
                { key: 'volume', label: 'Volume', kind: 'text', placeholder: 'percent, e.g. 5' },
                { key: 'displacement', label: 'Displacement', kind: 'text', placeholder: 'percent' },
                { key: 'mass', label: 'Mass', kind: 'text', placeholder: 'percent' },
            ];
        case 'price':
            return [
                named('Currency', 'e.g. USD'),
                { key: 'value', label: 'Price', kind: 'text', placeholder: 'e.g. <=25, or <=%width * 0.1%' },
            ];
        case 'has':
            return [
                {
                    key: 'name',
                    label: 'Has',
                    kind: 'select',
                    options: data.has_names ?? HAS_NAMES,
                    fixed: editing,
                },
                { key: 'required', label: 'Required', kind: 'select', options: ['true', 'false'] },
            ];
    }
}

function isMapping(value: unknown): value is Record<string, unknown> {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

/** A value inside another on one line. */
function nested(value: unknown): string {
    return isMapping(value) || Array.isArray(value) ? flow(value) : flowItem(value);
}

function text(value: unknown): string {
    if (value === null || value === undefined) {
        return '';
    }
    return String(value);
}

function record(value: unknown): Record<string, unknown> {
    return value !== null && typeof value === 'object' && !Array.isArray(value)
        ? (value as Record<string, unknown>)
        : {};
}

/** A part of the section that may be written as one name or a list of names, as the mapping it means. */
function namesAsRecord(value: unknown): Record<string, unknown> {
    if (typeof value === 'string') {
        return { [value]: null };
    }
    if (Array.isArray(value)) {
        return Object.fromEntries(value.filter((item) => typeof item === 'string').map((item) => [item, null]));
    }
    return record(value);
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
function typedText(value: unknown): string {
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
function flow(value: unknown): string {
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
function enumText(values: unknown[]): string {
    return values.some((item) => typeof item === 'string' && item.includes(','))
        ? flow(values)
        : values.map(typedText).join(', ');
}

/** A location requirement as the section holds it - a mapping, or '[position, direction, angle]' - as fields. */
function locationValues(raw: unknown): Record<string, string> {
    const location = Array.isArray(raw)
        ? { position: raw[0], direction: raw[1], angle: raw[2] }
        : (record(raw) as { position?: unknown; direction?: unknown; angle?: unknown });
    const values: Record<string, string> = { angle: text(location.angle) };
    for (const key of ['position', 'direction'] as const) {
        const vector = Array.isArray(location[key]) ? (location[key] as unknown[]) : [];
        AXES.forEach((axis, index) => (values[`${key}.${axis}`] = text(vector[index])));
    }
    return values;
}

/** The entry of the object's own section a row is about, as written there; undefined when it holds none. */
export function writtenAt(data: RequirementsData, address: RequirementAddress): unknown {
    const section = record(data.section);
    switch (address.requirement) {
        case 'feature':
            return record(section.features)[address.name];
        case 'param':
            return namesAsRecord(section.parameters)[address.name];
        case 'port':
            return record(section.ports)[address.name];
        case 'interface': {
            const interfaces = record(section.interfaces);
            if (!(address.name in interfaces)) {
                return undefined;
            }
            const entry = interfaces[address.name];
            if (address.instance === undefined || address.instance === null) {
                return entry;
            }
            return record(entry)[address.instance] ?? null;
        }
        case 'physics': {
            const [field, member] = address.name.split('.', 2);
            const value = record(section.physics)[field];
            return member === undefined ? value : record(value)[member];
        }
        case 'match':
            return record(section.match)[address.name];
        case 'price':
            return record(section.price)[address.name];
        case 'has': {
            const key = address.name.startsWith('has_') ? address.name : `has_${address.name}`;
            return section[key] ?? (key === 'has_weight' ? section.has_mass : undefined);
        }
    }
}

/** What a form is filled with to edit the requirement a row is about. */
export function prefill(data: RequirementsData, address: RequirementAddress): Record<string, string> {
    const raw = writtenAt(data, address);
    switch (address.requirement) {
        case 'feature':
            return isMapping(raw)
                ? {
                      name: address.name,
                      desc: text(raw.desc),
                      conditions: raw.conditions === undefined || raw.conditions === null ? '' : flow(raw.conditions),
                      expect:
                          typeof raw.expect === 'string'
                              ? raw.expect
                              : raw.expect === undefined || raw.expect === null
                                ? ''
                                : flow(raw.expect),
                  }
                : { name: address.name, desc: text(raw) };
        case 'param': {
            const parameter = record(raw);
            return {
                name: address.name,
                desc: text(parameter.desc),
                type: text(parameter.type),
                min: text(parameter.min),
                max: text(parameter.max),
                default: flow(parameter.default),
                enum: Array.isArray(parameter.enum) ? enumText(parameter.enum) : '',
                value: flow(parameter.value),
            };
        }
        case 'port': {
            const port = record(raw);
            return { name: address.name, ...locationValues(raw), sketch: text(port.sketch) };
        }
        case 'interface':
            return {
                name: address.name,
                instance: text(address.instance),
                ...(address.instance === undefined || address.instance === null
                    ? Array.isArray(raw) && raw.length === 3 && !raw.every((item) => typeof item === 'string')
                        ? locationValues(raw)
                        : {}
                    : locationValues(raw)),
            };
        case 'physics': {
            const values: Record<string, string> = { name: address.name };
            if (Array.isArray(raw)) {
                AXES.forEach((axis, index) => (values[`vector.${axis}`] = text(raw[index])));
            } else {
                values.value = text(raw);
            }
            return values;
        }
        case 'match': {
            const limits = record(raw);
            return {
                name: address.name,
                volume: text(limits.volume),
                displacement: text(limits.displacement),
                mass: text(limits.mass ?? limits.weight),
            };
        }
        case 'price':
            return { name: address.name, value: text(raw) };
        case 'has':
            return { name: address.name.replace(/^has_/, ''), required: raw === false ? 'false' : 'true' };
    }
}

/** A location from its fields, as the daemon reads one; null when no field says anything. */
function locationOf(values: Record<string, string>): Record<string, unknown> | null {
    const location: Record<string, unknown> = {};
    for (const key of ['position', 'direction']) {
        const vector = AXES.map((axis) => (values[`${key}.${axis}`] ?? '').trim());
        if (vector.some((item) => item !== '')) {
            location[key] = vector;
        }
    }
    if ((values.angle ?? '').trim() !== '') {
        location.angle = values.angle.trim();
    }
    return Object.keys(location).length > 0 ? location : null;
}

/**
 * The request a form makes, or what is missing from it, in words.
 *
 * 'editing' is the row the form edits, and makes the request a replacement of
 * it; without one the form adds, and the daemon refuses what is there already.
 */
export function editFrom(
    kind: RequirementKind,
    values: Record<string, string>,
    data: RequirementsData,
    editing?: RequirementAddress,
): RequirementEdit | string {
    const name = (values.name ?? '').trim();
    if (name === '') {
        return 'Say which: the name is empty.';
    }
    const edit: RequirementEdit = { op: 'add', requirement: kind, name, text: true, replace: editing !== undefined };
    switch (kind) {
        case 'feature': {
            const desc = (values.desc ?? '').trim();
            if (desc === '') {
                return 'Say what the feature is: the description is empty.';
            }
            const conditions = (values.conditions ?? '').trim();
            const expect = (values.expect ?? '').trim();
            if (conditions === '' && expect === '' && editing === undefined) {
                // Prose, not a value: sent as it is.
                return { ...edit, value: desc, text: false };
            }
            // The daemon reads the conditions as the same text in 'partcad.yaml' is read,
            // and an empty one takes out what the feature stated.
            return { ...edit, value: { desc, conditions: conditions || null, expect: expect || null } };
        }
        case 'param': {
            // Only what was said: an empty field is no requirement on it, and a
            // form with nothing in it requires that the parameter is declared
            // and used.
            const parameter: Record<string, unknown> = {};
            for (const key of ['type', 'min', 'max', 'default', 'value']) {
                const given = (values[key] ?? '').trim();
                if (given !== '') {
                    parameter[key] = given;
                }
            }
            const enumText = (values.enum ?? '').trim();
            if (enumText !== '') {
                // A list typed as YAML writes one is read as one; otherwise
                // each value between commas is one of it.
                parameter.enum = enumText.startsWith('[')
                    ? enumText
                    : enumText
                          .split(',')
                          .map((item) => item.trim())
                          .filter((item) => item !== '');
            }
            const desc = (values.desc ?? '').trim();
            if (desc !== '') {
                // Prose, which the daemon keeps as it was typed.
                parameter.desc = desc;
            }
            return { ...edit, value: Object.keys(parameter).length > 0 ? parameter : null };
        }
        case 'port': {
            const location = locationOf(values);
            const sketch = (values.sketch ?? '').trim();
            const port = sketch === '' ? location : { ...(location ?? {}), sketch };
            return { ...edit, value: port };
        }
        case 'interface': {
            const instance = editing !== undefined ? editing.instance : (values.instance ?? '').trim() || undefined;
            const location = locationOf(values);
            if (instance === undefined || instance === null) {
                return { ...edit, value: location };
            }
            return { ...edit, value: location, instances: [instance] };
        }
        case 'physics': {
            if (isVector(data, name)) {
                const vector = AXES.map((axis) => (values[`vector.${axis}`] ?? '').trim());
                if (vector.every((item) => item === '')) {
                    return `Say what '${name}' is required to be: a value for at least one axis.`;
                }
                return { ...edit, value: vector };
            }
            const value = (values.value ?? '').trim();
            if (value === '') {
                return `Say what '${name}' is required to be: the value is empty.`;
            }
            return { ...edit, value };
        }
        case 'match': {
            const limits: Record<string, string> = {};
            for (const amount of ['volume', 'displacement', 'mass']) {
                const given = (values[amount] ?? '').trim();
                if (given !== '') {
                    limits[amount] = given;
                }
            }
            if (Object.keys(limits).length === 0) {
                return 'Say how closely: a percentage of its volume, its displacement or its mass.';
            }
            return { ...edit, value: limits };
        }
        case 'price': {
            const value = (values.value ?? '').trim();
            if (value === '') {
                return `Say what one may cost in ${name}: the price is empty.`;
            }
            return { ...edit, name: name.toUpperCase(), value };
        }
        case 'has':
            return { ...edit, value: values.required !== 'false', text: false };
    }
}

/** The request that removes the requirement a row is about; a feature, with what names it when asked to. */
export function removalOf(address: RequirementAddress, withReferences = false): RequirementEdit {
    const edit: RequirementEdit = { op: 'remove', requirement: address.requirement, name: address.name };
    if (address.instance !== undefined && address.instance !== null) {
        edit.instances = [address.instance];
    }
    if (address.amount !== undefined && address.amount !== null) {
        edit.amounts = [address.amount];
    }
    if (withReferences) {
        edit.with_references = true;
    }
    return edit;
}

/** The address of a feature's row. */
export function featureAddress(feature: RequirementFeature): RequirementAddress {
    return { requirement: 'feature', name: feature.name };
}

/** What names a feature, in words: what removing it would take out of as well. */
export function namedBy(feature: RequirementFeature): string[] {
    return [
        ...(feature.simulations ?? []).map((name) => `the simulation '${name}'`),
        ...(feature.analyses ?? []).map(({ analysis, name }) => `the ${analysis} scenario '${name}'`),
    ];
}

const MARK_TEXT: Record<Mark, string> = { pass: '✓', fail: '✗', pending: '…' };
const MARK_TITLE: Record<Mark, string> = {
    pass: 'Met (pc req test)',
    fail: 'Not met (pc req test)',
    pending: 'Not checked yet',
};

/** What the view asks of the panel: a change to a requirement, sent on to the daemon. */
export interface RequirementsCallbacks {
    onEdit(edit: RequirementEdit): void;
    /** Open the tab a scenario is judged on, on that scenario. */
    onOpen?(analysis: string, scenario: string): void;
    /** Run a scenario of a feature that was not run for being shown. */
    onRun?(feature: string): void;
}

/** The form open over the lists: a kind to add, or the row being edited. */
interface OpenForm {
    kind: RequirementKind;
    editing?: RequirementAddress;
    values: Record<string, string>;
}

export class RequirementsView {
    private data: RequirementsData | undefined;
    private checking = false;
    /** The feature a scenario is being run for, if one is. */
    private running: string | undefined;
    private form: OpenForm | undefined;
    /** The feature whose removal is waiting to be confirmed, because something names it. */
    private confirming: RequirementFeature | undefined;
    private note: { text: string; error: boolean } | undefined;
    /** A change has been sent, and its answer is not in: nothing else may be sent meanwhile. */
    private saving = false;
    /** What kind of subject the tab is about, for its opening paragraph (see 'introOf'), before its data is in. */
    private kind: string | undefined;

    constructor(
        private readonly root: HTMLElement,
        private readonly callbacks?: RequirementsCallbacks,
    ) {}

    /**
     * Say what kind of subject is on screen, before anything is known about what
     * it requires: what the tab opens with depends on it (see 'introOf'), and is
     * said while the tab waits or fails as much as once it is drawn.
     */
    public about(kind: string | null | undefined): void {
        this.kind = kind ?? undefined;
    }

    public setBusy(text: Waiting): void {
        this.reset();
        this.intro(this.kind);
        this.root.appendChild(waitingLine(text));
    }

    public showError(text: string): void {
        this.reset();
        this.intro(this.kind);
        this.root.appendChild(el('p', 'error', text));
    }

    /**
     * Draw what is required, and the verdicts where they are in; 'checking' says
     * they are on the way, and 'running' that all are but one feature's, which a
     * scenario is run for.
     */
    public show(data: RequirementsData, checking: boolean, running?: string): void {
        if (this.data !== undefined && this.data.object !== data.object) {
            // Another object: what was being typed was about the last one.
            this.form = undefined;
            this.confirming = undefined;
            this.note = undefined;
            this.saving = false;
        }
        this.data = data;
        this.kind = data.kind;
        this.checking = checking;
        this.running = running;
        this.render();
    }

    /** Whether a form is open or a change is on its way: what a show of the same object must not throw away. */
    public get busy(): boolean {
        return this.form !== undefined || this.saving;
    }

    /** The change sent has been made: close the form, and say what was changed. */
    public edited(changed: string | null | undefined): void {
        this.saving = false;
        this.form = undefined;
        this.confirming = undefined;
        this.note = { text: changed ? `Changed: ${changed}.` : 'Changed.', error: false };
        this.render();
    }

    /** The change sent was refused: keep the form as it was typed, and say why, as an error. */
    public editFailed(error: string): void {
        this.saving = false;
        this.note = undefined;
        this.render();
        reportMessage({ level: 'error', title: 'The requirement was not changed', text: error });
    }

    private reset(): void {
        empty(this.root);
        this.root.className = 'pane';
    }

    /** The paragraph the tab opens with for this kind of subject, if it has one, as a sheet. */
    private intro(kind: string | undefined): void {
        const text = introOf(kind);
        if (text !== undefined) {
            this.root.classList.add('sheet', 'requirements');
            this.root.appendChild(el('p', 'requirements-intro', text));
        }
    }

    private send(edit: RequirementEdit): void {
        if (this.saving || this.callbacks === undefined) {
            return;
        }
        // While it is written the form waits, and the host's notification says
        // what is being written.
        this.saving = true;
        this.note = undefined;
        this.render();
        this.callbacks.onEdit(edit);
    }

    private open(kind: RequirementKind, editing?: RequirementAddress): void {
        if (this.data === undefined) {
            return;
        }
        this.confirming = undefined;
        this.note = undefined;
        this.form = { kind, editing, values: editing !== undefined ? prefill(this.data, editing) : {} };
        this.render();
    }

    private render(): void {
        const data = this.data;
        if (data === undefined) {
            return;
        }
        this.reset();
        this.root.classList.add('sheet', 'requirements');
        // First, and whatever follows it: a package's requirements, or that it
        // declares none, mean nothing to a reader who does not know where they apply.
        this.intro(data.kind);
        // While the verdicts are on their way the line is a 'working' one, never
        // drawn: the daemon's process says what it is doing.
        const said = summary(data, this.checking);
        this.root.appendChild(
            this.checking && !data.verified && data.requirements.length > 0 ? working(said) : el('p', 'subtitle', said),
        );

        if (this.running !== undefined) {
            this.root.appendChild(working(`Running a scenario that '${this.running}' names…`));
        }
        for (const warning of data.warnings ?? []) {
            this.root.appendChild(el('p', 'requirements-note', `Warning: ${warning}.`));
        }

        const editable = canEdit(data) && this.callbacks !== undefined;
        if (editable) {
            this.root.appendChild(this.kindStrip());
        } else if (typeof data.editable === 'string' && data.editable) {
            this.root.appendChild(el('p', 'requirements-note', `To be changed by hand: ${data.editable}.`));
        }
        if (this.note !== undefined) {
            this.root.appendChild(el('p', `requirements-note${this.note.error ? ' error' : ''}`, this.note.text));
        }
        if (this.confirming !== undefined) {
            this.root.appendChild(this.confirmation(this.confirming));
        }
        if (this.form !== undefined && editable) {
            this.root.appendChild(this.formOf(this.form, data));
        }

        for (const group of groupChecks(data.requirements)) {
            this.root.appendChild(el('h2', undefined, group.heading));
            this.root.appendChild(this.checkTable(group.checks, editable));
        }

        if (data.features.length > 0) {
            this.root.appendChild(el('h2', undefined, 'Features'));
            this.root.appendChild(this.featureTable(data.features, editable));
        }
    }

    private button(label: string, className: string, title: string, onClick: () => void): HTMLButtonElement {
        const button = el('button', className, label);
        button.type = 'button';
        button.title = title;
        button.disabled = this.saving;
        button.addEventListener('click', () => {
            if (!button.disabled) {
                onClick();
            }
        });
        return button;
    }

    private kindStrip(): HTMLElement {
        const strip = el('div', 'requirements-add');
        strip.appendChild(el('span', 'requirements-add-label', 'Add:'));
        // Only what this object may hold: a package's own section is features
        // and what its parts have, and the daemon says so ('kinds').
        const offered = this.data?.kinds;
        for (const [kind, label] of KINDS) {
            if (offered !== undefined && !offered.includes(kind)) {
                continue;
            }
            strip.appendChild(
                this.button(label, 'requirements-button', `Add a requirement of this kind (pc req add ${kind})`, () =>
                    this.open(kind),
                ),
            );
        }
        return strip;
    }

    private formOf(form: OpenForm, data: RequirementsData): HTMLElement {
        const box = el('div', 'requirements-form');
        const label = KINDS.find(([kind]) => kind === form.kind)?.[1] ?? form.kind;
        box.appendChild(el('h3', undefined, form.editing !== undefined ? `Edit ${label}` : `Add ${label}`));
        const grid = el('div', 'requirements-fields');
        for (const field of formFields(form.kind, data, form.editing !== undefined)) {
            const row = el('label', 'requirements-field');
            row.appendChild(el('span', 'requirements-field-label', field.label));
            row.appendChild(this.input(field, form));
            grid.appendChild(row);
        }
        box.appendChild(grid);
        const buttons = el('div', 'requirements-buttons');
        buttons.appendChild(
            this.button('Save', 'requirements-button', "Write it into the object's partcad.yaml", () => {
                const edit = editFrom(form.kind, form.values, data, form.editing);
                if (typeof edit === 'string') {
                    // Not sent: what is missing, over the form, which keeps what was typed.
                    this.note = undefined;
                    this.render();
                    reportMessage({ title: 'Nothing was written', text: edit, level: 'warning' });
                    return;
                }
                this.send(edit);
            }),
        );
        buttons.appendChild(
            this.button('Cancel', 'requirements-button secondary', 'Change nothing', () => {
                this.form = undefined;
                this.note = undefined;
                this.render();
            }),
        );
        box.appendChild(buttons);
        return box;
    }

    private input(field: FieldSpec, form: OpenForm): HTMLElement {
        const value = form.values[field.key] ?? '';
        let input: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
        if (field.kind === 'select') {
            const select = el('select', 'requirements-input');
            const options = [...(field.options ?? [])];
            if (value !== '' && !options.includes(value)) {
                options.push(value);
            }
            for (const option of options) {
                const node = el('option', undefined, option);
                node.value = option;
                select.appendChild(node);
            }
            select.value = value !== '' ? value : (options[0] ?? '');
            form.values[field.key] = select.value;
            input = select;
        } else if (field.kind === 'textarea') {
            input = el('textarea', 'requirements-input');
            input.value = value;
        } else {
            const text = el('input', 'requirements-input');
            text.type = 'text';
            text.spellcheck = false;
            text.value = value;
            input = text;
        }
        if (field.placeholder !== undefined && field.kind !== 'select') {
            (input as HTMLInputElement | HTMLTextAreaElement).placeholder = field.placeholder;
        }
        input.disabled = field.fixed === true || this.saving;
        input.setAttribute('aria-label', field.label);
        const changed = () => (form.values[field.key] = input.value);
        input.addEventListener('input', changed);
        input.addEventListener('change', changed);
        return input;
    }

    private confirmation(feature: RequirementFeature): HTMLElement {
        const box = el('div', 'requirements-form');
        box.appendChild(
            el(
                'p',
                undefined,
                `The feature '${feature.name}' is named by ${namedBy(feature).join(', ')}. ` +
                    'Removing it takes it out of those as well.',
            ),
        );
        const buttons = el('div', 'requirements-buttons');
        buttons.appendChild(
            this.button('Remove both', 'requirements-button', 'pc req remove feature --with-references', () =>
                this.send(removalOf(featureAddress(feature), true)),
            ),
        );
        buttons.appendChild(
            this.button('Cancel', 'requirements-button secondary', 'Change nothing', () => {
                this.confirming = undefined;
                this.render();
            }),
        );
        box.appendChild(buttons);
        return box;
    }

    private actions(address: RequirementAddress | null | undefined, onRemove?: () => void): HTMLElement {
        const cell = el('td', 'actions');
        if (address === undefined || address === null) {
            return cell;
        }
        if (this.data !== undefined && writtenAt(this.data, address) !== undefined) {
            // A match is edited whole - every amount of it in one form - and
            // removed an amount at a time, as its rows list it.
            const edited: RequirementAddress =
                address.requirement === 'match' ? { requirement: 'match', name: address.name } : address;
            cell.appendChild(
                this.button('Edit', 'requirements-button small', 'Change this requirement', () =>
                    this.open(edited.requirement, edited),
                ),
            );
        }
        cell.appendChild(
            this.button(
                'Remove',
                'requirements-button small secondary',
                'Take this requirement out (pc req remove)',
                onRemove ?? (() => this.send(removalOf(address))),
            ),
        );
        return cell;
    }

    private checkTable(checks: RequirementCheck[], editable: boolean): HTMLElement {
        const table = el('table', 'grid requirement-checks');
        const head = el('tr');
        for (const column of ['', 'Name', 'Required', 'Found', ...(editable ? [''] : [])]) {
            head.appendChild(el('th', undefined, column));
        }
        table.appendChild(el('thead')).appendChild(head);

        const body = el('tbody');
        for (const check of checks) {
            const mark = markOf(check);
            const row = el('tr', `requirement ${mark}`);
            const cell = el('td', `mark ${mark}`, MARK_TEXT[mark]);
            cell.title = MARK_TITLE[mark];
            cell.setAttribute('aria-label', MARK_TITLE[mark]);
            row.appendChild(cell);
            const name = el('td', 'name', check.name);
            if (check.desc) {
                // What it is for, in the words of whoever asked: under its name.
                name.title = check.desc;
                name.appendChild(el('div', 'requirement-desc', check.desc));
            }
            row.appendChild(name);
            row.appendChild(el('td', undefined, check.requirement));
            row.appendChild(el('td', 'detail', check.detail ?? ''));
            if (editable) {
                row.appendChild(this.actions(check.address));
            }
            body.appendChild(row);
        }
        table.appendChild(body);
        return table;
    }

    /** A banner: a button that opens its scenario's tab, where it is about one and the panel can. */
    private banner(banner: Banner): HTMLElement {
        const opens = banner.opens;
        if (opens === undefined || this.callbacks?.onOpen === undefined) {
            const node = el('span', `banner ${banner.kind}`, banner.label);
            node.title = banner.title;
            return node;
        }
        const node = el('button', `banner ${banner.kind}`, banner.label);
        node.type = 'button';
        node.title = `${banner.title}. Click to see it`;
        node.addEventListener('click', () => this.callbacks?.onOpen?.(opens.analysis, opens.name));
        return node;
    }

    private featureTable(features: RequirementFeature[], editable: boolean): HTMLElement {
        const table = el('table', 'grid requirement-features');
        const head = el('tr');
        for (const column of ['Feature', 'Description', 'Validated by', ...(editable ? [''] : [])]) {
            head.appendChild(el('th', undefined, column));
        }
        table.appendChild(el('thead')).appendChild(head);

        const body = el('tbody');
        for (const feature of features) {
            const row = el('tr');
            row.appendChild(el('td', 'name', feature.name));
            const description = el('td', 'description', feature.desc);
            for (const { name, required } of feature.conditions ?? []) {
                const condition = el('div', 'requirement-condition');
                condition.appendChild(el('span', 'requirement-condition-name', `${name}: `));
                condition.appendChild(el('span', undefined, required));
                description.appendChild(condition);
            }
            if (feature.expect) {
                const expected = el('div', 'requirement-condition');
                expected.appendChild(el('span', 'requirement-condition-name', 'expected: '));
                // A criterion a line, as they are sent.
                for (const criterion of feature.expect.split('\n').filter((line) => line.trim())) {
                    expected.appendChild(el('code', 'requirement-criterion', criterion.trim().split(/\s+/).join(' ')));
                }
                description.appendChild(expected);
            }
            row.appendChild(description);
            const validators = el('td', 'validators');
            for (const banner of bannersOf(feature)) {
                validators.appendChild(this.banner(banner));
            }
            if (feature.ensured && feature.ensured.verdict !== 'ensured') {
                // Why, where it can be read without hovering: it is what there is to do.
                validators.appendChild(el('div', 'requirement-why', feature.ensured.detail));
            }
            if (feature.ensured?.verdict === 'not-run' && this.running === undefined) {
                const why = feature.ensured.slow ? 'Its kind says it takes long, so it is run when asked' : 'Run it';
                validators.appendChild(
                    this.button('Run', 'requirement-run', why, () => this.callbacks?.onRun?.(feature.name)),
                );
            }
            row.appendChild(validators);
            if (editable) {
                const named = namedBy(feature).length > 0;
                row.appendChild(
                    this.actions(
                        featureAddress(feature),
                        named
                            ? () => {
                                  this.form = undefined;
                                  this.confirming = feature;
                                  this.render();
                              }
                            : undefined,
                    ),
                );
            }
            body.appendChild(row);
        }
        table.appendChild(body);
        return table;
    }
}
