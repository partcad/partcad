//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What the extension host sends the daemon when the 2D or Draft tab asks for a
// render: the panel's filter and overlay have to reach 'render.inline' as the
// panel composed them, or the picture is of the whole object whatever is ticked.
//
// And when an Analysis tab asks for its analysis: the tab's id is the analysis
// 'cae.analyze' is asked for, so a tab the renderer draws and the host does not
// know is a tab that can only answer "nothing to fill it with". What the part
// declares for all four is asked under the group's id, 'analysis', and comes
// back with the configured implementations beside it.
//
// And when a show arrives: the tab it asks for, and the scenario on that tab,
// reach the renderer as they came.
//
// And when the panel moves on - or the renderer starts over on the same
// object - what it asked for and will now drop is cancelled, not left running
// on the daemon.
//
// And when a colour, a material or a finish is opened: there is nothing for
// PartCAD to draw, so the host shows it itself, and its CMF tab asks the daemon
// by the kind, which is the only thing that finds a declaration.
//
// And when an Analysis tab's controls ask for a run drawn again: 'cae.render'
// of that run - its analysis, scenario, solver and remesh - and never the run
// itself; a newer drawing of a type takes back the older one of that type only.
//
// And when an Operations tab asks a question, or for a change: a question is
// about the object, its package or the package at a state, and is cancelled
// only by a newer one of its kind; a change is never cancelled, a new revision
// is made as the user git names here, and a revision refused says why.
//

import * as assert from 'assert';
import { execFileSync } from 'child_process';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as vscode from 'vscode';

import {
    caeDrawRequest,
    outputFormatsRequest,
    renderInlineRequest,
    simulateDrawRequest,
    simulateRunRequest,
} from '../../common/backend';
import { showMarks } from '../../common/showMarks';
import { PartcadViewer, inFlightKey } from '../../viewer/PartcadViewer';
import { ANALYSES } from '../../webview/messages';
import { standIn } from './standIn';

suite('The Digital Thread host, asked to render', () => {
    const sent: Record<string, unknown>[] = [];
    let registration: vscode.Disposable | undefined;

    suiteSetup(() => {
        registration = standIn('partcad.renderInline', (args: Record<string, unknown>) => {
            sent.push(args);
            return { object: '//pkg:logo', format: 'svg', filename: 'logo.svg', extension: 'svg', content: '' };
        });
    });

    suiteTeardown(() => registration?.dispose());

    test('passes the panel filter and overlay on to the daemon', async () => {
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'logo', kind: 'assembly', package: '//pkg' };

        await host.fetchTab({
            tab: '2d',
            token: 1,
            format: 'svg',
            // eslint-disable-next-line @typescript-eslint/naming-convention
            filter: { head_half_1: {} },
            withPorts: true,
            ports: ['hold'],
        });

        assert.strictEqual(sent.length, 1);
        // eslint-disable-next-line @typescript-eslint/naming-convention
        assert.deepStrictEqual(sent[0].filter, { head_half_1: {} });
        assert.strictEqual(sent[0].withPorts, true);
        assert.deepStrictEqual(sent[0].ports, ['hold']);
        // No callout box said anything a render does not do anyway.
        assert.strictEqual(sent[0].withComponentNames, undefined);
        assert.strictEqual(sent[0].withPortNames, undefined);
        viewer.dispose();
    });

    test('passes the callout boxes on to the daemon', async () => {
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'logo', kind: 'assembly', package: '//pkg' };
        sent.length = 0;

        await host.fetchTab({
            tab: '2d',
            token: 2,
            format: 'svg',
            withPorts: true,
            withComponentNames: true,
            withComponentPrices: true,
            withMaterials: true,
            withPortNames: false,
            withInterfaceNames: false,
        });

        assert.strictEqual(sent.length, 1);
        assert.strictEqual(sent[0].withComponentNames, true);
        assert.strictEqual(sent[0].withComponentPrices, true);
        assert.strictEqual(sent[0].withMaterials, true);
        assert.strictEqual(sent[0].withPortNames, false);
        assert.strictEqual(sent[0].withInterfaceNames, false);
        viewer.dispose();
    });

    test("passes the 2D tab's picture options on to the daemon, as 'pc design render' spells them", async () => {
        // Style, background, size and turn (docs/design/export-and-render.md,
        // 10.2): what the panel says, and nothing where it says nothing.
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'logo', kind: 'part', package: '//pkg' };
        sent.length = 0;
        await host.fetchTab({
            tab: '2d',
            token: 21,
            format: 'png',
            style: 'shaded',
            background: '#102030',
            size: '1280x720',
            turn: [0, 0, 90],
        });
        await host.fetchTab({ tab: '2d', token: 22, format: 'svg' });
        assert.strictEqual(sent.length, 2);
        const shaded = renderInlineRequest(sent[0]);
        assert.deepStrictEqual(
            [shaded.format, shaded.style, shaded.background, shaded.size, shaded.turn],
            ['png', 'shaded', '#102030', '1280x720', [0, 0, 90]],
        );
        const lines = renderInlineRequest(sent[1]);
        assert.deepStrictEqual(
            [lines.format, lines.style, lines.background, lines.size, lines.turn],
            ['svg', undefined, undefined, undefined, undefined],
        );
        viewer.dispose();
    });

    test('asks both tabs for the fast drawing unless the caller says otherwise (review P7)', async () => {
        // A tab draws to be looked at: a package's 'reproducible: true' is said
        // for the files it checks in, and would otherwise reach a tab's picture
        // - the exact projection, minutes on an assembly. What the daemon is
        // sent says false, as the top layer, for the Draft tab and the 2D tab.
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'logo', kind: 'assembly', package: '//pkg' };
        sent.length = 0;
        await host.fetchTab({ tab: 'draft', token: 11, format: 'svg', plugin: '//builtin/draft' });
        await host.fetchTab({ tab: '2d', token: 12, format: 'svg' });
        assert.strictEqual(sent.length, 2);
        for (const args of sent) {
            const asked = renderInlineRequest(args);
            assert.strictEqual(asked.reproducible, false, JSON.stringify(asked));
            assert.strictEqual(asked.format, 'svg');
        }
        assert.strictEqual(renderInlineRequest(sent[0]).options_package, '//builtin/draft');
        // A caller that asks for the reproducible file gets it.
        assert.strictEqual(renderInlineRequest({ ...sent[1], reproducible: true }).reproducible, true);
        viewer.dispose();
    });

    test("asks the Draft tab's drawing of the parts as they are, and leaves the 2D tab's to the file type", async () => {
        // A dimensioned drawing is of the object as it is: never of a part's
        // 'visual:', whichever package draws it. A picture is the file type's call.
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'logo', kind: 'assembly', package: '//pkg' };
        sent.length = 0;

        await host.fetchTab({ tab: 'draft', token: 3, format: 'svg', plugin: '//pub/feature/render/draftwright' });
        await host.fetchTab({ tab: '2d', token: 4, format: 'png' });

        assert.strictEqual(sent.length, 2);
        assert.strictEqual(sent[0].visuals, false);
        assert.strictEqual(sent[0].plugin, '//pub/feature/render/draftwright');
        assert.strictEqual(sent[1].visuals, undefined);
        viewer.dispose();
    });
});

suite('The Digital Thread host, asked what the components cost', () => {
    const asked: Record<string, unknown>[] = [];
    let registration: vscode.Disposable | undefined;

    suiteSetup(() => {
        registration = standIn('partcad.componentPrices', (args: Record<string, unknown>) => {
            asked.push(args);
            // eslint-disable-next-line @typescript-eslint/naming-convention
            return { object: '//pkg:logo', prices: { '//pkg:bolt': { price: 0.25, currency: 'USD' } } };
        });
    });

    suiteTeardown(() => registration?.dispose());

    test("asks under the Design group's id, about the object on screen, and posts the answer back", async () => {
        const posted: Record<string, unknown>[] = [];
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            panel: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'logo', kind: 'assembly', package: '//pkg' };
        host.panel = {
            webview: {
                postMessage: (message: Record<string, unknown>) => {
                    posted.push(message);
                    return Promise.resolve(true);
                },
            },
            dispose: () => undefined,
        };

        await host.fetchTab({ tab: 'design', token: 7 });

        assert.strictEqual(asked.length, 1);
        assert.strictEqual(asked[0].pkg, '//pkg');
        assert.strictEqual(asked[0].name, 'logo');
        assert.strictEqual(asked[0].kind, 'assembly');
        const answer = posted.find((message) => message.type === 'tabData');
        assert.strictEqual(answer?.tab, 'design');
        assert.strictEqual(answer?.token, 7);
        assert.deepStrictEqual(answer?.data, {
            object: '//pkg:logo',
            // eslint-disable-next-line @typescript-eslint/naming-convention
            prices: { '//pkg:bolt': { price: 0.25, currency: 'USD' } },
        });
        viewer.dispose();
    });
});

