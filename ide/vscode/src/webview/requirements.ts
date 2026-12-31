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
//   - the features, which are prose, in a table: what each is, and what it is
//     validated by - the 'qual: sim:' entries that name it, the analysis
//     scenarios that name it (an entry of a part's 'fea:', 'dynamic:',
//     'thermal:' or 'cfd:', or its 'warpage:'), and whoever reads the evidence,
//     with the '/pc:qual-test' skill or without it. First, being where the
//     requirements of most objects start;
//   - what PartCAD can measure - the parameters the design has to declare and
//     use, the ports, the interfaces, the physical properties (its dimensions
//     among them), how closely the volume, the displacement and the mass match
//     another object's, what buying one may cost, and the yes-or-no 'has_'
//     requirements - in one table under one header, a group of rows for each,
//     with a mark beside each row: green where 'pc req test' finds the model
//     meets it, red where it does not. How many are red is said over the lists
//     and on the tab, and the lists can be narrowed to those.
//
// And every one of them can be changed here: added (the button of its list,
// which is drawn empty for a kind nothing is required of yet), edited and
// removed (the buttons on its row), and the last change undone. The form opens
// where it was asked for, in its list or under its row, and says what is wrong
// with it beside the field. That is 'pc req add' and 'pc req remove' - the same
// daemon methods, 'requirements.add' and 'requirements.remove' - so the tab
// cannot write what the command line would refuse, and a refusal is said here
// in the daemon's words. A form's fields are sent as typed ('text'), and the
// daemon reads each as the same text in 'partcad.yaml' is read: '5' is the
// number, '>5' the comparison, and no YAML quoting is needed in a field. A value
// may be a constraint on the object's parameters ('<=%width / 4%'), which the
// daemon works out as it checks it. An object whose requirements are not its own
// to change - an alias, a template - says why instead of offering the buttons.
//
// None of the verdicts is worked out here. The daemon's 'requirements.check'
// answers with what 'partcad.requirements' decided, which is the code 'pc req
// test' runs; this file only draws the answer, and turns a form into a request.
//

import { icon, reportMessage } from './banners';
import { el, empty, textNode, Waiting, waitingLine, working } from './dom';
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
import {
    ConditionRow,
    Conditions,
    FormError,
    choiceOf,
    conditionChoices,
    conditionKinds,
    conditionsFrom,
    rowsOf,
} from './requirementConditions';
import { enumText, flow, isMapping, text } from './yamlText';

/**
 * What validates a feature that is only a sentence: no program can, so an agent
 * reads the evidence with this skill, or a person without it.
 *
 * Cursor's spelling of the skill rather than Claude Code's ('/pc:qual-test'),
 * because it is the one both editors' users can read as a name: the IDE does not
 * know which agent is open beside it.
 */
export const REVIEW_SKILL = '/pc-qual-test';

/** What the "Needs review" banner says when pointed at. */
export const REVIEW_HINT = `A sentence, which PartCAD cannot measure: read the evidence, or have an agent do it with ${REVIEW_SKILL}`;

/** What an agent is told, to validate an object's requirements: what the button beside that banner copies. */
export function reviewCommand(object: string): string {
    return `${REVIEW_SKILL} ${object}`;
}

/** One list of the tab: a kind of requirement, and what is said of it. */
export interface ListSpec {
    kind: RequirementKind;
    /** The section of the daemon's checks that is listed in it. */
    section: string;
    heading: string;
    /** What one is called, in the heading of its form: "Add a port". */
    one: string;
    /** What belongs in it, said while it is empty. */
    about: string;
}

/** Every list, in the order drawn: the features, and then what PartCAD measures. */
export const LISTS: ListSpec[] = [
    {
        kind: 'feature',
        section: 'features',
        heading: 'Features',
        one: 'a feature',
        about: 'What it has to have or do, in words.',
    },
    {
        // What the object has to take: declared, as required, and used by the design.
        kind: 'param',
        section: 'parameters',
        heading: 'Parameters',
        one: 'a parameter',
        about: 'The parameters the design has to take, and their limits.',
    },
    {
        kind: 'port',
        section: 'ports',
        heading: 'Ports',
        one: 'a port',
        about: 'The ports it has to have, and where they are.',
    },
    {
        kind: 'interface',
        section: 'interfaces',
        heading: 'Interfaces',
        one: 'an interface',
        about: 'The interfaces it has to implement, and where.',
    },
    {
        kind: 'physics',
        section: 'physics',
        heading: 'Physics',
        one: 'a physical property',
        about: 'Limits on its dimensions, its mass and its other properties.',
    },
    {
        kind: 'match',
        section: 'match',
        heading: 'Similar to',
        one: 'an object to be similar to',
        about: 'How close its volume or its mass has to be to that of another object.',
    },
    { kind: 'price', section: 'price', heading: 'Price', one: 'a price', about: 'What buying one may cost.' },
    {
        // The yes-or-no requirements: has_color, ..., has_private_dependencies.
        kind: 'has',
        section: 'has',
        heading: 'Must specify',
        one: 'what it must specify',
        about: 'What it has to say of itself, or must not have: a material, a color, private dependencies.',
    },
];

/** The features' list, which has a table of its own. */
const FEATURES = LISTS[0];

/** The sections PartCAD measures, in the order they are listed, and their headings. */
export const SECTIONS: [string, string][] = LISTS.slice(1).map(({ section, heading }) => [section, heading]);

/** Where a check of any other section - a requirement that could not be read, a dangling 'feature:' - is listed. */
export const PROBLEMS = 'Problems';

/** What the check of a feature that states conditions requires, as the daemon words it. */
const ENSURED = 'ensured by a scenario';

/** The yes-or-no requirements, for a daemon that does not list them. */
export const HAS_NAMES = ['color', 'material', 'finish', 'weight', 'dependencies', 'private_dependencies'];

/** What the tab says of an object that requires nothing. */
export const NOTHING_DEFINED = 'No requirements defined yet.';

/** Whether nothing at all is required: no feature, and nothing for PartCAD to check. */
export function nothingRequired(data: RequirementsData): boolean {
    return data.features.length === 0 && data.requirements.length === 0;
}

/** The kinds of requirement a package's own section may hold, for an answer that does not say ('kinds'). */
const PACKAGE_KINDS: RequirementKind[] = ['feature', 'has'];

/** The requirements of an object nothing is known to be required of, where the daemon answered nothing about it. */
export function nothingKnown(target: {
    package?: string | null;
    name?: string | null;
    kind?: string | null;
}): RequirementsData {
    const ofPackage = target.kind === 'package';
    return {
        object: ofPackage ? (target.package ?? '') : `${target.package ?? ''}:${target.name ?? ''}`,
        kind: target.kind ?? 'part',
        defined: false,
        verified: true,
        features: [],
        requirements: [],
        section: null,
        editable: null,
        ...(ofPackage ? { kinds: [...PACKAGE_KINDS] } : {}),
    };
}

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
    kind: 'simulation' | 'analysis' | 'test' | 'review' | 'ensured' | 'not-ensured' | 'pending';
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
 * analysis scenario that does, then that it needs a reader.
 *
 * An analysis scenario is labelled with the analysis as well as its name -
 * "Static FEA: loaded" - because scenarios are named within an analysis, and a
 * part's static and thermal analyses can both have one called 'loaded'. The
 * label is the study it is listed as ('analysisName'), and the
 * tooltip is the command that runs it.
 *
 * The review banner is on every feature that is a sentence, the ones a simulation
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
    banners.push({ label: 'Needs review', title: REVIEW_HINT, kind: 'review' });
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

