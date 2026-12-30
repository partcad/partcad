//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Requirements tab: which mark each requirement gets, how the list is
// grouped, and what each feature says it is validated by.
//
// The verdicts are the daemon's ('partcad.requirements', the code 'pc qual test -f
// requirements' runs). What is pinned here is that this side draws them as
// they are - a requirement not yet measured is neither green nor red - that a
// feature no program can judge says so, naming the skill that can, and that
// every requirement is added, changed, removed and put back where it is listed.
//

// The keys of what the daemon sends and is sent are the YAML's and the JSON-RPC's own.
/* eslint-disable @typescript-eslint/naming-convention */

import * as assert from 'assert';

import { LogMessage, setMessageSink } from '../../webview/banners';
import { RequirementCheck, RequirementEdit, RequirementFeature, RequirementsData } from '../../webview/messages';
import {
    CONDITIONS_FOLD,
    LISTS,
    LOCATION_FOLD,
    PACKAGE_INTRO,
    PROBLEMS,
    REVIEW_HINT,
    RequirementsView,
    SECTIONS,
    bannersOf,
    editFrom,
    ensuredBanner,
    nextToRun,
    withFeatures,
    formFields,
    groupChecks,
    markOf,
    nothingKnown,
    nothingRequired,
    prefill,
    removalOf,
    reviewCommand,
    summary,
    undoOf,
    unmetCount,
    unmetOnly,
    withoutVerdicts,
    writtenAt,
} from '../../webview/requirements';
import { FormError, conditionChoices, conditionsFrom, rowsOf } from '../../webview/requirementConditions';

/** Just enough of an element for 'dom.ts'. */
class FakeElement {
    public readonly children: FakeElement[] = [];
    public className = '';
    public textContent = '';
    public title = '';
    public hidden = false;
    public disabled = false;
    public type = '';
    public value = '';
    public placeholder = '';
    public spellcheck = true;
    public open = false;
    public id = '';
    public selection: number[] = [];
    public readonly attributes: Record<string, string> = {};
    public readonly listeners: Record<string, ((event: unknown) => void)[]> = {};
    /** The element the reader is in, as the document says it, and those that were scrolled to. */
    public static active: FakeElement | undefined;
    public static readonly scrolledTo: FakeElement[] = [];

    public addEventListener(event: string, listener: (event: unknown) => void): void {
        (this.listeners[event] ??= []).push(listener);
    }

    /** What a person does: a click, typing into a field, or a key. */
    public fire(event: string, details: Record<string, unknown> = {}): void {
        const said = { preventDefault: () => undefined, stopPropagation: () => undefined, ...details };
        (this.listeners[event] ?? []).forEach((listener) => listener(said));
    }

    public focus(): void {
        FakeElement.active = this;
    }

    public scrollIntoView(): void {
        FakeElement.scrolledTo.push(this);
    }

    public setSelectionRange(from: number, to: number): void {
        this.selection = [from, to];
    }
    public readonly classList = {
        add: (...names: string[]) => {
            const classes = new Set(this.className.split(' ').filter((name) => name.length > 0));
            names.forEach((name) => classes.add(name));
            this.className = Array.from(classes).join(' ');
        },
    };

    constructor(public readonly tagName: string) {}

    public appendChild(child: FakeElement): FakeElement {
        this.children.push(child);
        return child;
    }

    public replaceChildren(): void {
        this.children.length = 0;
        // What is taken out of the page is no longer where the reader is.
        FakeElement.active = undefined;
    }

    public setAttribute(name: string, value: string): void {
        this.attributes[name] = value;
    }
}

/** Every element under 'root' whose class list holds 'className', in the order drawn. */
function find(root: FakeElement, className: string): FakeElement[] {
    const found: FakeElement[] = [];
    const walk = (node: FakeElement) => {
        if (node.className.split(' ').includes(className)) {
            found.push(node);
        }
        node.children.forEach(walk);
    };
    walk(root);
    return found;
}

/** The text of an element and of everything in it. */
function said(node: FakeElement): string {
    return node.textContent + node.children.map(said).join('');
}

/** Every element under 'root' of a tag, in the order drawn. */
function tagged(root: FakeElement, tag: string): FakeElement[] {
    return root.children.flatMap((child) => [...(child.tagName === tag ? [child] : []), ...tagged(child, tag)]);
}

/** The element under 'root' that is called 'label' to whoever cannot see it. */
function labelled(root: FakeElement, label: string): FakeElement {
    const found = [root, ...root.children.flatMap((child) => [child, ...descendants(child)])].find(
        (node) => node.attributes['aria-label'] === label,
    );
    assert.ok(found, `nothing is called '${label}'`);
    return found;
}

function descendants(root: FakeElement): FakeElement[] {
    return root.children.flatMap((child) => [child, ...descendants(child)]);
}

/** The button under 'root' that says 'text'. */
function button(root: FakeElement, text: string): FakeElement {
    const found = tagged(root, 'button').find((node) => node.textContent === text);
    assert.ok(found, `there is no button '${text}'`);
    return found;
}

/** Type into the field called 'label'. */
function type(root: FakeElement, label: string, text: string): FakeElement {
    const input = labelled(root, label);
    input.value = text;
    input.fire('input');
    return input;
}

/** Choose from the list called 'label'. */
function choose(root: FakeElement, label: string, value: string): void {
    const select = labelled(root, label);
    select.value = value;
    select.fire('change');
}

function check(section: string, name: string, passed: boolean | null): RequirementCheck {
    return { section, name, requirement: 'present', passed, detail: passed === false ? 'missing' : null };
}

/** What the object's own declaration holds, as 'requirements.check' says it: what the forms are filled from. */
const SECTION = {
    features: { stands: 'Does not tip over', pretty: 'Looks good' },
    parameters: {
        width: { desc: 'How wide it is, in mm', type: 'float', min: 300, max: '>=900' },
        finish: { enum: ['plain', 'oak'], default: 'plain' },
        holes: { default: [10, 20] },
        angle: null,
        lip: { value: '<=%width / 4%' },
    },
    ports: { top: { direction: [0, 0, -1], sketch: 'm3' } },
    interfaces: { m3: { left: { position: [0, 0, '>=5'] } }, m4: [null, [0, 0, 1], null] },
    physics: { mass: '>0,<=0.05', centerOfMass: [null, null, '<5'], inertia: { ixx: '>0' } },
    match: { ':old': { mass: 5, volume: '10%' } },
    price: { USD: '<=%width * 0.05%', EUR: 20 },
    has_private_dependencies: false,
};

/** The headings of the lists drawn, in order. */
function headings(root: FakeElement): string[] {
    const own = root.tagName === 'h2' ? [root.textContent] : [];
    return [...own, ...root.children.flatMap(headings)];
}

/** A part whose requirements can be changed here. */
function editable(overrides: Partial<RequirementsData> = {}): RequirementsData {
    return data({
        section: SECTION,
        declared: SECTION,
        editable: null,
        physics_fields: { mass: 'value', centerOfMass: 'vector', inertia: ['ixx', 'iyy'] },
        has_names: ['color', 'material', 'private_dependencies'],
        requirements: [
            { ...check('physics', 'mass', true), address: { requirement: 'physics', name: 'mass' } },
            { ...check('ports', 'top', false), address: { requirement: 'port', name: 'top' } },
            {
                ...check('match', 'mass of :old', true),
                address: { requirement: 'match', name: ':old', amount: 'mass' },
            },
            // A 'feature:' that names nothing: no one requirement, so nothing to edit.
            check('sim', 'upright', false),
        ],
        ...overrides,
    });
}

function data(overrides: Partial<RequirementsData> = {}): RequirementsData {
    return {
        object: '//pkg:bracket',
        kind: 'part',
        defined: true,
        verified: true,
        features: [
            { name: 'stands', desc: 'Does not tip over', simulations: ['upright'] },
            { name: 'pretty', desc: 'Looks good', simulations: [] },
            {
                name: 'carries-a-shelf',
                desc: 'Holds a full shelf',
                simulations: [],
                analyses: [
                    { analysis: 'fea', name: 'loaded' },
                    { analysis: 'thermal', name: 'sunlit' },
                ],
            },
        ],
        requirements: [
            check('physics', 'mass', true),
            check('ports', 'top', false),
            check('sim', 'upright', false),
            check('interfaces', 'm3', true),
            check('fea', 'dropped', false),
        ],
        ...overrides,
    };
}