suite('The Digital Thread host, asked where each material is', () => {
    const asked: Record<string, unknown>[] = [];
    let registration: vscode.Disposable | undefined;
    const cluster = { material: '//pkg:abs', name: 'abs', at: [5, 0, 0], nodes: [[0], [1]], faces: 12 };

    suiteSetup(() => {
        registration = standIn('partcad.materialClusters', (args: Record<string, unknown>) => {
            asked.push(args);
            return { object: '//pkg:logo', distance: 10, clusters: [cluster] };
        });
    });

    suiteTeardown(() => registration?.dispose());

    test("asks under the 3D tab's id, about the object on screen, and posts the answer back", async () => {
        const posted: Record<string, unknown>[] = [];
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            panel: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'logo', kind: 'assembly', package: '//pkg' };
        host.panel = {
            webview: {
                postMessage: (message: Record<string, unknown>) => {
                    posted.push(message);
                    return Promise.resolve(true);
                },
            },
            dispose: () => undefined,
        };

        await host.fetchTab({ tab: '3d', token: 9, section: { z: [0, 5] } });

        assert.strictEqual(asked.length, 1);
        assert.strictEqual(asked[0].pkg, '//pkg');
        assert.strictEqual(asked[0].name, 'logo');
        assert.strictEqual(asked[0].kind, 'assembly');
        // What the view is cut to, so that only what is drawn is called out.
        assert.deepStrictEqual(asked[0].section, { z: [0, 5] });
        const answer = posted.find((message) => message.type === 'tabData');
        assert.strictEqual(answer?.tab, '3d');
        assert.strictEqual(answer?.token, 9);
        assert.deepStrictEqual(answer?.data, { object: '//pkg:logo', distance: 10, clusters: [cluster] });
        viewer.dispose();
    });
});

suite('The Digital Thread host, asked to analyse', () => {
    const sent: Record<string, unknown>[] = [];
    const registrations: vscode.Disposable[] = [];
    /** What 'cae.defaults' answers: the user configuration's implementation per analysis. */
    const defaults: Record<string, string> = {
        fea: '//pub/cae/calculix:fea',
        dynamic: '//pub/cae/calculix:dynamic',
        thermal: '//pub/cae/calculix:thermal',
        cfd: '//pub/cae/openfoam:cfd',
    };

    /** What 'cae.list' was asked with. */
    const listed: Record<string, unknown>[] = [];

    suiteSetup(() => {
        registrations.push(
            standIn('partcad.cae', (args: Record<string, unknown>) => {
                sent.push(args);
                const entry = {
                    object: '//pkg:bracket',
                    analysis: args.analysis,
                    scenario: args.scenario,
                    implementation: args.implementation ?? defaults[args.analysis as string],
                    filepath: '/tmp/bracket.png',
                    extension: 'png',
                    content: '',
                    findings: [],
                    error: null,
                };
                return { object: '//pkg:bracket', analysis: args.analysis, analyses: [entry], findings: [] };
            }),
            standIn('partcad.caeList', (args: Record<string, unknown>) => {
                listed.push(args);
                return {
                    object: '//pkg:bracket',
                    kind: 'part',
                    analyses: { fea: [{ name: 'loaded', implementation: null }], dynamic: [], thermal: [], cfd: [] },
                    errors: {},
                };
            }),
            standIn('partcad.caeDefaults', () => defaults),
        );
    });

    suiteTeardown(() => registrations.forEach((registration) => registration.dispose()));

    /** A host showing the bracket, and everything it posts to its webview. */
    function bracket(): {
        viewer: PartcadViewer;
        host: { fetchTab(message: Record<string, unknown>): Promise<void> };
        posted: Record<string, unknown>[];
    } {
        const posted: Record<string, unknown>[] = [];
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            panel: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'bracket', kind: 'part', package: '//pkg' };
        host.panel = {
            webview: {
                postMessage: (message: Record<string, unknown>) => {
                    posted.push(message);
                    return Promise.resolve(true);
                },
            },
            dispose: () => undefined,
        };
        return { viewer, host, posted };
    }

    test('the point of a sweep whose model is asked for is sent as the panel says it, and only then', async () => {
        sent.length = 0;
        const { viewer, host } = bracket();
        await host.fetchTab({ tab: 'cfd', token: 1, scenario: 'gale' });
        await host.fetchTab({ tab: 'cfd', token: 2, scenario: 'gale', point: 'yaw=45' });
        assert.deepStrictEqual(
            sent.map((args) => ['point' in args, args.point]),
            [
                [false, undefined],
                [true, 'yaw=45'],
            ],
        );
        viewer.dispose();
        const drawn = caeDrawRequest({ analysis: 'cfd', scenario: 'gale', point: 'yaw=45', draw: { format: 'glb' } });
        assert.strictEqual(drawn.point, 'yaw=45');
    });

    test('a remesh is sent only when the panel says one, a plugin or false, over what the scenario says', async () => {
        sent.length = 0;
        const { viewer, host } = bracket();
        await host.fetchTab({ tab: 'fea', token: 1, scenario: 'loaded' });
        await host.fetchTab({
            tab: 'fea',
            token: 2,
            scenario: 'loaded',
            remesh: '//pub/feature/remesh/quadwild-bimdf:quadmesh;quadSize=2',
        });
        await host.fetchTab({ tab: 'fea', token: 3, scenario: 'loaded', remesh: false });
        assert.deepStrictEqual(
            sent.map((args) => ['remesh' in args, args.remesh]),
            [
                [false, undefined],
                [true, '//pub/feature/remesh/quadwild-bimdf:quadmesh;quadSize=2'],
                [true, false],
            ],
        );
        viewer.dispose();
    });

    test('runs the scenario asked for, of the analysis each run names, overriding nothing it was not told to', async () => {
        sent.length = 0;
        const { viewer, host, posted } = bracket();

        // A run names its analysis, not the tab it is listed on: the FEA tab
        // runs the static, dynamic and thermal scenarios alike.
        // Multibody is a pane of runs, which asks for its own ('partcad.simulateRun').
        let token = 0;
        for (const tab of ANALYSES.filter((analysis) => analysis !== 'multibody')) {
            await host.fetchTab({ tab, token: ++token, scenario: 'loaded' });
        }
        // A typed implementation is the override 'pc cae <analysis> --implementation' is.
        await host.fetchTab({ tab: 'thermal', token: ++token, scenario: 'sunlit', implementation: '//mine:thermal' });

        // Without one, none is sent: the daemon runs the scenario with the one
        // it names, and failing that with the configured default. Sending the
        // default from here would outrank what the scenario names.
        assert.deepStrictEqual(
            sent.map((args) => [args.analysis, args.scenario, args.implementation, args.inline]),
            [
                ['fea', 'loaded', undefined, true],
                ['dynamic', 'loaded', undefined, true],
                ['thermal', 'loaded', undefined, true],
                ['cfd', 'loaded', undefined, true],
                ['warpage', 'loaded', undefined, true],
                ['thermal', 'sunlit', '//mine:thermal', true],
            ],
        );
        // Every answer goes back under the analysis that asked, and none of them is a refusal.
        assert.deepStrictEqual(
            posted.map((message) => [message.tab, message.token, message.error]),
            [
                ['fea', 1, undefined],
                ['dynamic', 2, undefined],
                ['thermal', 3, undefined],
                ['cfd', 4, undefined],
                ['warpage', 5, undefined],
                ['thermal', 6, undefined],
            ],
        );
        viewer.dispose();
    });

    test('looking at the Warpage tab asks for what was last answered, which a run does not say', async () => {
        sent.length = 0;
        const { viewer, host } = bracket();
        await host.fetchTab({ tab: 'warpage', token: 1, scenario: 'default', stored: true });
        await host.fetchTab({ tab: 'warpage', token: 2, scenario: 'default' });
        assert.deepStrictEqual(
            sent.map((args) => [args.analysis, args.stored]),
            [
                ['warpage', true],
                ['warpage', undefined],
            ],
        );
        viewer.dispose();
    });

    test('asks what the part declares once, for all of them, with the configured implementations beside it', async () => {
        listed.length = 0;
        const { viewer, host, posted } = bracket();

        await host.fetchTab({ tab: 'analysis', token: 7 });

        // With the token that cancels it if the panel moves on (see 'inFlight').
        assert.deepStrictEqual(
            listed.map(({ pkg, name }) => ({ pkg, name })),
            [{ pkg: '//pkg', name: 'bracket' }],
        );
        assert.ok(listed[0].cancellation);
        assert.strictEqual(posted.length, 1);
        assert.strictEqual(posted[0].tab, 'analysis');
        const data = posted[0].data as { analyses: Record<string, unknown[]>; defaults: Record<string, string> };
        assert.deepStrictEqual(Object.keys(data.analyses), ['fea', 'dynamic', 'thermal', 'cfd']);
        // The field over the model is pre-filled from these for a scenario that names none.
        assert.deepStrictEqual(data.defaults, defaults);
        viewer.dispose();
    });
});

