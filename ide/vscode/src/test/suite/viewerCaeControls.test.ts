//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What an Analysis tab lets a reader choose of a result beside its model
// ('caeControls.ts', docs/design/export-and-render.md 10.2 item 4): the field,
// the step or mode, the range and the deformation, each a question to
// 'cae.render' and never a run - and "Play", the same as a video.
//
// What is pinned is that the controls are the result's own choices, set to
// what it drew; that each is enabled by what its file type reads, as
// 'output.formats' says it (7.2), and says why where it is not; that a choice
// asks with every control's value, but only those its type reads; and that a
// section, while it is set, disables every one of them, saying so.
//

import * as assert from 'assert';

import { ASKING, CaeControls, CaeDrawAsk, controlReading, rangeOf } from '../../webview/caeControls';
import { CaeChoices, CaeScale } from '../../webview/messages';
import { TypeReads } from '../../webview/reads';

/** The few DOM members the controls are drawn with. */
class FakeElement {
    public children: FakeElement[] = [];
    public className = '';
    public hidden = false;
    public disabled = false;
    public title = '';
    public type = '';
    public step = '';
    public min = '';
    public placeholder = '';
    public onchange: (() => void) | null = null;
    public onclick: (() => void) | null = null;
    private text = '';
    private chosen: string | undefined;
    public ownValue = '';

    constructor(public readonly tagName: string) {}

    public get textContent(): string {
        return this.text + this.children.map((child) => child.textContent).join('');
    }

    public set textContent(text: string) {
        this.children = [];
        this.text = text;
    }

    public get childNodes(): FakeElement[] {
        return this.children;
    }

    /** A select's value is its chosen option's, its first one's until one is chosen; anything else's its own. */
    public get value(): string {
        if (this.tagName !== 'select') {
            return this.ownValue;
        }
        const options = this.children;
        if (this.chosen !== undefined && options.some((option) => option.ownValue === this.chosen)) {
            return this.chosen;
        }
        return options[0]?.ownValue ?? '';
    }

    public set value(value: string) {
        if (this.tagName === 'select') {
            this.chosen = value;
        } else {
            this.ownValue = value;
        }
    }

    public appendChild(child: FakeElement): FakeElement {
        this.children.push(child);
        return child;
    }

    public replaceChildren(): void {
        this.children = [];
        this.chosen = undefined;
    }

    /** Every element under this one, depth first. */
    public all(): FakeElement[] {
        return this.children.flatMap((child) => [child, ...child.all()]);
    }

    public find(className: string): FakeElement | undefined {
        return this.all().find((element) => element.className.split(' ').includes(className));
    }
}

/** What 'cae_result.choices' answers for a modal result of two fields: the displacement four modes, the stress one. */
const CHOICES: CaeChoices = {
    fields: [
        {
            field: 'displacement',
            quantity: 'Displacement',
            unit: 'mm',
            kind: 'vector',
            steps: [
                { number: 1, said: 'Mode 1, 412 Hz' },
                { number: 2, said: 'Mode 2, 980 Hz' },
                { number: 3, said: 'Mode 3, 1.6 kHz' },
                { number: 4, said: 'Mode 4, 2.2 kHz' },
            ],
            more: 0,
        },
        { field: 'von_mises', quantity: 'von Mises stress', unit: 'MPa', kind: 'scalar', steps: [], more: 0 },
    ],
    deformable: true,
};

/** How the run drew it: the second mode's displacement, over its own range, five times deformed. */
const SCALE: CaeScale = {
    field: 'displacement',
    quantity: 'Displacement',
    unit: 'mm',
    range: 'auto',
    low: 0,
    high: 0.5,
    step: 'Mode 2, 980 Hz',
    deformation: 5,
};

/** What 'output.formats' answers for an analysis's render types: PartCAD's own, as 'cae: render:' declares them. */
const READS = {
    subject: 'cae',
    formats: [
        {
            name: 'png',
            type: 'png',
            verb: 'render',
            reads: ['camera', 'canvas', 'legend', 'field', 'range', 'deformation', 'step'],
        },
        { name: 'glb', type: 'glb', verb: 'render', reads: ['field', 'range', 'deformation', 'step'] },
        {
            name: 'webm',
            type: 'webm',
            verb: 'render',
            reads: ['camera', 'canvas', 'video', 'field', 'range', 'deformation', 'step'],
        },
    ],
    groups: { camera: ['viewport_origin', 'viewport_up'], canvas: ['size', 'credit'], video: ['fps', 'duration'] },
};

/** The same, from a package whose 'glb' reads no step and that declares no video. */
const NO_STEP = {
    subject: 'cae',
    formats: [{ name: 'glb', type: 'glb', verb: 'render', reads: ['field', 'range', 'deformation'] }],
    groups: {},
};