/** How many of the requirements the model was found not to meet. */
export function unmetCount(data: RequirementsData): number {
    return data.requirements.filter((check) => check.passed === false).length;
}

/** The requirements with only those left that the model was found not to meet: a feature, where no scenario ensures it. */
export function unmetOnly(data: RequirementsData): RequirementsData {
    const requirements = data.requirements.filter((check) => check.passed === false);
    const features = new Set(requirements.filter(isEnsuredCheck).map(({ name }) => name));
    return { ...data, requirements, features: data.features.filter(({ name }) => features.has(name)) };
}

/** The checks with their verdicts taken back: a new check is under way, and the old marks are not its answer. */
export function withoutVerdicts(data: RequirementsData): RequirementsData {
    return {
        ...data,
        verified: false,
        features: data.features.map((feature) => ({ ...feature, ensured: null })),
        requirements: data.requirements.map((check) => ({ ...check, passed: null, detail: null })),
    };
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
            : NOTHING_DEFINED;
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
    /** 'vector' is three fields on one line, 'key.x', 'key.y' and 'key.z'; 'conditions' the rows a feature states. */
    kind: 'text' | 'textarea' | 'select' | 'vector' | 'conditions';
    options?: string[];
    placeholder?: string;
    /** Named by the row being edited, so not to be changed by editing it. */
    fixed?: boolean;
    /** What is offered while it is typed: names there are, any other being as good. */
    suggestions?: string[];
    /** The heading it is folded away under, where it is one of the fields most requirements do without. */
    fold?: string;
    /** On a 'vector': the axes asked for, where they are fewer than three ('vector_axes'); the rest say nothing. */
    axes?: string[];
}

const AXES = ['x', 'y', 'z'];

/** What a location is folded under. */
export const LOCATION_FOLD = 'Location (optional)';

/** And when a feature has to hold. */
export const CONDITIONS_FOLD = 'When it has to hold (optional)';

/** The kind of scenario of a feature that a scenario of any kind can show. */
const ANY_KIND = '';