suite('The Digital Thread host, shown something', () => {
    test('passes the tab and the scenario a show asks for on to the renderer, as they came', () => {
        const posted: Record<string, unknown>[] = [];
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as { panel: unknown };
        host.panel = {
            webview: {
                postMessage: (message: Record<string, unknown>) => {
                    posted.push(message);
                    return Promise.resolve(true);
                },
            },
            dispose: () => undefined,
        };

        // 'pc ide view --analysis-fea --scenario dropped'.
        viewer.handle({
            type: 'show',
            name: 'bracket',
            kind: 'part',
            package: '//pkg',
            tab: 'fea',
            scenario: 'dropped',
            object: null,
        });
        // And a show that asks for neither, which says so rather than leaving them out.
        viewer.handle({ type: 'show', name: 'bracket', kind: 'part', package: '//pkg', object: null });

        assert.deepStrictEqual(
            posted.map((message) => [message.type, message.tab, message.scenario]),
            [
                ['show', 'fea', 'dropped'],
                ['show', null, null],
            ],
        );
        viewer.dispose();
    });
});

suite('The Digital Thread host, and the view panel', () => {
    /** A host showing the bracket, and everything it posts to its webview. */
    function bracket(): {
        viewer: PartcadViewer;
        host: {
            fetchTab(message: Record<string, unknown>): Promise<void>;
            showSection(token: number, section: unknown): Promise<void>;
        };
        posted: Record<string, unknown>[];
    } {
        const posted: Record<string, unknown>[] = [];
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            panel: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
            showSection(token: number, section: unknown): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'bracket;length=10', kind: 'assembly', package: '//pkg' };
        host.panel = {
            webview: {
                postMessage: (message: Record<string, unknown>) => {
                    posted.push(message);
                    return Promise.resolve(true);
                },
            },
            dispose: () => undefined,
        };
        return { viewer, host, posted };
    }

    test('a render carries where it is looked at from and what it is cut to', async () => {
        const sent: Record<string, unknown>[] = [];
        const registration = standIn('partcad.renderInline', (args: Record<string, unknown>) => {
            sent.push(args);
            return { object: '//pkg:bracket', format: 'png', filename: 'b.png', extension: 'png', content: '' };
        });
        try {
            const { viewer, host } = bracket();
            await host.fetchTab({
                tab: '2d',
                token: 1,
                format: 'png',
                viewportOrigin: [0, 0, 100],
                viewportUp: [0, 1, 0],
                section: { z: [0, 5] },
            });
            assert.deepStrictEqual(sent[0].viewportOrigin, [0, 0, 100]);
            assert.deepStrictEqual(sent[0].viewportUp, [0, 1, 0]);
            assert.deepStrictEqual(sent[0].section, { z: [0, 5] });
            viewer.dispose();
        } finally {
            registration.dispose();
        }
    });

    test('a section of the 3D view is the object on screen shown again, cut, and answered once shown', async () => {
        const asked: Record<string, unknown>[] = [];
        let fail = false;
        const registration = standIn('partcad.showSection', (args: Record<string, unknown>) => {
            asked.push(args);
            if (fail) {
                throw new Error('the boolean did not complete');
            }
            return null;
        });
        try {
            const { viewer, host, posted } = bracket();
            await host.showSection(7, { x: [0, 5] });
            // The name it was shown under, parameter values and all, and its kind.
            const { mark, ...request } = asked[0];
            assert.deepStrictEqual(request, {
                pkg: '//pkg',
                name: 'bracket;length=10',
                kind: 'assembly',
                section: { x: [0, 5] },
            });
            // And the mark of what is on screen: it is that object again, and
            // its show is dropped if the user has moved on by the time it lands.
            assert.strictEqual(mark, showMarks.current());
            assert.deepStrictEqual(posted[posted.length - 1], { type: 'sectionShown', token: 7 });

            fail = true;
            await host.showSection(8, null);
            assert.deepStrictEqual(asked[1].section, null);
            assert.strictEqual(posted[posted.length - 1].token, 8);
            assert.ok(String(posted[posted.length - 1].error).includes('the boolean did not complete'));
            viewer.dispose();
        } finally {
            registration.dispose();
        }
    });

    test('how an assembly comes apart is asked of the object on screen, and an old PartCAD is said to be one', async () => {
        const asked: Record<string, unknown>[] = [];
        let failure: string | undefined;
        const offsets = [
            [0, 0, 0],
            [0, 0, 5],
        ];
        const registration = standIn('partcad.explodeOffsets', (args: Record<string, unknown>) => {
            asked.push(args);
            if (failure !== undefined) {
                throw new Error(failure);
            }
            return { object: '//pkg:bracket;length=10', offsets, ports: { top: 1 } };
        });
        try {
            const { viewer, host, posted } = bracket();
            const explode = host as unknown as { fetchExplode(token: number): Promise<void> };
            await explode.fetchExplode(3);
            const { cancellation, ...said } = asked[0];
            assert.deepStrictEqual(said, { pkg: '//pkg', name: 'bracket;length=10' });
            assert.ok(cancellation, 'the next show can cancel it');
            assert.deepStrictEqual(posted[posted.length - 1], {
                type: 'explodeOffsets',
                token: 3,
                offsets,
                ports: { top: 1 },
            });

            failure = 'It is drawn exploded already';
            await explode.fetchExplode(4);
            assert.deepStrictEqual(posted[posted.length - 1], { type: 'explodeOffsets', token: 4, error: failure });

            failure = 'Method not found: assembly.explode';
            await explode.fetchExplode(5);
            assert.match(String(posted[posted.length - 1].error), /update PartCAD/);
            viewer.dispose();
        } finally {
            registration.dispose();
        }
    });

    test('how an assembly comes apart is cancelled by the next show, and its late answer dropped', async () => {
        let release: (answer: unknown) => void = () => undefined;
        let token: vscode.CancellationToken | undefined;
        let registration: vscode.Disposable | undefined;
        const asked = new Promise<void>((resolve) => {
            registration = standIn('partcad.explodeOffsets', (args: Record<string, unknown>) => {
                token = args.cancellation as vscode.CancellationToken;
                resolve();
                return new Promise((answer) => (release = answer));
            });
        });
        try {
            const { viewer, host, posted } = bracket();
            const explode = host as unknown as { fetchExplode(token: number): Promise<void> };
            const fetching = explode.fetchExplode(3);
            await asked;
            viewer.showPackage('//pkg');
            assert.strictEqual(token?.isCancellationRequested, true);
            release({ offsets: [[0, 0, 0]] });
            await fetching;
            assert.ok(!posted.some((message) => message.type === 'explodeOffsets'));
            viewer.dispose();
        } finally {
            registration?.dispose();
        }
    });

    test('a drawing a newer one replaced on the daemon is answered as done, not as a failure', async () => {
        const registration = standIn('partcad.showSection', () => {
            // What the daemon answers a show its client sent again, cut elsewhere ('core.lanes').
            throw Object.assign(new Error('Request cancelled: a newer request asked for the same thing'), {
                code: -32800,
            });
        });
        try {
            const { viewer, host, posted } = bracket();
            await host.showSection(11, { x: [0, 5] });
            assert.deepStrictEqual(posted[posted.length - 1], { type: 'sectionShown', token: 11 });
            viewer.dispose();
        } finally {
            registration.dispose();
        }
    });

    test('how it is drawn goes with a section: the Extra details box, and what the CAM tab tries', async () => {
        const asked: Record<string, unknown>[] = [];
        const registration = standIn('partcad.showSection', (args: Record<string, unknown>) => {
            asked.push(args);
            return args.cam ? { stats: { layers: 25 } } : null;
        });
        try {
            const { viewer, host, posted } = bracket();
            const draw = host as unknown as {
                showSection(token: number, section: unknown, drawing: Record<string, unknown>): Promise<void>;
            };
            await draw.showSection(9, null, { extraDetails: false, what: 'drawing bracket' });
            assert.strictEqual(asked[0].extraDetails, false);
            assert.ok(!('cam' in asked[0]));
            const cam = { machine: 'fff', settings: { infill: '40%' } };
            await draw.showSection(10, { z: [0, 2] }, { cam });
            assert.deepStrictEqual(asked[1].cam, cam);
            assert.ok(!('extraDetails' in asked[1]));
            // What the product came to goes back with the answer.
            assert.deepStrictEqual(posted[posted.length - 1], {
                type: 'sectionShown',
                token: 10,
                stats: { layers: 25 },
            });
            viewer.dispose();
        } finally {
            registration.dispose();
        }
    });

    test("the CAM tab's Save is the daemon's, and its answer goes back", async () => {
        const asked: Record<string, unknown>[] = [];
        const registration = standIn('partcad.camSave', (args: Record<string, unknown>) => {
            asked.push(args);
            return { object: '//pkg:bracket', config: '/w/partcad.yaml', materialized: null };
        });
        try {
            const { viewer, host, posted } = bracket();
            const save = host as unknown as {
                saveCam(token: number, machine: string | undefined, settings: unknown): Promise<void>;
            };
            await save.saveCam(11, 'fff', { infill: '30%', walls: null });
            assert.deepStrictEqual(asked[0], {
                pkg: '//pkg',
                name: 'bracket;length=10',
                machine: 'fff',
                settings: { infill: '30%', walls: null },
            });
            const answer = posted[posted.length - 1];
            assert.strictEqual(answer.type, 'camSaved');
            assert.strictEqual(answer.token, 11);
            assert.deepStrictEqual((answer.data as Record<string, unknown>).config, '/w/partcad.yaml');
            viewer.dispose();
        } finally {
            registration.dispose();
        }
    });

    test("the Requirements tab's changes are the daemon's, and its answer or refusal goes back", async () => {
        const asked: Record<string, unknown>[] = [];
        let refuse = false;
        let answer: unknown = { object: '//pkg:bracket', kind: 'part', changed: "the physical property 'mass'" };
        const registration = standIn('partcad.requirementsEdit', (args: Record<string, unknown>) => {
            asked.push(args);
            if (refuse) {
                throw new Error("The physical property 'mass' is required already: say '--replace' to replace it");
            }
            return answer;
        });
        try {
            const { viewer, host, posted } = bracket();
            const edit = host as unknown as {
                editRequirement(token: number, edit: unknown, target: unknown): Promise<void>;
            };
            const change = { op: 'add', requirement: 'physics', name: 'mass', value: '>0', text: true };
            const target = { package: '//pkg', name: 'bracket;length=10', kind: 'assembly' };
            await edit.editRequirement(12, change, target);
            assert.deepStrictEqual(asked[0], {
                pkg: '//pkg',
                name: 'bracket;length=10',
                kind: 'assembly',
                edit: change,
            });
            assert.deepStrictEqual(posted[posted.length - 1], {
                type: 'requirementEdited',
                token: 12,
                changed: "the physical property 'mass'",
            });
            refuse = true;
            await edit.editRequirement(13, change, target);
            const refusal = posted[posted.length - 1];
            assert.strictEqual(refusal.type, 'requirementEdited');
            assert.match(String(refusal.error), /required already/);
            // No answer at all is the daemon having changed nothing, which is not said as a change.
            refuse = false;
            answer = null;
            await edit.editRequirement(15, change, target);
            assert.match(String(posted[posted.length - 1].error), /changed nothing/);
            // Made on an object no longer on screen: refused here, and the daemon is not asked.
            await edit.editRequirement(14, change, { ...target, name: 'bracket' });
            assert.strictEqual(asked.length, 3);
            assert.match(String(posted[posted.length - 1].error), /Another object was shown/);
            viewer.dispose();
        } finally {
            registration.dispose();
        }
    });

    test('a show says what it was cut to - absent from a PartCAD that cannot cut - as it came', () => {
        const { viewer, posted } = bracket();
        viewer.handle({ type: 'show', name: 'bracket', kind: 'part', package: '//pkg', object: null, section: null });
        viewer.handle({
            type: 'show',
            name: 'bracket',
            kind: 'part',
            package: '//pkg',
            object: null,
            section: { y: [0, 15] },
        });
        viewer.handle({ type: 'show', name: 'bracket', kind: 'part', package: '//pkg', object: null });
        assert.deepStrictEqual(
            posted.map((message) => message.section),
            [null, { y: [0, 15] }, undefined],
        );
        viewer.dispose();
    });
});

