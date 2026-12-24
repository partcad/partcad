//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Analysis group's Warpage tab: when it is offered and what it says when it
// is not, that looking at it runs nothing, that it lists the faces and edges
// that came out worst first with what each is allowed, and that selecting one
// singles it out on the model.
//
// Like the other panes' suites this runs in the extension host, which has no
// DOM and no WebGL, so it is given the handful of things 'dom.ts' and the pane
// ask of an element, and a stand-in for the bands the model is drawn in.
//

import * as assert from 'assert';

import type * as THREE from 'three';

import { CaeResultView, analysisTabSpecs } from '../../webview/analysis';
import { fadeAllBut } from '../../webview/caeHighlight';
import { CaeDrawAsk } from '../../webview/caeControls';
import { Waiting } from '../../webview/dom';
import {
    ANALYSIS_LEAVES,
    ANALYSIS_TABS,
    DISCIPLINE_TABS,
    DisciplineTabId,
    AnalysisTabId,
    CaeData,
    CaeDrawData,
    CaeListData,
    WarpageFeature,
} from '../../webview/messages';
import { TypeReads } from '../../webview/reads';
import { WarpageView, featureNumbers, featureVerdict } from '../../webview/warpage';

class FakeElement {
    public readonly children: FakeElement[] = [];
    public className = '';
    public textContent = '';
    public title = '';
    public hidden = false;
    public disabled = false;
    public tabIndex = -1;
    public type = '';
    public value = '';
    public checked = false;
    public placeholder = '';
    public spellcheck = true;
    public readonly dataset: Record<string, string> = {};
    public readonly attributes: Record<string, string> = {};
    public readonly classList = {
        add: (...names: string[]) => {
            this.className = [...this.className.split(' ').filter(Boolean), ...names].join(' ');
        },
        toggle: (name: string, on?: boolean) => {
            const names = this.className.split(' ').filter((existing) => existing && existing !== name);
            if (on ?? !this.className.split(' ').includes(name)) {
                names.push(name);
            }
            this.className = names.join(' ');
        },
    };
    private readonly listeners: Record<string, ((event?: unknown) => void)[]> = {};

    constructor(public readonly tagName: string) {}

    public appendChild(child: FakeElement): FakeElement {
        this.children.push(child);
        return child;
    }

    public append(...children: FakeElement[]): void {
        children.forEach((child) => this.appendChild(child));
    }

    public replaceChildren(): void {
        this.children.length = 0;
    }

    public setAttribute(name: string, value: string): void {
        this.attributes[name] = value;
    }

    public addEventListener(name: string, handler: (event?: unknown) => void): void {
        (this.listeners[name] ??= []).push(handler);
    }

    /** Take the focus, as far as 'document.activeElement' says. */
    public focus(): void {
        (globalThis as unknown as { document: { activeElement: unknown } }).document.activeElement = this;
    }

    /** Raise an event the way the user would. */
    public fire(name: string, event?: unknown): void {
        (this.listeners[name] ?? []).forEach((handler) => handler(event));
    }

    /** Everything under this element with this class, in the order it is drawn. */
    public find(className: string): FakeElement[] {
        const found: FakeElement[] = [];
        const walk = (element: FakeElement) => {
            if (element.className.split(' ').includes(className)) {
                found.push(element);
            }
            element.children.forEach(walk);
        };
        this.children.forEach(walk);
        return found;
    }
}

/** What the bands were last told to show, and every feature singled out, in order. */
class FakeResult implements CaeResultView {
    public last: { kind: 'busy' | 'error' | 'render'; text?: string; data?: CaeData } | undefined;
    public renders = 0;
    public readonly highlights: (string | null)[] = [];

    public setBusy(text: Waiting): void {
        this.last = { kind: 'busy', text: typeof text === 'string' ? text : (text.textContent ?? '') };
    }

    public showError(message: string): void {
        this.last = { kind: 'error', text: message };
    }

    public render(data: CaeData): void {
        this.renders += 1;
        this.last = { kind: 'render', data };
    }

    public resize(): void {}

    public highlight(feature: string | null): void {
        this.highlights.push(feature);
    }

