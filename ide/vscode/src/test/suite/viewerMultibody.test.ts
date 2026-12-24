//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Qualification's Multibody tab: a run judged. The criteria with what each came
// to, the state it ended in coloured by the criteria that read it, and the scene
// as it left it - what 'viewerSimulation.test.ts' is for the tab that plays one.
//

import * as assert from 'assert';

import { CriterionData, SimulationListData, SimulationRunData } from '../../webview/messages';
import { SimulationView } from '../../webview/simulation';
import {
    Judged,
    endlessJoints,
    jointEnds,
    judgeBodies,
    pathSteps,
    posedBodies,
    stateRows,
} from '../../webview/stateView';

/** As much of the DOM as the pane draws with. */
class FakeElement {
    public textContent = '';
    public className = '';
    public hidden = false;
    public disabled = false;
    public title = '';
    public type = '';
    public value = '';
    public readonly children: FakeElement[] = [];
    public readonly dataset: Record<string, string> = {};
    public readonly attributes: Record<string, string> = {};
    public readonly style = { setProperty: () => undefined };
    public readonly classList = {
        add: (...names: string[]) => {
            this.className = [...this.names(), ...names].join(' ');
        },
        remove: (...names: string[]) => {
            this.className = this.names()
                .filter((name) => !names.includes(name))
                .join(' ');
        },
        toggle: (name: string, on?: boolean) => {
            const rest = this.names().filter((existing) => existing !== name);
            this.className = ((on ?? !this.names().includes(name)) ? [...rest, name] : rest).join(' ');
        },
    };
    private readonly listeners: Record<string, ((event?: unknown) => void)[]> = {};

    constructor(public readonly tagName: string) {}