suite('The Digital Thread host, moving on', () => {
    /** The tokens each command was asked with, and a way to answer each call. */
    const asked: {
        command: string;
        args: Record<string, unknown>;
        token: vscode.CancellationToken;
        answer: () => void;
    }[] = [];
    const registrations: vscode.Disposable[] = [];

    suiteSetup(() => {
        for (const command of ['partcad.bom', 'partcad.cae', 'partcad.supplyQuote', 'partcad.componentPrices']) {
            registrations.push(
                standIn(
                    command,
                    (args: Record<string, unknown>) =>
                        new Promise((resolve) =>
                            asked.push({
                                command,
                                args,
                                token: args.cancellation as vscode.CancellationToken,
                                answer: () => resolve({}),
                            }),
                        ),
                ),
            );
        }
        registrations.push(standIn('partcad.caeDefaults', () => ({})));
    });

    suiteTeardown(() => registrations.forEach((registration) => registration.dispose()));

    function shown(): {
        viewer: PartcadViewer;
        host: { fetchTab(message: Record<string, unknown>): Promise<void> };
    } {
        asked.length = 0;
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            panel: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'bracket', kind: 'part', package: '//pkg' };
        host.panel = { webview: { postMessage: () => Promise.resolve(true) }, dispose: () => undefined };
        return { viewer, host };
    }

    async function until(condition: () => boolean): Promise<void> {
        for (let i = 0; i < 500 && !condition(); i++) {
            await new Promise((resolve) => setTimeout(resolve, 10));
        }
        assert.ok(condition());
    }

    test('a tab asked again cancels what it asked before, and nothing else', async () => {
        const { viewer, host } = shown();
        const first = host.fetchTab({ tab: 'bom', token: 1 });
        const other = host.fetchTab({ tab: 'supply', token: 2 });
        await until(() => asked.length === 2);
        const second = host.fetchTab({ tab: 'bom', token: 3 });
        await until(() => asked.length === 3);

        assert.strictEqual(asked[0].token.isCancellationRequested, true);
        assert.strictEqual(asked[1].token.isCancellationRequested, false);
        assert.strictEqual(asked[2].token.isCancellationRequested, false);
        asked.forEach((call) => call.answer());
        await Promise.all([first, other, second]);
        viewer.dispose();
    });

    test('the Buy tab and the component prices say which quotes to ask for again', async () => {
        const { viewer, host } = shown();
        const pending = [
            host.fetchTab({ tab: 'supply', token: 1, quotes: 'anew' }),
            host.fetchTab({ tab: 'design', token: 2, quotes: 'more' }),
            host.fetchTab({ tab: 'bom', token: 3 }),
        ];
        await until(() => asked.length === 3);
        const sent = Object.fromEntries(asked.map((call) => [call.command, call.args]));
        assert.strictEqual(sent['partcad.supplyQuote'].quotes, 'anew');
        assert.strictEqual(sent['partcad.componentPrices'].quotes, 'more');
        assert.ok(!('quotes' in sent['partcad.bom']));
        asked.forEach((call) => call.answer());
        await Promise.all(pending);
        viewer.dispose();
    });

    test('another object cancels everything asked for the last one', async () => {
        const { viewer, host } = shown();
        const pending = [
            host.fetchTab({ tab: 'bom', token: 1 }),
            host.fetchTab({ tab: 'fea', token: 2, scenario: 'a' }),
        ];
        await until(() => asked.length === 2);
        viewer.handle({ type: 'show', name: 'nut', kind: 'part', package: '//pkg', object: null });

        assert.deepStrictEqual(
            asked.map((call) => call.token.isCancellationRequested),
            [true, true],
        );
        asked.forEach((call) => call.answer());
        await Promise.all(pending);
        viewer.dispose();
    });

    test('the same object posted again cancels everything asked for before it', async () => {
        // A webview that reloaded says 'ready', and one that lacked geometry it
        // was thought to hold says 'geometryMissing': either way it is posted
        // the show again, and starts over - asking again for what it wants.
        asked.length = 0;
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        let receive: ((message: Record<string, unknown>) => void) | undefined;
        const nothing = { dispose: () => undefined };
        const panel = {
            active: false,
            visible: false,
            webview: {
                options: {},
                html: '',
                cspSource: '',
                asWebviewUri: (uri: vscode.Uri) => uri,
                postMessage: () => Promise.resolve(true),
                onDidReceiveMessage: (listener: (message: Record<string, unknown>) => void) => {
                    receive = listener;
                    return nothing;
                },
            },
            onDidDispose: () => nothing,
            onDidChangeViewState: () => nothing,
            dispose: () => undefined,
        };
        viewer.restore(panel as unknown as vscode.WebviewPanel);
        viewer.handle({ type: 'show', name: 'bracket', kind: 'part', package: '//pkg', object: null });
        assert.ok(receive);

        for (const type of ['ready', 'geometryMissing']) {
            const before = asked.length;
            receive({ type: 'fetchTab', tab: 'bom', token: before + 1 });
            receive({ type: 'fetchTab', tab: 'supply', token: before + 2 });
            await until(() => asked.length === before + 2);
            receive({ type, digests: [] });

            assert.deepStrictEqual(
                asked.slice(before).map((call) => call.token.isCancellationRequested),
                [true, true],
                type,
            );
        }
        asked.forEach((call) => call.answer());
        viewer.dispose();
    });

    test('what is chosen while the Quotes view is in front is brought in front of it', () => {
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const nothing = { dispose: () => undefined };
        const revealed: unknown[][] = [];
        const panel = {
            visible: false,
            viewColumn: vscode.ViewColumn.Two,
            reveal: (...how: unknown[]) => revealed.push(how),
            webview: {
                asWebviewUri: (uri: vscode.Uri) => uri,
                postMessage: () => Promise.resolve(true),
                onDidReceiveMessage: () => nothing,
            },
            onDidDispose: () => nothing,
            onDidChangeViewState: () => nothing,
            dispose: () => undefined,
        };
        viewer.restore(panel as unknown as vscode.WebviewPanel);
        const show = (more = {}) =>
            viewer.handle({ type: 'show', name: 'nut', kind: 'part', package: '//pkg', object: null, ...more });
        // Behind a file it stays, as it always has, and behind quotes in another column.
        show();
        const quotes = { viewColumn: vscode.ViewColumn.Three, visible: true };
        viewer.neighbour = () => quotes;
        show();
        assert.deepStrictEqual(revealed, []);
        quotes.viewColumn = vscode.ViewColumn.Two;
        // Both behind a file.
        quotes.visible = false;
        show();
        assert.deepStrictEqual(revealed, []);
        quotes.visible = true;
        // The same object drawn another way was not chosen now.
        show({ keepCamera: true });
        assert.deepStrictEqual(revealed, []);
        show();
        // The focus stays where it was chosen.
        assert.deepStrictEqual(revealed, [[undefined, true]]);
        panel.visible = true;
        show();
        assert.strictEqual(revealed.length, 1);
        viewer.dispose();
    });

    test('runs of an analysis do not replace one another', async () => {
        // A user who retypes the implementation and runs again has asked twice.
        const { viewer, host } = shown();
        const pending = [
            host.fetchTab({ tab: 'fea', token: 1, scenario: 'loaded' }),
            host.fetchTab({ tab: 'fea', token: 2, scenario: 'loaded', implementation: '//mine:fea' }),
        ];
        await until(() => asked.length === 2);

        assert.deepStrictEqual(
            asked.map((call) => call.token.isCancellationRequested),
            [false, false],
        );
        asked.forEach((call) => call.answer());
        await Promise.all(pending);
        viewer.dispose();
    });
});