    /** As its controls ask, set by the pane. */
    public onDraw: ((ask: CaeDrawAsk) => void) | undefined;
    public onStopDraw: (() => void) | undefined;
    public readonly drawn: (CaeDrawData | string | undefined)[] = [];
    public readonly reads: (TypeReads | undefined)[] = [];

    public showDrawn(_ask: CaeDrawAsk, answer: CaeDrawData | undefined, error?: string): void {
        this.drawn.push(error ?? answer);
    }

    public setReads(reads: TypeReads | undefined): void {
        this.reads.push(reads);
    }
}

const PART = { package: '//shop', kind: 'part' };
const BRACKET = '//shop:bracket-printed';
const DAWN = '//pub/feature/cae/dawn:warpage';
const MINE = '//mine/solver:warpage';

/** What 'cae.list' answers for a part printed on a filament printer, plus the host's defaults. */
function listed(overrides: Partial<CaeListData> = {}): CaeListData {
    return {
        object: BRACKET,
        kind: 'part',
        analyses: {
            fea: [],
            dynamic: [],
            thermal: [],
            cfd: [],
            warpage: [{ name: 'default', implementation: null, features: [], implied: true }],
        },
        errors: {},
        locked: {},
        process: [
            { name: 'material', label: 'Material', value: '//pub/std/manufacturing/material/plastic:pla' },
            { name: 'nozzleTemperature', label: 'Nozzle', value: '210 C' },
            { name: 'bedTemperature', label: 'Bed', value: '60 C' },
            { name: 'chamberTemperature', label: 'Chamber', value: null },
            { name: 'coolingCoefficient', label: 'Cooling', value: '40 W/(m^2*K)' },
        ],
        defaults: { warpage: DAWN },
        ...overrides,
    };
}

/** The same, for a part that is not printed on one. */
function locked(reason = "it is not printed on a filament printer ('manufacturing: fff:')"): CaeListData {
    return listed({
        analyses: { fea: [], dynamic: [], thermal: [], cfd: [], warpage: [] },
        locked: { warpage: reason },
        process: [],
    });
}

function feature(name: string, deviation: number | null, tolerance: number | null = 0.2): WarpageFeature {
    const [kind, index] = name.split(':');
    return {
        feature: name,
        kind,
        label: `${kind === 'face' ? 'Face' : 'Edge'} ${index}`,
        geometry: kind === 'face' ? 'plane' : 'line',
        deviation,
        tolerance,
        within: deviation === null || tolerance === null ? null : deviation <= tolerance,
    };
}

const FEATURES = [feature('edge:7', 0.26), feature('face:3', 0.21), feature('face:1', 0.05)];

/** The run's answer, as 'cae.analyze' gives it. */
function ran(overrides: Partial<CaeData> = {}): CaeData {
    return {
        object: BRACKET,
        analysis: 'warpage',
        scenario: 'default',
        implementation: DAWN,
        filepath: '/tmp/bracket-printed.warpage.glb',
        extension: 'glb',
        content: new TextEncoder().encode('glTF'),
        findings: [
            { severity: 'error', message: 'Edge 7: 0.26 mm, tolerance 0.20 mm', where: 'edge:7' },
            { severity: 'error', message: 'Face 3: 0.21 mm, tolerance 0.20 mm', where: 'face:3' },
        ],
        features: FEATURES,
        tolerance: 0.2,
        summary: '2 of 3 faces and edges are out of tolerance',
        results: [{ name: 'peak_deviation', label: 'Peak deviation', unit: 'mm', value: 0.26 }],
        error: null,
        ...overrides,
    };
}

function pane(): {
    root: FakeElement;
    view: WarpageView;
    result: FakeResult;
    runs: [string, string | undefined, boolean][];
    edits: () => number;
    asks: unknown[][];
} {
    const root = new FakeElement('div');
    const result = new FakeResult();
    const runs: [string, string | undefined, boolean][] = [];
    const asks: unknown[][] = [];
    let edited = 0;
    const view = new WarpageView(
        root as unknown as HTMLElement,
        {
            onRun: (scenario, implementation, stored) => runs.push([scenario, implementation, stored]),
            onEdit: () => (edited += 1),
            onDraw: (...asked) => asks.push(['draw', ...asked]),
            onStopDraw: (...asked) => asks.push(['stop', ...asked]),
            onReads: (...asked) => asks.push(['reads', ...asked]),
        },
        () => result,
    );
    return { root, view, result, runs, edits: () => edited, asks };
}