    private names(): string[] {
        return this.className.split(' ').filter(Boolean);
    }
    public get firstChild(): FakeElement | undefined {
        return this.children[0];
    }
    public appendChild(child: FakeElement): FakeElement {
        this.children.push(child);
        return child;
    }
    public append(...children: FakeElement[]): void {
        this.children.push(...children);
    }
    public insertBefore(child: FakeElement, before: FakeElement | undefined): void {
        this.children.splice(before === undefined ? this.children.length : this.children.indexOf(before), 0, child);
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
    public fire(name: string): void {
        (this.listeners[name] ?? []).forEach((handler) => handler());
    }
    public remove(): void {}
    public getBoundingClientRect(): { left: number; top: number } {
        return { left: 0, top: 0 };
    }
    public find(name: string): FakeElement[] {
        return this.children.flatMap((child) => [
            ...(child.names().includes(name) ? [child] : []),
            ...child.find(name),
        ]);
    }
    public text(): string {
        return this.textContent + this.children.map((child) => child.text()).join('');
    }
}

const AFTER = {
    time: 10,
    bodies: {
        top: { pos: [29.7, 0, 9.8], quat: [1, 0, 0, 0], loads: [{ kind: 'joint', joint: 'hinge' }] },
        'base/leg.1': { pos: [0, 0, 5], quat: [1, 0, 0, 0], loads: [{ kind: 'joint', joint: 'hinge' }] },
        floor: { pos: [0, 0, 0] },
    },
    joints: { hinge: { pos: 12 } },
};

function criterion(name: string, holds: boolean, ...reads: string[]): CriterionData {
    return { name, expression: `${name} expression`, holds, reads };
}

const FELL = criterion('stays-up', false, 'after.bodies.top.pos[2]');
const LEG = criterion('leg-still', true, 'after.bodies["base/leg.1"].pos', 'before.bodies["base/leg.1"].pos');

const LIST: SimulationListData = {
    object: '//p:stack',
    kind: 'scene',
    simulations: [
        { name: 'stands', desc: 'It stands', simulation: 'sim-mujoco:mujoco', validation: 'x' },
        { name: 'slides', simulation: 'sim-mujoco:mujoco' },
    ],
};

function ran(criteria: CriterionData[] | undefined, after: unknown = AFTER, error?: string): SimulationRunData {
    const holds = (criteria ?? []).every((each) => each.holds);
    return {
        total: 1,
        failed: 0,
        ok: holds,
        simulations: [
            {
                object: LIST.object,
                simulation: 'stands',
                validation: 'all of it',
                passed: error ? null : holds,
                error: error ?? null,
                ...(criteria === undefined ? {} : { verdict: { holds, criteria } }),
                result: error ? {} : { before: AFTER, after },
                images: {
                    before: { filename: 'b.png', extension: 'png', content: new Uint8Array([1]) },
                    after: { filename: 'a.png', extension: 'png', content: new Uint8Array([2]) },
                },
            },
        ],
    };
}

interface Stage {
    glb: Uint8Array;
    tints: Record<string, Judged>[];
    disposed: boolean;
}

function pane(): {
    root: FakeElement;
    view: SimulationView;
    runs: (string | undefined)[][];
    asked: string[];
    stages: Stage[];
} {
    const root = new FakeElement('div');
    const runs: (string | undefined)[][] = [];
    const asked: string[] = [];
    const stages: Stage[] = [];
    const view = new SimulationView(
        root as unknown as HTMLElement,
        {
            onRun: (scenario, plugin) => runs.push([scenario, plugin]),
            onStage: (scenario) => asked.push(scenario),
            stage: (glb, bodies) => {
                const stage: Stage = { glb, tints: [Object.fromEntries(bodies)], disposed: false };
                stages.push(stage);
                const element = new FakeElement('div');
                element.className = 'fake-stage';
                return {
                    element: element as unknown as HTMLElement,
                    tint: (again) => stage.tints.push(Object.fromEntries(again)),
                    dispose: () => {
                        stage.disposed = true;
                    },
                };
            },
        },
        'qualification',
    );
    view.setScenarios(LIST);
    view.start();
    return { root, view, runs, asked, stages };
}

/** The rows of the state on screen: what each says and what it is coloured. */
function rows(root: FakeElement): [string, string][] {
    return root
        .find('state-row')
        .map((row) => [
            row.find('state-text')[0].textContent,
            row.className.replace(/state-row|state-end/g, '').trim(),
        ]);
}

function tab(root: FakeElement, show: string): FakeElement {
    return root
        .find('simulation-judged-tabs')[0]
        .find('tab')
        .find((each) => each.dataset.show === show)!;
}

suite('What the criteria decided by', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (name: string) => new FakeElement(name),
        };
    });
    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test('a path is read as PartCAD writes one, whatever a body is called', () => {
        assert.deepStrictEqual(pathSteps('after.bodies.block.pos[2]'), ['after', 'bodies', 'block', 'pos', '2']);
        assert.deepStrictEqual(pathSteps('after.bodies["base/leg.1"].pos'), ['after', 'bodies', 'base/leg.1', 'pos']);
        assert.deepStrictEqual(pathSteps('after.bodies["a \\"b\\"[1]"]'), ['after', 'bodies', 'a "b"[1]']);
        assert.deepStrictEqual(pathSteps('mass'), ['mass']);
    });

    test('a body is coloured by every criterion that read it, wherever in a run it read it', () => {
        const bodies = posedBodies(AFTER);
        assert.deepStrictEqual(bodies, ['top', 'base/leg.1', 'floor']);
        const judged = (...criteria: CriterionData[]) =>
            Object.fromEntries(judgeBodies(criteria, bodies, jointEnds(AFTER)));
        assert.deepStrictEqual(judged(FELL, LEG), { top: 'fails', 'base/leg.1': 'holds', floor: undefined });
        // One that does not hold outweighs one that does.
        assert.strictEqual(judged(FELL, criterion('there', true, 'after.bodies.top.quat')).top, 'fails');
        // A sample is a reading; a fact about the object, or a joint of others, is of no body.
        assert.strictEqual(judged(criterion('s', true, 'result.samples[3].bodies.floor.pos')).floor, 'holds');
        assert.deepStrictEqual(judged(criterion('m', true, 'mass')), {
            top: undefined,
            'base/leg.1': undefined,
            floor: undefined,
        });
        // The ends of a joint, for a criterion that reads the joint.
        assert.deepStrictEqual(judged(criterion('j', false, 'after.joints.hinge.pos')), {
            top: 'fails',
            'base/leg.1': 'fails',
            floor: undefined,
        });
        // Every body, for one that read them all.
        assert.deepStrictEqual(Object.values(judged(criterion('all', true, 'before.bodies'))), [
            'holds',
            'holds',
            'holds',
        ]);
    });

    test('a state is a row a line, a vector one line, coloured by what read it or what holds it', () => {
        const host = new FakeElement('div');
        host.appendChild(stateRows(AFTER, 'after', [FELL, LEG]) as unknown as FakeElement);
        const said = new Map(rows(host));
        assert.strictEqual(said.get('"time": 10,'), '');
        assert.strictEqual(said.get('"pos": [29.7, 0, 9.8],'), 'state-fails');
        assert.strictEqual(said.get('"pos": [0, 0, 5],'), 'state-holds');
        assert.strictEqual(said.get('"pos": [0, 0, 0]'), '');
        // What is deep is folded, and says it holds more; an open container is not coloured by what is in it.
        assert.strictEqual(said.get('"loads": [ … ]'), '');
        assert.strictEqual(said.get('"bodies": {'), '');
        // A criterion about all of them colours the container and everything in it.
        const all = new FakeElement('div');
        all.appendChild(stateRows(AFTER, 'after', [criterion('all', true, 'after.bodies')]) as unknown as FakeElement);
        const covered = new Map(rows(all));
        assert.strictEqual(covered.get('"bodies": {'), 'state-holds');
        assert.strictEqual(covered.get('"quat": [1, 0, 0, 0],'), 'state-holds');
        assert.strictEqual(covered.get('"joints": {'), '');
    });
});