suite('The Digital Thread host, and CMF', () => {
    const sent: Record<string, unknown>[] = [];
    let registration: vscode.Disposable | undefined;

    suiteSetup(() => {
        registration = standIn('partcad.cmfInfo', (args: Record<string, unknown>) => {
            sent.push(args);
            return { object: `${args.pkg}:${args.name}`, kind: args.kind, items: [] };
        });
    });

    suiteTeardown(() => registration?.dispose());

    /** A host whose webview records what it is posted. */
    function host(): {
        viewer: PartcadViewer;
        internals: { lastShow: unknown; fetchTab(message: Record<string, unknown>): Promise<void> };
        posted: Record<string, unknown>[];
    } {
        const posted: Record<string, unknown>[] = [];
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const internals = viewer as unknown as {
            lastShow: unknown;
            panel: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        internals.panel = {
            webview: {
                postMessage: (message: Record<string, unknown>) => {
                    posted.push(message);
                    return Promise.resolve(true);
                },
            },
            dispose: () => undefined,
        };
        return { viewer, internals, posted };
    }

    test('a declaration is shown with no object, its package and its kind, and asks for no tab', () => {
        const { viewer, posted } = host();

        viewer.showDeclaration('//pkg', 'Medium Stone Grey', 'color');

        assert.strictEqual(posted.length, 1);
        const { type, name, kind, package: pkg, object, tab } = posted[0];
        assert.deepStrictEqual(
            { type, name, kind, pkg, object, tab },
            { type: 'show', name: 'Medium Stone Grey', kind: 'color', pkg: '//pkg', object: null, tab: null },
        );
        viewer.dispose();
    });

    test("the CMF tab asks about what is shown by its kind: a declaration's, or an object's", async () => {
        const { viewer, internals, posted } = host();

        viewer.showDeclaration('//pkg', 'satin', 'finish');
        await internals.fetchTab({ tab: 'cmf', token: 1 });
        internals.lastShow = { type: 'show', name: 'housing', kind: 'part', package: '//pkg' };
        await internals.fetchTab({ tab: 'cmf', token: 2 });
        // Shown by a PartCAD that did not say what it is: the daemon looks it up.
        internals.lastShow = { type: 'show', name: 'housing', package: '//pkg' };
        await internals.fetchTab({ tab: 'cmf', token: 3 });

        assert.deepStrictEqual(
            sent.map((args) => [args.pkg, args.name, args.kind]),
            [
                ['//pkg', 'satin', 'finish'],
                ['//pkg', 'housing', 'part'],
                ['//pkg', 'housing', undefined],
            ],
        );
        const answers = posted.filter((message) => message.type === 'tabData');
        assert.deepStrictEqual(
            answers.map((message) => [message.tab, message.token]),
            [
                ['cmf', 1],
                ['cmf', 2],
                ['cmf', 3],
            ],
        );
        viewer.dispose();
    });
});

suite('The Digital Thread host, asked by an Operations tab', () => {
    /** What each Operations command was asked with, and a way to answer it. */
    const asked: { command: string; args: Record<string, unknown>; answer: (data: unknown) => void }[] = [];
    /** What the next call of a command throws, instead of waiting for an answer. */
    const failing = new Map<string, unknown>();
    const registrations: vscode.Disposable[] = [];

    suiteSetup(() => {
        for (const command of [
            'partcad.opsRevList',
            'partcad.opsRevDiff',
            'partcad.opsRevNew',
            'partcad.opsDepsList',
            'partcad.opsUsedBy',
        ]) {
            registrations.push(
                standIn(command, (args: Record<string, unknown>) => {
                    const error = failing.get(command);
                    if (error !== undefined) {
                        failing.delete(command);
                        return Promise.reject(error);
                    }
                    return new Promise((resolve) => asked.push({ command, args, answer: resolve }));
                }),
            );
        }
    });

    suiteTeardown(() => registrations.forEach((registration) => registration.dispose()));

    function shown(): {
        viewer: PartcadViewer;
        internals: {
            fetchTab(message: Record<string, unknown>): Promise<void>;
            opsWrite(
                token: number,
                tab: string,
                ops: unknown,
                made: unknown,
                directory: string | null | undefined,
            ): Promise<void>;
        };
        posted: Record<string, unknown>[];
    } {
        asked.length = 0;
        const posted: Record<string, unknown>[] = [];
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const internals = viewer as unknown as {
            lastShow: unknown;
            panel: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
            opsWrite(
                token: number,
                tab: string,
                ops: unknown,
                made: unknown,
                directory: string | null | undefined,
            ): Promise<void>;
        };
        internals.lastShow = { type: 'show', name: 'bracket', kind: 'part', package: '//pkg' };
        internals.panel = {
            webview: {
                postMessage: (message: Record<string, unknown>) => {
                    posted.push(message);
                    return Promise.resolve(true);
                },
            },
            dispose: () => undefined,
        };
        return { viewer, internals, posted };
    }

    async function until(condition: () => boolean): Promise<void> {
        for (let i = 0; i < 500 && !condition(); i++) {
            await new Promise((resolve) => setTimeout(resolve, 10));
        }
        assert.ok(condition());
    }

    test('a question is about the object, its package, or the package at a state', async () => {
        const { viewer, internals } = shown();
        const pending = [
            internals.fetchTab({
                tab: 'revisions',
                token: 1,
                ops: { method: 'ops.rev.diff', params: { from: 'HEAD', to: 'WORKTREE' } },
            }),
            internals.fetchTab({ tab: 'revisions', token: 2, ops: { method: 'ops.deps.list', at: 'abc' } }),
            internals.fetchTab({ tab: 'revisions', token: 3, ops: { method: 'ops.used_by', at: 'abc', whole: true } }),
            // Opened with no question named: the tab's own first one.
            internals.fetchTab({ tab: 'dependencies', token: 4 }),
        ];
        await until(() => asked.length === 4);

        assert.deepStrictEqual(
            asked.map(({ command, args }) => [command, args.pkg, args.name, args.kind, args.from, args.to]),
            [
                ['partcad.opsRevDiff', '//pkg', 'bracket', 'part', 'HEAD', 'WORKTREE'],
                ['partcad.opsDepsList', '//pkg@abc', 'bracket', 'part', undefined, undefined],
                ['partcad.opsUsedBy', '//pkg@abc', 'bracket', 'package', undefined, undefined],
                ['partcad.opsDepsList', '//pkg', 'bracket', 'part', undefined, undefined],
            ],
        );
        asked.forEach((call) => call.answer({}));
        await Promise.all(pending);
        viewer.dispose();
    });

    test('a newer question of one kind cancels only the older one of that kind', async () => {
        const { viewer, internals } = shown();
        const pending = [
            internals.fetchTab({ tab: 'revisions', token: 1, ops: { method: 'ops.rev.list' } }),
            internals.fetchTab({ tab: 'revisions', token: 2, ops: { method: 'ops.rev.diff', params: { from: 'a' } } }),
        ];
        await until(() => asked.length === 2);
        pending.push(
            internals.fetchTab({ tab: 'revisions', token: 3, ops: { method: 'ops.rev.diff', params: { from: 'b' } } }),
        );
        await until(() => asked.length === 3);

        const cancelled = asked.map(
            ({ args }) => (args.cancellation as vscode.CancellationToken).isCancellationRequested,
        );
        assert.deepStrictEqual(cancelled, [false, true, false]);
        asked.forEach((call) => call.answer({}));
        await Promise.all(pending);
        viewer.dispose();
    });

    test('a change is never asked as a question', async () => {
        const { viewer, internals, posted } = shown();

        await internals.fetchTab({ tab: 'revisions', token: 1, ops: { method: 'ops.rev.new' } });

        assert.strictEqual(asked.length, 0);
        assert.ok(String(posted.find((message) => message.type === 'tabData')?.error).includes('nothing to fill'));
        viewer.dispose();
    });

    test('a new revision is made as the user git names here, and another show does not take it back', async () => {
        const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'partcad-revision-'));
        try {
            execFileSync('git', ['init', '-q'], { cwd: directory });
            execFileSync('git', ['config', 'user.name', 'Ada Lovelace'], { cwd: directory });
            execFileSync('git', ['config', 'user.email', 'ada@example.com'], { cwd: directory });
            const { viewer, internals, posted } = shown();
            const made = internals.opsWrite(
                7,
                'revisions',
                { method: 'ops.rev.new', params: { message: 'Longer', expectIndex: 'abc' } },
                { package: '//pkg', name: 'bracket', kind: 'part' },
                directory,
            );
            await until(() => asked.length === 1);
            viewer.handle({ type: 'show', name: 'nut', kind: 'part', package: '//pkg', object: null });

            const { command, args, answer } = asked[0];
            assert.strictEqual(command, 'partcad.opsRevNew');
            assert.deepStrictEqual(args.author, { name: 'Ada Lovelace', email: 'ada@example.com' });
            assert.deepStrictEqual([args.message, args.expectIndex, args.pkg], ['Longer', 'abc', '//pkg']);
            assert.strictEqual(args.cancellation, undefined);
            answer({ sha: 'c0ffee', short: 'c0ffee', summary: 'Longer', checks: [] });
            await made;

            const written = posted.find((message) => message.type === 'opsWritten');
            assert.strictEqual(written?.token, 7);
            assert.deepStrictEqual((written?.data as { author?: unknown }).author, {
                name: 'Ada Lovelace',
                email: 'ada@example.com',
            });
            viewer.dispose();
        } finally {
            fs.rmSync(directory, { recursive: true, force: true });
        }
    });

    test('a revision refused says which reason, for the tab to ask the user', async () => {
        const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'partcad-revision-'));
        try {
            execFileSync('git', ['init', '-q'], { cwd: directory });
            execFileSync('git', ['config', 'user.name', 'Ada Lovelace'], { cwd: directory });
            execFileSync('git', ['config', 'user.email', 'ada@example.com'], { cwd: directory });
            const { viewer, internals, posted } = shown();
            failing.set('partcad.opsRevNew', {
                code: -32002,
                message: 'Also staged: //other',
                data: { code: 'others-staged', status: { staged: [] } },
            });

            await internals.opsWrite(
                8,
                'revisions',
                { method: 'ops.rev.new', params: { message: 'm' } },
                { package: '//pkg', name: 'bracket', kind: 'part' },
                directory,
            );

            const written = posted.find((message) => message.type === 'opsWritten');
            assert.strictEqual(written?.error, 'Also staged: //other');
            assert.deepStrictEqual(written?.refusal, { code: 'others-staged', status: { staged: [] } });
            viewer.dispose();
        } finally {
            fs.rmSync(directory, { recursive: true, force: true });
        }
    });

    test('a change asked on another object than the one shown is not made', async () => {
        const { viewer, internals, posted } = shown();

        await internals.opsWrite(
            9,
            'dependencies',
            { method: 'ops.deps.add', params: { name: 'std', location: '../std' } },
            { package: '//pkg', name: 'nut', kind: 'part' },
            null,
        );

        assert.strictEqual(asked.length, 0);
        assert.ok(
            String(posted.find((message) => message.type === 'opsWritten')?.error).includes('nothing was changed'),
        );
        viewer.dispose();
    });
});