/** Each row: its mark, its name and its numbers. */
function rows(root: FakeElement): string[][] {
    return root
        .find('cae-item')
        .map((row) => ['cae-mark', 'build-title', 'scenario-chip'].map((part) => row.find(part)[0].textContent));
}

function analyse(root: FakeElement): FakeElement {
    return root.find('cae-run')[0];
}

suite('Digital Thread Warpage tab', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tag: string) => new FakeElement(tag),
        };
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    /** The tab as the strip has it. */
    function tab(message: { package?: string; kind?: string }, list: CaeListData | 'failed' | undefined) {
        const panes = Object.fromEntries(
            [...DISCIPLINE_TABS, ...ANALYSIS_LEAVES].map((id) => [
                id,
                new FakeElement('div') as unknown as HTMLElement,
            ]),
        ) as Record<DisciplineTabId | AnalysisTabId, HTMLElement>;
        return analysisTabSpecs(message, list, panes).find((spec) => spec.id === 'analysis-warpage')!;
    }

    test('it is the last Analysis tab, for a part printed on a filament printer and for no other', () => {
        assert.deepStrictEqual(ANALYSIS_TABS, [
            'analysis-fea',
            'analysis-cfd',
            'analysis-multibody',
            'analysis-warpage',
        ]);
        assert.strictEqual(tab(PART, listed()).label, 'Warpage');
        assert.strictEqual(tab(PART, listed()).disabled, false);

        // Any other says why, in the words the daemon has for it.
        const other = tab(PART, locked());
        assert.strictEqual(other.disabled, true);
        assert.strictEqual(
            other.hint,
            "Only a filament print is analysed for warpage: it is not printed on a filament printer ('manufacturing: fff:')",
        );
        // A section for it opens nothing on a part that is not printed on one.
        const declared = { ...locked(), errors: { warpage: "'warpage:' is for a filament print" } };
        assert.strictEqual(tab(PART, declared).disabled, true);
        // One that is, whose section cannot be read, opens to say so.
        const unreadable = listed({
            analyses: { warpage: [] },
            errors: { warpage: "'warpage:' takes no 'load'" },
        });
        assert.strictEqual(tab(PART, unreadable).disabled, false);

        assert.strictEqual(
            tab({ package: '//shop', kind: 'assembly' }, undefined).hint,
            'Only a part is analysed for warpage',
        );
        assert.strictEqual(tab(PART, undefined).hint, 'Asking PartCAD how this is printed…');
        // A daemon from before there was such an analysis says nothing of it.
        const older = listed({ analyses: { fea: [] }, locked: undefined, process: undefined });
        assert.strictEqual(tab(PART, older).disabled, true);
        assert.match(tab(PART, older).hint ?? '', /update PartCAD/);
    });

    test('looking at it asks what was last answered, once, and runs nothing', () => {
        const { root, view, result, runs } = pane();
        view.setScenarios(listed());
        assert.deepStrictEqual(runs, []);
        view.start();
        view.start();
        assert.deepStrictEqual(runs, [['default', undefined, true]]);

        // Never run as the part stands: it says so, and waits to be told.
        view.showRun('warpage', 'default', { ...ran(), content: null, features: [], findings: [], not_run: true });
        assert.strictEqual(result.last?.kind, 'busy');
        assert.match(result.last?.text ?? '', /Press "Analyse"/);
        assert.strictEqual(view.state().scenarios[0].verdict, null);
        view.start();
        assert.strictEqual(runs.length, 1);

        analyse(root).fire('click');
        assert.deepStrictEqual(runs[1], ['default', undefined, false]);
        assert.strictEqual(analyse(root).disabled, true);
        assert.strictEqual(view.state().scenarios[0].verdict, 'running');
        // Pressed again while it runs, nothing more is started.
        analyse(root).fire('click');
        assert.strictEqual(runs.length, 2);

        view.showRun('warpage', 'default', ran());
        assert.strictEqual(result.last?.kind, 'render');
        assert.strictEqual(analyse(root).disabled, false);
        assert.strictEqual(view.state().scenarios[0].verdict, 'failed');
    });

    test('a run started before "what was last answered" is answered is not ended by it', () => {
        const { root, view, runs } = pane();
        view.setScenarios(listed());
        view.start();
        analyse(root).fire('click');
        assert.strictEqual(runs.length, 2);
        view.showRun('warpage', 'default', { ...ran(), not_run: true });
        assert.strictEqual(view.state().scenarios[0].verdict, 'running');
    });

    test('lists every face and edge, worst first, with how far out it is and what it is allowed', () => {
        const { root, view, result } = pane();
        view.setScenarios(listed());
        view.start();
        view.showRun('warpage', 'default', {
            ...ran(),
            findings: [...ran().findings, { severity: 'error', message: 'not judged: nothing is printed there' }],
        });
        assert.deepStrictEqual(rows(root), [
            ['✗', 'Edge 7', '0.26 / 0.20'],
            ['✗', 'Face 3', '0.21 / 0.20'],
            ['✓', 'Face 1', '0.05 / 0.20'],
        ]);
        assert.strictEqual(root.find('cae-summary')[0].textContent, '2 of 3 faces and edges are out of tolerance');
        assert.strictEqual(root.find('cae-summary')[0].hidden, false);
        // What is a row of the list is not said again under the model.
        assert.deepStrictEqual(
            result.last?.data?.findings.map((finding) => finding.message),
            ['not judged: nothing is printed there'],
        );
    });

    test('selecting a face or an edge singles it out, and selecting it again puts the rest back', () => {
        const { root, view, result } = pane();
        view.setScenarios(listed());
        view.start();
        view.showRun('warpage', 'default', ran());
        const row = (index: number) => root.find('cae-item')[index];
        row(0).fire('click');
        assert.strictEqual(view.state().feature, 'edge:7');
        row(1).fire('click');
        row(1).fire('click');
        assert.deepStrictEqual(result.highlights, ['edge:7', 'face:3', null]);
        assert.strictEqual(view.state().feature, null);
        // The model is drawn once: selecting does not frame it afresh.
        assert.strictEqual(result.renders, 1);
    });

    test('is drawn otherwise by the controls beside it, from what was last answered', () => {
        const { root, view, result, runs, asks } = pane();
        const ask = { format: 'glb', field: 'displacement', deformation: 10 };
        view.setScenarios(listed());
        // Nothing to draw yet: nothing is asked.
        result.onDraw?.(ask);
        assert.deepStrictEqual(asks, []);

        view.start();
        view.showRun('warpage', 'default', ran());
        // What its types read, once, by which the controls are enabled.
        assert.deepStrictEqual(asks.splice(0), [['reads', 'default', undefined]]);
        const reads = new TypeReads(undefined);
        view.setReads('warpage', 'default', undefined, reads);
        assert.deepStrictEqual(result.reads, [undefined, reads]);

        // One surface is drawn, with no face or edge of its own: none is left selected.
        root.find('cae-item')[0].fire('click');
        result.onDraw?.(ask);
        assert.deepStrictEqual(asks.splice(0), [['draw', 'default', undefined, ask]]);
        assert.deepStrictEqual(result.highlights, ['edge:7', null]);
        assert.strictEqual(view.state().feature, null);

        const answer = { exports: [], failed: [] } as unknown as CaeDrawData;
        view.showDrawn('warpage', 'default', undefined, undefined, ask, answer);
        view.showDrawn('warpage', 'default', undefined, undefined, ask, undefined, 'it has not been analysed yet');
        // Of another implementation than the one on screen: drawn over nothing.
        view.showDrawn('warpage', 'default', MINE, undefined, ask, answer);
        assert.deepStrictEqual(result.drawn, [answer, 'it has not been analysed yet']);

        result.onStopDraw?.();
        assert.deepStrictEqual(asks, [['stop', 'default', undefined]]);
        // None of it ran the analysis: only what it last answered was asked for.
        assert.deepStrictEqual(runs, [['default', undefined, true]]);
    });

    test('says how the part is printed and what is not stated, and "Edit" opens where', () => {
        const { root, view, edits } = pane();
        view.setScenarios(listed());
        const process = root.find('cae-process')[0];
        assert.strictEqual(process.hidden, false);
        assert.deepStrictEqual(
            process
                .find('cae-process-figure')
                .map((figure) => figure.children.map((child) => child.textContent).join(' ')),
            [
                'Material: //pub/std/manufacturing/material/plastic:pla',
                'Nozzle: 210 °C',
                'Bed: 60 °C',
                'Chamber: not stated',
                'Cooling: 40 W/(m²·K)',
            ],
        );
        process.find('cae-process-edit')[0].fire('click');
        assert.strictEqual(edits(), 1);
        // The tab has no field for any of it: the solver is the one thing chosen here.
        assert.strictEqual(root.find('package-picker').length, 1);
    });

    test("a run that could not be made says what is missing, in the model's place", () => {
        const { root, view, result } = pane();
        view.setScenarios(listed());
        view.start();
        const error = "the chamber temperature is not stated: 'manufacturing: fff: chamberTemperature:'";
        view.showRun('warpage', 'default', { ...ran(), content: null, features: undefined, findings: [], error });
        assert.deepStrictEqual(result.last, { kind: 'error', text: error });
        assert.deepStrictEqual(rows(root), []);
        assert.strictEqual(view.state().scenarios[0].verdict, 'error');
    });

    test('another implementation is asked what it last answered, and is run only by "Analyse"', () => {
        const { root, view, runs } = pane();
        view.setScenarios(listed());
        view.start();
        view.showRun('warpage', 'default', ran());
        const field = root.find('cae-implementation')[0];
        field.value = MINE;
        field.fire('blur');
        assert.deepStrictEqual(runs[1], ['default', MINE, true]);
        assert.deepStrictEqual(rows(root), []);
        view.showRun('warpage', 'default', { ...ran(), not_run: true }, MINE);
        analyse(root).fire('click');
        assert.deepStrictEqual(runs[2], ['default', MINE, false]);
        // The first one's answer is kept, and is there to go back to.
        field.value = DAWN;
        field.fire('blur');
        assert.strictEqual(rows(root).length, 3);
        assert.strictEqual(runs.length, 3);
    });

    test('what was last answered does not end a run started before it came', () => {
        const { root, view, runs } = pane();
        const isRunning = () => analyse(root).disabled;
        for (const late of [
            () => view.showRun('warpage', 'default', ran(), undefined, undefined, true),
            () => view.showRunError('warpage', 'default', 'no answer', undefined, undefined, true),
        ]) {
            view.setBusy('');
            view.setScenarios(listed());
            view.start();
            analyse(root).fire('click');
            assert.strictEqual(isRunning(), true);
            late();
            assert.strictEqual(isRunning(), true);
            assert.deepStrictEqual(rows(root), []);
            view.showRun('warpage', 'default', ran());
            assert.strictEqual(isRunning(), false);
            assert.strictEqual(rows(root).length, 3);
        }
        assert.deepStrictEqual(
            runs.map(([, , stored]) => stored),
            [true, false, true, false],
        );
    });

    test('a run taken back before it was answered is said to be running no more, and "Analyse" runs it again', () => {
        const { root, view, result, runs } = pane();
        view.setScenarios(listed());
        view.start();
        // The question about the last run, taken back: not asking any more.
        view.stopped('warpage', 'default', undefined, undefined, true);
        assert.doesNotMatch(String(result.last?.text ?? ''), /Asking PartCAD/);
        assert.strictEqual(view.state().scenarios[0].verdict, null);

        analyse(root).fire('click');
        assert.strictEqual(analyse(root).disabled, true);
        // A question about the last run taken back once a run was started is not the run.
        view.stopped('warpage', 'default', undefined, undefined, true);
        assert.strictEqual(analyse(root).disabled, true);
        assert.strictEqual(view.state().scenarios[0].verdict, 'running');

        // The run itself, taken back: it is not running, and can be run again.
        view.stopped('warpage', 'default', undefined, undefined, false);
        assert.strictEqual(analyse(root).disabled, false);
        assert.strictEqual(view.state().scenarios[0].verdict, null);
        assert.doesNotMatch(String(result.last?.text ?? ''), /Running the analysis/);
        analyse(root).fire('click');
        assert.deepStrictEqual(
            runs.map(([, , stored]) => stored),
            [true, false, false],
        );
    });

    test('a result is not offered to be cut', () => {
        const { view } = pane();
        view.setScenarios(listed());
        assert.strictEqual(view.sectionable, undefined);
        view.start();
        view.showRun('warpage', 'default', ran());
        assert.strictEqual(view.sectionable, false);
        assert.match(view.uncut ?? '', /no inside to cut/);
    });

    test('another part starts over', () => {
        const { root, view, runs } = pane();
        view.setScenarios(listed());
        view.start();
        view.showRun('warpage', 'default', ran());
        view.setBusy('Nothing to analyse.');
        assert.deepStrictEqual(rows(root), []);
        assert.strictEqual(root.find('cae-process')[0].hidden, true);
        view.setScenarios(locked());
        view.start();
        assert.strictEqual(runs.length, 1);
        assert.deepStrictEqual(view.state(), { selected: null, scenarios: [], feature: null });
    });

    test('a feature that is out never reads as if it were not', () => {
        assert.strictEqual(featureNumbers(feature('face:1', 0.2004)), '0.2004 / 0.20');
        assert.strictEqual(featureNumbers(feature('face:1', 0.002)), '0.002 / 0.20');
        assert.strictEqual(featureNumbers(feature('face:1', 0)), '0.00 / 0.20');
        assert.strictEqual(featureNumbers(feature('face:1', 0.26, null)), '0.26 mm');
        assert.strictEqual(featureNumbers(feature('face:1', null)), '– / 0.20');
        assert.strictEqual(featureVerdict(feature('face:1', 0.26, null)).mark, '?');
        assert.match(featureVerdict(feature('face:1', null)).label, /nothing is printed there/);
    });

    test('singling a feature out fades the others and leaves every colour as it is', () => {
        // As three makes them of a glTF: the ':' is taken out of a node's name, and kept in 'userData'.
        const mesh = (name: string) => ({
            isMesh: true,
            userData: { name },
            parent: null,
            material: { transparent: false, opacity: 1, depthWrite: true, needsUpdate: false },
        });
        const meshes = [mesh('face:1'), mesh('face:3'), mesh('edge:7')];
        const scene = {
            traverse: (visit: (node: unknown) => void) => meshes.forEach(visit),
        } as unknown as THREE.Object3D;
        const faded = () => meshes.map(({ material }) => material.transparent);

        fadeAllBut(scene, 'face:3');
        assert.deepStrictEqual(faded(), [true, false, true]);
        assert.ok(meshes[0].material.opacity < 0.5);
        assert.strictEqual(meshes[0].material.depthWrite, false);
        assert.strictEqual(meshes[1].material.opacity, 1);
        fadeAllBut(scene, 'edge:7');
        assert.deepStrictEqual(faded(), [true, true, false]);
        fadeAllBut(scene, null);
        assert.deepStrictEqual(faded(), [false, false, false]);
        assert.ok(meshes.every(({ material }) => material.opacity === 1 && material.depthWrite));
        // A name this model does not have hides nothing.
        fadeAllBut(scene, 'face:99');
        assert.deepStrictEqual(faded(), [false, false, false]);
    });

    test('a result that is see-through to begin with is left so, and is so again afterwards', () => {
        const glass = { transparent: true, opacity: 0.4, depthWrite: false, needsUpdate: false };
        const meshes = ['face:1', 'face:3'].map((name) => ({
            isMesh: true,
            userData: { name },
            parent: null,
            material: { ...glass },
        }));
        const scene = {
            traverse: (visit: (node: unknown) => void) => meshes.forEach(visit),
        } as unknown as THREE.Object3D;
        fadeAllBut(scene, null);
        assert.deepStrictEqual(meshes[0].material, glass);
        fadeAllBut(scene, 'face:3');
        assert.ok(meshes[0].material.opacity < 0.4);
        assert.deepStrictEqual(meshes[1].material, glass);
        fadeAllBut(scene, null);
        assert.deepStrictEqual(meshes[0].material, { ...glass, needsUpdate: true });
    });
});