/** The fields of a location: a position, a direction and an angle. */
function locationFields(): FieldSpec[] {
    return [
        { key: 'position', label: 'Position', kind: 'vector', placeholder: 'mm', fold: LOCATION_FOLD },
        { key: 'direction', label: 'Faces', kind: 'vector', placeholder: 'e.g. 0, 0, -1', fold: LOCATION_FOLD },
        {
            key: 'angle',
            label: 'Angle',
            kind: 'text',
            placeholder: 'degrees about that direction',
            fold: LOCATION_FOLD,
        },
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

/** What a feature's form asks of when it has to hold: nothing of a package's, which is not analysed. */
function conditionFields(data: RequirementsData, asText: boolean): FieldSpec[] {
    if (data.condition_fields !== undefined && conditionKinds(data).length === 0) {
        return [];
    }
    const typed = asText || data.condition_fields === undefined;
    return [
        {
            key: 'conditions',
            label: 'Conditions',
            kind: typed ? 'textarea' : 'conditions',
            placeholder: typed ? '{kind: fea, load: {shelf: ">=200 N"}}' : undefined,
            fold: CONDITIONS_FOLD,
        },
        {
            key: 'expect',
            label: 'Expected',
            kind: 'textarea',
            placeholder: 'What has to be measured then, e.g. peak_displacement <= 1',
            fold: CONDITIONS_FOLD,
        },
    ];
}

/**
 * The fields of the form for one kind of requirement.
 *
 * 'editing' fixes the ones that name it. 'name' is what is named so far, which
 * decides what a physical property is asked for: a value, or one per axis.
 * 'asText' asks for conditions rows cannot hold as the YAML they are.
 */
export function formFields(
    kind: RequirementKind,
    data: RequirementsData,
    editing: boolean,
    { name, asText = false }: { name?: string; asText?: boolean } = {},
): FieldSpec[] {
    const named = (label: string, placeholderText?: string, suggestions?: string[]): FieldSpec => ({
        key: 'name',
        label,
        kind: 'text',
        placeholder: placeholderText,
        fixed: editing,
        suggestions,
    });
    switch (kind) {
        case 'feature':
            return [
                named('Name', 'e.g. mount'),
                { key: 'desc', label: 'Description', kind: 'textarea', placeholder: 'What it has to have or do' },
                ...conditionFields(data, asText),
            ];
        case 'param':
            return [
                named('Parameter', parameterPlaceholder(data), data.parameter_names),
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
            return [
                named('Port'),
                { key: 'sketch', label: 'Boundary sketch', kind: 'text', suggestions: data.sketch_names },
                ...locationFields(),
            ];
        case 'interface':
            return [
                named('Interface', 'e.g. //pub/std/metric/m3:m3-hole', data.interface_names),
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
                isVector(data, name ?? choices[0] ?? '')
                    ? {
                          key: 'vector',
                          label: 'Value',
                          kind: 'vector',
                          placeholder: 'e.g. <=5',
                          axes: data.vector_axes?.[name ?? choices[0] ?? ''],
                      }
                    : { key: 'value', label: 'Value', kind: 'text', placeholder: 'e.g. >0,<=0.05' },
            ];
        }
        case 'match':
            return [
                named('Object', 'e.g. :bracket-v1', data.object_names),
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
 * The request a form makes, or what is missing from it, in words, and from which field.
 *
 * 'editing' is the row the form edits, and makes the request a replacement of
 * it; without one the form adds, and the daemon refuses what is there already.
 * 'rows' is when a feature has to hold, where the form asked for it as rows.
 */
export function editFrom(
    kind: RequirementKind,
    values: Record<string, string>,
    data: RequirementsData,
    editing?: RequirementAddress,
    rows?: Conditions,
): RequirementEdit | FormError {
    const problem = (field: string, said: string): FormError => ({ field, text: said });
    const name = (values.name ?? '').trim();
    if (name === '') {
        return problem('name', 'Say which: the name is empty.');
    }
    const edit: RequirementEdit = { op: 'add', requirement: kind, name, text: true, replace: editing !== undefined };
    switch (kind) {
        case 'feature': {
            const desc = (values.desc ?? '').trim();
            if (desc === '') {
                return problem('desc', 'Say what the feature is: the description is empty.');
            }
            const stated = rows === undefined ? undefined : conditionsFrom(data, rows);
            if (stated !== undefined && 'field' in stated) {
                return stated;
            }
            // The text is what the form opened with, so it says nothing once the rows are what is asked for.
            const conditions = stated === undefined ? (values.conditions ?? '').trim() : (stated.conditions ?? '');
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
                    return problem('vector.x', `Say what '${name}' is required to be: a value for at least one axis.`);
                }
                return { ...edit, value: vector };
            }
            const value = (values.value ?? '').trim();
            if (value === '') {
                return problem('value', `Say what '${name}' is required to be: the value is empty.`);
            }
            return { ...edit, value };
        }
        case 'match': {
            const limits: Record<string, string | null> = {};
            const held = editing === undefined ? {} : amountsOf(writtenAt(data, editing));
            for (const amount of AMOUNTS) {
                const given = (values[amount] ?? '').trim();
                if (given !== '') {
                    limits[amount] = given;
                } else if (amount in held) {
                    // Emptied: taken out. One that is not said stays as it is.
                    limits[amount] = null;
                }
            }
            if (Object.values(limits).every((given) => given === null)) {
                return problem('volume', 'Say how closely: a percentage of its volume, its displacement or its mass.');
            }
            return { ...edit, value: limits };
        }
        case 'price': {
            const value = (values.value ?? '').trim();
            if (value === '') {
                return problem('value', `Say what one may cost in ${name}: the price is empty.`);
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

/** What a match is held to, by amount. */
const AMOUNTS = ['volume', 'displacement', 'mass'];

/** The limits of a match, the mass by one name whichever of its two it is written under. */
function amountsOf(raw: unknown): Record<string, unknown> {
    const { weight, ...limits } = record(raw);
    return weight === undefined ? limits : { ...limits, mass: limits.mass ?? weight };
}

/**
 * The request that puts back what 'edit' changes, worked out from the section as
 * it is before the change; undefined where one request cannot. That is a feature
 * taken out of the scenarios that named it as well, which is asked about first.
 */
export function undoOf(edit: RequirementEdit, data: RequirementsData): RequirementEdit | undefined {
    const { requirement, name, instances } = edit;
    if (edit.op === 'add' && edit.replace !== true) {
        const added: RequirementAddress = { requirement, name, instance: instances?.[0] };
        const amounts = requirement === 'match' ? Object.keys(record(edit.value)) : undefined;
        return { ...removalOf(added), ...(amounts === undefined ? {} : { amounts }) };
    }
    const before = writtenAt(data, { requirement, name, instance: instances?.[0] });
    if (before === undefined || edit.with_references === true) {
        return undefined;
    }
    let value: unknown = before;
    if (requirement === 'feature') {
        // What a replacement does not say of a feature is kept, so all of it is said.
        value = { conditions: null, expect: null, ...(isMapping(before) ? before : { desc: before }) };
    } else if (requirement === 'match') {
        // The amounts the change is about and no others: one written since is not this change's to overwrite.
        const held = amountsOf(before);
        const changed = edit.op === 'add' ? Object.keys(record(edit.value)) : (edit.amounts ?? Object.keys(held));
        const amounts = changed.map((amount) => (amount === 'weight' ? 'mass' : amount));
        value = Object.fromEntries(amounts.map((amount) => [amount, held[amount] ?? null]));
    }
    return {
        op: 'add',
        requirement,
        name,
        value,
        // The value as it was read, and no text to be read again.
        text: false,
        // An amount of a match is put back beside the ones left. Anything else taken out is not there to
        // replace, and one written there since is not this change's to overwrite.
        replace: edit.op === 'add' || edit.amounts !== undefined,
        ...(instances === undefined ? {} : { instances }),
    };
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

// Codicons, from '@vscode/codicons' as the banners' are ('banners.ts'): 'edit', 'trash' and 'copy'.
const EDIT_ICON =
    'M14.236 1.76386C13.2123 0.740172 11.5525 0.740171 10.5289 1.76386L2.65722 9.63549C2.28304 10.0097 2.01623 10.4775 ' +
    '1.88467 10.99L1.01571 14.3755C0.971767 14.5467 1.02148 14.7284 1.14646 14.8534C1.27144 14.9783 1.45312 15.028 ' +
    '1.62432 14.9841L5.00978 14.1151C5.52234 13.9836 5.99015 13.7168 6.36433 13.3426L14.236 5.47097C15.2596 4.44728 ' +
    '15.2596 2.78755 14.236 1.76386ZM11.236 2.47097C11.8691 1.8378 12.8957 1.8378 13.5288 2.47097C14.162 3.10413 14.162 ' +
    '4.1307 13.5288 4.76386L12.75 5.54269L10.4571 3.24979L11.236 2.47097ZM9.75002 3.9569L12.0429 6.24979L5.65722 ' +
    '12.6355C5.40969 12.883 5.10023 13.0595 4.76117 13.1465L2.19447 13.8053L2.85327 11.2386C2.9403 10.8996 3.1168 ' +
    '10.5901 3.36433 10.3426L9.75002 3.9569Z';
const REMOVE_ICON =
    'M14 2H10C10 0.897 9.103 0 8 0C6.897 0 6 0.897 6 2H2C1.724 2 1.5 2.224 1.5 2.5C1.5 2.776 1.724 3 2 3H2.54L3.349 ' +
    '12.708C3.456 13.994 4.55 15 5.84 15H10.159C11.449 15 12.543 13.993 12.65 12.708L13.459 3H13.999C14.275 3 14.499 ' +
    '2.776 14.499 2.5C14.499 2.224 14.275 2 13.999 2H14ZM8 1C8.551 1 9 1.449 9 2H7C7 1.449 7.449 1 8 1ZM11.655 ' +
    '12.625C11.591 13.396 10.934 14 10.16 14H5.841C5.067 14 4.41 13.396 4.346 12.625L3.544 3H12.458L11.656 ' +
    '12.625H11.655ZM7 5.5V11.5C7 11.776 6.776 12 6.5 12C6.224 12 6 11.776 6 11.5V5.5C6 5.224 6.224 5 6.5 5C6.776 5 7 ' +
    '5.224 7 5.5ZM10 5.5V11.5C10 11.776 9.776 12 9.5 12C9.224 12 9 11.776 9 11.5V5.5C9 5.224 9.224 5 9.5 5C9.776 5 10 ' +
    '5.224 10 5.5Z';
const COPY_ICON =
    'M3 5V12.73C2.4 12.38 2 11.74 2 11V5C2 2.79 3.79 1 6 1H9C9.74 1 10.38 1.4 10.73 2H6C4.35 2 3 3.35 3 5ZM11 15H6C4.897 ' +
    '15 4 14.103 4 13V5C4 3.897 4.897 3 6 3H11C12.103 3 13 3.897 13 5V13C13 14.103 12.103 15 11 15ZM12 5C12 4.448 11.552 ' +
    '4 11 4H6C5.448 4 5 4.448 5 5V13C5 13.552 5.448 14 6 14H11C11.552 14 12 13.552 12 13V5Z';

/** What the view asks of the panel: a change to a requirement, sent on to the daemon. */
export interface RequirementsCallbacks {
    onEdit(edit: RequirementEdit): void;
    /** Open the tab a scenario is judged on, on that scenario. */
    onOpen?(analysis: string, scenario: string): void;
    /** Run a scenario of a feature that was not run for being shown. */
    onRun?(feature: string): void;
    /** Put on the clipboard what an agent is told to validate the requirements. */
    onCopy?(command: string): void;
    /** How many requirements are not met, as far as is known now: what the tab itself says. */
    onUnmet?(count: number): void;
}

/** The form open in a list: a kind to add, or the row being edited. */
interface OpenForm {
    kind: RequirementKind;
    editing?: RequirementAddress;
    values: Record<string, string>;
    /** When a feature has to hold, where it is asked for as rows. */
    conditions?: Conditions;
    /** Whether the conditions are ones rows cannot hold, and are asked for as YAML. */
    asText: boolean;
    /** The headings unfolded. */
    unfolded: Set<string>;
    /** What is missing, and from which field. */
    error?: FormError;
    /** Why the daemon refused it. */
    refused?: string;
}

/** What a button is found by once the tab is drawn again: which list's Add, or which row's Edit. */
function buttonKey(kind: RequirementKind, editing?: RequirementAddress): string {
    return editing === undefined ? `add ${kind}` : `edit ${kind} ${editing.name} ${editing.instance ?? ''}`;
}

/** Whether a row is the one a form edits: a match is edited whole, from the row of any amount of it. */
function isEdited(address: RequirementAddress | null | undefined, editing: RequirementAddress | undefined): boolean {
    return (
        !!address &&
        editing !== undefined &&
        address.requirement === editing.requirement &&
        address.name === editing.name &&
        (address.instance ?? null) === (editing.instance ?? null)
    );
}

export class RequirementsView {
    private data: RequirementsData | undefined;
    private checking = false;
    /** The feature a scenario is being run for, if one is. */
    private running: string | undefined;
    private form: OpenForm | undefined;
    /** The feature whose removal is waiting to be confirmed, because something names it. */
    private confirming: RequirementFeature | undefined;
    /** What was last changed, and the request that undoes it. */
    private note: { text: string; undo?: RequirementEdit } | undefined;
    /** The change that has been sent and not answered: nothing else may be sent meanwhile. */
    private sent: { edit: RequirementEdit; undo?: RequirementEdit; undoing: boolean } | undefined;
    /**
     * A change has been made, and what is drawn is from before it: a form filled
     * from it would write the old values back over the new ones, so nothing can be
     * changed until the declaration has been read again.
     */
    private stale = false;
    /** Whether the reader asked for what is not met alone. */
    private onlyUnmet = false;
    /** The fields and the buttons drawn that are gone back to, by key. */
    private readonly nodes = new Map<string, HTMLElement>();
    /** What is to be gone to once the tab is drawn: a field, and scrolled to with its form; or the button it was opened by. */
    private goTo: string | undefined;
    /** What kind of subject the tab is about, for its opening paragraph (see 'introOf'), before its data is in. */
    private kind: string | undefined;
    /** What the tab opens with, above everything it says itself: the object's description and images. */
    private lead: HTMLElement | undefined;

    constructor(
        private readonly root: HTMLElement,
        private readonly callbacks?: RequirementsCallbacks,
    ) {}

    /**
     * Put 'lead' at the top of the tab, above its summary, however the tab is
     * drawn: waiting, failed, or with what is required. It is somebody else's
     * element ('describe.ts'), kept and put back each time the tab is drawn
     * again - and whoever was typing in it is left typing in it.
     */
    public setLead(lead: HTMLElement): void {
        this.lead = lead;
    }

    /**
     * Say what kind of subject is on screen, before anything is known about what
     * it requires: what the tab opens with depends on it (see 'introOf'), and is
     * said while the tab waits or fails as much as once it is drawn.
     */
    public about(kind: string | null | undefined): void {
        this.kind = kind ?? undefined;
    }

    public setBusy(text: Waiting): void {
        // Nothing drawn is waited for any more: an answer to a change sent from it may never be told here, when the
        // reader has been to another object meanwhile, and what is drawn next must not wait for it.
        this.sent = undefined;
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
            this.sent = undefined;
            this.onlyUnmet = false;
        }
        this.data = data;
        this.kind = data.kind;
        this.checking = checking;
        this.running = running;
        this.stale = false;
        this.render();
    }

    /**
     * The change sent has been made: close the form, and say what was changed.
     * What is drawn stays, its verdicts taken back, until it is shown as it is now.
     */
    public edited(changed: string | null | undefined): void {
        const sent = this.sent;
        this.sent = undefined;
        this.form = undefined;
        this.confirming = undefined;
        const did = sent?.undoing
            ? 'Undone'
            : sent?.edit.op === 'remove'
              ? 'Removed'
              : sent?.edit.replace === false
                ? 'Added'
                : 'Changed';
        this.note = { text: changed ? `${did}: ${changed}.` : `${did}.`, undo: sent?.undoing ? undefined : sent?.undo };
        if (this.data !== undefined) {
            this.data = withoutVerdicts(this.data);
            this.checking = true;
            this.stale = true;
        }
        this.render();
    }

    /** The change sent was refused: keep the form as it was typed, and say why, as an error and in the form. */
    public editFailed(error: string): void {
        const undoing = this.sent?.undoing ? this.sent.edit : undefined;
        this.sent = undefined;
        if (undoing === undefined) {
            this.note = undefined;
        }
        if (this.form !== undefined) {
            this.form.refused = error;
        }
        this.render();
        reportMessage({
            level: 'error',
            title: undoing === undefined ? 'The requirement was not changed' : 'The change was not undone',
            text: error,
        });
    }

    /** Whether nothing may be sent now: a change is on its way, or what is drawn is from before it. */
    private get locked(): boolean {
        return this.sent !== undefined || this.stale;
    }

    private reset(): void {
        const active = typeof document !== 'undefined' ? (document.activeElement as HTMLInputElement | null) : null;
        if (active && this.lead !== undefined && this.lead.contains?.(active)) {
            this.heldInLead = { node: active, at: active.selectionStart, to: active.selectionEnd };
        }
        empty(this.root);
        this.nodes.clear();
        this.root.className = 'pane';
        this.callbacks?.onUnmet?.(0);
    }

    /**
     * What the tab opens with: the object's description and images ('lead'), and
     * the paragraph for this kind of subject, if it has one - as a sheet.
     */
    private intro(kind: string | undefined): void {
        const text = introOf(kind);
        if (text !== undefined || this.lead !== undefined) {
            this.root.classList.add('sheet', 'requirements');
        }
        if (this.lead !== undefined) {
            // Emptying the pane took it out, and with it the field somebody may be typing in.
            const typing = this.typingInLead();
            this.root.appendChild(this.lead);
            if (typing !== undefined) {
                typing.node.focus({ preventScroll: true });
                if (typing.at !== null && typing.at !== undefined) {
                    typing.node.setSelectionRange?.(typing.at, typing.to ?? typing.at);
                }
            }
        }
        if (text !== undefined) {
            this.root.appendChild(el('p', 'requirements-intro', text));
        }
    }

    /** The field of the lead the reader was in when the pane was emptied, and where in it. */
    private heldInLead: { node: HTMLInputElement; at?: number | null; to?: number | null } | undefined;

    private typingInLead(): { node: HTMLInputElement; at?: number | null; to?: number | null } | undefined {
        const held = this.heldInLead;
        this.heldInLead = undefined;
        return held;
    }

    private send(edit: RequirementEdit, undoing = false): void {
        if (this.locked || this.callbacks === undefined || this.data === undefined) {
            return;
        }
        // While it is written the form waits, and the host's notification says
        // what is being written.
        this.sent = { edit, undo: undoing ? undefined : undoOf(edit, this.data), undoing };
        if (this.form !== undefined) {
            this.form.error = undefined;
            this.form.refused = undefined;
        }
        if (!undoing) {
            this.note = undefined;
        }
        this.render();
        this.callbacks.onEdit(edit);
    }

    private open(kind: RequirementKind, editing?: RequirementAddress): void {
        const data = this.data;
        if (data === undefined) {
            return;
        }
        this.confirming = undefined;
        this.note = undefined;
        const values = editing !== undefined ? prefill(data, editing) : {};
        let conditions: Conditions | undefined;
        let asText = false;
        if (kind === 'feature' && conditionKinds(data).length > 0) {
            const raw = editing !== undefined ? writtenAt(data, editing) : undefined;
            conditions = rowsOf(data, isMapping(raw) ? raw.conditions : undefined);
            asText = conditions === undefined;
        }
        this.form = { kind, editing, values, conditions, asText, unfolded: new Set() };
        const stated = (key: string) =>
            Object.entries(values).some(([name, value]) => name.split('.')[0] === key && value !== '');
        const fields = formFields(kind, data, editing !== undefined, { name: values.name, asText });
        for (const { key, fold } of fields) {
            // What is there already is not hidden from whoever came to change it.
            if (fold !== undefined && stated(key)) {
                this.form.unfolded.add(fold);
            }
        }
        // The first field there is something to type in.
        const first = fields.find(({ fixed }) => fixed !== true);
        if (first?.fold !== undefined) {
            // A field folded away takes no focus.
            this.form.unfolded.add(first.fold);
        }
        this.goTo = first?.kind === 'vector' ? `${first.key}.x` : first?.key;
        this.render();
    }

    /** Close the form with nothing changed, and go back to the button it was opened by. */
    private close(): void {
        if (this.form === undefined || this.locked) {
            return;
        }
        this.goTo = buttonKey(this.form.kind, this.form.editing);
        this.form = undefined;
        this.render();
    }

    private save(): void {
        const { form, data } = this;
        if (form === undefined || data === undefined || this.locked) {
            return;
        }
        const edit = editFrom(form.kind, form.values, data, form.editing, form.conditions);
        if ('field' in edit) {
            // Not sent: what is missing, beside the field it is missing from.
            form.error = edit;
            form.refused = undefined;
            const [key] = edit.field.split('.');
            const { fold } =
                formFields(form.kind, data, form.editing !== undefined, { name: form.values.name }).find(
                    (field) => field.key === key,
                ) ?? {};
            if (fold !== undefined) {
                form.unfolded.add(fold);
            }
            this.goTo = edit.field;
            this.render();
            return;
        }
        this.send(edit);
    }

    /** Draw the tab again, and leave the reader where they were: in the field they were typing in, if they were. */
    private render(): void {
        const typing = this.goTo === undefined ? this.typingIn() : undefined;
        this.draw();
        const key = this.goTo;
        this.goTo = undefined;
        if (key !== undefined) {
            const node = this.nodes.get(key);
            node?.focus({ preventScroll: true });
            // All of the form, where there is one: a field alone would leave its Save under the edge.
            (this.nodes.get('form') ?? node)?.scrollIntoView({ block: 'nearest' });
        } else if (typing !== undefined) {
            const node = this.nodes.get(typing.key) as HTMLInputElement | undefined;
            node?.focus({ preventScroll: true });
            if (node !== undefined && typing.at !== null && typing.at !== undefined) {
                node.setSelectionRange(typing.at, typing.to ?? typing.at);
            }
        }
    }

    /** The field or the button the reader is in, and where in it. */
    private typingIn(): { key: string; at?: number | null; to?: number | null } | undefined {
        for (const [key, node] of this.nodes) {
            if (node === document.activeElement) {
                // Null for what has no text to be in the middle of: a list, a button.
                const { selectionStart: at, selectionEnd: to } = node as HTMLInputElement;
                return { key, at, to };
            }
        }
        return undefined;
    }

    private draw(): void {
        const data = this.data;
        if (data === undefined) {
            return;
        }
        this.reset();
        this.root.classList.add('sheet', 'requirements');
        // First, and whatever follows it: a package's requirements, or that it
        // declares none, mean nothing to a reader who does not know where they apply.
        this.intro(data.kind);
        const unmet = unmetCount(data);
        this.callbacks?.onUnmet?.(unmet);
        this.root.appendChild(this.standing(data, unmet));

        if (this.running !== undefined) {
            this.root.appendChild(working(`Running a scenario that '${this.running}' names…`));
        }
        for (const warning of data.warnings ?? []) {
            this.root.appendChild(el('p', 'requirements-note', `Warning: ${warning}.`));
        }

        const editable = canEdit(data) && this.callbacks !== undefined;
        if (!editable && typeof data.editable === 'string' && data.editable) {
            this.root.appendChild(el('p', 'requirements-note', `To be changed by hand: ${data.editable}.`));
        }
        if (this.note !== undefined) {
            this.root.appendChild(this.changed(this.note));
        }

        const narrowed = this.onlyUnmet && unmet > 0;
        const drawn = narrowed ? unmetOnly(data) : data;
        this.featureList(drawn, editable, narrowed);
        this.checkLists(drawn, editable, narrowed);
    }

    /** How it stands: how many are not met, the line, and what narrows the lists to those. */
    private standing(data: RequirementsData, unmet: number): HTMLElement {
        const said = summary(data, this.checking);
        if (this.checking && !data.verified && data.requirements.length > 0) {
            // While the verdicts are on their way the line is a 'working' one, never
            // drawn: the daemon's process says what it is doing.
            return working(said);
        }
        const line = el('p', 'subtitle');
        if (unmet > 0) {
            line.appendChild(el('span', 'requirements-unmet', `${unmet} not met`));
        }
        line.appendChild(textNode(said));
        if (unmet > 0) {
            const toggle = this.button(
                'Show only unmet',
                'requirements-button small secondary requirements-filter',
                'List the requirements that are not met, and leave out the rest',
                () => {
                    this.onlyUnmet = !this.onlyUnmet;
                    this.render();
                },
            );
            toggle.disabled = false;
            toggle.setAttribute('aria-pressed', String(this.onlyUnmet));
            this.nodes.set('filter', toggle);
            line.appendChild(toggle);
        }
        return line;
    }

    /** What was changed, with what undoes it: held at the top of the tab, wherever in it the change was made. */
    private changed(note: { text: string; undo?: RequirementEdit }): HTMLElement {
        const line = el('p', 'requirements-note requirements-changed');
        line.setAttribute('role', 'status');
        line.appendChild(el('span', undefined, note.text));
        const undo = note.undo;
        if (undo !== undefined) {
            line.appendChild(
                this.button('Undo', 'requirements-button small secondary', 'Put it back as it was', () =>
                    this.send(undo, true),
                ),
            );
        }
        return line;
    }

    private button(label: string, className: string, title: string, onClick: () => void): HTMLButtonElement {
        const button = el('button', className, label);
        button.type = 'button';
        button.title = title;
        button.disabled = this.locked;
        button.addEventListener('click', () => {
            if (!button.disabled) {
                onClick();
            }
        });
        return button;
    }

    /** A button that is an icon: quiet on a row of its own kind, and named in full for whoever does not see it. */
    private iconButton(path: string, label: string, title: string, onClick: () => void): HTMLButtonElement {
        const button = this.button('', 'requirements-icon', title, onClick);
        button.setAttribute('aria-label', label);
        button.appendChild(icon(path, 'requirements-glyph'));
        return button;
    }

    /**
     * Whether this object may hold a kind of requirement: a package's own
     * section is features and what its parts have, and the daemon says so
     * ('kinds').
     */
    private offers(kind: RequirementKind): boolean {
        const offered = this.data?.kinds;
        return offered === undefined || offered.includes(kind);
    }

    /** The heading of a list: what it is, the button that adds to it, and what belongs in it while nothing is. */
    private listHead(list: ListSpec, editable: boolean, empty: boolean): HTMLElement {
        const head = el('div', 'requirements-list-head');
        // Called something else of this kind of object where the daemon says so: a sketch's physics is its size.
        head.appendChild(el('h2', undefined, this.data?.labels?.[list.kind] ?? list.heading));
        if (editable && this.offers(list.kind)) {
            const add = this.button(
                'Add',
                'requirements-button small secondary',
                `Add ${list.one} (pc req add ${list.kind})`,
                () => this.open(list.kind),
            );
            // Eight buttons say 'Add': which is which has to be said to whoever does not see the heading beside it.
            add.setAttribute('aria-label', `Add ${list.one}`);
            this.nodes.set(buttonKey(list.kind), add);
            head.appendChild(add);
        }
        if (empty) {
            head.appendChild(el('span', 'requirements-about', list.about));
        }
        return head;
    }

    /** Whether a list is drawn: with something in it, with its form open, or to be added to. */
    private isDrawn(kind: RequirementKind, count: number, editable: boolean, narrowed: boolean): boolean {
        return count > 0 || (editable && this.offers(kind) && (!narrowed || this.form?.kind === kind));
    }

    /** The form open in a list, where no row of it is there to open it under: one that adds, or whose row is gone. */
    private formIn(kind: RequirementKind, rows: (RequirementAddress | null | undefined)[], editable: boolean) {
        const form = this.form;
        const elsewhere = form?.editing !== undefined && rows.some((address) => isEdited(address, form.editing));
        return form !== undefined && form.kind === kind && editable && !elsewhere ? this.formOf(form) : undefined;
    }

    /** What is open under a row, as a row of its own across the table; nothing where nothing is. */
    private under(body: HTMLElement, columns: number, content: HTMLElement | undefined): void {
        if (content === undefined) {
            return;
        }
        const cell = el('td');
        cell.colSpan = columns;
        cell.appendChild(content);
        body.appendChild(el('tr', 'requirement-open')).appendChild(cell);
    }

    private featureList(data: RequirementsData, editable: boolean, narrowed: boolean): void {
        const { features } = data;
        if (!this.isDrawn('feature', features.length, editable, narrowed)) {
            return;
        }
        this.root.appendChild(this.listHead(FEATURES, editable, features.length === 0));
        const form = this.formIn('feature', features.map(featureAddress), editable);
        if (form !== undefined) {
            this.root.appendChild(form);
        }
        if (features.length > 0) {
            this.root.appendChild(this.featureTable(features, editable));
        }
    }

    /** What PartCAD measures, in one table: its header once, and then a group of rows for each kind. */
    private checkLists(data: RequirementsData, editable: boolean, narrowed: boolean): void {
        const columns = ['', 'Name', 'Required', 'Found', ...(editable ? [''] : [])];
        const table = el('table', 'grid requirement-checks');
        const groups = groupChecks(data.requirements);
        if (groups.length > 0) {
            table.appendChild(this.header(columns));
        }
        const group = (heading: HTMLElement): HTMLElement => {
            const body = table.appendChild(el('tbody'));
            const cell = el('th');
            cell.colSpan = columns.length;
            cell.setAttribute('scope', 'rowgroup');
            cell.appendChild(heading);
            body.appendChild(el('tr', 'requirement-group')).appendChild(cell);
            return body;
        };
        let any = false;
        for (const list of LISTS.slice(1)) {
            const checks = groups.find(({ heading }) => heading === list.heading)?.checks ?? [];
            if (!this.isDrawn(list.kind, checks.length, editable, narrowed)) {
                continue;
            }
            any = true;
            const body = group(this.listHead(list, editable, checks.length === 0));
            const rows = checks.map(({ address }) => address);
            this.under(body, columns.length, this.formIn(list.kind, rows, editable));
            this.checkRows(body, checks, editable, columns.length);
        }
        const problems = groups.find(({ heading }) => heading === PROBLEMS)?.checks ?? [];
        if (problems.length > 0) {
            any = true;
            const head = el('div', 'requirements-list-head');
            head.appendChild(el('h2', undefined, PROBLEMS));
            this.checkRows(group(head), problems, editable, columns.length);
        }
        if (any) {
            this.root.appendChild(table);
        }
    }

    private header(columns: string[]): HTMLElement {
        const row = el('tr');
        for (const column of columns) {
            row.appendChild(el('th', undefined, column));
        }
        const head = el('thead');
        head.appendChild(row);
        return head;
    }

    private formOf(form: OpenForm): HTMLElement {
        const data = this.data as RequirementsData;
        const box = el('div', 'requirements-form');
        this.nodes.set('form', box);
        box.addEventListener('keydown', (event: KeyboardEvent) => {
            if (event.key === 'Escape' && !event.isComposing) {
                event.preventDefault();
                event.stopPropagation();
                this.close();
            }
        });
        const one = LISTS.find(({ kind }) => kind === form.kind)?.one ?? form.kind;
        const title = form.editing !== undefined ? `Edit ${one.replace(/^an? /, '')}` : `Add ${one}`;
        box.appendChild(el('h3', undefined, title));

        const fields = formFields(form.kind, data, form.editing !== undefined, {
            name: form.values.name,
            asText: form.asText,
        });
        const plain = fields.filter(({ fold }) => fold === undefined);
        box.appendChild(this.fieldGrid(plain, form));
        for (const fold of new Set(fields.flatMap((field) => field.fold ?? []))) {
            const details = el('details', 'requirements-fold');
            details.open = form.unfolded.has(fold);
            details.addEventListener('toggle', () => {
                if (details.open) {
                    form.unfolded.add(fold);
                } else {
                    form.unfolded.delete(fold);
                }
            });
            details.appendChild(el('summary', undefined, fold));
            details.appendChild(
                this.fieldGrid(
                    fields.filter((field) => field.fold === fold),
                    form,
                ),
            );
            box.appendChild(details);
        }
        if (form.refused !== undefined) {
            box.appendChild(this.problem(form.refused));
        }

        const buttons = el('div', 'requirements-buttons');
        buttons.appendChild(
            this.button('Save', 'requirements-button', "Write it into the object's partcad.yaml (Enter)", () =>
                this.save(),
            ),
        );
        buttons.appendChild(
            this.button('Cancel', 'requirements-button secondary', 'Change nothing (Escape)', () => this.close()),
        );
        box.appendChild(buttons);
        return box;
    }

    private fieldGrid(fields: FieldSpec[], form: OpenForm): HTMLElement {
        const grid = el('div', 'requirements-fields');
        for (const field of fields) {
            grid.appendChild(
                field.kind === 'conditions' && form.conditions !== undefined
                    ? this.conditionRows(form.conditions, form)
                    : this.fieldRow(field, field.key, form.values, form),
            );
        }
        return grid;
    }

    private problem(text: string): HTMLElement {
        const said = el('span', 'requirements-field-error', text);
        said.setAttribute('role', 'alert');
        return said;
    }

    /**
     * One field with its label, and under it what is wrong with it. 'key' is what
     * it is called in the form, and 'values[field.key]' what is in it.
     */
    private fieldRow(field: FieldSpec, key: string, values: Record<string, string>, form: OpenForm): HTMLElement {
        const vector = field.kind === 'vector';
        // One label per input: what holds three of them is not a label itself.
        const shape = vector ? ' vector' : field.kind === 'textarea' ? ' wide' : '';
        const row = el(vector ? 'div' : 'label', `requirements-field${shape}`);
        row.appendChild(el('span', 'requirements-field-label', field.label));
        if (vector) {
            const axes = row.appendChild(el('div', 'requirements-axes'));
            // Fewer than three where the daemon says so: a sketch's size is of its plane, and its Z is not asked.
            for (const axis of field.axes ?? AXES) {
                const part = axes.appendChild(el('label', 'requirements-axis'));
                part.appendChild(el('span', 'requirements-field-label', axis.toUpperCase()));
                const one: FieldSpec = {
                    ...field,
                    key: `${field.key}.${axis}`,
                    label: `${field.label} ${axis.toUpperCase()}`,
                    kind: 'text',
                };
                part.appendChild(this.input(one, `${key}.${axis}`, values, form));
            }
        } else {
            row.appendChild(this.input(field, key, values, form));
        }
        const error = form.error;
        if (error !== undefined && (error.field === key || (vector && error.field.startsWith(`${key}.`)))) {
            row.appendChild(this.problem(error.text));
        }
        return row;
    }

    private input(field: FieldSpec, key: string, values: Record<string, string>, form: OpenForm): HTMLElement {
        const value = values[field.key] ?? '';
        let input: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
        if (field.kind === 'select') {
            input = this.select(field.options ?? [], value);
            values[field.key] = input.value;
        } else if (field.kind === 'textarea') {
            input = el('textarea', 'requirements-input');
            input.value = value;
        } else {
            const line = el('input', 'requirements-input');
            line.type = 'text';
            line.spellcheck = false;
            line.value = value;
            this.suggest(line, key, field.suggestions ?? []);
            input = line;
        }
        if (field.placeholder !== undefined && field.kind !== 'select') {
            (input as HTMLInputElement | HTMLTextAreaElement).placeholder = field.placeholder;
        }
        this.settle(input, key, field.label, form);
        input.disabled = field.fixed === true || this.locked;
        const changed = () => (values[field.key] = input.value);
        input.addEventListener('input', changed);
        input.addEventListener('change', () => {
            changed();
            if (form.kind === 'physics' && key === 'name') {
                // A value, or one per axis: the property says which.
                form.error = undefined;
                this.render();
            }
        });
        return input;
    }

    private select(options: string[], value: string, labels: Record<string, string> = {}): HTMLSelectElement {
        const select = el('select', 'requirements-input');
        // One that is there and is not offered is still what is there.
        for (const option of value === '' || options.includes(value) ? options : [...options, value]) {
            const node = el('option', undefined, labels[option] ?? option);
            node.value = option;
            select.appendChild(node);
        }
        select.value = options.includes(value) || value !== '' ? value : (options[0] ?? '');
        return select;
    }

    /** What is common to every field: its name, that it is wrong, and the keys that save the form. */
    private settle(
        input: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement,
        key: string,
        label: string,
        form: OpenForm,
    ): void {
        this.nodes.set(key, input);
        input.setAttribute('aria-label', label);
        input.disabled = this.locked;
        if (form.error?.field === key) {
            input.setAttribute('aria-invalid', 'true');
        }
        const tag = input.tagName.toLowerCase();
        input.addEventListener('keydown', (event: Event) => {
            const { key: pressed, isComposing, ctrlKey, metaKey } = event as KeyboardEvent;
            // Enter is a new line in a text of several, and opens a list: there it takes Ctrl or Cmd.
            if (pressed === 'Enter' && !isComposing && (tag === 'input' || ctrlKey || metaKey)) {
                event.preventDefault();
                this.save();
            }
        });
    }

    /** Offer names as a field is typed in: the ones there are, any other being as good. */
    private suggest(input: HTMLInputElement, key: string, names: string[]): void {
        if (names.length === 0) {
            return;
        }
        const list = el('datalist');
        list.id = `requirements-${key}`;
        for (const name of names) {
            list.appendChild(el('option')).value = name;
        }
        input.setAttribute('list', list.id);
        this.root.appendChild(list);
    }

    /** When a feature has to hold: the kind of scenario, and a row for each condition. */
    private conditionRows(conditions: Conditions, form: OpenForm): HTMLElement {
        const data = this.data as RequirementsData;
        const box = el('div', 'requirements-conditions');

        const kindRow = box.appendChild(el('label', 'requirements-field'));
        kindRow.appendChild(el('span', 'requirements-field-label', 'Kind of scenario'));
        const kinds = conditionKinds(data);
        const names = Object.fromEntries(kinds.map((kind) => [kind, isAnalysis(kind) ? analysisName(kind) : kind]));
        const kind = this.select([ANY_KIND, ...kinds], conditions.kind, { ...names, [ANY_KIND]: 'any' });
        this.settle(kind, 'conditions.kind', 'Kind of scenario', form);
        kind.addEventListener('change', () => {
            conditions.kind = kind.value;
            form.error = undefined;
            this.render();
        });
        kindRow.appendChild(kind);

        conditions.rows.forEach((row, index) => box.appendChild(this.conditionRow(conditions, row, index, form)));

        const choices = conditionChoices(data, conditions.kind);
        const add = this.button(
            'Add condition',
            'requirements-button small secondary',
            'What a scenario has to be asked under to show it',
            () => {
                const taken = new Set(conditions.rows.map(({ what }) => what));
                // One that is not there yet, and otherwise another interface of the last.
                const next = choices.find(({ id }) => !taken.has(id)) ?? choices[0];
                conditions.rows.push({ what: next.id });
                form.error = undefined;
                this.goTo = `conditions.${conditions.rows.length - 1}.what`;
                this.render();
            },
        );
        add.disabled ||= choices.length === 0;
        box.appendChild(add);
        return box;
    }

    private conditionRow(conditions: Conditions, row: ConditionRow, index: number, form: OpenForm): HTMLElement {
        const data = this.data as RequirementsData;
        const choices = conditionChoices(data, conditions.kind);
        const choice = choiceOf(data, conditions.kind, row.what);
        const key = `conditions.${index}`;
        const line = el('div', 'requirements-condition');

        const whatRow = line.appendChild(el('label', 'requirements-field'));
        whatRow.appendChild(el('span', 'requirements-field-label', 'Condition'));
        const labels = Object.fromEntries([...choices, choice].map(({ id, label }) => [id, label]));
        const what = this.select(
            choices.map(({ id }) => id),
            row.what,
            labels,
        );
        this.settle(what, `${key}.what`, 'Condition', form);
        what.addEventListener('change', () => {
            row.what = what.value;
            form.error = undefined;
            this.render();
        });
        whatRow.appendChild(what);
        if (form.error?.field === `${key}.what`) {
            whatRow.appendChild(this.problem(form.error.text));
        }

        const field = (spec: FieldSpec) => line.appendChild(this.fieldRow(spec, `${key}.${spec.key}`, row, form));
        if (choice.onInterface) {
            const suggestions = data.interface_names;
            field({ key: 'at', label: 'On interface', kind: 'text', placeholder: 'e.g. mount', suggestions });
        }
        const unit = choice.unit === '' ? '' : ` ${choice.unit}`;
        if (choice.typed === 'instances') {
            field({ key: 'value', label: 'Instances', kind: 'text', placeholder: 'empty: every one' });
        } else if (choice.typed === 'vector') {
            field({ key: 'value', label: `Has to be${unit && `,${unit}`}`, kind: 'vector', placeholder: 'e.g. <=5' });
        } else {
            field({ key: 'value', label: 'Has to be', kind: 'text', placeholder: `e.g. >=20${unit}` });
        }
        line.appendChild(
            this.iconButton(REMOVE_ICON, `Remove the condition ${choice.label}`, 'Take this condition out', () => {
                conditions.rows.splice(index, 1);
                form.error = undefined;
                this.goTo =
                    conditions.rows.length > 0 ? `conditions.${Math.max(0, index - 1)}.what` : 'conditions.kind';
                this.render();
            }),
        );
        return line;
    }

    private confirmation(feature: RequirementFeature): HTMLElement {
        const box = el('div', 'requirements-form');
        this.nodes.set('form', box);
        box.appendChild(
            el(
                'p',
                undefined,
                `The feature '${feature.name}' is named by ${namedBy(feature).join(', ')}. ` +
                    'Removing it takes it out of those as well, which cannot be undone here.',
            ),
        );
        const buttons = el('div', 'requirements-buttons');
        const both = this.button('Remove both', 'requirements-button', 'pc req remove feature --with-references', () =>
            this.send(removalOf(featureAddress(feature), true)),
        );
        buttons.appendChild(both);
        const cancel = this.button('Cancel', 'requirements-button secondary', 'Change nothing', () => {
            this.confirming = undefined;
            this.render();
        });
        this.nodes.set('confirm', cancel);
        buttons.appendChild(cancel);
        box.appendChild(buttons);
        return box;
    }

    private actions(address: RequirementAddress | null | undefined, label: string, onRemove?: () => void): HTMLElement {
        const cell = el('td', 'actions');
        if (address === undefined || address === null) {
            return cell;
        }
        if (this.data !== undefined && writtenAt(this.data, address) !== undefined) {
            // A match is edited whole - every amount of it in one form - and
            // removed an amount at a time, as its rows list it.
            const edited: RequirementAddress =
                address.requirement === 'match' ? { requirement: 'match', name: address.name } : address;
            const edit = this.iconButton(EDIT_ICON, `Edit ${label}`, 'Change this requirement', () =>
                this.open(edited.requirement, edited),
            );
            this.nodes.set(buttonKey(edited.requirement, edited), edit);
            cell.appendChild(edit);
        }
        cell.appendChild(
            this.iconButton(
                REMOVE_ICON,
                `Remove ${label}`,
                'Take this requirement out (pc req remove)',
                onRemove ?? (() => this.send(removalOf(address))),
            ),
        );
        return cell;
    }

    private checkRows(body: HTMLElement, checks: RequirementCheck[], editable: boolean, columns: number): void {
        let form = editable ? this.form : undefined;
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
                row.appendChild(this.actions(check.address, check.name));
            }
            body.appendChild(row);
            if (form !== undefined && isEdited(check.address, form.editing)) {
                this.under(body, columns, this.formOf(form));
                // Once: the amounts of a match are rows of one requirement.
                form = undefined;
            }
        }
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
        const columns = ['Feature', 'Description', 'Validated by', ...(editable ? [''] : [])];
        table.appendChild(this.header(columns));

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
            row.appendChild(this.validators(feature));
            if (editable) {
                const named = namedBy(feature).length > 0;
                row.appendChild(
                    this.actions(
                        featureAddress(feature),
                        feature.name,
                        named
                            ? () => {
                                  this.form = undefined;
                                  this.confirming = feature;
                                  this.goTo = 'confirm';
                                  this.render();
                              }
                            : undefined,
                    ),
                );
            }
            body.appendChild(row);
            if (editable && isEdited(featureAddress(feature), this.form?.editing) && this.form !== undefined) {
                this.under(body, columns.length, this.formOf(this.form));
            } else if (editable && this.confirming?.name === feature.name) {
                this.under(body, columns.length, this.confirmation(this.confirming));
            }
        }
        table.appendChild(body);
        return table;
    }

    /** What a feature is validated by, and what there is to do where nothing has. */
    private validators(feature: RequirementFeature): HTMLElement {
        const cell = el('td', 'validators');
        for (const banner of bannersOf(feature)) {
            cell.appendChild(this.banner(banner));
            const copy = this.callbacks?.onCopy;
            if (banner.kind === 'review' && copy !== undefined) {
                const command = reviewCommand(this.data?.object ?? '');
                const button = this.iconButton(
                    COPY_ICON,
                    `Copy ${REVIEW_SKILL} for ${feature.name}`,
                    `Copy '${command}', for your agent`,
                    () => copy(command),
                );
                // It changes nothing, so it waits for nothing.
                button.disabled = false;
                cell.appendChild(button);
            }
        }
        if (feature.ensured && feature.ensured.verdict !== 'ensured') {
            // Why, where it can be read without hovering: it is what there is to do.
            cell.appendChild(el('div', 'requirement-why', feature.ensured.detail));
        }
        if (feature.ensured?.verdict === 'not-run' && this.running === undefined) {
            const why = feature.ensured.slow ? 'Its kind says it takes long, so it is run when asked' : 'Run it';
            cell.appendChild(this.button('Run', 'requirement-run', why, () => this.callbacks?.onRun?.(feature.name)));
        }
        return cell;
    }
}