suite('What the Multibody tab asks for', () => {
    test('the simulation selected and no other: its name exactly, not as a prefix', () => {
        // '-f' is a prefix, so 'dropped' alone ran 'dropped_in_gazebo' as well
        // and drew what that one said over the run on screen.
        const request = simulateRunRequest({ pkg: '//p', name: 'arm', kind: 'assembly', scenario: 'dropped' });
        assert.strictEqual(request.filter, 'dropped');
        assert.strictEqual(request.exact, true);
        assert.strictEqual(request.assembly, true);
        assert.strictEqual(request.inline, true);
        assert.ok(!('pictures' in request));
    });

    test('after a watch, its verdict alone: no picture drawn and no second video (review D4)', () => {
        const request = simulateRunRequest({ pkg: '//p', name: 'arm', scenario: 'dropped', pictures: false });
        assert.strictEqual(request.pictures, false);
        assert.strictEqual(request.inline, true);
    });
});

suite("The Digital Thread host, asked what a tab's file types read", () => {
    const asked: Record<string, unknown>[] = [];
    let registrations: vscode.Disposable[] = [];

    suiteSetup(() => {
        registrations = [
            standIn('partcad.outputFormats', (args: Record<string, unknown>) => {
                asked.push(args);
                return { subject: 'design', formats: [], groups: {} };
            }),
        ];
    });

    suiteTeardown(() => registrations.forEach((registration) => registration.dispose()));

    test("asks 'output.formats' about the object on screen, whatever the question names", async () => {
        // What a tab enables its controls by (7.2, 10.2): the subject and the
        // verb the tab names, about the object the panel shows - never another
        // package or object a question could carry.
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const posted: Record<string, unknown>[] = [];
        const host = viewer as unknown as {
            lastShow: unknown;
            panel: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.panel = { webview: { postMessage: (message: Record<string, unknown>) => posted.push(message) } };
        host.lastShow = { type: 'show', name: 'logo', kind: 'part', package: '//pkg' };
        asked.length = 0;
        await host.fetchTab({
            tab: '2d',
            token: 31,
            formats: { subject: 'design', verb: 'render', pkg: '//elsewhere', name: 'other' },
        });
        assert.strictEqual(asked.length, 1);
        const request = outputFormatsRequest(asked[0]);
        assert.deepStrictEqual(request, {
            subject: 'design',
            verb: 'render',
            package: '//pkg',
            object: 'logo',
            kind: 'part',
        });
        // The answer goes back under the question's token, to the tab that asked.
        const answer = posted.find((message) => message.token === 31);
        assert.ok(answer, JSON.stringify(posted));
        assert.strictEqual(answer!.tab, '2d');
        assert.deepStrictEqual((answer!.data as Record<string, unknown>).groups, {});
        host.panel = undefined;
        viewer.dispose();
    });

    test('a question of an analysis or a simulation names its run, and nothing else is sent', () => {
        assert.deepStrictEqual(
            outputFormatsRequest({
                subject: 'cae',
                verb: 'render',
                pkg: '//pkg',
                name: 'bracket',
                analyses: ['fea'],
                scenario: 'load',
                implementation: undefined,
                cancellation: {},
            }),
            {
                subject: 'cae',
                verb: 'render',
                package: '//pkg',
                object: 'bracket',
                analyses: ['fea'],
                scenario: 'load',
            },
        );
        assert.deepStrictEqual(
            outputFormatsRequest({
                subject: 'simulation',
                pkg: '//pkg',
                name: 'arm',
                kind: 'assembly',
                filter: 'swing',
                plugin: null,
            }),
            { subject: 'simulation', package: '//pkg', object: 'arm', kind: 'assembly', filter: 'swing' },
        );
    });
});

suite("The Digital Thread host, asked to draw an analysis's run again", () => {
    /** Every draw asked of the backend, and how to answer each. */
    const drew: { args: Record<string, unknown>; answer: (value: unknown) => void }[] = [];
    const ran: Record<string, unknown>[] = [];
    const registrations: vscode.Disposable[] = [];

    suiteSetup(() => {
        registrations.push(
            standIn(
                'partcad.caeDraw',
                (args: Record<string, unknown>) => new Promise((answer) => drew.push({ args, answer })),
            ),
            standIn('partcad.cae', (args: Record<string, unknown>) => {
                ran.push(args);
                return { object: '//pkg:bracket', analysis: args.analysis, analyses: [], findings: [] };
            }),
        );
    });

    suiteTeardown(() => registrations.forEach((registration) => registration.dispose()));

    function bracket(): {
        viewer: PartcadViewer;
        host: { fetchTab(message: Record<string, unknown>): Promise<void> };
        posted: Record<string, unknown>[];
    } {
        const posted: Record<string, unknown>[] = [];
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            panel: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'bracket', kind: 'part', package: '//pkg' };
        host.panel = {
            webview: {
                postMessage: (message: Record<string, unknown>) => {
                    posted.push(message);
                    return Promise.resolve(true);
                },
            },
            dispose: () => undefined,
        };
        return { viewer, host, posted };
    }

    /** Until the backend has been asked as often as 'count' says. */
    async function asked(count: number): Promise<void> {
        for (let i = 0; i < 200 && drew.length < count; i++) {
            await new Promise((resolve) => setTimeout(resolve, 5));
        }
        assert.strictEqual(drew.length, count);
    }

    test('draws the run of the scenario, solver and remesh asked, and runs nothing', async () => {
        drew.length = 0;
        ran.length = 0;
        const { viewer, host, posted } = bracket();
        const draw = { format: 'glb', field: 'displacement', step: 2, range: '0:1', deformation: 10 };
        const fetched = host.fetchTab({
            tab: 'dynamic',
            token: 4,
            scenario: 'swing',
            implementation: '//mine:dynamic',
            remesh: false,
            draw,
        });
        await asked(1);
        const { args } = drew[0];
        assert.strictEqual(args.analysis, 'dynamic');
        assert.strictEqual(args.scenario, 'swing');
        assert.strictEqual(args.implementation, '//mine:dynamic');
        assert.strictEqual(args.remesh, false);
        assert.deepStrictEqual(args.draw, draw);
        // Bytes back, whichever way the daemon sent them.
        drew[0].answer({
            exports: [{ stem: 'bracket.dynamic.swing', files: [{ name: 'x.glb', content: 'iVBORw==' }] }],
        });
        await fetched;
        assert.deepStrictEqual(ran, []);
        const answer = posted.find((message) => message.type === 'tabData' && message.token === 4);
        const content = (answer?.data as { exports: { files: { content: unknown }[] }[] }).exports[0].files[0].content;
        assert.ok(content instanceof Uint8Array);
        assert.deepStrictEqual([...content], [137, 80, 78, 71]);
        viewer.dispose();
    });

    test('a newer choice about a run takes back what is in flight for it, of any type, and nothing of another run (review D8)', async () => {
        drew.length = 0;
        const { viewer, host } = bracket();
        const run = host.fetchTab({ tab: 'fea', token: 1, scenario: 'loaded' });
        const first = host.fetchTab({ tab: 'fea', token: 2, scenario: 'loaded', draw: { format: 'glb', step: 1 } });
        await asked(1);
        // "Play": the video takes back the colouring still in flight...
        const video = host.fetchTab({ tab: 'fea', token: 3, scenario: 'loaded', draw: { format: 'webm' } });
        await asked(2);
        // ... and a glb chosen while the video is drawn takes the video back.
        const second = host.fetchTab({ tab: 'fea', token: 4, scenario: 'loaded', draw: { format: 'glb', step: 2 } });
        await asked(3);
        // Another scenario's drawing, or the same with another solver, is another run's.
        const other = host.fetchTab({ tab: 'fea', token: 5, scenario: 'sized', draw: { format: 'glb' } });
        const solver = host.fetchTab({
            tab: 'fea',
            token: 6,
            scenario: 'loaded',
            implementation: '//mine:fea',
            draw: { format: 'glb' },
        });
        await asked(5);
        const cancelled = drew.map(
            ({ args }) => (args.cancellation as vscode.CancellationToken).isCancellationRequested,
        );
        assert.deepStrictEqual(cancelled, [true, true, false, false, false]);
        drew.forEach(({ answer }) => answer({ exports: [] }));
        await Promise.all([run, first, video, second, other, solver]);
        viewer.dispose();
    });

    test('a tab\'s drawings are taken back when it is left, and one run\'s when its "Stop" is pressed (review D8)', async () => {
        drew.length = 0;
        const { viewer, host } = bracket();
        const pending = [
            host.fetchTab({ tab: 'fea', token: 1, scenario: 'loaded', draw: { format: 'webm' } }),
            host.fetchTab({ tab: 'fea', token: 2, scenario: 'sized', draw: { format: 'webm' } }),
            host.fetchTab({ tab: 'thermal', token: 3, scenario: 'hot', draw: { format: 'glb' } }),
        ];
        await asked(3);
        const inFlight = (
            viewer as unknown as { inFlight: { cancel(key: string): void; cancelMatching(p: string): void } }
        ).inFlight;
        // "Stop" on 'loaded': that run's drawing alone.
        inFlight.cancel(
            inFlightKey({ tab: 'fea', scenario: 'loaded', draw: { format: '' } }, 'partcad.caeDraw', undefined)!,
        );
        const cancelled = () =>
            drew.map(({ args }) => (args.cancellation as vscode.CancellationToken).isCancellationRequested);
        assert.deepStrictEqual(cancelled(), [true, false, false]);
        // The FEA tab left: every drawing it has in flight, and not the thermal tab's.
        inFlight.cancelMatching('fea:draw:');
        assert.deepStrictEqual(cancelled(), [true, true, false]);
        drew.forEach(({ answer }) => answer({ exports: [] }));
        await Promise.all(pending);
        viewer.dispose();
    });

    test("asks 'cae.render' for that run, drawn by the type, its options only where the tab said them", () => {
        assert.deepStrictEqual(
            caeDrawRequest({
                pkg: '//pkg',
                name: 'bracket',
                analysis: 'dynamic',
                scenario: 'swing',
                implementation: '//mine:dynamic',
                remesh: false,
                draw: { format: 'glb', field: 'displacement', step: 2, range: 'allowable', deformation: 10 },
            }),
            {
                package: '//pkg',
                object: 'bracket',
                analyses: ['dynamic'],
                scenario: 'swing',
                implementation: '//mine:dynamic',
                remesh: false,
                format: 'glb',
                field: 'displacement',
                step: 2,
                range: 'allowable',
                deformation: 10,
            },
        );
        // Nothing said, nothing sent: the type's own defaults, and the scenario's solver and remesh - but for the
        // codec of a video, which is the one this editor plays (review E1 of the N re-check).
        assert.deepStrictEqual(
            caeDrawRequest({
                pkg: '//pkg',
                name: 'bracket',
                analysis: 'fea',
                scenario: 'loaded',
                draw: { format: 'webm' },
            }),
            {
                package: '//pkg',
                object: 'bracket',
                analyses: ['fea'],
                scenario: 'loaded',
                format: 'webm',
                credit: false,
                codec: 'vp8',
            },
        );
    });

    test('a warpage analysis is drawn from what it last answered, and never run by its controls', () => {
        const run = { pkg: '//pkg', name: 'printed', scenario: 'default', draw: { format: 'glb', deformation: 10 } };
        assert.strictEqual(caeDrawRequest({ ...run, analysis: 'warpage' }).stored, true);
        assert.ok(!('stored' in caeDrawRequest({ ...run, analysis: 'fea' })));
    });

    test("a choice made while the result is cut asks 'cae.render' for it cut to that section (review D9)", () => {
        assert.deepStrictEqual(
            caeDrawRequest({
                pkg: '//pkg',
                name: 'bracket',
                analysis: 'fea',
                scenario: 'loaded',
                draw: { format: 'glb', field: 'displacement', deformation: 5, section: { x: [0, 5], z: [1, 2] } },
            }),
            {
                package: '//pkg',
                object: 'bracket',
                analyses: ['fea'],
                scenario: 'loaded',
                format: 'glb',
                field: 'displacement',
                deformation: 5,
                section: { x: [0, 5], z: [1, 2] },
            },
        );
    });
});