/** Controls drawn for CHOICES and SCALE, their types reading as 'reads' says - null: still asked. */
function controls(reads: TypeReads | null = new TypeReads(READS)): {
    host: FakeElement;
    view: CaeControls;
    asked: CaeDrawAsk[];
    stops: number[];
} {
    const host = new FakeElement('div');
    const asked: CaeDrawAsk[] = [];
    const stops: number[] = [];
    const view = new CaeControls(
        host as unknown as HTMLElement,
        (ask) => asked.push(ask),
        () => stops.push(1),
    );
    view.show(CHOICES, SCALE, reads ?? undefined);
    return { host, view, asked, stops };
}

function control(host: FakeElement, name: string): FakeElement {
    const found = host.find(`cae-control-${name}`);
    assert.ok(found, `no '${name}' control`);
    return found;
}

/** Choose a value, the way the user would. */
function choose(host: FakeElement, name: string, value: string): void {
    const element = control(host, name);
    element.value = value;
    element.onchange?.();
}

suite('What an analysis tab lets a reader choose of a result', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tagName: string) => new FakeElement(tagName),
        };
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test("the controls are the result's own choices, set to what the run drew", () => {
        const { host } = controls();
        assert.strictEqual(host.hidden, false);
        const field = control(host, 'field');
        assert.deepStrictEqual(
            field.children.map((option) => [option.value, option.textContent]),
            [
                ['displacement', 'Displacement (mm)'],
                ['von_mises', 'von Mises stress (MPa)'],
            ],
        );
        assert.strictEqual(field.value, 'displacement');
        // Its modes by their numbers, the one drawn selected: by what the legend said of it.
        const step = control(host, 'step');
        assert.deepStrictEqual(
            step.children.map((option) => option.value),
            ['1', '2', '3', '4'],
        );
        assert.strictEqual(step.value, '2');
        assert.strictEqual(control(host, 'range').value, 'auto');
        assert.strictEqual(control(host, 'deformation').value, '5');
        // The two ends of a range given only while one is to be given.
        assert.strictEqual(control(host, 'low').hidden, true);
        assert.strictEqual(control(host, 'high').hidden, true);
    });

    test('a result that offers nothing to choose draws no controls', () => {
        const host = new FakeElement('div');
        const view = new CaeControls(
            host as unknown as HTMLElement,
            () => assert.fail('nothing to ask'),
            () => undefined,
        );
        view.show(null, SCALE, new TypeReads(READS));
        assert.strictEqual(host.hidden, true);
        assert.strictEqual(host.children.length, 0);
        view.show({ fields: [], deformable: false }, SCALE, new TypeReads(READS));
        assert.strictEqual(host.hidden, true);
    });

    test('a step drawn that none listed says so, and a field of one step has no step to pick', () => {
        const { host } = controls();
        choose(host, 'field', 'von_mises');
        // The step row hides with a field of a single step.
        const stepRow = host.all().find((element) => element.children.includes(control(host, 'step')));
        assert.strictEqual(stepRow?.hidden, true);
        const host2 = new FakeElement('div');
        const view = new CaeControls(
            host2 as unknown as HTMLElement,
            () => undefined,
            () => undefined,
        );
        view.show(CHOICES, { ...SCALE, step: 'Mode 9, 9 kHz' }, new TypeReads(READS));
        const step = control(host2, 'step');
        assert.strictEqual(step.value, '');
        assert.strictEqual(step.children[0].textContent, 'Mode 9, 9 kHz (as drawn)');
    });

    test('every control is enabled by what its type reads, and says why where it is not', () => {
        const { host } = controls(new TypeReads(NO_STEP));
        for (const name of ['field', 'range', 'deformation']) {
            assert.strictEqual(control(host, name).disabled, false, name);
        }
        const step = control(host, 'step');
        assert.strictEqual(step.disabled, true);
        assert.match(step.title, /does not read --step/);
        // No video is declared, so there is nothing to play.
        const play = control(host, 'play');
        assert.strictEqual(play.disabled, true);
        assert.match(play.title, /No 'webm' render/);
    });

    test('while what its types read is asked, every control is disabled and says so; once known, enabled', () => {
        const { host, view } = controls(null);
        for (const name of ['field', 'step', 'range', 'deformation', 'play']) {
            assert.strictEqual(control(host, name).disabled, true, name);
            assert.strictEqual(control(host, name).title, ASKING, name);
        }
        view.setReads(new TypeReads(READS));
        for (const name of ['field', 'step', 'range', 'deformation', 'play']) {
            assert.strictEqual(control(host, name).disabled, false, name);
        }
    });

    test('a daemon that could not say what its types read takes no control away', () => {
        const { host } = controls(new TypeReads(undefined));
        for (const name of ['field', 'step', 'range', 'deformation', 'play']) {
            assert.strictEqual(control(host, name).disabled, false, name);
        }
        assert.strictEqual(controlReading(new TypeReads(undefined), 'glb', 'step'), true);
        // But an answer that lists the types and not this one is the daemon saying there is none.
        assert.match(String(controlReading(new TypeReads(NO_STEP), 'webm', 'field')), /No 'webm' render/);
    });

    test('a choice asks for the model coloured again with every control as it is set', () => {
        const { host, asked } = controls();
        choose(host, 'step', '3');
        assert.deepStrictEqual(asked, [{ format: 'glb', field: 'displacement', step: 3, deformation: 5 }]);
        choose(host, 'deformation', '20');
        assert.deepStrictEqual(asked[1], { format: 'glb', field: 'displacement', step: 3, deformation: 20 });
        // Undeformed: left out, as '--deformation' left out is.
        choose(host, 'deformation', '');
        assert.deepStrictEqual(asked[2], { format: 'glb', field: 'displacement', step: 3 });
        choose(host, 'range', 'allowable');
        assert.deepStrictEqual(asked[3], { format: 'glb', field: 'displacement', step: 3, range: 'allowable' });
    });

    test('only what its type reads is sent', () => {
        const { host, asked } = controls(new TypeReads(NO_STEP));
        choose(host, 'field', 'displacement');
        assert.deepStrictEqual(asked, [{ format: 'glb', field: 'displacement', deformation: 5 }]);
    });

    test('a range given is asked once both its ends are numbers, the low under the high', () => {
        const { host, asked } = controls();
        choose(host, 'range', 'given');
        assert.strictEqual(control(host, 'low').hidden, false);
        // From what the run drew, 0 to 0.5: already a range, so it is asked.
        assert.deepStrictEqual(asked.at(-1)?.range, '0:0.5');
        const before = asked.length;
        control(host, 'high').value = '';
        control(host, 'high').onchange?.();
        assert.strictEqual(asked.length, before, 'half a range is not asked');
        control(host, 'high').value = '-1';
        control(host, 'high').onchange?.();
        assert.strictEqual(asked.length, before, 'a range upside down is not asked');
        control(host, 'high').value = '2.5';
        control(host, 'high').onchange?.();
        assert.strictEqual(asked.at(-1)?.range, '0:2.5');
        assert.strictEqual(rangeOf('given', '1', 'x'), undefined);
        assert.strictEqual(rangeOf('auto', '', ''), 'auto');
    });

    test('"Play" is "Stop" from the moment it is pressed - while the video is drawn, and while it plays (review D8)', () => {
        const { host, view, asked, stops } = controls();
        const play = control(host, 'play');
        assert.strictEqual(play.textContent, 'Play');
        play.onclick?.();
        assert.deepStrictEqual(asked, [{ format: 'webm', field: 'displacement', step: 2, deformation: 5 }]);
        // Still being drawn: "Stop" already, and pressing it stops what is being drawn.
        assert.strictEqual(play.textContent, 'Stop');
        play.onclick?.();
        assert.strictEqual(stops.length, 1);
        assert.strictEqual(play.textContent, 'Play');
        assert.strictEqual(asked.length, 1, 'stopping asks for nothing');
        // Played: "Stop" while it plays, and stopping says so.
        play.onclick?.();
        view.started();
        assert.strictEqual(play.textContent, 'Stop');
        play.onclick?.();
        assert.strictEqual(stops.length, 2);
        assert.strictEqual(play.textContent, 'Play');
        // A video that will not come - taken back, or failed - is "Play" again.
        play.onclick?.();
        view.stopped();
        assert.strictEqual(play.textContent, 'Play');
    });

    test('a section disables every control, saying why, until it is cleared', () => {
        const { host, view } = controls();
        view.block('The result is drawn cut to a section: clear the section to colour it again');
        for (const name of ['field', 'step', 'range', 'low', 'high', 'deformation', 'play']) {
            assert.strictEqual(control(host, name).disabled, true, name);
            assert.match(control(host, name).title, /cut to a section/, name);
        }
        view.block(undefined);
        for (const name of ['field', 'step', 'range', 'deformation', 'play']) {
            assert.strictEqual(control(host, name).disabled, false, name);
        }
    });

    test('what is being drawn is said under the controls, and nothing said is no line', () => {
        const { host, view } = controls();
        const note = host.find('cae-control-note');
        view.say('Colouring it again…');
        assert.strictEqual(note?.textContent, 'Colouring it again…');
        assert.strictEqual(note?.hidden, false);
        view.say(undefined);
        assert.strictEqual(note?.hidden, true);
    });
});