suite('The Requirements tab', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tagName: string) => new FakeElement(tagName),
            createElementNS: (_: string, tagName: string) => new FakeElement(tagName),
            createTextNode: (text: string) => Object.assign(new FakeElement('#text'), { textContent: text }),
            get activeElement() {
                return FakeElement.active;
            },
        };
    });

    setup(() => {
        FakeElement.active = undefined;
        FakeElement.scrolledTo.length = 0;
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test('a requirement is green when met, red when not, and neither until it has been measured', () => {
        assert.strictEqual(markOf(check('ports', 'top', true)), 'pass');
        assert.strictEqual(markOf(check('ports', 'top', false)), 'fail');
        assert.strictEqual(markOf(check('ports', 'top', null)), 'pending');
    });

    test('the measured sections are listed in a fixed order, and anything else after them', () => {
        const groups = groupChecks(data().requirements);

        assert.deepStrictEqual(
            groups.map((group) => [group.heading, group.checks.map((item) => item.name)]),
            [
                ['Ports', ['top']],
                ['Interfaces', ['m3']],
                ['Physics', ['mass']],
                // A scenario naming a feature nobody declared is a problem too.
                [PROBLEMS, ['upright', 'dropped']],
            ],
        );
    });

    test('the parameters are a measured section of their own, before the ports', () => {
        const groups = groupChecks([
            check('ports', 'top', true),
            check('parameters', 'width', false),
            check('physics', 'mass', true),
        ]);

        assert.deepStrictEqual(
            groups.map((group) => group.heading),
            ['Parameters', 'Ports', 'Physics'],
        );
    });

    test('a parameter is drawn with what it is for under its name', () => {
        const root = new FakeElement('div');
        new RequirementsView(root as unknown as HTMLElement).show(
            data({
                requirements: [
                    {
                        ...check('parameters', 'width', false),
                        requirement: 'float, min 300',
                        detail: 'it is not used: its script, shelf.py, never reads it',
                        desc: 'How wide it is, in mm',
                    },
                ],
            }),
            false,
        );

        const [desc] = find(root, 'requirement-desc');
        assert.strictEqual(desc.textContent, 'How wide it is, in mm');
        assert.strictEqual(
            find(root, 'name').find((each) => each.textContent === 'width')?.title,
            'How wide it is, in mm',
        );
    });

    test('a parameter requirement is filled from the declaration and sent as typed, its description as prose', () => {
        const part = editable({ parameter_names: ['width', 'depth'] });
        assert.deepStrictEqual(prefill(part, { requirement: 'param', name: 'width' }), {
            name: 'width',
            desc: 'How wide it is, in mm',
            type: 'float',
            min: '300',
            max: '>=900',
            default: '',
            enum: '',
            value: '',
        });
        assert.strictEqual(prefill(part, { requirement: 'param', name: 'finish' }).enum, 'plain, oak');
        // What it is built with, a constraint over the other parameters as written.
        assert.strictEqual(prefill(part, { requirement: 'param', name: 'lip' }).value, '<=%width / 4%');
        assert.strictEqual(prefill(part, { requirement: 'param', name: 'holes' }).default, '[10, 20]');
        // Filled so that saving the form unchanged writes back what was there: a
        // comparison in a list quoted (`[10, >0]` is not a list), and a string
        // that would read back as a number, a boolean or no value quoted too.
        const typed = editable({
            section: {
                parameters: {
                    holes: { default: [10, '>0', 'M3'] },
                    size: { default: '8', enum: ['8', '10', 'yes'] },
                    note: { default: 'null' },
                    thread: { enum: ['M3, coarse', 'M4'] },
                    plain: { default: 'oak', enum: ['plain', 'oak'], min: '>=1' },
                    item: { default: '- oak' },
                    key: { default: 'oak:' },
                    marker: { default: '---' },
                },
            },
        });
        assert.strictEqual(prefill(typed, { requirement: 'param', name: 'holes' }).default, '[10, ">0", M3]');
        assert.strictEqual(prefill(typed, { requirement: 'param', name: 'size' }).default, '"8"');
        assert.strictEqual(prefill(typed, { requirement: 'param', name: 'size' }).enum, '"8", "10", "yes"');
        assert.strictEqual(prefill(typed, { requirement: 'param', name: 'note' }).default, '"null"');
        assert.strictEqual(prefill(typed, { requirement: 'param', name: 'thread' }).enum, '["M3, coarse", M4]');
        // Nor as a list, a mapping or no document at all: '- oak' unquoted is the list ['oak'].
        assert.strictEqual(prefill(typed, { requirement: 'param', name: 'item' }).default, '"- oak"');
        assert.strictEqual(prefill(typed, { requirement: 'param', name: 'key' }).default, '"oak:"');
        assert.strictEqual(prefill(typed, { requirement: 'param', name: 'marker' }).default, '"---"');
        const plain = prefill(typed, { requirement: 'param', name: 'plain' });
        assert.deepStrictEqual([plain.default, plain.enum, plain.min], ['oak', 'plain, oak', '>=1']);
        // Required with nothing more said: there, and an Edit offered.
        assert.strictEqual(writtenAt(part, { requirement: 'param', name: 'angle' }), null);
        assert.strictEqual(writtenAt(part, { requirement: 'param', name: 'depth' }), undefined);
        assert.match(formFields('param', part, false)[0].placeholder ?? '', /width, depth/);

        assert.deepStrictEqual(
            editFrom('param', { name: 'depth', min: ' <=150 ', max: '', enum: 'a, b,', desc: ' Deep ' }, part),
            {
                op: 'add',
                requirement: 'param',
                name: 'depth',
                text: true,
                replace: false,
                value: { min: '<=150', enum: ['a', 'b'], desc: 'Deep' },
            },
        );
        // A list typed as YAML writes one is sent for the daemon to read as one.
        assert.deepStrictEqual((editFrom('param', { name: 'holes', enum: '[1, 2]' }, part) as RequirementEdit).value, {
            enum: '[1, 2]',
        });
        // Nothing said: declared and used, that is all.
        assert.strictEqual((editFrom('param', { name: 'angle' }, part) as RequirementEdit).value, null);
        assert.deepStrictEqual(
            (editFrom('param', { name: 'lip', value: ' <=%width / 4% ' }, part) as RequirementEdit).value,
            {
                value: '<=%width / 4%',
            },
        );
    });

    test('a price is filled and sent in its currency, the code written as ISO 4217 writes it', () => {
        const part = editable();
        assert.deepStrictEqual(prefill(part, { requirement: 'price', name: 'USD' }), {
            name: 'USD',
            value: '<=%width * 0.05%',
        });
        assert.strictEqual(prefill(part, { requirement: 'price', name: 'EUR' }).value, '20');
        assert.strictEqual(writtenAt(part, { requirement: 'price', name: 'GBP' }), undefined);
        assert.deepStrictEqual(editFrom('price', { name: 'usd', value: ' <=25 ' }, part), {
            op: 'add',
            requirement: 'price',
            name: 'USD',
            text: true,
            replace: false,
            value: '<=25',
        });
        assert.match((editFrom('price', { name: 'USD', value: ' ' }, part) as FormError).text, /the price is empty/);
    });

    test('a match with another object is a measured section of its own, after the physics', () => {
        const groups = groupChecks([
            check('match', 'mass of :bracket', false),
            check('physics', 'mass', true),
            check('match', 'volume of :bracket', true),
        ]);

        assert.deepStrictEqual(
            groups.map((group) => [group.heading, group.checks.map((item) => item.name)]),
            [
                ['Physics', ['mass']],
                ['Similar to', ['mass of :bracket', 'volume of :bracket']],
            ],
        );
    });

    test('the yes-or-no requirements are a measured section of their own, after the matches', () => {
        const groups = groupChecks([
            check('has', 'has_material', false),
            check('match', 'mass of :bracket', true),
            check('has', 'has_weight', true),
        ]);

        assert.deepStrictEqual(
            groups.map((group) => [group.heading, group.checks.map((item) => item.name)]),
            [
                ['Similar to', ['mass of :bracket']],
                ['Must specify', ['has_material', 'has_weight']],
            ],
        );
    });

    test('a feature lists the simulations that name it, and always last that it needs a reader, naming the skill', () => {
        const [stands, pretty] = data().features;

        assert.deepStrictEqual(
            bannersOf(stands).map((banner) => [banner.label, banner.kind]),
            [
                ['upright', 'simulation'],
                ['Needs review', 'review'],
            ],
        );
        assert.deepStrictEqual(
            bannersOf(pretty).map((banner) => banner.label),
            ['Needs review'],
        );
        assert.match(bannersOf(pretty)[0].title, /\/pc-qual-test$/);
        assert.strictEqual(reviewCommand('//pkg:bracket'), '/pc-qual-test //pkg:bracket');
    });

    test('a feature lists the analysis scenarios that demonstrate it, after the simulations and before the reader', () => {
        const feature = {
            name: 'carries-a-shelf',
            desc: 'Holds a full shelf',
            simulations: ['upright'],
            analyses: [
                { analysis: 'fea', name: 'loaded' },
                { analysis: 'thermal', name: 'sunlit' },
                // From a PartCAD that runs an analysis this extension has no tab for yet.
                { analysis: 'acoustic', name: 'hum' },
            ],
        };

        assert.deepStrictEqual(
            bannersOf(feature).map((banner) => [banner.label, banner.kind]),
            [
                ['upright', 'simulation'],
                ['Static FEA: loaded', 'analysis'],
                ['Thermal FEA: sunlit', 'analysis'],
                ['acoustic: hum', 'analysis'],
                ['Needs review', 'review'],
            ],
        );
        // The tooltip is the command that runs it, by the analysis's own id.
        assert.strictEqual(
            bannersOf(feature)[1].title,
            "Demonstrated by the Static FEA scenario 'loaded' (pc cae fea -f loaded)",
        );
        assert.strictEqual(
            bannersOf(feature)[2].title,
            "Demonstrated by the Thermal FEA scenario 'sunlit' (pc cae thermal -f sunlit)",
        );
        // A daemon from before analyses had scenarios says nothing of them.
        assert.deepStrictEqual(
            bannersOf({ name: 'stands', desc: '', simulations: [] }).map((banner) => banner.kind),
            ['review'],
        );
    });

    test('the warpage of a print has no scenario to name, nor to run by name', () => {
        const [banner] = bannersOf({
            name: 'lies-flat',
            desc: '',
            simulations: [],
            analyses: [{ analysis: 'warpage', name: 'default', validation: null }],
        });
        assert.deepStrictEqual(banner, {
            label: 'Warpage',
            title: 'Demonstrated by the Warpage analysis (pc cae warpage)',
            kind: 'analysis',
        });
    });

    test("a scenario's validation is the number the feature is held to, said in its banner's tooltip", () => {
        const feature = {
            name: 'carries-a-shelf',
            desc: 'Holds a full shelf',
            simulations: [],
            analyses: [
                { analysis: 'fea', name: 'loaded', validation: 'peak_von_mises <= 120\nand reaction >= 95' },
                { analysis: 'fea', name: 'dropped', validation: null },
            ],
        };
        const [loaded, dropped] = bannersOf(feature);
        assert.strictEqual(
            loaded.title,
            "Demonstrated by the Static FEA scenario 'loaded' (pc cae fea -f loaded), held to: peak_von_mises <= 120 and reaction >= 95",
        );
        assert.strictEqual(dropped.title, "Demonstrated by the Static FEA scenario 'dropped' (pc cae fea -f dropped)");
    });

    test('the line over the lists says how it stands', () => {
        assert.strictEqual(summary(data(), false), '2 of 5 requirements are met.');
        assert.strictEqual(
            summary(data({ requirements: [check('ports', 'top', true)] }), false),
            'The requirement is met.',
        );
        assert.strictEqual(
            summary(data({ verified: false, requirements: [check('ports', 'top', null)] }), true),
            'Checking the model against what is required…',
        );
        assert.match(summary(data({ requirements: [] }), false), /Nothing here is for PartCAD to measure/);
        assert.match(summary(data({ requirements: [] }), false), /by a simulation or an analysis/);
    });

    test('drawn, every requirement has its mark and every feature its banners', () => {
        const root = new FakeElement('div');
        const view = new RequirementsView(root as unknown as HTMLElement);

        view.show(data(), false);

        assert.deepStrictEqual(
            find(root, 'mark').map((mark) => [mark.className, mark.textContent]),
            [
                ['mark fail', '✗'],
                ['mark pass', '✓'],
                ['mark pass', '✓'],
                ['mark fail', '✗'],
                ['mark fail', '✗'],
            ],
        );
        const banners = find(root, 'banner');
        assert.deepStrictEqual(
            banners.map((banner) => banner.textContent),
            ['upright', 'Needs review', 'Needs review', 'Static FEA: loaded', 'Thermal FEA: sunlit', 'Needs review'],
        );
        assert.deepStrictEqual(
            find(root, 'analysis').map((banner) => banner.className),
            ['banner analysis', 'banner analysis'],
        );
        assert.deepStrictEqual(
            find(root, 'review').map((banner) => banner.title),
            [REVIEW_HINT, REVIEW_HINT, REVIEW_HINT],
        );
    });

    test('an object with features alone draws no list of checks', () => {
        const root = new FakeElement('div');
        const view = new RequirementsView(root as unknown as HTMLElement);

        view.show(data({ requirements: [] }), false);

        assert.deepStrictEqual(find(root, 'mark'), []);
        assert.strictEqual(find(root, 'requirement-features').length, 1);
    });
    test('a form is filled from what the declaration holds, in whichever shape it was written', () => {
        const part = editable();
        assert.deepStrictEqual(prefill(part, { requirement: 'port', name: 'top' }), {
            name: 'top',
            angle: '',
            'position.x': '',
            'position.y': '',
            'position.z': '',
            'direction.x': '0',
            'direction.y': '0',
            'direction.z': '-1',
            sketch: 'm3',
        });
        assert.strictEqual(
            prefill(part, { requirement: 'interface', name: 'm3', instance: 'left' })['position.z'],
            '>=5',
        );
        // Any instance at a location: written as '[position, direction, angle]'.
        assert.strictEqual(prefill(part, { requirement: 'interface', name: 'm4' })['direction.z'], '1');
        assert.strictEqual(prefill(part, { requirement: 'physics', name: 'inertia.ixx' }).value, '>0');
        assert.strictEqual(prefill(part, { requirement: 'physics', name: 'centerOfMass' })['vector.z'], '<5');
        assert.deepStrictEqual(prefill(part, { requirement: 'match', name: ':old' }), {
            name: ':old',
            volume: '10%',
            displacement: '',
            mass: '5',
        });
        assert.deepStrictEqual(prefill(part, { requirement: 'has', name: 'has_private_dependencies' }), {
            name: 'private_dependencies',
            required: 'false',
        });
        assert.strictEqual(writtenAt(part, { requirement: 'port', name: 'side' }), undefined);
    });

    test('a form is sent as typed, for the daemon to read as partcad.yaml is read; prose as it is', () => {
        const part = editable();
        assert.deepStrictEqual(editFrom('physics', { name: 'mass', value: ' >1 ' }, part), {
            op: 'add',
            requirement: 'physics',
            name: 'mass',
            text: true,
            replace: false,
            value: '>1',
        });
        assert.deepStrictEqual(
            (editFrom('physics', { name: 'centerOfMass', 'vector.z': '<5' }, part) as RequirementEdit).value,
            ['', '', '<5'],
        );
        assert.deepStrictEqual(
            editFrom('port', { name: 'top', 'direction.x': '0', 'direction.y': '0', 'direction.z': '-1' }, part, {
                requirement: 'port',
                name: 'top',
            }),
            {
                op: 'add',
                requirement: 'port',
                name: 'top',
                text: true,
                replace: true,
                value: { direction: ['0', '0', '-1'] },
            },
        );
        const feature = editFrom('feature', { name: 'fits', desc: 'Fits: a 20 mm slot' }, part) as RequirementEdit;
        assert.strictEqual(feature.text, false);
        assert.strictEqual(feature.value, 'Fits: a 20 mm slot');
        assert.deepStrictEqual(
            (editFrom('interface', { name: 'm3', instance: 'right' }, part) as RequirementEdit).instances,
            ['right'],
        );
        assert.deepStrictEqual(editFrom('has', { name: 'material', required: 'false' }, part), {
            op: 'add',
            requirement: 'has',
            name: 'material',
            text: false,
            replace: false,
            value: false,
        });
    });

    test('a form that says too little is answered here, with the field it is about, and sends nothing', () => {
        const part = editable();
        const missing = (...[kind, values]: [Parameters<typeof editFrom>[0], Record<string, string>]) => {
            const { field, text } = editFrom(kind, values, part) as FormError;
            return [field, text];
        };
        assert.deepStrictEqual(missing('physics', { name: '' }), ['name', 'Say which: the name is empty.']);
        assert.match(missing('physics', { name: 'mass', value: '' }).join(), /^value,.*value is empty/);
        assert.match(missing('physics', { name: 'centerOfMass', value: '5' }).join(), /^vector\.x,.*one axis/);
        assert.match(missing('match', { name: ':old' }).join(), /^volume,.*how closely/);
        assert.match(missing('feature', { name: 'fits' }).join(), /^desc,.*description is empty/);
    });

    test('a row is removed by what it is about: one instance, one amount, a feature with what names it', () => {
        assert.deepStrictEqual(removalOf({ requirement: 'interface', name: 'm3', instance: 'left' }), {
            op: 'remove',
            requirement: 'interface',
            name: 'm3',
            instances: ['left'],
        });
        assert.deepStrictEqual(removalOf({ requirement: 'match', name: ':old', amount: 'mass' }).amounts, ['mass']);
        assert.strictEqual(removalOf({ requirement: 'feature', name: 'stands' }, true).with_references, true);
    });

    test('the physical properties are offered as the daemon lists them, a member of a mapping on its own', () => {
        const [property] = formFields('physics', editable(), false);
        assert.deepStrictEqual(property.options, ['mass', 'centerOfMass', 'inertia.ixx', 'inertia.iyy']);
        assert.strictEqual(formFields('physics', editable(), true)[0].fixed, true);
        assert.deepStrictEqual(formFields('has', editable(), false)[0].options, [
            'color',
            'material',
            'private_dependencies',
        ]);
    });

    /** The tab of an object, and what it sent. */
    function drawn(shown: RequirementsData, checking = false) {
        const root = new FakeElement('div');
        const sent: RequirementEdit[] = [];
        const unmet: number[] = [];
        const copied: string[] = [];
        const view = new RequirementsView(root as unknown as HTMLElement, {
            onEdit: (edit) => sent.push(edit),
            onUnmet: (count) => unmet.push(count),
            onCopy: (command) => copied.push(command),
        });
        view.show(shown, checking);
        return { root, sent, view, unmet, copied };
    }

    const NOTHING = { defined: false, features: [], requirements: [], section: null };

    test('every list is drawn with its own Add, the features first, and what is measured under one header', () => {
        const { root } = drawn(editable());

        const lists = LISTS.map(({ heading }) => heading);
        assert.deepStrictEqual(lists, [
            'Features',
            'Parameters',
            'Ports',
            'Interfaces',
            'Physics',
            'Similar to',
            'Price',
            'Must specify',
        ]);
        assert.deepStrictEqual(headings(root), [...lists, PROBLEMS]);
        assert.deepStrictEqual(
            SECTIONS.map(([, heading]) => heading),
            lists.slice(1),
        );
        const adds = tagged(root, 'button').filter(({ textContent }) => textContent === 'Add');
        assert.deepStrictEqual(
            adds.map((add) => add.attributes['aria-label']),
            LISTS.map(({ one }) => `Add ${one}`),
        );
        // What belongs in a list is said while nothing is in it.
        assert.deepStrictEqual(
            find(root, 'requirements-about').map(({ textContent }) => textContent),
            LISTS.filter(({ heading }) => ['Parameters', 'Interfaces', 'Price', 'Must specify'].includes(heading)).map(
                ({ about }) => about,
            ),
        );
        assert.strictEqual(find(root, 'requirement-checks').length, 1);
        assert.strictEqual(tagged(find(root, 'requirement-checks')[0], 'thead').length, 1);
    });

    test('each row that is one requirement has its Edit and Remove, and nothing more is sent until the answer', () => {
        const { root, sent, view } = drawn(editable());
        const rows = find(root, 'requirement');
        assert.deepStrictEqual(
            rows.map((row) => find(row, 'requirements-icon').map((icon) => icon.attributes['aria-label'])),
            [
                ['Edit top', 'Remove top'],
                ['Edit mass', 'Remove mass'],
                ['Edit mass of :old', 'Remove mass of :old'],
                // The one that is no one requirement has neither.
                [],
            ],
        );

        // Remove on the match's row removes that amount.
        labelled(root, 'Remove mass of :old').fire('click');
        assert.deepStrictEqual(sent, [{ op: 'remove', requirement: 'match', name: ':old', amounts: ['mass'] }]);
        assert.ok(find(root, 'requirements-icon').every((each) => each.disabled || /^Copy/.test(each.title)));
        labelled(root, 'Remove top').fire('click');
        assert.strictEqual(sent.length, 1);

        // Made: what is drawn is from before it, so nothing is changed from it, and no verdict is held to.
        view.edited("matching the mass of ':old'");
        assert.match(said(find(root, 'requirements-changed')[0]), /^Removed: matching the mass of ':old'\./);
        assert.strictEqual(find(root, 'requirements-changed')[0].attributes.role, 'status');
        assert.deepStrictEqual(
            find(root, 'mark').map(({ textContent }) => textContent),
            ['…', '…', '…', '…'],
        );
        assert.ok(button(root, 'Undo').disabled);
        // And once it is read again, it can be.
        view.show(editable(), true);
        assert.ok(!button(root, 'Undo').disabled);
    });

    test('Undo sends what puts the last change back, and is not itself undone', () => {
        const { root, sent, view } = drawn(editable());
        labelled(root, 'Remove top').fire('click');
        view.edited("the port 'top'");
        view.show(editable(), false);
        button(root, 'Undo').fire('click');
        assert.deepStrictEqual(sent[1], {
            op: 'add',
            requirement: 'port',
            name: 'top',
            value: { direction: [0, 0, -1], sketch: 'm3' },
            text: false,
            replace: false,
        });
        // Refused, it can be tried again: the change is still there to undo.
        const before = setMessageSink(() => undefined);
        try {
            view.editFailed('The file is not writable');
        } finally {
            setMessageSink(before);
        }
        button(root, 'Undo').fire('click');
        assert.strictEqual(sent.length, 3);
        view.edited("the port 'top'");
        view.show(editable(), false);
        assert.strictEqual(said(find(root, 'requirements-changed')[0]), "Undone: the port 'top'.");
        // Another object: what was changed was of the last one.
        view.show(editable({ object: '//pkg:other' }), false);
        assert.deepStrictEqual(find(root, 'requirements-changed'), []);
    });

    test('a change whose answer never comes, the reader having left the object, holds nothing back', () => {
        const { root, view } = drawn(editable());
        labelled(root, 'Remove top').fire('click');
        assert.ok(labelled(root, 'Edit mass').disabled);
        // The same object again: the panel waits for its declaration as if it were new.
        view.setBusy('Asking…');
        view.show(editable(), false);
        assert.ok(!labelled(root, 'Edit mass').disabled);
    });

    test('what undoes a change is worked out from what was written before it', () => {
        const part = editable();
        const undo = (edit: Omit<RequirementEdit, 'name'> & { name?: string }) =>
            undoOf({ name: 'x', ...edit } as RequirementEdit, part);
        const raw = { op: 'add', text: false };

        // Added: taken out again, and of a match or an interface only what was added.
        assert.deepStrictEqual(undo({ op: 'add', requirement: 'port', replace: false }), {
            op: 'remove',
            requirement: 'port',
            name: 'x',
        });
        assert.deepStrictEqual(
            undo({ op: 'add', requirement: 'match', name: ':old', value: { displacement: '3' } })?.amounts,
            ['displacement'],
        );
        assert.deepStrictEqual(
            undo({ op: 'add', requirement: 'interface', name: 'm3', instances: ['right'] })?.instances,
            ['right'],
        );
        // Changed: written back as it was, whatever it held that a form does not.
        assert.deepStrictEqual(undo({ op: 'add', requirement: 'physics', name: 'mass', replace: true }), {
            ...raw,
            requirement: 'physics',
            name: 'mass',
            value: '>0,<=0.05',
            replace: true,
        });
        assert.deepStrictEqual(undo({ op: 'add', requirement: 'feature', name: 'pretty', replace: true })?.value, {
            desc: 'Looks good',
            conditions: null,
            expect: null,
        });
        // An amount the change added is taken out as the others it wrote are put back.
        const limits = { displacement: 3, mass: 6, volume: '10%' };
        assert.deepStrictEqual(
            undo({ op: 'add', requirement: 'match', name: ':old', value: limits, replace: true })?.value,
            { displacement: null, mass: 5, volume: '10%' },
        );
        // Of an amount it did not write nothing is said: somebody may have changed it since.
        assert.deepStrictEqual(
            undo({ op: 'add', requirement: 'match', name: ':old', value: { mass: 6 }, replace: true })?.value,
            { mass: 5 },
        );
        // Removed: put back, beside what is left of it.
        assert.deepStrictEqual(undo({ op: 'remove', requirement: 'interface', name: 'm3', instances: ['left'] }), {
            ...raw,
            requirement: 'interface',
            name: 'm3',
            value: { position: [0, 0, '>=5'] },
            replace: false,
            instances: ['left'],
        });
        const amount = undo({ op: 'remove', requirement: 'match', name: ':old', amounts: ['mass'] });
        assert.deepStrictEqual([amount?.value, amount?.replace], [{ mass: 5 }, true]);
        const whole = undo({ op: 'remove', requirement: 'match', name: ':old' });
        assert.deepStrictEqual([whole?.value, whole?.replace], [{ mass: 5, volume: '10%' }, false]);
        // The mass by its other name is the same amount.
        const heavy = editable({ section: { match: { ':old': { weight: 5, volume: 1 } } } });
        const weighed = { op: 'remove' as const, requirement: 'match' as const, name: ':old', amounts: ['weight'] };
        assert.deepStrictEqual(undoOf(weighed, heavy)?.value, { mass: 5 });
        assert.strictEqual(undo({ op: 'remove', requirement: 'has', name: 'has_private_dependencies' })?.value, false);
        // What names a feature is not put back with it, and what is not written here is not known.
        assert.strictEqual(
            undo({ op: 'remove', requirement: 'feature', name: 'stands', with_references: true }),
            undefined,
        );
        assert.strictEqual(undo({ op: 'remove', requirement: 'port', name: 'side' }), undefined);
    });

    test('a feature something names is removed only once the reader agrees, asked under its row, for good', () => {
        const { root, sent, view } = drawn(editable());

        labelled(root, 'Remove stands').fire('click');
        assert.deepStrictEqual(sent, []);
        const rows = tagged(find(root, 'requirement-features')[0], 'tr').slice(1);
        assert.deepStrictEqual(
            rows.slice(0, 2).map(({ className }) => className),
            ['', 'requirement-open'],
        );
        assert.match(said(rows[1]), /'stands' is named by the simulation 'upright'.*cannot be undone/);
        assert.strictEqual(FakeElement.active, button(root, 'Cancel'));
        button(root, 'Remove both').fire('click');
        assert.deepStrictEqual(sent, [{ op: 'remove', requirement: 'feature', name: 'stands', with_references: true }]);
        view.edited("the feature 'stands'");
        assert.strictEqual(said(find(root, 'requirements-changed')[0]), "Removed: the feature 'stands'.");
    });

    test('an edit is saved from the form opened under its row, and a refusal keeps the form as typed', () => {
        const { root, sent, view } = drawn(editable());

        labelled(root, 'Edit mass').fire('click');
        const [form] = find(root, 'requirements-form');
        const rows = descendants(root).filter(({ tagName }) => tagName === 'tr');
        const own = rows.findIndex((row) => row.children.some((cell) => cell.textContent === 'mass'));
        assert.ok(descendants(rows[own + 1]).includes(form));
        // Gone to: the first field that is not what names the row, and the form brought into sight.
        assert.strictEqual(FakeElement.active, labelled(root, 'Value'));
        assert.deepStrictEqual(FakeElement.scrolledTo, [form]);
        assert.strictEqual(labelled(root, 'Value').value, '>0,<=0.05');

        type(root, 'Value', '>1').fire('keydown', { key: 'Enter' });
        assert.deepStrictEqual(sent, [
            { op: 'add', requirement: 'physics', name: 'mass', text: true, replace: true, value: '>1' },
        ]);

        // Said as an error, and in the form, which keeps what was typed.
        const notices: LogMessage[] = [];
        const before = setMessageSink((message) => {
            notices.push(message);
        });
        const refusal = "The requirements would not read: mass: '>heavy'";
        try {
            view.editFailed(refusal);
        } finally {
            setMessageSink(before);
        }
        assert.strictEqual(labelled(root, 'Value').value, '>1');
        assert.deepStrictEqual(
            find(root, 'requirements-field-error').map(({ textContent }) => textContent),
            [refusal],
        );
        assert.deepStrictEqual(notices, [{ level: 'error', title: 'The requirement was not changed', text: refusal }]);
    });

    test('Escape closes the form with nothing sent, and goes back to the button it was opened by', () => {
        const { root, sent } = drawn(editable());
        labelled(root, 'Edit mass').fire('click');
        type(root, 'Value', '>1');
        find(root, 'requirements-form')[0].fire('keydown', { key: 'Escape' });
        assert.deepStrictEqual([find(root, 'requirements-form'), sent], [[], []]);
        assert.strictEqual(FakeElement.active, labelled(root, 'Edit mass'));

        // Enter is a new line in a text of several: there it takes Ctrl, or Cmd.
        labelled(root, 'Add a feature').fire('click');
        type(root, 'Name', 'fits');
        type(root, 'Description', 'Fits a slot').fire('keydown', { key: 'Enter' });
        assert.deepStrictEqual(sent, []);
        labelled(root, 'Description').fire('keydown', { key: 'Enter', ctrlKey: true });
        assert.strictEqual(sent.length, 1);
        // While it is written the form is not to be closed.
        find(root, 'requirements-form')[0].fire('keydown', { key: 'Escape' });
        assert.strictEqual(find(root, 'requirements-form').length, 1);
    });

    test('what is missing is said beside its field, unfolded if it was folded away', () => {
        const { root, sent } = drawn(editable({ condition_fields: CONDITION_FIELDS }));
        const errors = () => find(root, 'requirements-field-error').map(({ textContent }) => textContent);

        labelled(root, 'Add a feature').fire('click');
        button(root, 'Save').fire('click');
        assert.deepStrictEqual(errors(), ['Say which: the name is empty.']);
        assert.strictEqual(labelled(root, 'Name').attributes['aria-invalid'], 'true');
        assert.strictEqual(FakeElement.active, labelled(root, 'Name'));

        type(root, 'Name', 'holds');
        type(root, 'Description', 'Holds a shelf');
        button(root, 'Add condition').fire('click');
        find(root, 'requirements-fold')[0].open = false;
        find(root, 'requirements-fold')[0].fire('toggle');
        button(root, 'Save').fire('click');
        assert.deepStrictEqual(errors(), ['Say which interface: the name is empty.']);
        assert.strictEqual(find(root, 'requirements-fold')[0].open, true);
        assert.strictEqual(FakeElement.active, labelled(root, 'On interface'));
        assert.deepStrictEqual(sent, []);
    });

    test('a verdict that arrives while somebody types leaves them in their field, where they were in it', () => {
        const { root, view } = drawn(editable(), true);
        labelled(root, 'Add a parameter').fire('click');
        const input = type(root, 'Min', '10');
        Object.assign(input, { selectionStart: 1, selectionEnd: 2 });
        input.focus();
        view.show(editable(), false);
        const again = labelled(root, 'Min');
        assert.notStrictEqual(again, input);
        assert.deepStrictEqual([again.value, again.selection], ['10', [1, 2]]);
        assert.strictEqual(FakeElement.active, again);
    });

    test('a physical property is asked for a value, or for one per axis, whichever it is', () => {
        const { root, sent } = drawn(editable());
        const asked = () => find(root, 'requirements-input').map((input) => input.attributes['aria-label']);
        labelled(root, 'Add a physical property').fire('click');
        assert.deepStrictEqual(asked(), ['Property', 'Value']);
        choose(root, 'Property', 'centerOfMass');
        assert.deepStrictEqual(asked(), ['Property', 'Value X', 'Value Y', 'Value Z']);
        type(root, 'Value Z', '<5');
        button(root, 'Save').fire('click');
        assert.deepStrictEqual([sent[0].name, sent[0].value], ['centerOfMass', ['', '', '<5']]);
    });

    test('where a port has to be is folded away until it is asked for, or is there already', () => {
        const { root } = drawn(editable());
        const folds = () => find(root, 'requirements-fold').map((fold) => [fold.children[0].textContent, fold.open]);
        labelled(root, 'Add a port').fire('click');
        assert.deepStrictEqual(folds(), [[LOCATION_FOLD, false]]);
        labelled(root, 'Edit top').fire('click');
        assert.deepStrictEqual(folds(), [[LOCATION_FOLD, true]]);
        assert.strictEqual(find(root, 'vector').length, 2);
        assert.strictEqual(labelled(root, 'Faces Z').value, '-1');
    });

    test('a form whose first field to type in is folded away opens there', () => {
        const address = { requirement: 'interface' as const, name: 'm3', instance: 'left' };
        const { root } = drawn(
            editable({
                section: { interfaces: { m3: { left: null } } },
                requirements: [{ ...check('interfaces', 'm3', true), address }],
            }),
        );
        labelled(root, 'Edit m3').fire('click');
        // Its name and its instance are what it is about: where it has to be is all there is to change.
        assert.strictEqual(find(root, 'requirements-fold')[0].open, true);
        assert.strictEqual(FakeElement.active, labelled(root, 'Position X'));
    });

    test('names there are already are offered as they are typed', () => {
        const names = {
            parameter_names: ['width'],
            interface_names: ['m3', 'mount'],
            object_names: [':old'],
            sketch_names: ['outline'],
        };
        const { root } = drawn(editable(names));
        const offered = (list: string, field: string) => {
            labelled(root, list).fire('click');
            const listed = tagged(root, 'datalist').find(({ id }) => id === labelled(root, field).attributes.list);
            return listed?.children.map(({ value }) => value);
        };
        assert.deepStrictEqual(offered('Add a parameter', 'Parameter'), ['width']);
        assert.deepStrictEqual(offered('Add an interface', 'Interface'), ['m3', 'mount']);
        assert.deepStrictEqual(offered('Add an object to be similar to', 'Object'), [':old']);
        assert.deepStrictEqual(offered('Add a port', 'Boundary sketch'), ['outline']);
        // An older daemon offers none, and the field is typed in as it was.
        assert.strictEqual(offered('Add a port', 'Port'), undefined);
    });

    test('how many are not met is said on the tab and over the lists, which narrow to those', () => {
        const ensured = { ...check('features', 'stands', false), requirement: 'ensured by a scenario' };
        const known = editable({ requirements: [...editable().requirements, ensured] });
        assert.strictEqual(unmetCount(known), 3);
        assert.deepStrictEqual(
            unmetOnly(known).features.map(({ name }) => name),
            ['stands'],
        );

        const { root, view, unmet } = drawn(known);
        assert.strictEqual(unmet.at(-1), 3);
        assert.strictEqual(find(root, 'requirements-unmet')[0].textContent, '3 not met');
        button(root, 'Show only unmet').fire('click');
        assert.strictEqual(button(root, 'Show only unmet').attributes['aria-pressed'], 'true');
        assert.deepStrictEqual(headings(root), ['Features', 'Ports', PROBLEMS]);
        assert.deepStrictEqual(
            find(root, 'name').map(({ textContent }) => textContent),
            ['stands', 'top', 'upright'],
        );
        // Taken back while the model is checked again: nothing is known to be unmet, so nothing is left out.
        view.show(withoutVerdicts(known), true);
        assert.strictEqual(unmet.at(-1), 0);
        assert.strictEqual(headings(root).length, LISTS.length + 1);
        // Still asked for once it is, and not of another object.
        view.show(known, false);
        assert.strictEqual(headings(root).length, 3);
        view.show({ ...known, object: '//pkg:other' }, false);
        assert.strictEqual(headings(root).length, LISTS.length + 1);
        // All met: nothing to narrow to.
        view.show(editable({ requirements: [check('ports', 'top', true)] }), false);
        assert.deepStrictEqual(find(root, 'requirements-filter'), []);
        view.setBusy('Asking…');
        assert.strictEqual(unmet.at(-1), 0);
    });

    test('a feature for a reader has a button that copies what an agent is told', () => {
        const { root, copied } = drawn(editable());
        labelled(root, 'Copy /pc-qual-test for pretty').fire('click');
        assert.deepStrictEqual(copied, ['/pc-qual-test //pkg:bracket']);
    });

    test('an object whose requirements are not its own to change says why, and offers nothing', () => {
        const { root } = drawn(editable({ editable: "it is an alias of '//pkg:bracket'" }));

        assert.deepStrictEqual(
            tagged(root, 'button').filter(({ textContent }) => textContent !== 'Show only unmet').length,
            // To copy what an agent is told changes nothing.
            data().features.length,
        );
        // Nor the lists it has nothing in.
        assert.deepStrictEqual(headings(root), ['Features', 'Ports', 'Physics', 'Similar to', PROBLEMS]);
        assert.match(find(root, 'requirements-note')[0].textContent, /alias of/);
    });

    test('an object that requires nothing yet is where the first requirement is added, in any list', () => {
        const nothing = editable(NOTHING);
        const { root, view, sent } = drawn(nothing);

        assert.strictEqual(said(find(root, 'subtitle')[0]), 'No requirements defined yet.');
        assert.deepStrictEqual(
            headings(root),
            LISTS.map(({ heading }) => heading),
        );
        // No header over a table of nothing.
        assert.deepStrictEqual(tagged(root, 'thead'), []);
        // An object says nothing about where its requirements apply: they are its own.
        assert.deepStrictEqual(find(root, 'requirements-intro'), []);

        for (const { one, heading } of LISTS) {
            view.show(nothing, false);
            labelled(root, `Add ${one}`).fire('click');
            const [form] = find(root, 'requirements-form');
            assert.strictEqual(form.children[0].textContent, `Add ${one}`);
            // Under the heading it was opened from, and over the next.
            const order = descendants(root).filter((node) => node === form || node.tagName === 'h2');
            assert.strictEqual(order[order.indexOf(form) - 1].textContent, heading);
        }

        labelled(root, 'Add a feature').fire('click');
        type(root, 'Name', 'mount');
        type(root, 'Description', 'Bolts to a wall');
        button(root, 'Save').fire('click');
        assert.deepStrictEqual(sent, [
            {
                op: 'add',
                requirement: 'feature',
                name: 'mount',
                text: false,
                replace: false,
                value: 'Bolts to a wall',
            },
        ]);
        view.edited("the feature 'mount'");
        assert.match(said(find(root, 'requirements-changed')[0]), /^Added: the feature 'mount'\./);
    });

    test('nothing required and nothing to be changed here: it says both, and offers no list to add to', () => {
        const { root } = drawn(editable({ ...NOTHING, editable: "it is an alias of '//pkg:bracket'" }));

        assert.strictEqual(said(find(root, 'subtitle')[0]), 'No requirements defined yet.');
        assert.match(find(root, 'requirements-note')[0].textContent, /alias of/);
        assert.deepStrictEqual(headings(root), []);
        assert.deepStrictEqual(tagged(root, 'button'), []);
    });

    test('an object the daemon answered nothing about is drawn as one that requires nothing', () => {
        const part = nothingKnown({ package: '//pkg', name: 'bracket', kind: 'part' });
        // The name the daemon gives it, so that a form opened on it survives the next answer.
        assert.strictEqual(part.object, data().object);
        assert.ok(nothingRequired(part));
        assert.ok(!nothingRequired(data()));

        const { root, view } = drawn(part);
        assert.strictEqual(said(find(root, 'subtitle')[0]), 'No requirements defined yet.');
        assert.strictEqual(headings(root).length, LISTS.length);

        const pkg = nothingKnown({ package: '//pkg', name: '//pkg', kind: 'package' });
        assert.strictEqual(pkg.object, '//pkg');
        view.show(pkg, false);
        assert.deepStrictEqual(headings(root), ['Features', 'Must specify']);
    });

    // --- when a feature has to hold, as rows ----------------------------------

    /** What a daemon says a scenario of each kind is asked under. */
    const CONDITION_FIELDS: RequirementsData['condition_fields'] = {
        fea: {
            fix: { how: 'set', unit: '' },
            load: { how: 'values', unit: 'N' },
            gravity: { how: 'vector', unit: 'm/s^2' },
        },
        cfd: {
            medium: { how: 'reference', unit: '' },
            stream: { how: 'stream', unit: '', members: { speed: 'm/s', yaw: 'degrees' } },
        },
    };

    test('the conditions of a feature are rows, and come back as what they were', () => {
        const part = editable({ condition_fields: CONDITION_FIELDS });
        const back = (raw: unknown) => {
            const rows = rowsOf(part, raw);
            assert.ok(rows);
            return (conditionsFrom(part, rows) as { conditions: unknown }).conditions;
        };
        const raw = {
            kind: 'fea',
            fix: ['wall', 'floor'],
            load: { shelf: '>=200 N', hook: { left: '>5', right: 3 } },
            gravity: [null, 0, '<=-9'],
        };
        assert.deepStrictEqual(rowsOf(part, raw)?.rows, [
            { what: 'fix', at: 'wall', value: '' },
            { what: 'fix', at: 'floor', value: '' },
            { what: 'load', at: 'shelf', value: '>=200 N' },
            // An amount per instance is kept in the row as YAML writes it.
            { what: 'load', at: 'hook', value: '{left: ">5", right: 3}' },
            { what: 'gravity', 'value.x': '', 'value.y': '0', 'value.z': '<=-9' },
        ]);
        // Every value as text, for the daemon to read as it reads the file.
        assert.deepStrictEqual(back(raw), {
            ...raw,
            load: { shelf: '>=200 N', hook: '{left: ">5", right: 3}' },
            gravity: ['', '0', '<=-9'],
        });
        assert.deepStrictEqual(back({ fix: 'wall' }), { fix: 'wall' });
        assert.deepStrictEqual(back({ fix: { wall: ['a', 'b'], floor: null } }), {
            fix: { wall: '[a, b]', floor: null },
        });
        assert.deepStrictEqual(back({ kind: 'fea', gravity: '>=9' }), { kind: 'fea', gravity: '>=9' });
        assert.deepStrictEqual(back({ kind: 'cfd', stream: { speed: '>=20', yaw: [0, 90] }, medium: ':air' }), {
            kind: 'cfd',
            stream: { speed: '>=20', yaw: '[0, 90]' },
            medium: ':air',
        });
        // One no kind has is kept, for the daemon to say so.
        assert.deepStrictEqual(back({ kind: 'fea', wind: 3 }), { kind: 'fea', wind: '3' });
        assert.strictEqual(back(null), null);
        // No mapping: not for rows to hold.
        assert.strictEqual(rowsOf(part, 'when loaded'), undefined);
        assert.deepStrictEqual(
            conditionChoices(part, 'fea').map(({ label }) => label),
            ['fix', 'load', 'gravity', 'gravity, its size'],
        );
        assert.deepStrictEqual(
            conditionChoices(part, 'cfd').map(({ id }) => id),
            ['medium', 'stream.speed', 'stream.yaw'],
        );
        const twice = conditionsFrom(part, {
            kind: 'fea',
            rows: [
                { what: 'load', at: 'shelf', value: '5' },
                { what: 'load', at: 'shelf', value: '6' },
            ],
        }) as FormError;
        assert.deepStrictEqual([twice.field, /twice/.test(twice.text)], ['conditions.1.at', true]);
    });

    test('a feature that says when it has to hold is written from fields, with no YAML typed', () => {
        const { root, sent } = drawn(editable({ condition_fields: CONDITION_FIELDS, interface_names: ['shelf'] }));
        labelled(root, 'Add a feature').fire('click');
        assert.deepStrictEqual(
            find(root, 'requirements-fold').map((fold) => [fold.children[0].textContent, fold.open]),
            [[CONDITIONS_FOLD, false]],
        );
        type(root, 'Name', 'holds');
        type(root, 'Description', 'Holds a shelf');
        choose(root, 'Kind of scenario', 'fea');
        button(root, 'Add condition').fire('click');
        assert.strictEqual(FakeElement.active, labelled(root, 'Condition'));
        choose(root, 'Condition', 'load');
        type(root, 'On interface', 'shelf');
        type(root, 'Has to be', '>=20 N');
        // Another, and taken out again.
        button(root, 'Add condition').fire('click');
        labelled(root, 'Remove the condition fix').fire('click');
        type(root, 'Expected', 'peak_displacement <= 1');
        button(root, 'Save').fire('click');
        assert.deepStrictEqual(sent, [
            {
                op: 'add',
                requirement: 'feature',
                name: 'holds',
                text: true,
                replace: false,
                value: {
                    desc: 'Holds a shelf',
                    conditions: { kind: 'fea', load: { shelf: '>=20 N' } },
                    expect: 'peak_displacement <= 1',
                },
            },
        ]);
    });

    test('conditions that are all taken out of a feature are not sent back as they were', () => {
        const holds = { desc: 'Holds a shelf', conditions: { fix: 'wall' }, expect: 'a < 1' };
        const { root, sent } = drawn(
            editable({
                condition_fields: CONDITION_FIELDS,
                section: { features: { holds } },
                features: [{ name: 'holds', desc: holds.desc, simulations: [] }],
                requirements: [],
            }),
        );
        labelled(root, 'Edit holds').fire('click');
        labelled(root, 'Remove the condition fix').fire('click');
        button(root, 'Save').fire('click');
        assert.deepStrictEqual(sent[0].value, { desc: holds.desc, conditions: null, expect: 'a < 1' });
    });

    test('conditions are typed as YAML where rows cannot hold them, and asked of no package', () => {
        const kinds = (part: RequirementsData, asText = false) =>
            formFields('feature', part, false, { asText }).map(({ key, kind }) => [key, kind]);
        const rest = [
            ['name', 'text'],
            ['desc', 'textarea'],
        ];
        const conditions = (kind: string) => [...rest, ['conditions', kind], ['expect', 'textarea']];
        const part = editable({ condition_fields: CONDITION_FIELDS });
        assert.deepStrictEqual(kinds(part), conditions('conditions'));
        assert.deepStrictEqual(kinds(part, true), conditions('textarea'));
        // From a daemon that does not say what there is to ask for.
        assert.deepStrictEqual(kinds(editable()), conditions('textarea'));
        assert.deepStrictEqual(kinds(editable({ condition_fields: {} })), rest);
    });

    test('emptying an amount of a match takes it out', () => {
        const part = editable();
        const address = { requirement: 'match' as const, name: ':old' };
        const filled = { ...prefill(part, address), mass: '' };
        assert.deepStrictEqual((editFrom('match', filled, part, address) as RequirementEdit).value, {
            volume: '10%',
            mass: null,
        });
        const none = editFrom('match', { ...filled, volume: '' }, part, address) as FormError;
        assert.match(none.text, /how closely/);
    });

    test('a package opens by saying its requirements apply to everything in it, whatever it requires', () => {
        const root = new FakeElement('div');
        const view = new RequirementsView(root as unknown as HTMLElement, { onEdit: () => undefined });
        const opening = () => root.children[0];

        // While the tab waits, and when it fails, as much as once it is drawn.
        view.about('package');
        view.setBusy('Asking PartCAD what this is required to be…');
        assert.strictEqual(opening().className, 'requirements-intro');
        assert.strictEqual(opening().textContent, PACKAGE_INTRO);
        view.showError('PartCAD had nothing to say.');
        assert.strictEqual(opening().textContent, PACKAGE_INTRO);

        // Nothing declared: first, over the line saying so.
        const pkg = { object: '//pkg', kind: 'package', kinds: ['feature', 'has'] };
        view.show(editable({ ...pkg, defined: false, features: [], requirements: [], section: null }), false);
        assert.strictEqual(opening().textContent, PACKAGE_INTRO);
        assert.strictEqual(said(root.children[1]), 'No requirements defined yet.');
        // Only the lists a package has.
        assert.deepStrictEqual(headings(root), ['Features', 'Must specify']);

        // And just as first where it declares some.
        view.show(editable(pkg), false);
        assert.strictEqual(opening().textContent, PACKAGE_INTRO);
        assert.strictEqual(find(root, 'requirements-intro').length, 1);
        assert.ok(find(root, 'requirement-checks').length > 0);

        // Another kind of subject after it: not said.
        view.about('part');
        view.setBusy('Asking PartCAD what this is required to be…');
        assert.deepStrictEqual(find(root, 'requirements-intro'), []);
    });

    // --- features that say when they have to hold ----------------------------

    /** A feature that states conditions, as a daemon says it, ensured or not. */
    function stating(ensured: RequirementFeature['ensured']): RequirementFeature {
        return {
            name: 'holds',
            desc: 'Carries a full shelf',
            simulations: [],
            analyses: [{ analysis: 'fea', name: 'loaded' }],
            conditions: [
                { name: 'kind', required: 'fea' },
                { name: 'load: shelf', required: '>=200 N' },
            ],
            expect: 'peak_displacement <= 1',
            ensured,
        };
    }
    const LOADED = { by: { analysis: 'fea', name: 'loaded' }, verdict: 'ensured' as const, detail: 'it ensures it' };
    const SHORT = { by: null, verdict: 'not-ensured' as const, detail: 'its load is 100 N' };

    test("a feature that says when it has to hold leads with whether a scenario ensures it, and is no reader's to judge", () => {
        const banners = (ensured: RequirementFeature['ensured']) =>
            bannersOf(stating(ensured)).map((banner) => [banner.label, banner.kind]);
        const named = ['Static FEA: loaded', 'analysis'];
        assert.deepStrictEqual(banners(LOADED), [['ensured by loaded', 'ensured'], named]);
        assert.deepStrictEqual(banners(SHORT), [['not ensured', 'not-ensured'], named]);
        assert.deepStrictEqual(banners({ ...SHORT, verdict: 'not-known' }), [['not known', 'not-ensured'], named]);
        assert.deepStrictEqual(banners(null), [['not checked yet', 'pending'], named]);
        // A sentence is what it was, from a daemon that says so and from one that does not know.
        assert.strictEqual(ensuredBanner({ name: 'x', desc: '', simulations: [], conditions: null }), undefined);
        assert.strictEqual(ensuredBanner({ name: 'x', desc: '', simulations: [] }), undefined);
    });

    test('whether it is ensured is taken back with the marks while it is checked again', () => {
        const taken = withoutVerdicts(data({ features: [stating(LOADED)] })).features[0];
        assert.deepStrictEqual(ensuredBanner(taken)?.label, 'not checked yet');
    });

    test('what it expects is a criterion a line', () => {
        const root = new FakeElement('div');
        const view = new RequirementsView(root as unknown as HTMLElement, { onEdit: () => undefined });
        const feature = { ...stating(SHORT), expect: 'min(tipping_margin) >= 1\nmin(sliding_margin)   >= 1\n' };
        view.show(data({ features: [feature], requirements: [] }), false);
        assert.deepStrictEqual(
            find(root, 'requirement-criterion').map((each) => each.textContent),
            ['min(tipping_margin) >= 1', 'min(sliding_margin) >= 1'],
        );
    });

    test('its row says its conditions, why it is not ensured, and opens the scenario', () => {
        const root = new FakeElement('div');
        const opened: string[][] = [];
        const view = new RequirementsView(root as unknown as HTMLElement, {
            onEdit: () => undefined,
            onOpen: (analysis, scenario) => opened.push([analysis, scenario]),
        });
        const requirements = [
            { ...check('features', 'holds', false), requirement: 'ensured by a scenario' },
            { ...check('features', 'odd', false), requirement: 'unreadable' },
        ];
        view.show(data({ features: [stating(SHORT)], requirements }), false);
        assert.deepStrictEqual(find(root, 'requirement-condition').map(said), [
            'kind: fea',
            'load: shelf: >=200 N',
            'expected: peak_displacement <= 1',
        ]);
        assert.deepStrictEqual(find(root, 'requirement-why').map(said), ['its load is 100 N']);
        find(root, 'analysis')[0].fire('click');
        assert.deepStrictEqual(opened, [['fea', 'loaded']]);
        // Its verdict is on its row, and not a problem of the section's; one that cannot be read is.
        assert.deepStrictEqual(
            groupChecks(requirements).map((group) => [group.heading, group.checks.map((each) => each.name)]),
            [['Problems', ['odd']]],
        );
    });

    test('the features left to a reader are counted beside the verdicts', () => {
        const counts = { ensured: 1, not_ensured: 0, no_conditions: 2 };
        const met = [check('ports', 'top', true)];
        assert.strictEqual(
            summary(data({ requirements: met, feature_counts: counts }), false),
            'The requirement is met. 2 features state no conditions, and are for a reader to judge.',
        );
        assert.match(
            summary(data({ requirements: met, feature_counts: { ...counts, no_conditions: 1 } }), false),
            /One feature states no conditions, and is for a reader to judge\./,
        );
        assert.strictEqual(summary(data({ requirements: met }), false), 'The requirement is met.');
    });

    const waiting = (name: string, slow = false): RequirementFeature => ({
        ...stating({ by: null, verdict: 'not-run', detail: `not run yet: '${name}'`, slow }),
        name,
    });

    test('what takes no run is said first, and then a feature at a time is run, but for a slow one', () => {
        const known = data({
            features: [stating(LOADED), waiting('lasts', true), waiting('bends'), waiting('stands')],
            requirements: ['holds', 'lasts', 'bends', 'stands'].map((name) => ({
                ...check('features', name, name === 'holds' ? true : null),
                requirement: 'ensured by a scenario',
            })),
        });
        assert.strictEqual(nextToRun(known, new Set()), 'bends');
        assert.strictEqual(nextToRun(known, new Set(['bends'])), 'stands');
        // One that could not be asked about is not asked about for ever, and a slow one waits for its button.
        assert.strictEqual(nextToRun(known, new Set(['bends', 'stands'])), undefined);
        assert.strictEqual(summary(known, false), '1 of 4 requirements are met. 3 have no verdict yet.');

        const answered = withFeatures(known, [{ ...waiting('bends'), ensured: SHORT }]);
        assert.strictEqual(nextToRun(answered, new Set()), 'stands');
        const bends = answered.requirements.find(({ name }) => name === 'bends');
        assert.deepStrictEqual([bends?.passed, bends?.detail], [false, SHORT.detail]);
        assert.deepStrictEqual(answered.features[0], known.features[0]);
        // An answer that says nothing of one changes nothing of it.
        assert.deepStrictEqual(withFeatures(known, [{ ...waiting('bends'), ensured: null }]), known);
    });

    test('a feature that was not run says so, and has a button that runs it', () => {
        const ran: string[] = [];
        const root = new FakeElement('div');
        const view = new RequirementsView(root as unknown as HTMLElement, {
            onEdit: () => undefined,
            onRun: (feature) => ran.push(feature),
        });
        const known = data({ features: [waiting('lasts', true)], warnings: ["the check names 'x'"] });
        view.show(known, false);
        assert.deepStrictEqual(
            find(root, 'requirements-note').map((node) => node.textContent),
            ["Warning: the check names 'x'."],
        );
        assert.strictEqual(find(root, 'pending')[0].textContent, 'not run yet');
        const [run] = find(root, 'requirement-run');
        assert.match(run.title, /takes long/);
        run.fire('click');
        assert.deepStrictEqual(ran, ['lasts']);
        // While one is running there is nothing to press, and it says which.
        view.show(known, false, 'lasts');
        assert.deepStrictEqual(find(root, 'requirement-run'), []);
    });

    test('a feature is edited with its conditions, as the text they are written as', () => {
        const holds = {
            desc: 'Carries a full shelf',
            conditions: { kind: 'fea', load: { shelf: '>=200 N' }, gravity: [null, null, '<=-9'] },
            expect: { stiff: 'peak_displacement <= 1' },
        };
        const part = editable({ section: { features: { holds, plain: { desc: 'x', expect: 'a < b' } } } });
        const address = { requirement: 'feature' as const, name: 'holds' };
        const filled = prefill(part, address);
        assert.deepStrictEqual(filled, {
            name: 'holds',
            desc: 'Carries a full shelf',
            conditions: '{kind: fea, load: {shelf: ">=200 N"}, gravity: [null, null, "<=-9"]}',
            expect: '{stiff: "peak_displacement <= 1"}',
        });
        assert.strictEqual(prefill(part, { ...address, name: 'plain' }).expect, 'a < b');
        assert.deepStrictEqual(editFrom('feature', filled, part, address), {
            op: 'add',
            requirement: 'feature',
            name: 'holds',
            text: true,
            replace: true,
            value: { desc: filled.desc, conditions: filled.conditions, expect: filled.expect },
        });
        // One that says neither is the sentence it was, sent as it is.
        const plain = editFrom('feature', { name: 'a', desc: 'yes', conditions: ' ' }, part) as RequirementEdit;
        assert.deepStrictEqual([plain.value, plain.text], ['yes', false]);
    });
});