suite('The Digital Thread host, and what a request is kept in flight under (review D2)', () => {
    const draws: { args: Record<string, unknown>; answer: (value: unknown) => void }[] = [];
    let registration: vscode.Disposable | undefined;

    suiteSetup(() => {
        registration = standIn(
            'partcad.simulateDraw',
            (args: Record<string, unknown>) =>
                new Promise((answer, fail) => {
                    draws.push({ args, answer });
                    // As the backend does: a request cancelled is answered as cancelled.
                    (args.cancellation as vscode.CancellationToken).onCancellationRequested(() =>
                        fail(new vscode.CancellationError()),
                    );
                }),
        );
    });

    suiteTeardown(() => registration?.dispose());

    function block(): {
        viewer: PartcadViewer;
        host: { fetchTab(message: Record<string, unknown>): Promise<void> };
        posted: Record<string, unknown>[];
    } {
        draws.length = 0;
        const posted: Record<string, unknown>[] = [];
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            panel: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'unstable', kind: 'assembly', package: '//pkg' };
        host.panel = {
            webview: {
                postMessage: (message: Record<string, unknown>) => {
                    posted.push(message);
                    return Promise.resolve(true);
                },
            },
            dispose: () => undefined,
        };
        return { viewer, host, posted };
    }

    async function drawn(count: number): Promise<void> {
        for (let i = 0; i < 200 && draws.length < count; i++) {
            await new Promise((resolve) => setTimeout(resolve, 5));
        }
        assert.strictEqual(draws.length, count);
    }

    function cancelled(): boolean[] {
        return draws.map(({ args }) => (args.cancellation as vscode.CancellationToken).isCancellationRequested);
    }

    test('a second simulation chosen while the first is watched takes back nothing of the first', async () => {
        const { viewer, host } = block();
        const watch = { format: 'webm', live: true, closeOnCancel: false };
        const first = host.fetchTab({ tab: 'qualification-multibody', token: 1, scenario: 'falls', draw: watch });
        await drawn(1);
        const second = host.fetchTab({
            tab: 'qualification-multibody',
            token: 2,
            scenario: 'falls_in_gazebo',
            draw: watch,
        });
        await drawn(2);
        // And the same simulation with another plugin is another run too.
        const third = host.fetchTab({
            tab: 'qualification-multibody',
            token: 3,
            scenario: 'falls',
            plugin: '//x:y',
            draw: watch,
        });
        await drawn(3);
        assert.deepStrictEqual(cancelled(), [false, false, false]);
        draws.forEach(({ answer }) => answer({ exports: [] }));
        await Promise.all([first, second, third]);
        viewer.dispose();
    });

    test('a picture taken back by a newer one of its run and moment is told so, and can be asked again', async () => {
        const { viewer, host, posted } = block();
        const first = host.fetchTab({
            tab: 'qualification-multibody',
            token: 1,
            scenario: 'falls',
            draw: { format: 'png', at: 'before' },
        });
        await drawn(1);
        const other = host.fetchTab({
            tab: 'qualification-multibody',
            token: 2,
            scenario: 'falls',
            draw: { format: 'png', at: 'after' },
        });
        await drawn(2);
        const again = host.fetchTab({
            tab: 'qualification-multibody',
            token: 3,
            scenario: 'falls',
            draw: { format: 'png', at: 'before' },
        });
        await drawn(3);
        assert.deepStrictEqual(cancelled(), [true, false, false]);
        await first;
        // Told, under its own token, that nothing of it will come.
        assert.deepStrictEqual(
            posted.filter((message) => message.token === 1),
            [{ type: 'tabData', tab: 'qualification-multibody', token: 1, cancelled: true }],
        );
        draws.slice(1).forEach(({ answer }) => answer({ exports: [] }));
        await Promise.all([other, again]);
        assert.strictEqual(posted.filter((message) => message.cancelled).length, 1);
        viewer.dispose();
    });

    test('each key names the run it is about: its tab, scenario, plugin or solver and remesh, type and moment', () => {
        const draw = (format: string, at?: string) => ({ format, ...(at === undefined ? {} : { at }) });
        const keys = [
            inFlightKey(
                { tab: 'qualification-multibody', scenario: 'a', draw: draw('png', 'before') },
                'partcad.simulateDraw',
                undefined,
            ),
            inFlightKey(
                { tab: 'qualification-multibody', scenario: 'b', draw: draw('png', 'before') },
                'partcad.simulateDraw',
                undefined,
            ),
            inFlightKey(
                { tab: 'qualification-multibody', scenario: 'a', plugin: 'p', draw: draw('png', 'before') },
                'partcad.simulateDraw',
                undefined,
            ),
            inFlightKey(
                { tab: 'qualification-multibody', scenario: 'a', draw: draw('png', 'after') },
                'partcad.simulateDraw',
                undefined,
            ),
            inFlightKey(
                { tab: 'qualification-multibody', scenario: 'a', draw: draw('webm') },
                'partcad.simulateDraw',
                undefined,
            ),
            inFlightKey({ tab: 'fea', scenario: 'a', draw: draw('glb') }, 'partcad.caeDraw', undefined),
            inFlightKey({ tab: 'fea', scenario: 'b', draw: draw('glb') }, 'partcad.caeDraw', undefined),
            inFlightKey(
                { tab: 'fea', scenario: 'a', implementation: 'i', draw: draw('glb') },
                'partcad.caeDraw',
                undefined,
            ),
            inFlightKey({ tab: 'fea', scenario: 'a', remesh: false, draw: draw('glb') }, 'partcad.caeDraw', undefined),
            inFlightKey({ tab: 'fea', scenario: 'a', point: 'p', draw: draw('glb') }, 'partcad.caeDraw', undefined),
            inFlightKey(
                { tab: 'qualification-multibody', formats: { subject: 'simulation', filter: 'a' } },
                'partcad.outputFormats',
                undefined,
            ),
            inFlightKey(
                { tab: 'qualification-multibody', formats: { subject: 'simulation', filter: 'b' } },
                'partcad.outputFormats',
                undefined,
            ),
            // A watch of the run and its video asked for this editor take nothing back of each other (review E1).
            inFlightKey(
                { tab: 'qualification-multibody', scenario: 'a', draw: { format: 'webm', live: true } },
                'partcad.simulateDraw',
                undefined,
            ),
        ];
        assert.strictEqual(new Set(keys).size, keys.length, keys.join('\n'));
        // A run is kept under none: nothing takes it back but the panel moving on.
        assert.strictEqual(
            inFlightKey({ tab: 'qualification-multibody', scenario: 'a' }, 'partcad.simulateRun', undefined),
            undefined,
        );
        assert.strictEqual(inFlightKey({ tab: 'fea', scenario: 'a' }, 'partcad.cae', undefined), undefined);
        // And the same question twice is one key.
        assert.strictEqual(
            inFlightKey({ tab: 'fea', scenario: 'a', draw: draw('glb') }, 'partcad.caeDraw', undefined),
            keys[5],
        );
    });

    test('every video the tab plays is asked in a codec this editor plays, and nothing else asks one (review E1)', () => {
        const run = { pkg: '//pkg', name: 'unstable', scenario: 'falls' };
        assert.strictEqual(simulateDrawRequest({ ...run, draw: { format: 'webm', live: true } }).codec, 'vp8');
        assert.strictEqual(simulateDrawRequest({ ...run, draw: { format: 'webm' } }).codec, 'vp8');
        assert.ok(!('codec' in simulateDrawRequest({ ...run, draw: { format: 'png', at: 'after' } })));
        assert.ok(!('codec' in simulateDrawRequest({ ...run, draw: { format: 'glb' } })));
        const result = { pkg: '//pkg', name: 'bracket', analysis: 'fea', scenario: 'loaded' };
        assert.strictEqual(caeDrawRequest({ ...result, draw: { format: 'webm' } }).codec, 'vp8');
        assert.ok(!('codec' in caeDrawRequest({ ...result, draw: { format: 'glb' } })));
    });

    test('a watch keeps up with the run, and what a tab plays is a preview with no credit line (the review of H6)', () => {
        const run = { pkg: '//pkg', name: 'unstable', scenario: 'falls' };
        const watch = simulateDrawRequest({
            ...run,
            draw: { format: 'webm', live: true, closeOnCancel: false, keepUp: true },
        });
        assert.strictEqual(watch.keep_up, true);
        // No file handed out, as a picture shown is not: "Save to ..." writes
        // the type's own file, credit line and all. The watch and the video
        // played again are asked alike, so that one is the other read back.
        assert.strictEqual(watch.credit, false);
        assert.strictEqual(simulateDrawRequest({ ...run, draw: { format: 'webm' } }).credit, false);
        // Only a watch keeps up; a picture shown is no file and has no credit line.
        assert.ok(!('keep_up' in simulateDrawRequest({ ...run, draw: { format: 'webm', keepUp: true } })));
        assert.ok(!('keep_up' in simulateDrawRequest({ ...run, draw: { format: 'webm', live: true } })));
        assert.strictEqual(simulateDrawRequest({ ...run, draw: { format: 'png', at: 'after' } }).credit, false);
        assert.strictEqual(simulateDrawRequest({ ...run, draw: { format: 'glb' } }).credit, false);
    });

    test('a watch, and the video of a run watched, are asked at the size and the rate it was watched at (review H5)', () => {
        const run = { pkg: '//pkg', name: 'unstable', scenario: 'falls' };
        const watch = simulateDrawRequest({
            ...run,
            draw: { format: 'webm', live: true, closeOnCancel: false, keepUp: true, size: '640x360', fps: 14 },
        });
        assert.strictEqual(watch.size, '640x360');
        assert.strictEqual(watch.fps, 14);
        // Its video asked again, once the run is over: the same video.
        const again = simulateDrawRequest({ ...run, draw: { format: 'webm', size: '640x360', fps: 14 } });
        assert.strictEqual(again.size, '640x360');
        assert.strictEqual(again.fps, 14);
        // Never asked of anything but a video the tab plays, nor made up where nothing was said.
        const glb = simulateDrawRequest({ ...run, draw: { format: 'glb', size: '640x360', fps: 14 } });
        assert.ok(!('size' in glb) && !('fps' in glb));
        const png = simulateDrawRequest({ ...run, draw: { format: 'png', at: 'after', size: '640x360', fps: 14 } });
        assert.ok(!('size' in png) && !('fps' in png));
        const unsaid = simulateDrawRequest({ ...run, draw: { format: 'webm' } });
        assert.ok(!('size' in unsaid) && !('fps' in unsaid));
        assert.ok(!('fps' in simulateDrawRequest({ ...run, draw: { format: 'webm', fps: '14' } })));
    });

    test('a watch says it is to be stopped at once if taken back, and nothing else does (review D2)', () => {
        const watch = simulateDrawRequest({
            pkg: '//pkg',
            name: 'unstable',
            scenario: 'falls',
            draw: { format: 'webm', live: true, closeOnCancel: false },
        });
        assert.strictEqual(watch.close_on_cancel, false);
        assert.strictEqual(watch.live, true);
        const picture = simulateDrawRequest({
            pkg: '//pkg',
            name: 'unstable',
            scenario: 'falls',
            draw: { format: 'png', at: '2.5', closeOnCancel: false },
        });
        assert.ok(!('close_on_cancel' in picture) && !('live' in picture));
        // The moment the time slider was let go at goes as it was (review D14: nothing held this).
        assert.strictEqual(picture.at, '2.5');
        assert.strictEqual(picture.format, 'png');
        assert.strictEqual(picture.filter, 'falls');
        assert.strictEqual(picture.exact, true);
    });
});
