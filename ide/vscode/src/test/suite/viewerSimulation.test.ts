//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Qualification group's Multibody tab: which simulation is on screen, when one
// is run, which side of the arrow each picture is on, and that a run with a
// video is played -- the pictures its still -- by the player the panel hands in.
//
// The pane runs in the webview and this suite in the extension host, which has
// no DOM, so it is given the handful of things 'dom.ts' and the pane ask of an
// element. The pictures are not decoded here; what is pinned is that the first
// simulation is the one selected, that each is run once for an object however
// often it is looked at, and that "before" is always on the left -- named by a
// Blob URL of the bytes the host posted, which Node resolves as a browser would.
//

// The daemon's keys are its own spelling ('video_size'), not this file's.
/* eslint-disable @typescript-eslint/naming-convention */

import * as assert from 'assert';
import { resolveObjectURL } from 'buffer';
import * as fs from 'fs';
import * as path from 'path';

import {
    SIMULATION_PLUGINS,
    SimulationImage,
    SimulationListData,
    SimulationRunData,
    pathTo,
} from '../../webview/messages';
import { FormatsAnswer, TypeReads } from '../../webview/reads';
import {
    SimulationPlayer,
    SimulationStill,
    SimulationView,
    pluginChoices,
    posedTime,
    prettyJson,
    runTime,
    watchRate,
    watchSize,
} from '../../webview/simulation';