suite('Digital Thread Qualification > Multibody tab', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (name: string) => new FakeElement(name),
        };
    });
    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test('it judges with the engine the scenario names: nothing to choose, "Run again" and no Save', () => {
        const { root, runs } = pane();
        assert.deepStrictEqual(runs, [['stands', undefined]]);
        assert.strictEqual(root.find('simulation-run')[0].textContent, 'Run again');
        assert.strictEqual(root.find('simulation-save')[0].hidden, true);
        assert.strictEqual(root.find('simulation-details').length, 0);
    });

    test('2D is the picture after, the criteria each with what it came to, and the state coloured by them', () => {
        const { root, view } = pane();
        view.showRun('stands', ran([FELL, LEG]));
        assert.strictEqual(view.judged, '2d');
        assert.deepStrictEqual(
            root.find('simulation-figure').map((figure) => figure.text()),
            ['After'],
        );
        assert.deepStrictEqual(
            root.find('criterion').map((row) => [row.dataset.criterion, row.find('criterion-mark')[0].textContent]),
            [
                ['stays-up', '✗'],
                ['leg-still', '✓'],
            ],
        );
        assert.strictEqual(new Map(rows(root)).get('"pos": [29.7, 0, 9.8],'), 'state-fails');
    });

    test('a criterion chosen singles out what it read, and chosen again nothing', () => {
        const { root, view } = pane();
        view.showRun('stands', ran([FELL, LEG]));
        root.find('criterion')[1].fire('click');
        const said = new Map(rows(root));
        assert.strictEqual(said.get('"pos": [0, 0, 5],'), 'state-holds');
        assert.strictEqual(said.get('"pos": [29.7, 0, 9.8],'), 'state-fails state-faded');
        assert.strictEqual(said.get('"time": 10,'), 'state-faded');
        assert.strictEqual(root.find('criterion')[1].attributes['aria-selected'], 'true');
        assert.strictEqual(view.state().criterion, 'leg-still');
        root.find('criterion')[1].fire('click');
        assert.strictEqual(new Map(rows(root)).get('"time": 10,'), '');
    });

    test('a container folds and opens, and stays as it was left', () => {
        const { root, view } = pane();
        view.showRun('stands', ran([LEG]));
        const texts = () => rows(root).map(([text]) => text);
        assert.ok(!texts().some((text) => text.includes('"kind"')));
        const loads = root.find('state-row').find((row) => row.text().includes('"loads"'))!;
        loads.find('state-fold')[0].fire('click');
        assert.ok(texts().includes('"kind": "joint",'));
        // Drawn again - another answer, a criterion chosen - it is still open.
        root.find('criterion')[0].fire('click');
        assert.ok(texts().includes('"kind": "joint",'));
    });

    test('3D is the scene as the run left it: asked once, its bodies coloured, and again without another', () => {
        const { root, view, asked, stages } = pane();
        view.showRun('stands', ran([FELL, LEG]));
        assert.deepStrictEqual(asked, []);
        tab(root, '3d').fire('click');
        assert.deepStrictEqual(asked, ['stands']);
        assert.match(root.text(), /Drawing the scene as the run left it/);
        assert.strictEqual(view.state().shows, '3d');
        view.showStage('stands', undefined, new Uint8Array([7]));
        assert.deepStrictEqual(stages[0].tints, [{ top: 'fails', 'base/leg.1': 'holds', floor: undefined }]);
        assert.strictEqual(root.find('fake-stage').length, 1);
        // Another criterion: the same stage, coloured by it alone.
        root.find('criterion')[1].fire('click');
        assert.strictEqual(stages.length, 1);
        assert.deepStrictEqual(stages[0].tints[1], { top: undefined, 'base/leg.1': 'holds', floor: undefined });
        assert.strictEqual(stages[0].disposed, false);
        assert.strictEqual(root.find('fake-stage').length, 1);
        // Back to 2D ends it, and 3D again asks for no other scene.
        tab(root, '2d').fire('click');
        assert.strictEqual(stages[0].disposed, true);
        tab(root, '3d').fire('click');
        assert.deepStrictEqual(asked, ['stands']);
        assert.strictEqual(stages.length, 2);
        // The choice is kept for the next scenario, and a run afresh is a scene afresh.
        assert.strictEqual(view.judged, '3d');
        root.find('simulation-run')[0].fire('click');
        view.showRun('stands', ran([FELL]));
        assert.deepStrictEqual(asked, ['stands', 'stands']);
        view.showStage('stands', undefined, undefined, 'PartCAD could not draw it');
        assert.match(root.text(), /PartCAD could not draw it/);
    });

    test('a joint whose bodies the engine does not name colours none, and 3D says so', () => {
        const bent = criterion('bends', false, 'after.joints.hinge.pos');
        // As Gazebo reports it: where the bodies are and what the joint reads, and no loads.
        const { hinge } = AFTER.joints;
        const bare = { time: 10, bodies: { top: { pos: [0, 0, 9] }, base: { pos: [0, 0, 5] } }, joints: { hinge } };
        assert.deepStrictEqual(endlessJoints([bent, FELL], jointEnds(bare)), ['hinge']);
        assert.deepStrictEqual(endlessJoints([bent, FELL], jointEnds(AFTER)), []);

        const { root, view, stages } = pane();
        view.showRun('stands', ran([bent], bare));
        // Its rows are coloured all the same: what was read is known.
        assert.match(root.text(), /hinge/);
        tab(root, '3d').fire('click');
        view.showStage('stands', undefined, new Uint8Array([7]));
        assert.deepStrictEqual(stages[0].tints, [{ top: undefined, base: undefined }]);
        assert.match(root.text(), /No body is coloured for the joint hinge: nothing this engine reports says which/);
        // Of an engine that names them there is nothing to say.
        view.showRun('stands', ran([bent]));
        view.showStage('stands', undefined, new Uint8Array([8]));
        assert.doesNotMatch(root.text(), /No body is coloured/);
    });

    test('3D is not offered where the state says where no body is, and says so', () => {
        const { root, view, asked } = pane();
        view.showRun('stands', ran([FELL], { time: 1, bodies: { top: { mass: 1 } } }));
        assert.strictEqual(tab(root, '3d').disabled, true);
        assert.match(tab(root, '3d').title, /says where no body is/);
        tab(root, '3d').fire('click');
        assert.deepStrictEqual(asked, []);
        // Nor of a run that did not run, which is said.
        view.showRun('stands', ran([], undefined, 'no engine'));
        assert.match(root.find('error')[0].textContent, /no engine/);
        assert.strictEqual(tab(root, '3d').disabled, true);
    });

    test('a scenario that states no criteria passes nothing, and says so', () => {
        const { root, view } = pane();
        view.showRun('stands', ran([]));
        assert.match(root.text(), /states no criteria/);
        assert.strictEqual(root.find('criterion').length, 0);
        assert.ok(rows(root).every(([, colour]) => colour === ''));
    });

    test("a PartCAD that judges a 'validation:' whole is shown its one verdict, with nothing coloured", () => {
        const { root, view } = pane();
        view.showRun('stands', ran(undefined));
        assert.deepStrictEqual(
            root.find('criterion-text').map((text) => text.textContent),
            ['all of it'],
        );
        assert.strictEqual(root.find('criterion-holds').length, 1);
        assert.ok(rows(root).every(([, colour]) => colour === ''));
    });
});
