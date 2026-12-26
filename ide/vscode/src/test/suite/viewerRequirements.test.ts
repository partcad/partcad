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
// they are - a requirement not yet measured is neither green nor red - and that
// every feature offers the LLM, with the tooltip naming the skill.
//

// The keys of what the daemon sends and is sent are the YAML's and the JSON-RPC's own.
/* eslint-disable @typescript-eslint/naming-convention */

import * as assert from 'assert';

import { LogMessage, setMessageSink } from '../../webview/banners';
import { RequirementCheck, RequirementEdit, RequirementFeature, RequirementsData } from '../../webview/messages';
import {
    LLM_HINT,
    PACKAGE_INTRO,
    PROBLEMS,
    RequirementsView,
    bannersOf,
    editFrom,
    ensuredBanner,
    nextToRun,
    withFeatures,
    formFields,
    groupChecks,
    markOf,
    prefill,
    removalOf,
    summary,
    writtenAt,
} from '../../webview/requirements';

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
    public readonly attributes: Record<string, string> = {};
    public readonly listeners: Record<string, (() => void)[]> = {};

    public addEventListener(event: string, listener: () => void): void {
        (this.listeners[event] ??= []).push(listener);
    }

    /** What a person does: a click, or typing into a field. */
    public fire(event: string): void {
        (this.listeners[event] ?? []).forEach((listener) => listener());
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
        };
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
        assert.strictEqual(find(root, 'name')[0].title, 'How wide it is, in mm');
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
        assert.match(editFrom('price', { name: 'USD', value: ' ' }, part) as string, /the price is empty/);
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
                ['Matches', ['mass of :bracket', 'volume of :bracket']],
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
                ['Matches', ['mass of :bracket']],
                ['Specified', ['has_material', 'has_weight']],
            ],
        );
    });

    test('a feature lists the simulations that name it, and always the LLM last, with the skill as its tooltip', () => {
        const [stands, pretty] = data().features;

        assert.deepStrictEqual(
            bannersOf(stands).map((banner) => [banner.label, banner.kind]),
            [
                ['upright', 'simulation'],
                ['LLM', 'llm'],
            ],
        );
        assert.deepStrictEqual(
            bannersOf(pretty).map((banner) => banner.label),
            ['LLM'],
        );
        assert.strictEqual(bannersOf(pretty)[0].title, 'Validate using /pc-qual-test');
        assert.strictEqual(LLM_HINT, 'Validate using /pc-qual-test');
    });

    test('a feature lists the analysis scenarios that demonstrate it, after the simulations and before the LLM', () => {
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
                ['LLM', 'llm'],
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
            ['llm'],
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
            ['upright', 'LLM', 'LLM', 'Static FEA: loaded', 'Thermal FEA: sunlit', 'LLM'],
        );
        assert.deepStrictEqual(
            find(root, 'analysis').map((banner) => banner.className),
            ['banner analysis', 'banner analysis'],
        );
        assert.deepStrictEqual(
            find(root, 'llm').map((banner) => banner.title),
            [LLM_HINT, LLM_HINT, LLM_HINT],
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

    test('a form that says too little is answered here, and sends nothing', () => {
        const part = editable();
        assert.match(editFrom('physics', { name: '' }, part) as string, /name is empty/);
        assert.match(editFrom('physics', { name: 'mass', value: '' }, part) as string, /value is empty/);
        assert.match(editFrom('match', { name: ':old' }, part) as string, /how closely/);
        assert.match(editFrom('feature', { name: 'fits' }, part) as string, /description is empty/);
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

    test('an object whose requirements can be changed offers every kind, and each row its buttons', () => {
        const root = new FakeElement('div');
        const sent: RequirementEdit[] = [];
        const view = new RequirementsView(root as unknown as HTMLElement, { onEdit: (edit) => sent.push(edit) });

        view.show(editable(), false);

        assert.deepStrictEqual(
            find(root, 'requirements-add')[0]
                .children.slice(1)
                .map((button) => button.textContent),
            ['Feature', 'Parameter', 'Port', 'Interface', 'Physics', 'Match', 'Price', 'Specified'],
        );
        // Each check that is one requirement can be edited and removed; the one that is not, neither.
        const rows = find(root, 'requirement');
        const buttons = rows.map((row) => find(row, 'small').map((button) => button.textContent));
        assert.deepStrictEqual(buttons, [['Edit', 'Remove'], ['Edit', 'Remove'], ['Edit', 'Remove'], []]);

        // Remove on the match's row removes that amount.
        find(rows[2], 'small')[1].fire('click');
        assert.deepStrictEqual(sent, [{ op: 'remove', requirement: 'match', name: ':old', amounts: ['mass'] }]);
        // And nothing more is sent until the answer is in.
        assert.ok(find(root, 'small').every((button) => button.disabled));
        view.edited("matching the mass of ':old'");
        assert.strictEqual(find(root, 'requirements-note')[0].textContent, "Changed: matching the mass of ':old'.");
    });

    test('a feature something names is removed only once the reader agrees to remove both', () => {
        const root = new FakeElement('div');
        const sent: RequirementEdit[] = [];
        const view = new RequirementsView(root as unknown as HTMLElement, { onEdit: (edit) => sent.push(edit) });
        view.show(editable(), false);

        const stands = find(find(root, 'requirement-features')[0], 'small');
        stands[1].fire('click');
        assert.deepStrictEqual(sent, []);
        const both = find(root, 'requirements-button').find((button) => button.textContent === 'Remove both');
        assert.ok(both);
        both.fire('click');
        assert.deepStrictEqual(sent, [{ op: 'remove', requirement: 'feature', name: 'stands', with_references: true }]);
    });

    test('an edit is saved from the form it opens, and a refusal keeps the form as typed', () => {
        const root = new FakeElement('div');
        const sent: RequirementEdit[] = [];
        const view = new RequirementsView(root as unknown as HTMLElement, { onEdit: (edit) => sent.push(edit) });
        view.show(editable(), false);

        // Listed Ports first, then Physics: the second row is the mass.
        find(find(root, 'requirement')[1], 'small')[0].fire('click');
        const value = find(root, 'requirements-input').find((input) => input.attributes['aria-label'] === 'Value');
        assert.ok(value);
        assert.strictEqual(value.value, '>0,<=0.05');
        value.value = '>1';
        value.fire('input');
        find(root, 'requirements-button')
            .find((button) => button.textContent === 'Save')
            ?.fire('click');
        assert.deepStrictEqual(sent, [
            { op: 'add', requirement: 'physics', name: 'mass', text: true, replace: true, value: '>1' },
        ]);

        // Said as an error, over the form, which keeps what was typed.
        const notices: LogMessage[] = [];
        const before = setMessageSink((message) => {
            notices.push(message);
        });
        try {
            view.editFailed("The requirements would not read: mass: '>heavy'");
        } finally {
            setMessageSink(before);
        }
        assert.strictEqual(find(root, 'requirements-form').length, 1);
        assert.deepStrictEqual(notices, [
            {
                level: 'error',
                title: 'The requirement was not changed',
                text: "The requirements would not read: mass: '>heavy'",
            },
        ]);
        assert.deepStrictEqual(find(root, 'error'), []);
    });

    test('an object whose requirements are not its own to change says why, and offers nothing', () => {
        const root = new FakeElement('div');
        const view = new RequirementsView(root as unknown as HTMLElement, { onEdit: () => undefined });

        view.show(editable({ editable: "it is an alias of '//pkg:bracket'" }), false);

        assert.deepStrictEqual(find(root, 'requirements-add'), []);
        assert.deepStrictEqual(find(root, 'small'), []);
        assert.match(find(root, 'requirements-note')[0].textContent, /alias of/);
    });

    test('an object that requires nothing yet is where the first requirement is added', () => {
        const root = new FakeElement('div');
        const view = new RequirementsView(root as unknown as HTMLElement, { onEdit: () => undefined });

        view.show(editable({ defined: false, features: [], requirements: [], section: null }), false);

        assert.strictEqual(find(root, 'subtitle')[0].textContent, 'No requirements are declared.');
        assert.strictEqual(find(root, 'requirements-add').length, 1);
        // An object says nothing about where its requirements apply: they are its own.
        assert.deepStrictEqual(find(root, 'requirements-intro'), []);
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
        assert.strictEqual(root.children[1].textContent, 'No requirements are declared.');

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
        const said = (node: FakeElement): string => node.textContent + node.children.map(said).join('');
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