class FakeElement {
    public readonly children: FakeElement[] = [];
    public className = '';
    public textContent = '';
    public title = '';
    public hidden = false;
    public disabled = false;
    public tabIndex = -1;
    public type = '';
    public src = '';
    public alt = '';
    public value = '';
    public min = '';
    public max = '';
    public step = '';
    public selected = false;
    public draggable = true;
    public muted = false;
    public autoplay = false;
    public controls = false;
    public currentTime = 0;
    public readonly style: Record<string, string> = {};
    public readonly dataset: Record<string, string> = {};
    public readonly attributes: Record<string, string> = {};
    public readonly classList = {
        add: (...names: string[]) => {
            this.className = [...this.className.split(' ').filter(Boolean), ...names].join(' ');
        },
        remove: (...names: string[]) => {
            this.className = this.className
                .split(' ')
                .filter((existing) => existing && !names.includes(existing))
                .join(' ');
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

    /** Raise an event the way the user would, with what the browser would say of it. */
    public fire(name: string, event?: unknown): void {
        (this.listeners[name] ?? []).forEach((handler) => handler(event));
    }

    public remove(): void {
        this.removed = true;
    }

    public removed = false;

    public getBoundingClientRect(): { left: number; top: number } {
        return { left: 0, top: 0 };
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

    public text(): string {
        return this.textContent + this.children.map((child) => child.text()).join('');
    }
}

const LIST: SimulationListData = {
    object: '//examples/feature_simulate:unstable',
    kind: 'assembly',
    simulations: [
        { name: 'falls', desc: 'The top block topples off', simulation: 'sim-mujoco:mujoco', validation: 'True' },
        { name: 'falls_in_gazebo', desc: 'The same, in Gazebo', simulation: 'sim-gazebo:gazebo' },
    ],
};

/** An answer the daemon gave, as it gave it ('src/test/fixtures/daemon/README.md' says how each was recorded). */
function recorded<T>(name: string): T {
    const file = path.join(__dirname, '..', '..', '..', 'src', 'test', 'fixtures', 'daemon', name);
    return JSON.parse(fs.readFileSync(file, 'utf8')) as T;
}

const BEFORE = { time: 0, bodies: { top: { pos: [18, 0, 30] } } };
const AFTER = { time: 10, bodies: { top: { pos: [29.7, 0, 9.8] } } };

function bytes(text: string): Uint8Array {
    return new TextEncoder().encode(text);
}

/** What a Blob URL the pane made names: its media type and its bytes, as text. */
async function blobAt(url: string): Promise<{ type: string; text: string }> {
    const blob = resolveObjectURL(url);
    assert.ok(blob, `${url} names nothing`);
    return { type: blob.type, text: await blob.text() };
}

/** What 'output.formats' answers of a run whose pictures PartCAD draws from its poses: a viewpoint among them. */
const DRAWN_READS: FormatsAnswer = {
    formats: [{ name: 'png', type: 'png', package: '//builtin/render', verb: 'render', reads: ['camera', 'moment'] }],
    groups: { camera: ['viewport_origin', 'viewport_up', 'turn'], moment: ['at', 'from', 'to'] },
};

/** And of a run PartCAD draws, with its animated glTF listed. */
const WITH_GLB: FormatsAnswer = {
    ...DRAWN_READS,
    formats: [
        ...(DRAWN_READS.formats ?? []),
        { name: 'glb', type: 'glb', package: '//builtin/render', verb: 'render', reads: ['from', 'to'] },
    ],
};

/** And with its video PartCAD draws as the poses land: a run watched as it happens. */
const WATCHABLE: FormatsAnswer = {
    ...WITH_GLB,
    formats: [
        ...(WITH_GLB.formats ?? []),
        { name: 'webm', type: 'webm', package: '//builtin/render', verb: 'render', reads: ['camera', 'from', 'to'] },
    ],
};

/** PartCAD's PNG of a run, as 'output.formats' lists it. */
const PNG = { name: 'png', type: 'png', package: '//builtin/render', verb: 'render' };

/** And of a run its plugin recorded, whose pictures are picked from the recording: no viewpoint. */
const RECORDED_READS: FormatsAnswer = {
    formats: [{ name: 'png', type: 'png', package: '//builtin/render', verb: 'render', reads: ['moment'] }],
    groups: DRAWN_READS.groups,
};

const RECORDING: SimulationImage = { filename: 'video.webm', extension: 'webm', content: bytes('WEBM') };

function filmed(name: string, passed: boolean | null): SimulationRunData {
    const data = ran(name, passed);
    data.simulations[0].video = '/daemon/state/simulate/abc/video.webm';
    data.simulations[0].recording = RECORDING;
    return data;
}

/** The verdict of a run asked alone, after a watch ('pictures' false): neither pictures nor a video in it. */
function verdictAlone(name: string, passed: boolean | null): SimulationRunData {
    const data = ran(name, passed, false);
    delete data.simulations[0].images;
    return data;
}

function ran(name: string, passed: boolean | null, images = true, error?: string): SimulationRunData {
    return {
        total: 1,
        failed: passed === false || error ? 1 : 0,
        ok: passed !== false && !error,
        simulations: [
            {
                object: LIST.object,
                simulation: name,
                passed,
                error: error ?? null,
                result: error ? {} : { before: BEFORE, after: AFTER },
                images: images
                    ? {
                          before: { filename: 'snapshot-before.png', extension: 'png', content: bytes('BEFORE') },
                          after: { filename: 'snapshot-after.png', extension: 'png', content: bytes('AFTER') },
                      }
                    : undefined,
            },
        ],
    };
}

/** A player the way the panel hands one in, which says what it was asked to play and whether it was stopped. */
interface FakePlayer {
    recording: SimulationImage;
    still: SimulationStill;
    element: FakeElement;
    disposed: boolean;
}

function pane(withPlayer = false): {
    root: FakeElement;
    view: SimulationView;
    runs: string[];
    plugins: (string | undefined)[];
    players: FakePlayer[];
} {
    const root = new FakeElement('div');
    const runs: string[] = [];
    const plugins: (string | undefined)[] = [];
    const players: FakePlayer[] = [];
    const view = new SimulationView(root as unknown as HTMLElement, {
        onRun: (scenario, plugin) => {
            runs.push(scenario);
            plugins.push(plugin);
        },
        player: withPlayer
            ? (recording, still): SimulationPlayer => {
                  const element = new FakeElement('div');
                  element.className = 'fake-player';
                  const player: FakePlayer = { recording, still, element, disposed: false };
                  players.push(player);
                  return {
                      element: element as unknown as HTMLElement,
                      dispose: () => {
                          player.disposed = true;
                      },
                  };
              }
            : undefined,
    });
    return { root, view, runs, plugins, players };
}

const MUJOCO = '//pub/feature/simulate/mujoco:mujoco';
const GAZEBO = '//pub/feature/simulate/gazebo:gazebo';

/** The "Simulated by" field of the page on screen: a combo box ('packagePicker.ts'). */
function pluginSelect(root: FakeElement): FakeElement {
    return root.find('simulation-plugin')[0];
}

/** The quick choices "Simulated by" offers, in order. */
function offered(root: FakeElement): string[] {
    return root.find('package-picker-option').map((option) => option.find('package-picker-value')[0].textContent);
}

/** Name another plugin, the way the user would: typed into the field, and the field left. */
function choose(root: FakeElement, plugin: string): void {
    const field = pluginSelect(root);
    field.value = plugin;
    field.fire('blur');
}

function rows(root: FakeElement): FakeElement[] {
    return root.find('simulation-item');
}

/** The symbol before a simulation's name in the list. */
function mark(row: FakeElement): FakeElement {
    return row.find('simulation-mark')[0];
}

/** The titles of the folded views under the pictures, by what they show. */
function detailTitle(root: FakeElement, detail: string): FakeElement {
    const title = root.find('simulation-detail-tab').find((tab) => tab.dataset.detail === detail);
    assert.ok(title, `no '${detail}' title`);
    return title;
}

suite('Digital Thread Analysis > Multibody tab', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tag: string) => new FakeElement(tag),
        };
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test("a watch is asked at its pane's size and at no more frames a second than are drawn there (review H5)", () => {
        // As wide as the pane, sixteen by nine, even each way; no wider than
        // the video types' own size and no narrower than a size words read at.
        assert.strictEqual(watchSize(640), '640x360');
        assert.strictEqual(watchSize(961), '960x540');
        assert.strictEqual(watchSize(3000), '1280x720');
        assert.strictEqual(watchSize(100), '320x180');
        assert.strictEqual(watchSize(0), '640x360');
        assert.strictEqual(watchSize(Number.NaN), '640x360');
        for (const width of [320, 333, 641, 799, 1000, 1280]) {
            const [w, h] = watchSize(width).split('x').map(Number);
            assert.ok(w % 2 === 0 && h % 2 === 0, `${width}: ${w}x${h}`);
        }
        // Four fifths of what four painting threads drew there: 6.8 frames a
        // second at 1280x720, 10.3 at 960x540, 17.7 at 640x360.
        assert.strictEqual(watchRate(1280, 720), 5);
        assert.strictEqual(watchRate(960, 540), 8);
        assert.strictEqual(watchRate(640, 360), 14);
        // Never more than a feed hands over, and never fewer than a run is seen to move at.
        assert.strictEqual(watchRate(16, 9), 25);
        assert.strictEqual(watchRate(8000, 4500), 4);
        // The narrower the pane, the more of the run's frames are drawn.
        assert.ok(watchRate(320, 180) > watchRate(640, 360));
    });

    test("the 3D player's slider at its end says the end and poses the last frame, not the first (review G10)", () => {
        // A clock that loops the run: its end is its end, and past it the run again.
        assert.strictEqual(runTime(10, 10), 10);
        assert.strictEqual(runTime(0, 10), 0);
        assert.strictEqual(runTime(4, 10), 4);
        assert.strictEqual(runTime(14, 10), 4);
        assert.strictEqual(runTime(3, 0), 0);
        // A looped action posed at its length shows its first pose: the end is
        // posed a hair before it, anywhere else where it was asked.
        const end = posedTime(10, 10);
        assert.ok(end < 10 && end > 9.9999, String(end));
        assert.strictEqual(posedTime(4, 10), 4);
        assert.strictEqual(posedTime(-1, 10), 0);
        assert.ok(posedTime(12, 10) < 10);
        assert.strictEqual(posedTime(5, 0), 0);
    });

    test('lists the simulations in the order they are declared, the first one selected', () => {
        const { root, view } = pane();

        view.setScenarios(LIST);

        const listed = rows(root);
        assert.deepStrictEqual(
            listed.map((row) => row.dataset.name),
            ['falls', 'falls_in_gazebo'],
        );
        assert.ok(listed[0].className.includes('selected'));
        assert.ok(!listed[1].className.includes('selected'));
        assert.strictEqual(view.current, 'falls');
        // Laid out and drawn like the Build tab's list.
        assert.ok(listed.every((row) => row.className.split(' ').includes('build-item')));
    });

    test('a viewpoint chosen draws the two pictures again from there, where they read one, and never runs it (10.2)', async () => {
        const root = new FakeElement('div');
        const runs: string[] = [];
        const draws: { scenario: string; viewpoint: unknown; at: unknown }[] = [];
        const reads: [string, string | undefined][] = [];
        const shownFrom: unknown[] = [];
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: (scenario) => runs.push(scenario),
            onDraw: (scenario, _plugin, viewpoint, at) => draws.push({ scenario, viewpoint, at }),
            onReads: (scenario, plugin) => reads.push([scenario, plugin]),
            onShown: (viewpoint) => shownFrom.push(viewpoint),
        });
        view.setScenarios(LIST);
        view.start();
        // What its types read is asked first: whether it can be watched as it
        // happens is theirs to say. Running meanwhile.
        assert.deepStrictEqual(runs, []);
        assert.deepStrictEqual(reads, [['falls', undefined]]);
        assert.strictEqual(view.viewpointReading(), "Asking PartCAD what this simulation's pictures read");
        assert.match(root.text(), /Running the simulation/);
        // Where the scene says it is looked at from, which the run says.
        const answer = ran('falls', true);

        answer.simulations[0].viewport = { viewport_origin: [100, -100, 100], viewport_up: [0, 0, 1] };
        // PartCAD draws its pictures, from its poses: they read a viewpoint. No
        // video is listed to watch it in, so it is run, and answered when over.
        view.setReads('falls', undefined, new TypeReads(DRAWN_READS));
        assert.deepStrictEqual(runs, ['falls']);
        assert.strictEqual(view.viewpointReading(), true);
        view.showRun('falls', answer);
        assert.deepStrictEqual(shownFrom[shownFrom.length - 1], {
            origin: [100, -100, 100],
            up: [0, 0, 1],
            target: [0, 0, 0],
        });

        const top = { origin: [0, 0, 100] as [number, number, number], up: [0, 1, 0] as [number, number, number] };
        view.setViewpoint({ ...top, target: [0, 0, 0] });
        // Drawn, both of them, from there; nothing runs.
        assert.deepStrictEqual(runs, ['falls']);
        assert.deepStrictEqual(
            draws.map((draw) => [draw.scenario, draw.at, draw.viewpoint]),
            [
                ['falls', 'before', { ...top, target: [0, 0, 0] }],
                ['falls', 'after', { ...top, target: [0, 0, 0] }],
            ],
        );
        assert.deepStrictEqual(shownFrom[shownFrom.length - 1], { ...top, target: [0, 0, 0] });
        const figures = () => root.find('simulation-figure');
        assert.deepStrictEqual(
            figures().map((figure) => figure.text()),
            ['Drawing it…Before', 'Drawing it…After'],
        );

        // Each picture as it arrives; one that could not be drawn says why, in its place.
        view.showDrawn('falls', undefined, { ...top, target: [0, 0, 0] }, 'before', {
            filename: 'unstable.falls.before.png',
            extension: 'png',
            content: bytes('BEFORE FROM THE TOP'),
        });
        view.showDrawn('falls', undefined, { ...top, target: [0, 0, 0] }, 'after', undefined, 'The frames are gone');
        const [drawn] = root.find('image-view');
        assert.deepStrictEqual(await blobAt(drawn.src), { type: 'image/png', text: 'BEFORE FROM THE TOP' });
        assert.match(figures()[1].text(), /The frames are gone/);

        // The same viewpoint again draws nothing again: what was drawn is kept.
        view.setViewpoint({ ...top, target: [0, 0, 0] });
        assert.strictEqual(draws.length, 2);
        // Back to where the scene says: the run's own pictures, still with no run.
        view.setViewpoint(undefined);
        assert.deepStrictEqual(runs, ['falls']);
        assert.strictEqual(draws.length, 2);
        const [before] = root.find('image-view');
        assert.deepStrictEqual(await blobAt(before.src), { type: 'image/png', text: 'BEFORE' });

        // Run afresh: what was drawn of the last run is not of this one.
        view.setViewpoint({ ...top, target: [0, 0, 0] });
        root.find('simulation-run')[0].fire('click');
        assert.deepStrictEqual(runs, ['falls', 'falls']);
        view.showRun('falls', ran('falls', true));
        assert.strictEqual(draws.length, 4);
    });

    test("a recording's pictures read no viewpoint: the panel says which type does not, and moving it draws nothing", () => {
        const root = new FakeElement('div');
        const runs: string[] = [];
        const draws: unknown[] = [];
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: (scenario) => runs.push(scenario),
            onDraw: (_scenario, _plugin, _viewpoint, at) => draws.push(at),
            onReads: () => undefined,
            player: () => ({ element: new FakeElement('div') as unknown as HTMLElement, dispose: () => undefined }),
        });
        view.setScenarios(LIST);
        view.start();
        view.setReads('falls', undefined, new TypeReads(RECORDED_READS));
        view.showRun('falls', filmed('falls', true));
        assert.strictEqual(view.viewpointReading(), 'PNG (//builtin/render) does not read --viewport-origin');

        view.setViewpoint({ origin: [0, 0, 100], up: [0, 1, 0], target: [0, 0, 0] });
        assert.deepStrictEqual(runs, ['falls']);
        assert.deepStrictEqual(draws, []);
        // Its video is still offered: nothing was drawn from elsewhere.
        assert.strictEqual(view.shown, 'video');
    });

    test('a video is not offered beside pictures drawn from another viewpoint, which the page says', () => {
        const root = new FakeElement('div');
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: () => undefined,
            onDraw: () => undefined,
            onReads: () => undefined,
            player: () => ({ element: new FakeElement('div') as unknown as HTMLElement, dispose: () => undefined }),
        });
        view.setScenarios(LIST);
        view.start();
        view.showRun('falls', filmed('falls', true));
        view.setReads('falls', undefined, new TypeReads(DRAWN_READS));
        assert.strictEqual(view.shown, 'video');
        view.setViewpoint({ origin: [0, 0, 100], up: [0, 1, 0], target: [0, 0, 0] });
        assert.strictEqual(view.shown, 'pictures');
        assert.strictEqual(root.find('simulation-shows').length, 0);
        assert.match(root.find('simulation-note')[0].textContent, /video is from where the scene is rendered from/);
        view.setViewpoint(undefined);
        assert.strictEqual(view.shown, 'video');
    });

    test('the time slider asks for the frame at the time it is let go at, and shows it between the two pictures (10.2)', async () => {
        const root = new FakeElement('div');
        const draws: [unknown, unknown][] = [];
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: () => undefined,
            onDraw: (_scenario, _plugin, viewpoint, at) => draws.push([viewpoint, at]),
            onReads: () => undefined,
        });
        view.setScenarios(LIST);
        view.start();
        // Ten seconds long, as its 'after' says.
        view.showRun('falls', ran('falls', true));
        // Not before what its types read is known: nothing is offered on a guess.
        assert.strictEqual(root.find('simulation-time-slider').length, 0);
        view.setReads('falls', undefined, new TypeReads(DRAWN_READS));
        const slider = () => root.find('simulation-time-slider')[0];
        assert.deepStrictEqual([slider().min, slider().max, slider().step, slider().value], ['0', '10', '0.01', '0']);
        assert.strictEqual(root.find('simulation-time-value')[0].textContent, 'of 10 s');

        // Dragged: it says the time, and asks for nothing.
        slider().value = '2.5';
        slider().fire('input');
        assert.strictEqual(root.find('simulation-time-value')[0].textContent, '2.5 s of 10 s');
        assert.deepStrictEqual(draws, []);
        // Let go: the frame at that time, from where the run took its pictures.
        slider().fire('change');
        assert.deepStrictEqual(draws, [[undefined, 2.5]]);
        const captions = () => root.find('simulation-figure').map((figure) => figure.children[1].textContent);
        assert.deepStrictEqual(captions(), ['Before', 'At 2.5 s', 'After']);
        assert.match(root.find('simulation-figure')[1].text(), /Drawing it…/);
        assert.strictEqual(slider().value, '2.5');
        view.showDrawn('falls', undefined, undefined, 2.5, {
            filename: 'unstable.falls.2.5.png',
            extension: 'png',
            content: bytes('AT 2.5'),
        });
        const [, frame] = root.find('image-view');
        assert.deepStrictEqual(await blobAt(frame.src), { type: 'image/png', text: 'AT 2.5' });

        // From a viewpoint of the panel's: all three drawn from there.
        const top = { origin: [0, 0, 100] as [number, number, number], up: [0, 1, 0] as [number, number, number] };
        view.setViewpoint({ ...top, target: [0, 0, 0] });
        assert.deepStrictEqual(draws.slice(1), [
            [{ ...top, target: [0, 0, 0] }, 'before'],
            [{ ...top, target: [0, 0, 0] }, 'after'],
            [{ ...top, target: [0, 0, 0] }, 2.5],
        ]);
        assert.deepStrictEqual(captions(), ['Before', 'At 2.5 s', 'After']);
    });

    test('no time slider where the run says no length, or its pictures read no moment', () => {
        const root = new FakeElement('div');
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: () => undefined,
            onDraw: () => undefined,
            onReads: () => undefined,
        });
        view.setScenarios(LIST);
        view.start();
        // A recording's pictures are picked from it at a time: offered.
        view.showRun('falls', ran('falls', true));
        view.setReads('falls', undefined, new TypeReads(RECORDED_READS));
        assert.strictEqual(root.find('simulation-time-slider').length, 1);
        // A type that reads no '--at'.
        view.setReads(
            'falls',
            undefined,
            new TypeReads({ ...RECORDED_READS, formats: [{ ...PNG, reads: ['canvas'] }] }),
        );
        assert.strictEqual(root.find('simulation-time-slider').length, 0);
        // A run that says how long it was nowhere.
        view.setReads('falls', undefined, new TypeReads(DRAWN_READS));
        const silent = ran('falls', true);
        silent.simulations[0].result = { before: BEFORE, after: { bodies: AFTER.bodies } };
        view.showRun('falls', silent);
        assert.strictEqual(root.find('simulation-time-slider').length, 0);
        // A fed run says it in its feed.
        silent.simulations[0].result = { before: BEFORE, after: { bodies: AFTER.bodies }, feed: { duration: 4 } };
        view.showRun('falls', silent);
        assert.strictEqual(root.find('simulation-time-slider')[0].max, '4');
    });

    test('a run with a recording and no 3D video is played as its video, the two pictures its title screen', () => {
        // What the engine the index pins hands over: a recording and two pictures, and no poses.
        const { root, view, players } = pane(true);
        view.setScenarios(LIST);
        view.start();
        view.showRun('falls', filmed('falls', true));
        view.setReads('falls', undefined, new TypeReads(DRAWN_READS));

        assert.strictEqual(view.shown, 'video');
        const player = players[players.length - 1];
        assert.deepStrictEqual(player.recording, RECORDING);
        assert.deepStrictEqual(player.still.before?.content, bytes('BEFORE'));
        assert.deepStrictEqual(player.still.after?.content, bytes('AFTER'));
        assert.strictEqual(root.find('fake-player').length, 1);
        // Neither beside it, nor a stage, nor a word about what it has not.
        assert.strictEqual(root.find('simulation-pictures').length, 0);
        assert.strictEqual(root.find('error').length, 0);
        assert.doesNotMatch(root.text(), /3D/);
    });

    test('a run whose types list an animated glTF is played in 3D: asked once per run, its player ended with its page', () => {
        const root = new FakeElement('div');
        const models: [string, string | undefined][] = [];
        const players3d: { glb: Uint8Array; disposed: boolean }[] = [];
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: () => undefined,
            onDraw: () => undefined,
            onReads: () => undefined,
            onModel: (scenario, plugin) => models.push([scenario, plugin]),
            player: () => ({ element: new FakeElement('div') as unknown as HTMLElement, dispose: () => undefined }),
            player3d: (glb) => {
                const played = { glb, disposed: false };
                players3d.push(played);
                return {
                    element: new FakeElement('fake-3d') as unknown as HTMLElement,
                    dispose: () => {
                        played.disposed = true;
                    },
                };
            },
        });
        view.setScenarios(LIST);
        view.start();
        view.showRun('falls', filmed('falls', true));
        // No glTF listed: no 3D, and its video is what is played.
        view.setReads('falls', undefined, new TypeReads(DRAWN_READS));
        assert.strictEqual(view.shown, 'video');
        assert.deepStrictEqual(models, []);
        // Listed: played in 3D instead, asked for and said to be drawn meanwhile.
        view.setReads('falls', undefined, new TypeReads(WITH_GLB));
        assert.deepStrictEqual(models, [['falls', undefined]]);
        assert.strictEqual(view.shown, '3d');
        assert.match(root.text(), /Drawing the run in 3D…/);
        view.showModel('falls', undefined, bytes('GLB'));
        assert.strictEqual(players3d.length, 1);
        assert.deepStrictEqual(players3d[0].glb, bytes('GLB'));
        assert.strictEqual(
            root.find('simulation-body')[0].children.some((child) => child.tagName === 'fake-3d'),
            true,
        );

        // It is turned by dragging it, which the view panel says in place of its viewpoint.
        assert.match(String(view.viewpointReading()), /played in 3D/);

        // Another scenario ends the player; coming back plays the same glTF, asked no more.
        rows(root)[1].fire('click');
        assert.strictEqual(players3d[0].disposed, true);
        rows(root)[0].fire('click');
        assert.strictEqual(players3d.length, 2);
        assert.strictEqual(models.length, 1);

        // Run afresh: a new run is a new glTF.
        root.find('simulation-run')[0].fire('click');
        assert.strictEqual(players3d[1].disposed, true);
        view.showRun('falls', filmed('falls', true));
        assert.strictEqual(view.shown, '3d');
        assert.strictEqual(models.length, 2);
        // Where it could not be drawn, why - over the run's video, and over its pictures where it has none.
        view.showModel('falls', undefined, undefined, 'The frames are gone');
        assert.match(root.text(), /The frames are gone/);
        assert.strictEqual(view.shown, 'video');
        view.showRun('falls', ran('falls', true));
        view.showModel('falls', undefined, undefined, 'The frames are gone');
        assert.match(root.text(), /The frames are gone/);
        assert.strictEqual(view.shown, 'pictures');
        assert.strictEqual(root.find('simulation-pictures').length, 1);
    });

    test('a fed run is watched as it happens: how far it has got, its video as it grows, then its verdict (10.2)', async () => {
        const root = new FakeElement('div');
        const asked: string[] = [];
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: (scenario, _plugin, verdictOnly) => asked.push(`${verdictOnly ? 'verdict' : 'run'} ${scenario}`),
            onWatch: (scenario) => asked.push(`watch ${scenario}`),
            onDraw: () => undefined,
            onReads: () => undefined,
        });
        view.setScenarios(LIST);
        view.start();
        assert.deepStrictEqual(asked, []);
        // Its plugin hands over poses, and PartCAD draws a video as they land: watched.
        view.setReads('falls', undefined, new TypeReads(WATCHABLE));
        assert.deepStrictEqual(asked, ['watch falls']);
        const line = () => root.find('simulation-watch-line')[0].textContent;
        const video = () => root.find('simulation-watch-video')[0];
        assert.match(line(), /Running the simulation/);
        assert.strictEqual(video().hidden, true);

        // The start of a run as the daemon tells it, its length the producer's 'duration' (review D5).
        const start =
            recorded<{ kind: 'feed_start'; manifest: Record<string, unknown> }[]>('feed-watch-events.json')[0];
        assert.strictEqual(start.kind, 'feed_start');
        view.feed({
            kind: 'feed_start',
            simulation: 'falls',
            manifest: { duration: start.manifest.duration as number },
        });
        view.feed({ kind: 'feed_frame', simulation: 'falls', index: 61, time: 2.44 });
        assert.strictEqual(line(), 'Running: 2.44 s of 10 s, frame 62. The video plays what has been drawn so far.');
        // Another simulation's events are not this one's.
        view.feed({ kind: 'feed_frame', simulation: 'falls_in_gazebo', index: 300, time: 9 });
        assert.match(line(), /frame 62/);

        // The video as it grows: each piece at its offset, shown at most once a second.
        const realNow = Date.now;
        let clock = realNow();
        Date.now = () => clock;
        try {
            view.feed({ kind: 'feed_video', simulation: 'falls', offset: 0, data: bytes('WEBMxxxx') });
            assert.strictEqual(video().hidden, false);
            assert.deepStrictEqual(await blobAt(video().src), { type: 'video/webm', text: 'WEBMxxxx' });
            clock += 2000;
            view.feed({ kind: 'feed_video', simulation: 'falls', offset: 8, data: bytes('MORE') });
            assert.deepStrictEqual(await blobAt(video().src), { type: 'video/webm', text: 'WEBMxxxxMORE' });
            // Gone back over, once it is closed: the file written again as one that
            // says how long it is (review D12) - part old and part new until the
            // end is told, and not shown meanwhile, however long that takes.
            clock += 2000;
            view.feed({ kind: 'feed_video', simulation: 'falls', offset: 4, data: bytes('head') });
            assert.deepStrictEqual(await blobAt(video().src), { type: 'video/webm', text: 'WEBMxxxxMORE' });
        } finally {
            Date.now = realNow;
        }
        view.feed({ kind: 'feed_end', simulation: 'falls', frames: 250, error: null, video_size: 12 });
        assert.strictEqual(line(), 'The run is over: 250 frames. Judging it…');
        assert.deepStrictEqual(await blobAt(video().src), { type: 'video/webm', text: 'WEBMheadMORE' });

        // Watched whole: asked for its verdict alone - nothing drawn of it again (review D4).
        view.watched('falls', undefined, undefined, bytes('WEBMwhole'));
        assert.deepStrictEqual(asked, ['watch falls', 'verdict falls']);
        view.showRun('falls', verdictAlone('falls', true));
        assert.strictEqual(root.find('simulation-watch').length, 0);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✓');
    });

    test('after a watch the video played is the one watched, its still the two pictures drawn after its verdict (review D4)', async () => {
        const root = new FakeElement('div');
        const asked: string[] = [];
        const played: SimulationImage[] = [];
        const stills: string[][] = [];
        let plays = true;
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: (scenario, _plugin, verdictOnly) => asked.push(`${verdictOnly ? 'verdict' : 'run'} ${scenario}`),
            onWatch: (scenario) => asked.push(`watch ${scenario}`),
            onDraw: (scenario, _plugin, viewpoint, at) => asked.push(`draw ${scenario} ${viewpoint ?? 'own'} ${at}`),
            onReads: () => undefined,
            // As the tab has it: a run's video is asked for where none is held -
            // and none is asked for here, the watch's being held (review G3).
            onVideo: (scenario) => asked.push(`video ${scenario}`),
            get player() {
                return plays
                    ? (recording: SimulationImage) => {
                          played.push(recording);
                          return {
                              element: new FakeElement('div') as unknown as HTMLElement,
                              restill: ({ before, after }: SimulationStill) =>
                                  stills.push([before, after].map((each) => new TextDecoder().decode(each?.content))),
                              dispose: () => undefined,
                          };
                      }
                    : undefined;
            },
        });
        view.setScenarios(LIST);
        view.start();
        view.setReads('falls', undefined, new TypeReads(WATCHABLE));
        view.feed({ kind: 'feed_video', simulation: 'falls', offset: 0, data: bytes('WEBMgrown') });
        view.feed({ kind: 'feed_end', simulation: 'falls', frames: 250, error: null, video_size: 9 });
        view.watched('falls', undefined, undefined, bytes('WEBMwhole'));
        assert.deepStrictEqual(asked, ['watch falls', 'verdict falls']);
        view.showRun('falls', verdictAlone('falls', true));
        // The video is the one watched, as the watch's answer had it whole; its still is asked for after the verdict.
        assert.strictEqual(new TextDecoder().decode(played[played.length - 1].content), 'WEBMwhole');
        assert.deepStrictEqual(asked.slice(2), ['draw falls own before', 'draw falls own after']);
        // Where nothing plays it, its pictures, said to be drawn meanwhile.
        plays = false;
        rows(root)[1].fire('click');
        rows(root)[0].fire('click');
        assert.match(root.text(), /Drawing it…/);
        // Where something does, they go to the video on the page, which is not another for them.
        plays = true;
        rows(root)[1].fire('click');
        rows(root)[0].fire('click');
        const videos = played.length;
        view.showDrawn('falls', undefined, undefined, 'before', {
            filename: 'b.png',
            extension: 'png',
            content: bytes('B'),
        });
        view.showDrawn('falls', undefined, undefined, 'after', {
            filename: 'a.png',
            extension: 'png',
            content: bytes('A'),
        });
        assert.deepStrictEqual(stills[stills.length - 1], ['B', 'A']);
        assert.strictEqual(played.length, videos);
        plays = false;
        rows(root)[1].fire('click');
        rows(root)[0].fire('click');
        assert.doesNotMatch(root.text(), /Drawing it…/);
        assert.strictEqual(asked.filter((each) => each.startsWith('draw falls')).length, 2);
    });

    test('a watch that fell behind the run says it is a preview, while it is told and on the video played after (review G3)', () => {
        const root = new FakeElement('div');
        const asked: string[] = [];
        const played: SimulationImage[] = [];
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: (scenario, _plugin, verdictOnly) => asked.push(`${verdictOnly ? 'verdict' : 'run'} ${scenario}`),
            onWatch: (scenario) => asked.push(`watch ${scenario}`),
            onDraw: () => undefined,
            onReads: () => undefined,
            onVideo: () => undefined,
            player: (recording) => {
                played.push(recording);
                return { element: new FakeElement('div') as unknown as HTMLElement, dispose: () => undefined };
            },
        });
        view.setScenarios(LIST);
        view.start();
        view.setReads('falls', undefined, new TypeReads(WATCHABLE));
        view.feed({ kind: 'feed_video', simulation: 'falls', offset: 0, data: bytes('WEBMgrown') });
        view.feed({ kind: 'feed_end', simulation: 'falls', frames: 250, error: null, video_size: 9, skipped: 180 });
        const line = root.find('simulation-watch-line')[0].textContent;
        assert.match(line, /^The run is over: 250 frames\. Judging it…/);
        assert.match(line, /Preview: drawing fell behind the run, so 180 of 250 frames were passed over/);
        view.watched('falls', undefined, undefined, bytes('WEBMwhole'));
        view.showRun('falls', verdictAlone('falls', true));
        // Played, the preview says so above it - and that saving it draws the whole video.
        assert.strictEqual(new TextDecoder().decode(played[played.length - 1].content), 'WEBMwhole');
        const notes = root.find('simulation-preview');
        assert.strictEqual(notes.length, 1);
        assert.match(
            notes[0].textContent ?? '',
            /180 of 250 frames were passed over.*"Save to \.\.\." draws the whole video/,
        );
        assert.deepStrictEqual(asked, ['watch falls', 'verdict falls']);
    });

    test('a watch that kept up says nothing of a preview (review G3)', () => {
        const root = new FakeElement('div');
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: () => undefined,
            onWatch: () => undefined,
            onDraw: () => undefined,
            onReads: () => undefined,
            onVideo: () => undefined,
            player: () => ({ element: new FakeElement('div') as unknown as HTMLElement, dispose: () => undefined }),
        });
        view.setScenarios(LIST);
        view.start();
        view.setReads('falls', undefined, new TypeReads(WATCHABLE));
        view.feed({ kind: 'feed_video', simulation: 'falls', offset: 0, data: bytes('WEBMgrown') });
        view.feed({ kind: 'feed_end', simulation: 'falls', frames: 250, error: null, video_size: 9 });
        assert.doesNotMatch(root.find('simulation-watch-line')[0].textContent ?? '', /Preview/);
        view.watched('falls', undefined, undefined, bytes('WEBMwhole'));
        view.showRun('falls', verdictAlone('falls', true));
        assert.strictEqual(root.find('simulation-preview').length, 0);
    });

    test('the first run of a session, whose plugin is not loaded yet, is watched, and its types asked again after (review D3)', () => {
        const root = new FakeElement('div');
        const asked: string[] = [];
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: (scenario, _plugin, verdictOnly) => asked.push(`${verdictOnly ? 'verdict' : 'run'} ${scenario}`),
            onWatch: (scenario) => asked.push(`watch ${scenario}`),
            onReads: (scenario) => asked.push(`reads ${scenario}`),
            onDraw: () => undefined,
        });
        view.setScenarios(LIST);
        view.start();
        assert.deepStrictEqual(asked, ['reads falls']);
        // What a fresh daemon answers before the run: its plugin not loaded, PartCAD's own png and jpeg only.
        const before = new TypeReads(recorded<FormatsAnswer>('formats-simulation-before-run.json'));
        assert.strictEqual(before.known, false);
        view.setReads('falls', undefined, before);
        // Watched like any other run: the daemon knows what its plugin is once it has loaded it.
        assert.deepStrictEqual(asked, ['reads falls', 'watch falls']);
        // The viewpoint is not decided on a guess - it said png reads the camera, which it does not.
        assert.match(
            String(view.viewpointReading()),
            /^Not known yet: PartCAD has not loaded \/\/pub\/feature\/simulate\/mujoco\./,
        );
        view.watched('falls', undefined, undefined, bytes('WEBM'));
        view.showRun('falls', verdictAlone('falls', true));
        // Asked again now that the run has loaded its plugin; and decided by that answer.
        assert.deepStrictEqual(asked, ['reads falls', 'watch falls', 'verdict falls', 'reads falls']);
        view.setReads('falls', undefined, new TypeReads(recorded<FormatsAnswer>('formats-simulation-after-run.json')));
        assert.match(String(view.viewpointReading()), /does not read --viewport-origin/);
    });

    test('a watch taken back is no longer running, says so, and "Simulate" runs it again (review D2)', () => {
        const root = new FakeElement('div');
        const asked: string[] = [];
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: (scenario) => asked.push(`run ${scenario}`),
            onWatch: (scenario) => asked.push(`watch ${scenario}`),
            onReads: () => undefined,
        });
        view.setScenarios(LIST);
        view.start();
        view.setReads('falls', undefined, new TypeReads(WATCHABLE));
        assert.deepStrictEqual(asked, ['watch falls']);
        assert.strictEqual(view.state().simulations[0].verdict, 'running');
        // Taken back - the panel moved on, or a newer request of the same run took its place.
        view.stopped('falls', undefined);
        assert.strictEqual(view.state().simulations[0].verdict, null);
        assert.strictEqual(root.find('simulation-watch').length, 0);
        assert.match(root.text(), /Stopped before it was answered: "Simulate" runs it again\./);
        assert.strictEqual(root.find('simulation-run')[0].disabled, false);
        // Nothing of the watch that was taken back is played if its events arrive late.
        view.feed({ kind: 'feed_frame', simulation: 'falls', index: 3, time: 0.12 });
        assert.strictEqual(root.find('simulation-watch').length, 0);
        root.find('simulation-run')[0].fire('click');
        assert.deepStrictEqual(asked, ['watch falls', 'watch falls']);
        assert.doesNotMatch(root.text(), /Stopped before/);
    });

    test('a picture taken back before it was drawn is asked again when it is the one on screen (review D2)', () => {
        const root = new FakeElement('div');
        const drawn: string[] = [];
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: () => undefined,
            onDraw: (scenario, _plugin, viewpoint, at) =>
                drawn.push(`${scenario} ${viewpoint?.origin.join(',') ?? 'own'} ${at}`),
            onReads: () => undefined,
        });
        view.setScenarios(LIST);
        view.start();
        view.setReads('falls', undefined, new TypeReads(DRAWN_READS));
        view.showRun('falls', ran('falls', true));
        const there: {
            origin: [number, number, number];
            up: [number, number, number];
            target: [number, number, number];
        } = { origin: [1, 0, 0], up: [0, 0, 1], target: [0, 0, 0] };
        view.setViewpoint(there);
        assert.deepStrictEqual(drawn, ['falls 1,0,0 before', 'falls 1,0,0 after']);
        // Its "before" was taken back: it is not left "drawing", and is asked again.
        view.forgetDrawn('falls', undefined, there, 'before');
        assert.deepStrictEqual(drawn, ['falls 1,0,0 before', 'falls 1,0,0 after', 'falls 1,0,0 before']);
        view.forgetDrawn('falls', undefined, there, 'before');
        view.showDrawn('falls', undefined, there, 'before', {
            filename: 'b.png',
            extension: 'png',
            content: bytes('B'),
        });
        view.forgetDrawn('falls', undefined, there, 'before');
        assert.strictEqual(drawn.length, 4);
    });

    test('a watch that could not run is said as a run that failed, and asks for no verdict', () => {
        const root = new FakeElement('div');
        const asked: string[] = [];
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: (scenario) => asked.push(`run ${scenario}`),
            onWatch: (scenario) => asked.push(`watch ${scenario}`),
            onReads: () => undefined,
        });
        view.setScenarios(LIST);
        view.start();
        view.setReads('falls', undefined, new TypeReads(WATCHABLE));
        view.feed({ kind: 'feed_end', simulation: 'falls', frames: 3, error: 'the plugin crashed' });
        assert.match(root.find('simulation-watch-line')[0].textContent, /The run stopped: the plugin crashed/);
        view.watched('falls', undefined, 'PartCAD could not run it: the log says why.');
        assert.deepStrictEqual(asked, ['watch falls']);
        assert.match(root.text(), /PartCAD could not run it/);
        assert.strictEqual(mark(rows(root)[0]).textContent, '!');
    });

    test('Save names the run on screen, the viewpoint its pictures are drawn from and its time (review T2, 10.2)', () => {
        const root = new FakeElement('div');
        const saved: { scenario: string; viewpoint: unknown; ran: boolean; at: number | undefined }[] = [];
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: () => undefined,
            onDraw: () => undefined,
            onReads: () => undefined,
            onSave: (scenario, _plugin, viewpoint, ran, at) => saved.push({ scenario, viewpoint, ran, at }),
        });
        view.setScenarios(LIST);
        view.start();
        const answer = ran('falls', true);
        // Where the scene says it is looked at from: shown in the panel, and not
        // sent - it is what a picture of the run is drawn from anyway.

        answer.simulations[0].viewport = { viewport_origin: [100, -100, 100], viewport_up: [0, 0, 1] };
        view.showRun('falls', answer);
        view.setReads('falls', undefined, new TypeReads(DRAWN_READS));
        const save = root.find('simulation-save')[0];
        save.fire('click');
        assert.deepStrictEqual(saved[0], { scenario: 'falls', viewpoint: undefined, ran: true, at: undefined });

        // From a viewpoint chosen in the panel: the same run, drawn from there.
        const top = { origin: [0, 0, 100] as [number, number, number], up: [0, 1, 0] as [number, number, number] };
        view.setViewpoint({ ...top, target: [0, 0, 0] });
        save.fire('click');
        assert.deepStrictEqual(saved[1], {
            scenario: 'falls',
            viewpoint: { ...top, target: [0, 0, 0] },
            ran: true,
            at: undefined,
        });

        // At the time its slider was let go at: the frame at it ('pc qual sim render --at').
        const slider = root.find('simulation-time-slider')[0];
        slider.value = '2.5';
        slider.fire('change');
        save.fire('click');
        assert.strictEqual(saved[2].at, 2.5);
    });

    test('runs the selected simulation when the tab is opened, and once for the object', () => {
        const { root, view, runs } = pane();
        view.setScenarios(LIST);

        view.start();
        view.start();
        assert.deepStrictEqual(runs, ['falls']);

        // Another one, then back: the first is not run again.
        rows(root)[1].fire('click');
        view.showRun('falls', ran('falls', true));
        rows(root)[0].fire('click');
        assert.deepStrictEqual(runs, ['falls', 'falls_in_gazebo']);
    });

    test('shows the scene before on the left and after on the right, with an arrow between', async () => {
        const { root, view } = pane();
        view.setScenarios(LIST);
        view.start();

        view.showRun('falls', ran('falls', true));

        const [row] = root.find('simulation-pictures');
        assert.deepStrictEqual(
            row.children.map((child) => child.className),
            ['simulation-figure', 'simulation-arrow', 'simulation-figure'],
        );
        const [before, after] = root.find('image-view');
        assert.deepStrictEqual(await blobAt(before.src), { type: 'image/png', text: 'BEFORE' });
        assert.deepStrictEqual(await blobAt(after.src), { type: 'image/png', text: 'AFTER' });
        // No switch: there is nothing but the pictures to show.
        assert.strictEqual(root.find('simulation-shows').length, 0);
        assert.deepStrictEqual(
            row.children.filter((child) => child.tagName === 'figure').map((figure) => figure.children[1].textContent),
            ['Before', 'After'],
        );
        // The verdict is said once, before the name in the list, in its colour.
        assert.strictEqual(mark(rows(root)[0]).textContent, '✓');
        assert.ok(mark(rows(root)[0]).className.includes('simulation-passed'));
        assert.strictEqual(mark(rows(root)[0]).title, 'Passed');
    });

    test('a run with a video is played, its pictures the still, instead of being shown side by side', () => {
        const { root, view, players } = pane(true);
        view.setScenarios(LIST);
        view.start();

        view.showRun('falls', filmed('falls', true));

        assert.strictEqual(players.length, 1);
        const [player] = players;
        assert.deepStrictEqual(player.recording, RECORDING);
        assert.deepStrictEqual(player.still.before?.content, bytes('BEFORE'));
        assert.deepStrictEqual(player.still.after?.content, bytes('AFTER'));
        assert.strictEqual(root.find('fake-player').length, 1);
        assert.strictEqual(root.find('simulation-pictures').length, 0);
        // The verdict is still the list's to say.
        assert.strictEqual(mark(rows(root)[0]).textContent, '✓');
        // Opening a folded view does not start the video again.
        detailTitle(root, 'after').fire('click');
        assert.strictEqual(players.length, 1);
        assert.strictEqual(player.disposed, false);
    });

    test('a recording is played as this editor plays it: asked once in its codec, never the plugin file as it came (review E1)', () => {
        const root = new FakeElement('div');
        const asked: (string | undefined)[][] = [];
        const played: SimulationImage[] = [];
        const view = new SimulationView(root as unknown as HTMLElement, {
            onRun: () => undefined,
            onVideo: (scenario, plugin) => asked.push([scenario, plugin]),
            player: (recording): SimulationPlayer => {
                played.push(recording);
                return { element: new FakeElement('div') as unknown as HTMLElement, dispose: () => undefined };
            },
        });
        view.setScenarios(LIST);
        view.start();

        view.showRun('falls', filmed('falls', true));
        // The plugin's own recording (VP9 from MuJoCo) is not played: its video is asked for, once.
        assert.deepStrictEqual(asked, [['falls', undefined]]);
        assert.deepStrictEqual(played, []);
        assert.match(root.text(), /Drawing its video in a format this editor plays…/);
        detailTitle(root, 'after').fire('click');
        assert.strictEqual(asked.length, 1, 'asked again while it is drawn');

        const drawn: SimulationImage = { filename: 'falls.webm', extension: 'webm', content: bytes('VP8') };
        view.showVideo('falls', undefined, drawn);
        assert.deepStrictEqual(played, [drawn]);
        // A video drawn is not taken back: 'forgetVideo' is of one still being drawn.
        view.forgetVideo('falls', undefined);
        detailTitle(root, 'after').fire('click');
        assert.strictEqual(asked.length, 1);
        // One taken back while it was drawn is asked again, once it is shown again.
        const again = new FakeElement('div');
        const retold: string[] = [];
        const retaken = new SimulationView(again as unknown as HTMLElement, {
            onRun: () => undefined,
            onVideo: (scenario) => retold.push(scenario),
            player: () => ({ element: new FakeElement('div') as unknown as HTMLElement, dispose: () => undefined }),
        });
        retaken.setScenarios(LIST);
        retaken.start();
        retaken.showRun('falls', filmed('falls', true));
        retaken.forgetVideo('falls', undefined);
        assert.deepStrictEqual(retold, ['falls', 'falls']);
        // One that could not be drawn says why, over the pictures.
        const other = new FakeElement('div');
        const failing = new SimulationView(other as unknown as HTMLElement, {
            onRun: () => undefined,
            onVideo: () => undefined,
            player: () => ({ element: new FakeElement('div') as unknown as HTMLElement, dispose: () => undefined }),
        });
        failing.setScenarios(LIST);
        failing.start();
        failing.showRun('falls', filmed('falls', true));
        failing.showVideo('falls', undefined, undefined, 'PartCAD could not draw it: the log says why.');
        assert.match(other.text(), /PartCAD could not draw it: the log says why\./);
        assert.strictEqual(other.find('simulation-pictures').length, 1);
    });

    test('the pictures of a run each zoom about the pointer and move, and are let go of with their page', () => {
        const { root, view } = pane(true);
        view.setScenarios(LIST);
        view.start();
        view.showRun('falls', ran('falls', true));
        assert.strictEqual(view.shown, 'pictures');
        assert.strictEqual(root.find('fake-player').length, 0);
        const hosts = root.find('simulation-image');
        assert.strictEqual(hosts.length, 2);
        assert.ok(hosts.every((host) => host.className.includes('image-host')));

        // The wheel zooms the picture under the pointer about the pointer; a drag
        // moves it; a double-click puts it back. The other picture is left alone.
        const [before, after] = root.find('image-view');
        let prevented = false;
        hosts[0].fire('wheel', { deltaY: -400, clientX: 100, clientY: 50, preventDefault: () => (prevented = true) });
        assert.ok(prevented);
        assert.match(before.style.transform, /scale\(2\.71/);
        assert.match(before.style.transform, /translate\(-171\.8\d*px, -85\.9\d*px\)/);
        assert.strictEqual(after.style.transform, 'translate(0px, 0px) scale(1)');
        hosts[0].fire('dblclick');
        assert.strictEqual(before.style.transform, 'translate(0px, 0px) scale(1)');

        // A page drawn again lets go of its pictures.
        rows(root)[1].fire('click');
        assert.ok(before.removed);
    });

    test('a player is stopped when the page it is on is drawn again, or put away', () => {
        const { root, view, players } = pane(true);
        view.setScenarios(LIST);
        view.start();
        view.showRun('falls', filmed('falls', true));

        // Another simulation selected: the first one's video stops.
        rows(root)[1].fire('click');
        assert.strictEqual(players[0].disposed, true);
        view.showRun('falls_in_gazebo', filmed('falls_in_gazebo', null));
        assert.strictEqual(players.length, 2);

        // Run afresh: the old answer's player goes with it.
        root.find('simulation-run')[0].fire('click');
        assert.strictEqual(players[1].disposed, true);

        // And a new object puts every player away.
        view.showRun('falls_in_gazebo', filmed('falls_in_gazebo', null));
        view.setBusy('Loading…');
        assert.strictEqual(players[2].disposed, true);
    });

    test('a run with no video, or a panel with no player, shows the pictures side by side', () => {
        const withPlayer = pane(true);
        withPlayer.view.setScenarios(LIST);
        withPlayer.view.start();
        withPlayer.view.showRun('falls', ran('falls', true));
        assert.strictEqual(withPlayer.players.length, 0);
        assert.strictEqual(withPlayer.root.find('simulation-pictures').length, 1);

        const withoutPlayer = pane();
        withoutPlayer.view.setScenarios(LIST);
        withoutPlayer.view.start();
        withoutPlayer.view.showRun('falls', filmed('falls', true));
        assert.strictEqual(withoutPlayer.root.find('simulation-pictures').length, 1);
    });

    test('the page repeats neither the name nor the verdict, which the list says', () => {
        const { root, view } = pane();
        view.setScenarios(LIST);
        view.start();
        view.showRun('falls', ran('falls', true));

        const [page] = root.find('simulation-page');
        assert.strictEqual(page.find('simulation-mark').length, 0);
        // The toolbar is over the page, and kept while the page is drawn again.
        assert.ok(!root.find('simulation-toolbar')[0].text().includes('falls'));
        assert.match(page.find('simulation-desc')[0].textContent, /topples off/);
    });

    test('a simulation not run yet has an empty slot, so the names stay in a column', () => {
        const { root, view } = pane();
        view.setScenarios(LIST);

        assert.strictEqual(mark(rows(root)[1]).textContent, '');
        assert.ok(mark(rows(root)[1]).className.includes('simulation-unrun'));
    });

    test('the plugin it names is the one selected, among both, and is run as itself', () => {
        const { root, view, plugins } = pane();
        view.setScenarios(LIST);
        view.start();

        const select = pluginSelect(root);
        assert.deepStrictEqual(offered(root), SIMULATION_PLUGINS);
        assert.deepStrictEqual(SIMULATION_PLUGINS.slice(0, 2), [MUJOCO, GAZEBO]);
        // 'sim-mujoco:mujoco' is MuJoCo under its package's own name for it.
        assert.strictEqual(select.value, MUJOCO);
        // So nothing is overridden: the simulation runs with what it names.
        assert.deepStrictEqual(plugins, [undefined]);
        assert.match(root.find('simulation-toolbar')[0].text(), /Simulated by/);
        assert.strictEqual(root.find('simulation-run')[0].textContent, 'Simulate');
    });

    test('choosing another plugin runs it with that one, and each keeps its own answer', () => {
        const { root, view, runs, plugins } = pane();
        view.setScenarios(LIST);
        view.start();
        view.showRun('falls', ran('falls', true));

        choose(root, GAZEBO);
        assert.deepStrictEqual(plugins, [undefined, GAZEBO]);
        assert.strictEqual(mark(rows(root)[0]).textContent, '…');
        view.showRun('falls', ran('falls', false), GAZEBO);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✗');

        // Back to MuJoCo: its answer is still there, and nothing runs again.
        choose(root, MUJOCO);
        assert.strictEqual(runs.length, 2);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✓');
        assert.deepStrictEqual(view.state().simulations[0], { name: 'falls', plugin: MUJOCO, verdict: 'passed' });
    });

    test('any plugin may be named, not only the ones offered', () => {
        const { root, view, plugins } = pane();
        view.setScenarios(LIST);
        view.start();

        choose(root, '//acme/sim:bullet');
        assert.deepStrictEqual(plugins, [undefined, '//acme/sim:bullet']);
        assert.strictEqual(pluginSelect(root).value, '//acme/sim:bullet');
        assert.strictEqual(view.state().simulations[0].plugin, '//acme/sim:bullet');
    });

    /** The engines the index has besides the one a scenario names: none of them the one configured. */
    const others = (...named: string[]) =>
        SIMULATION_PLUGINS.filter((plugin) => !named.includes(plugin)).map((plugin) => [plugin, false]);

    test('a plugin that is none of the registered ones is offered as itself, first', () => {
        const choices = pluginChoices('//acme/sim:bullet');
        assert.deepStrictEqual(
            choices.map((choice) => [choice.value, choice.configured]),
            [['//acme/sim:bullet', true], ...others()],
        );
        assert.ok(pluginChoices('sim-gazebo:gazebo').find((choice) => choice.value === GAZEBO)?.configured);
    });

    test("a rooted name is that package's plugin, not the registered one of the same name", () => {
        assert.deepStrictEqual(
            pluginChoices('//acme/sim:mujoco').map((choice) => [choice.value, choice.configured]),
            [['//acme/sim:mujoco', true], ...others()],
        );
        assert.deepStrictEqual(
            pluginChoices(MUJOCO).map((choice) => [choice.value, choice.configured]),
            [[MUJOCO, true], ...others(MUJOCO)],
        );
    });

    test('before and after are folded away until their title is clicked, and nothing is judged here', () => {
        const { root, view } = pane();
        view.setScenarios(LIST);
        view.start();
        view.showRun('falls', ran('falls', true));

        assert.deepStrictEqual(
            root.find('simulation-detail-tab').map((tab) => tab.dataset.detail),
            ['before', 'after'],
        );
        assert.strictEqual(root.find('criteria').length, 0);
        assert.strictEqual(root.find('simulation-detail').length, 0);

        detailTitle(root, 'before').fire('click');
        const [open] = root.find('simulation-detail');
        assert.strictEqual(open.dataset.detail, 'before');
        // The object the plugin reported, indented to be read.
        assert.strictEqual(open.find('simulation-code')[0].textContent, prettyJson(BEFORE));
        // The open one says so, and is the one a click folds away again.
        assert.strictEqual(detailTitle(root, 'before').find('simulation-detail-chevron').length, 1);
        assert.strictEqual(detailTitle(root, 'after').find('simulation-detail-chevron').length, 0);
        detailTitle(root, 'before').fire('click');
        assert.strictEqual(root.find('simulation-detail').length, 0);
    });

    test('a vector is written on one line, and what is nested in it is not', () => {
        const text = prettyJson({ pos: [18, 0, 30], quat: [1, 0, 0, 0], samples: [{ t: 0 }], note: 'a [b]\nc' });

        assert.ok(text.includes('"pos": [18, 0, 30]'));
        assert.ok(text.includes('"quat": [1, 0, 0, 0]'));
        // An array of objects stays indented, and a string is left alone.
        assert.ok(text.includes('"samples": [\n'));
        assert.ok(text.includes('"note": "a [b]\\nc"'));
        // Still the same value.
        assert.deepStrictEqual(JSON.parse(text), {
            pos: [18, 0, 30],
            quat: [1, 0, 0, 0],
            samples: [{ t: 0 }],
            note: 'a [b]\nc',
        });
    });

    test('a long array of plain values keeps a line each', () => {
        const long = Array.from({ length: 40 }, (_, i) => i * 1000.5);
        assert.deepStrictEqual(prettyJson(long).split('\n').length, 42);
    });

    test('the open view is kept from one scenario to the next', () => {
        const { root, view } = pane();
        view.setScenarios(LIST);
        view.start();
        detailTitle(root, 'after').fire('click');
        rows(root)[1].fire('click');
        assert.strictEqual(view.openDetail, 'after');
        assert.strictEqual(root.find('simulation-detail')[0].dataset.detail, 'after');
    });

    test('before and after wait for the run, and say so when there was none', () => {
        const { root, view } = pane();
        view.setScenarios(LIST);
        view.start();
        detailTitle(root, 'after').fire('click');
        assert.match(root.find('simulation-detail')[0].text(), /Running/);

        view.showRun('falls', ran('falls', null, false, 'No Gazebo found'));
        assert.match(root.find('simulation-detail')[0].text(), /did not run/);
    });

    test('says why there is no verdict when the simulation could not run', () => {
        const { root, view } = pane();
        view.setScenarios(LIST);
        view.start();

        view.showRun('falls', ran('falls', null, false, 'No Gazebo found'));

        assert.match(root.find('error')[0].textContent, /No Gazebo found/);
        assert.match(root.find('simulation-pictures')[0].text(), /did not run/);
        assert.strictEqual(mark(rows(root)[0]).textContent, '!');
        assert.ok(mark(rows(root)[0]).className.includes('simulation-error'));
    });

    test('a plugin that took no pictures is said to have taken none, not to have failed', () => {
        const { root, view } = pane();
        view.setScenarios(LIST);
        view.start();

        view.showRun('falls', ran('falls', false, false));

        assert.strictEqual(root.find('image-view').length, 0);
        assert.match(root.find('simulation-pictures')[0].text(), /took no pictures/);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✗');
        assert.ok(mark(rows(root)[0]).className.includes('simulation-failed'));
    });

    test('a request that failed is shown on the simulation it was for', () => {
        const { root, view } = pane();
        view.setScenarios(LIST);
        view.start();

        view.showRunError('falls', 'PartCAD is not connected.');

        assert.match(root.find('error')[0].textContent, /not connected/);
    });

    test('says which simulation is on screen and how each went, for pc ide state', () => {
        const { view } = pane();
        view.setScenarios(LIST);
        view.start();
        view.showRun('falls', ran('falls', false));

        assert.deepStrictEqual(view.state(), {
            selected: 'falls',
            shows: 'pictures',
            simulations: [
                { name: 'falls', plugin: MUJOCO, verdict: 'failed' },
                { name: 'falls_in_gazebo', plugin: GAZEBO, verdict: null },
            ],
        });
    });

    test('"Simulate" runs the simulation on screen again', () => {
        const { root, view, runs } = pane();
        view.setScenarios(LIST);
        view.start();
        view.showRun('falls', ran('falls', true));

        root.find('simulation-run')[0].fire('click');

        assert.deepStrictEqual(runs, ['falls', 'falls']);
        assert.match(root.text(), /Running the simulation/);
    });

    test('an object with nothing to simulate says so, and a new object forgets the last one', () => {
        const { root, view, runs } = pane();
        view.setScenarios(LIST);
        view.start();
        view.showRun('falls', ran('falls', true));

        view.setScenarios({ object: '//p:block', kind: 'part', simulations: [] });
        view.start();

        assert.match(root.text(), /declares no multibody scenarios/);
        assert.strictEqual(runs.length, 1);
        assert.strictEqual(view.has('falls'), false);
    });

    test("a simulation a show asked for is selected instead of the first ('pc ide view --scenario')", () => {
        const { view, runs } = pane();

        view.request('falls_in_gazebo');
        view.setScenarios(LIST);
        assert.strictEqual(view.current, 'falls_in_gazebo');
        view.start();
        assert.deepStrictEqual(runs, ['falls_in_gazebo']);

        // Asked for once: the next object's list opens on its first again.
        view.setScenarios(LIST);
        assert.strictEqual(view.current, 'falls');

        // And one the object does not declare selects the first, as no request does.
        view.request('flies');
        view.setScenarios(LIST);
        assert.strictEqual(view.current, 'falls');
    });

    test("'pc ide view --qualification-multibody' and '--analysis-multibody' each open the group of their tab", () => {
        assert.deepStrictEqual(pathTo('qualification-multibody'), ['qualification', 'qualification-multibody']);
        assert.deepStrictEqual(pathTo('analysis-multibody'), ['analysis', 'analysis-multibody']);
        assert.strictEqual(pathTo('topology')?.[0], 'qualification');
        // Process Emulation holds nothing, so nothing can ask for it.
        assert.strictEqual(pathTo('emulation'), undefined);
    });
});
