//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Analysis tabs - FEA, which lists the static, dynamic and thermal
// scenarios a part declares under a group each, and CFD - as lists: which tabs
// are offered, which scenario is on screen, when one is run and by which
// analysis, which solver the toolbar over the model offers and selects, and
// what each row's mark says of its run.
//
// The pane runs in the webview and this suite in the extension host, which has
// no DOM and no WebGL, so it is given the handful of things 'dom.ts' and the
// pane ask of an element, and a stand-in for the bands the model and findings
// are drawn in ('cae.ts', which needs three.js). What is pinned is that the
// tabs apply where the part declares something, that the first scenario - or
// the one a show asked for - is selected, that each is run once for an object
// however often it is looked at, per implementation, and that the toolbar is
// the Dynamics tab's: the solver a scenario runs with unasked is selected,
// and choosing another runs it with that one. Beside it "Remeshed with" is a box
// and a field of the same kind: ticked with the scenario's own 'remesh:' when it
// says one, unticked with the first registered remesh plugin waiting otherwise,
// the field enabled only while the box is ticked; ticking, unticking or naming
// another runs the scenario that way, and each answer is kept beside the others.
//

import * as assert from 'assert';

import {
    AnalysisView,
    CaeResultView,
    RemeshAsk,
    analysisGroupHint,
    analysisTabSpecs,
    hollowReason,
    implementationChoices,
    remeshChoices,
    uncutReason,
} from '../../webview/analysis';
import { LogMessage, MessageSink, setMessageSink } from '../../webview/banners';
import { Waiting } from '../../webview/dom';
import {
    ANALYSIS_TABS,
    AnalysisId,
    AnalysisTabId,
    CaeData,
    CaeDrawData,
    CaeListData,
    CaeRunData,
    REMESH_PLUGINS,
    SCENARIO_TABS,
    analysisName,
    groupOf,
    tabOf,
} from '../../webview/messages';
import { Bounds, Section, sectionRequest } from '../../webview/section';
import { CaeDrawAsk } from '../../webview/caeControls';
import { TypeReads } from '../../webview/reads';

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

/** What the bands under the toolbar were last told to show. */
class FakeResult implements CaeResultView {
    public last: { kind: 'busy' | 'error' | 'render'; text?: string; data?: CaeData } | undefined;
    public renders = 0;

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

    /** Every cut drawn over the whole result, and null for "the whole one again", in order. */
    public readonly cuts: (CaeData | null)[] = [];
    /** Every box the whole result was clipped to, and null for "not clipped", in order. */
    public readonly clips: (Bounds | null)[] = [];
    /** How each clip said the result will be cut: solid, or hollow (false). */
    public readonly solids: (boolean | undefined)[] = [];

    /** How to tell the last cut asked for that it could not be drawn. */
    public cutFailed: ((error: unknown) => void) | undefined;
    /** Whether the view can clip: the painter cannot. */
    public canClip = true;

    public renderCut(data: CaeData | null, failed?: (error: unknown) => void): void {
        this.cuts.push(data);
        this.cutFailed = failed;
    }

    public clip(box: Bounds | null, solid?: boolean): boolean {
        this.clips.push(box);
        this.solids.push(solid);
        return box === null || this.canClip;
    }
}

const BRACKET = '//examples/feature_cae:bracket';
const CALCULIX = '//pub/feature/cae/calculix:fea';
/** A model's bytes, as the host posts them: what the daemon sent, or its base64 decoded. */
const PNG = new TextEncoder().encode('PNG');
const ELMER = '//pub/feature/cae/elmer:fea';
const QUADWILD = '//pub/feature/remesh/quadwild-bimdf:quadmesh';

/** What 'cae.list' answers for a part with two FEA scenarios and a heat transfer one, plus the host's defaults. */
function listed(overrides: Partial<CaeListData> = {}): CaeListData {
    return {
        object: BRACKET,
        kind: 'part',
        analyses: {
            fea: [
                { name: 'loaded', desc: 'A full shelf on it', implementation: null, features: ['carries-a-shelf'] },
                { name: 'dropped', desc: null, implementation: ELMER, features: [] },
            ],
            dynamic: [],
            thermal: [{ name: 'sunlit', implementation: null, features: [] }],
            cfd: [],
        },
        errors: {},
        defaults: { fea: CALCULIX },
        ...overrides,
    };
}

/** One scenario's answer, as 'cae.analyze' with 'scenario' gives it. */
function ran(scenario: string, findings = 0, error: string | null = null, implementation = CALCULIX): CaeRunData {
    const entry: CaeData = {
        object: BRACKET,
        analysis: 'fea',
        scenario,
        implementation,
        filepath: error ? null : `/tmp/bracket.fea.${scenario}.png`,
        extension: error ? null : 'png',
        content: error ? null : PNG,
        findings: Array.from({ length: findings }, (_, i) => ({ message: `finding ${i}`, severity: 'warning' })),
        error,
    };
    return {
        object: BRACKET,
        analysis: 'fea',
        analyses: [entry],
        findings: entry.findings,
        total: 1,
        failed: error ? 1 : 0,
        ok: !error && findings === 0,
    };
}

/**
 * An Analysis tab: what it draws in, and every run it asks for - as the
 * scenario and the implementation ('runs'), and with the analysis it is of
 * ('asked'), which matters only where the tab lists more than one.
 */
function pane(tab: AnalysisTabId = 'fea'): {
    root: FakeElement;
    view: AnalysisView;
    result: FakeResult;
    runs: [string, string | undefined][];
    asked: [AnalysisId, string, string | undefined][];
    remeshes: RemeshAsk[];
} {
    const root = new FakeElement('div');
    const result = new FakeResult();
    const runs: [string, string | undefined][] = [];
    const asked: [AnalysisId, string, string | undefined][] = [];
    const remeshes: RemeshAsk[] = [];
    const view = new AnalysisView(
        root as unknown as HTMLElement,
        tab,
        {
            onRun: (analysis, scenario, implementation, remesh) => {
                runs.push([scenario, implementation]);
                asked.push([analysis, scenario, implementation]);
                remeshes.push(remesh);
            },
        },
        () => result,
    );
    return { root, view, result, runs, asked, remeshes };
}

function rows(root: FakeElement): FakeElement[] {
    return root.find('cae-item');
}

/** What each row says: the scenario's name, which two groups may share. */
function names(root: FakeElement): string[] {
    return rows(root).map((row) => row.find('build-title')[0].textContent);
}

/** The headings of the FEA tab's groups. */
function headings(root: FakeElement): FakeElement[] {
    return root.find('cae-group');
}

/** The rows under each group, as their containers hold them. */
function groupRows(root: FakeElement): FakeElement[] {
    return root.find('cae-group-rows');
}

/** The symbol before a scenario's name in the list. */
function mark(row: FakeElement): FakeElement {
    return row.find('cae-mark')[0];
}

/** The "Analysed by" field over the model: a combo box ('packagePicker.ts'). */
function solvers(root: FakeElement): FakeElement {
    return root.find('cae-implementation')[0];
}

/** The quick choices a field of the toolbar offers, in order: "Analysed by", the first; "Remeshed with", the second. */
function offered(root: FakeElement, field = 0): string[] {
    return root
        .find('package-picker')
        [field].find('package-picker-option')
        .map((option) => option.find('package-picker-value')[0].textContent);
}

/** The box of "Remeshed with". */
function remeshBox(root: FakeElement): FakeElement {
    return root.find('cae-remesh-on')[0];
}

/** The field of "Remeshed with": a combo box, as "Analysed by" is. */
function remeshField(root: FakeElement): FakeElement {
    return root.find('cae-remesh')[0];
}

/** Tick or untick "Remeshed with", the way the user would. */
function tick(root: FakeElement, on: boolean): void {
    const box = remeshBox(root);
    box.checked = on;
    box.fire('change');
}

/** Name a solver in "Analysed by", the way the user would: typed into the field, and the field left. */
function choose(root: FakeElement, implementation: string): void {
    const field = solvers(root);
    field.value = implementation;
    field.fire('blur');
}

function analyseButton(root: FakeElement): FakeElement {
    return root.find('cae-run')[0];
}

function panes(): Record<AnalysisTabId, HTMLElement> {
    return Object.fromEntries(
        ANALYSIS_TABS.map((id) => [id, new FakeElement('div') as unknown as HTMLElement]),
    ) as Record<AnalysisTabId, HTMLElement>;
}

const PART = { package: '//examples/feature_cae', kind: 'part' };

/** What the tab reported: a cut that could not be made is a slider let go that failed. */
const notices: LogMessage[] = [];
/** The sink in place before the suite, put back after it: a suite leaves no process-wide state behind. */
let previousSink: MessageSink | undefined;

suite('Digital Thread Analysis tabs', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tag: string) => new FakeElement(tag),
        };
        previousSink = setMessageSink((message) => {
            notices.push(message);
        });
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
        setMessageSink(previousSink);
    });

    test('a tab is enabled only where the part declares a scenario it lists', () => {
        const specs = analysisTabSpecs(PART, listed(), panes());

        assert.deepStrictEqual(
            specs.map((spec) => [spec.id, spec.label, spec.disabled]),
            [
                ['fea', 'FEA', false],
                ['cfd', 'CFD', true],
                ['dynamics', 'Dynamics', true],
                ['warpage', 'Warpage', true],
            ],
        );
        // What a disabled one says when hovered: why it does not apply.
        assert.strictEqual(
            specs.find((spec) => spec.id === 'cfd')?.hint,
            "This part declares no CFD scenarios: it has no 'cfd:' section",
        );

        // FEA is enabled by any of the three it lists: a part held to a
        // thermal scenario alone has an FEA tab.
        const thermal = analysisTabSpecs(
            PART,
            listed({ analyses: { fea: [], dynamic: [], thermal: [{ name: 'sunlit', features: [] }], cfd: [] } }),
            panes(),
        );
        assert.strictEqual(thermal.find((spec) => spec.id === 'fea')?.disabled, false);
        const none = analysisTabSpecs(
            PART,
            listed({ analyses: { fea: [], dynamic: [], thermal: [], cfd: [] } }),
            panes(),
        );
        assert.strictEqual(
            none.find((spec) => spec.id === 'fea')?.hint,
            "This part declares no FEA scenarios: it has no 'fea:', 'dynamic:' or 'thermal:' section",
        );
    });

    test('while PartCAD is asked, and when it cannot say, every tab is disabled and says so', () => {
        const pending = analysisTabSpecs(PART, undefined, panes());
        assert.ok(pending.every((spec) => spec.disabled));
        assert.strictEqual(pending[0].hint, 'Asking PartCAD what this declares under fea:, dynamic:, thermal:…');
        assert.strictEqual(analysisGroupHint(PART, undefined), 'Asking PartCAD what this part analyses…');

        const failed = analysisTabSpecs(PART, 'failed', panes());
        assert.ok(failed.every((spec) => spec.disabled));
        assert.ok(failed.every((spec) => spec.hint === 'PartCAD could not say what this analyses'));
    });

    test('a section that cannot be read is a tab of its own, to read why', () => {
        const specs = analysisTabSpecs(
            PART,
            listed({
                analyses: { fea: [], dynamic: [], thermal: [], cfd: [] },
                errors: { thermal: "//examples/feature_cae:bracket: 'thermal:' has no 'heat:'" },
            }),
            panes(),
        );
        assert.deepStrictEqual(
            specs.filter((spec) => !spec.disabled).map((spec) => spec.id),
            ['fea'],
        );
    });

    test('an analysis is asked of the kinds of object it is for, of a known package', () => {
        const ASSEMBLY = { package: '//p', kind: 'assembly' };
        const assembly = analysisTabSpecs(ASSEMBLY, listed(), panes());
        // Whatever a list says: a load on the whole of an assembly is no question.
        assert.ok(assembly.every((spec) => spec.disabled));
        assert.strictEqual(assembly[0].hint, 'Only a part is analysed by FEA');
        assert.strictEqual(assembly[3].hint, 'Only a part is analysed for warpage');
        // A flow is asked of one as of a part, where it declares any.
        assert.strictEqual(assembly[1].hint, "This assembly declares no CFD scenarios: it has no 'cfd:' section");
        const flowing = listed({ analyses: { cfd: [{ name: 'gale', desc: null, features: [] }] } });
        assert.deepStrictEqual(
            analysisTabSpecs(ASSEMBLY, flowing, panes())
                .filter((spec) => !spec.disabled)
                .map((spec) => spec.id),
            ['cfd'],
        );
        assert.strictEqual(analysisGroupHint(ASSEMBLY, undefined), 'Asking PartCAD what this assembly analyses…');

        // And a world is switched on around a scene as much as around a part.
        const SCENE = { package: '//p', kind: 'scene' };
        const scene = analysisTabSpecs(SCENE, listed(), panes());
        assert.ok(scene.every((spec) => spec.disabled));
        assert.strictEqual(scene[1].hint, 'Only a part or an assembly is analysed by CFD');
        const standing = { asked: ['dynamics'], analyses: { dynamics: [{ name: 'stands', features: [] }] } };
        assert.deepStrictEqual(
            analysisTabSpecs(SCENE, listed(standing), panes())
                .filter((spec) => !spec.disabled)
                .map((spec) => spec.id),
            ['dynamics'],
        );
        const still = analysisTabSpecs(SCENE, listed({ asked: ['dynamics'] }), panes());
        assert.strictEqual(still[2].hint, "This scene declares no Dynamics scenarios: it has no 'dynamics:' section");
        // A daemon from before a simulation was an analysis: where its simulations still are.
        assert.match(scene[2].hint ?? '', /This PartCAD does not analyse dynamics: see Dynamics under Qualification/);
        const sketch = analysisTabSpecs({ package: '//p', kind: 'sketch' }, listed(), panes());
        assert.strictEqual(sketch[2].hint, 'Only a part, an assembly or a scene is analysed by dynamics');

        const loose = analysisTabSpecs({ package: null, kind: 'part' }, listed(), panes());
        assert.ok(loose.every((spec) => spec.disabled));
        assert.strictEqual(analysisGroupHint({ package: null, kind: 'part' }, undefined).startsWith('No '), true);
    });

    test('lists the scenarios in the order they are declared, the first one selected', () => {
        const { root, view } = pane();

        view.setScenarios(listed());

        const listedRows = rows(root);
        assert.deepStrictEqual(names(root), ['loaded', 'dropped', 'sunlit']);
        assert.ok(listedRows[0].className.includes('selected'));
        assert.ok(!listedRows[1].className.includes('selected'));
        assert.strictEqual(view.current?.scenario, 'loaded');
        // Laid out and drawn like the Build and Dynamics tabs' lists.
        assert.ok(listedRows.every((row) => row.className.split(' ').includes('build-item')));
        // What a scenario is about is its row's tooltip.
        assert.strictEqual(listedRows[0].title, 'loaded: A full shelf on it');
        assert.strictEqual(listedRows[1].title, 'dropped');
    });

    test('the FEA tab lists the static, dynamic and thermal scenarios under a group each', () => {
        const { root, view } = pane();
        view.setScenarios(
            listed({
                analyses: {
                    ...listed().analyses,
                    dynamic: [{ name: 'ringing', desc: 'Clamped and left to ring', features: [] }],
                },
            }),
        );

        // A group per analysis that declares something, in the order the tab
        // lists them, each saying how many it holds and what it is.
        assert.deepStrictEqual(
            headings(root).map((heading) => [
                heading.find('build-title')[0].textContent,
                heading.find('scenario-count')[0].textContent,
            ]),
            [
                ['Static', '2'],
                ['Dynamic', '1'],
                ['Thermal', '1'],
            ],
        );
        assert.ok(headings(root)[1].title.startsWith('Dynamic: natural frequencies and mode shapes'));
        assert.deepStrictEqual(names(root), ['loaded', 'dropped', 'ringing', 'sunlit']);
        // A tree, as a screen reader is told: headings that open and close, and rows under them.
        assert.strictEqual(root.find('cae-items')[0].attributes.role, 'tree');
        assert.strictEqual(headings(root)[0].attributes['aria-expanded'], 'true');
        assert.strictEqual(rows(root)[0].attributes.role, 'treeitem');
        assert.deepStrictEqual(
            groupRows(root).map((group) => group.children.map((row) => row.find('build-title')[0].textContent)),
            [['loaded', 'dropped'], ['ringing'], ['sunlit']],
        );
        // An analysis the part declares nothing of has no group.
        view.setScenarios(listed());
        assert.deepStrictEqual(
            headings(root).map((heading) => heading.find('build-title')[0].textContent),
            ['Static', 'Thermal'],
        );
    });

    test('CFD is a tab of its own, listed without groups', () => {
        const { root, view } = pane('cfd');
        view.setScenarios(listed({ analyses: { ...listed().analyses, cfd: [{ name: 'poiseuille', features: [] }] } }));
        assert.deepStrictEqual(names(root), ['poiseuille']);
        assert.strictEqual(headings(root).length, 0);
        assert.strictEqual(root.find('cae-items')[0].attributes.role, 'listbox');
    });

    test('a scenario is run by its own analysis, and two groups may each have one of a name', () => {
        const { root, view, result, asked } = pane();
        view.setScenarios(
            listed({
                analyses: { ...listed().analyses, thermal: [{ name: 'loaded', implementation: null, features: [] }] },
                defaults: { fea: CALCULIX, thermal: '//pub/feature/cae/elmer:thermal' },
            }),
        );
        view.start();
        assert.deepStrictEqual(names(root), ['loaded', 'dropped', 'loaded']);

        // The thermal one: run as 'pc cae thermal -f loaded', with the solvers
        // heat transfer has.
        rows(root)[2].fire('click');
        assert.deepStrictEqual(asked[asked.length - 1], ['thermal', 'loaded', undefined]);
        assert.strictEqual(solvers(root).value, '//pub/feature/cae/elmer:thermal');
        assert.ok(offered(root).every((solver) => solver.endsWith(':thermal')));
        assert.ok(solvers(root).title.startsWith('The implementation that runs this Thermal FEA scenario'));

        // Each answer is its own analysis's: the static 'loaded' is still running.
        const heated = ran('loaded');
        heated.analyses[0].analysis = 'thermal';
        view.showRun('thermal', 'loaded', heated);
        assert.strictEqual(mark(rows(root)[2]).textContent, '✓');
        assert.strictEqual(mark(rows(root)[0]).textContent, '…');
        assert.strictEqual(result.last?.data?.analysis, 'thermal');
        assert.deepStrictEqual(view.current, { analysis: 'thermal', scenario: 'loaded' });
    });

    test('a group folds away and opens again, by the mouse and by the keyboard', () => {
        const { root, view } = pane();
        view.setScenarios(listed());
        view.start();
        const key = (name: string) => ({ key: name, preventDefault: () => undefined });
        const active = () => (globalThis as unknown as { document: { activeElement: unknown } }).document.activeElement;

        // Folded, the Static group's rows are hidden, and stay so when a run answers.
        headings(root)[0].fire('click');
        assert.strictEqual(groupRows(root)[0].hidden, true);
        assert.strictEqual(headings(root)[0].attributes['aria-expanded'], 'false');
        assert.strictEqual(headings(root)[0].find('scenario-twisty')[0].textContent, '▸');
        view.showRun('fea', 'loaded', ran('loaded'));
        assert.strictEqual(groupRows(root)[0].hidden, true);
        // ... and what is on screen stays: folding is not selecting.
        assert.strictEqual(view.current?.scenario, 'loaded');

        // Right opens it again, Left folds it; the heading keeps the focus.
        headings(root)[0].fire('keydown', key('ArrowRight'));
        assert.strictEqual(groupRows(root)[0].hidden, false);
        assert.strictEqual(active(), headings(root)[0]);
        headings(root)[0].fire('keydown', key('ArrowLeft'));
        assert.strictEqual(groupRows(root)[0].hidden, true);

        // Down from a heading walks what is open: past the folded rows, onto
        // the next heading, then onto its first row, which it selects.
        headings(root)[0].fire('keydown', key('ArrowDown'));
        assert.strictEqual(active(), headings(root)[1]);
        headings(root)[1].fire('keydown', key('ArrowDown'));
        assert.deepStrictEqual(view.current, { analysis: 'thermal', scenario: 'sunlit' });
        // Left from a row goes up to its heading.
        rows(root)[2].fire('keydown', key('ArrowLeft'));
        assert.strictEqual(active(), headings(root)[1]);

        // Selecting in a folded group opens it: a show asked for it.
        view.request('fea', 'dropped');
        view.setScenarios(listed());
        assert.strictEqual(groupRows(root)[0].hidden, false);
        assert.strictEqual(view.current?.scenario, 'dropped');
    });

    test('a show that names an analysis opens on its group: its first scenario, or the one named', () => {
        const { view } = pane();
        view.request('thermal');
        view.setScenarios(listed());
        assert.deepStrictEqual(view.current, { analysis: 'thermal', scenario: 'sunlit' });

        // A name that group does not declare is its first, even where another group declares it.
        view.request('thermal', 'loaded');
        view.setScenarios(listed());
        assert.deepStrictEqual(view.current, { analysis: 'thermal', scenario: 'sunlit' });

        // A group with nothing in it opens the tab on its first.
        view.request('dynamic');
        view.setScenarios(listed());
        assert.deepStrictEqual(view.current, { analysis: 'fea', scenario: 'loaded' });

        // An analysis another tab lists is not this one's to select.
        view.request('cfd', 'loaded');
        view.setScenarios(listed());
        assert.deepStrictEqual(view.current, { analysis: 'fea', scenario: 'loaded' });
    });

    test('a section that cannot be read is a row of its group, which says why and runs nothing', () => {
        const { root, view, result, asked } = pane();
        const why = "//examples/feature_cae:bracket: 'dynamic:' cannot be read: 'fix' is not a list";
        view.setScenarios(listed({ errors: { dynamic: why } }));
        view.start();

        assert.deepStrictEqual(
            headings(root).map((heading) => heading.find('build-title')[0].textContent),
            ['Static', 'Dynamic', 'Thermal'],
        );
        const unreadable = groupRows(root)[1].children[0];
        assert.strictEqual(unreadable.find('build-title')[0].textContent, "'dynamic:' cannot be read");
        assert.strictEqual(mark(unreadable).textContent, '!');
        unreadable.fire('click');
        assert.deepStrictEqual(result.last, { kind: 'error', text: why });
        assert.strictEqual(root.find('cae-toolbar')[0].hidden, true);
        assert.deepStrictEqual(asked, [['fea', 'loaded', undefined]]);
        // Not a scenario: 'pc ide state' does not list it.
        assert.deepStrictEqual(
            view.state().scenarios.map((scenario) => scenario.name),
            ['loaded', 'dropped', 'sunlit'],
        );
    });

    test('runs the selected scenario when the tab is opened, and once for the object', () => {
        const { root, view, runs } = pane();
        view.setScenarios(listed());

        view.start();
        view.start();
        assert.deepStrictEqual(runs, [['loaded', undefined]]);

        // Another one, then back: the first is not run again.
        rows(root)[1].fire('click');
        view.showRun('fea', 'loaded', ran('loaded'));
        rows(root)[0].fire('click');
        assert.deepStrictEqual(runs, [
            ['loaded', undefined],
            ['dropped', undefined],
        ]);
    });

    test('the row with the focus keeps it when the list is drawn again, and the arrow keys move it', () => {
        const { root, view } = pane();
        view.setScenarios(listed());
        view.start();
        const active = () => (globalThis as unknown as { document: { activeElement: unknown } }).document.activeElement;
        const key = (name: string) => ({ key: name, preventDefault: () => undefined });

        rows(root)[0].focus();
        // A run answering draws every row again: the focus is not left on a row that is gone.
        view.showRun('fea', 'loaded', ran('loaded'));
        assert.strictEqual(active(), rows(root)[0]);

        rows(root)[0].fire('keydown', key('ArrowDown'));
        assert.strictEqual(view.current?.scenario, 'dropped');
        assert.strictEqual(active(), rows(root)[1]);

        // Enter selects the row it is pressed on, which stays focused too.
        rows(root)[1].fire('keydown', key('Enter'));
        assert.strictEqual(active(), rows(root)[1]);
    });

    test('says how each run went before its name: found nothing, found something, could not run', () => {
        const { root, view, result } = pane();
        view.setScenarios(listed());
        view.start();

        // Before any answer, the one asked for is running and the other is a blank slot.
        assert.strictEqual(mark(rows(root)[0]).textContent, '…');
        assert.ok(mark(rows(root)[0]).className.includes('cae-running'));
        assert.strictEqual(mark(rows(root)[1]).textContent, '');
        assert.ok(mark(rows(root)[1]).className.includes('cae-unrun'));
        assert.strictEqual(result.last?.text, 'Running the analysis…');

        view.showRun('fea', 'loaded', ran('loaded'));
        assert.strictEqual(mark(rows(root)[0]).textContent, '✓');
        assert.ok(mark(rows(root)[0]).className.includes('cae-passed'));
        assert.strictEqual(result.last?.kind, 'render');
        assert.strictEqual(result.last?.data?.scenario, 'loaded');

        rows(root)[1].fire('click');
        view.showRun('fea', 'dropped', ran('dropped', 2), ELMER);
        // Not with the implementation it named itself: that is an answer for an override nobody made.
        assert.strictEqual(mark(rows(root)[1]).textContent, '…');
        view.showRun('fea', 'dropped', ran('dropped', 2));
        assert.strictEqual(mark(rows(root)[1]).textContent, '✗');
        assert.ok(mark(rows(root)[1]).className.includes('cae-failed'));
        assert.strictEqual(mark(rows(root)[1]).title, 'Found 2 things');
    });

    test('a scenario that states a validation is marked by it, whatever the implementation found', () => {
        const { root, view } = pane();
        view.setScenarios(listed());
        view.start();

        // Held, with a finding of the implementation's own: a pass, as 'pc qual test' has it.
        const held = ran('loaded', 1);
        held.analyses[0].validation = { expression: 'peak_von_mises <= 120', holds: true };
        view.showRun('fea', 'loaded', held);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✓');
        assert.ok(mark(rows(root)[0]).className.includes('cae-passed'));
        assert.strictEqual(mark(rows(root)[0]).title, 'Ran, and its validation holds');

        // Not held, with nothing found: a failure.
        rows(root)[1].fire('click');
        const broken = ran('dropped');
        broken.analyses[0].validation = { expression: 'peak_von_mises <= 50', holds: false };
        view.showRun('fea', 'dropped', broken);
        assert.strictEqual(mark(rows(root)[1]).textContent, '✗');
        assert.ok(mark(rows(root)[1]).className.includes('cae-failed'));
        assert.strictEqual(mark(rows(root)[1]).title, 'Ran, and its validation does not hold');
    });

    test('a validation that holds does not pass a run the daemon found something else wrong with', () => {
        const { root, view } = pane();
        view.setScenarios(listed());
        view.start();

        // A condition that landed on nothing: numbers no limit can be held against, which the daemon says ('ok').
        const nowhere = ran('loaded', 1);
        nowhere.analyses[0].validation = { expression: 'peak_von_mises <= 120', holds: true };
        nowhere.analyses[0].ok = false;
        view.showRun('fea', 'loaded', nowhere);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✗');
        assert.ok(mark(rows(root)[0]).className.includes('cae-failed'));
        assert.strictEqual(
            mark(rows(root)[0]).title,
            'Its validation holds, and it found something that is not a limit',
        );
    });

    test("a scenario that could not run says why where the model would be, and is marked '!'", () => {
        const { root, view, result } = pane();
        view.setScenarios(listed());
        view.start();

        const why = '//examples/feature_cae:bracket: FEA loaded: CalculiX is not installed here';
        view.showRun('fea', 'loaded', ran('loaded', 0, why));

        assert.deepStrictEqual(result.last, { kind: 'error', text: why });
        assert.strictEqual(mark(rows(root)[0]).textContent, '!');
        assert.ok(mark(rows(root)[0]).className.includes('cae-error'));

        // And a request that failed outright is said on the scenario it was for.
        rows(root)[1].fire('click');
        view.showRunError('fea', 'dropped', 'PartCAD is not connected.');
        assert.deepStrictEqual(result.last, { kind: 'error', text: 'PartCAD is not connected.' });
    });

    test("the toolbar is the Dynamics tab's: the solver the scenario runs with unasked, and Analyse", () => {
        const { root, view } = pane();
        view.setScenarios(listed());

        // 'loaded' names none: what the user configuration runs FEA with is
        // selected, among every FEA solver '//pub/feature/cae' registers.
        assert.strictEqual(root.find('render-label')[0].textContent, 'Analysed by');
        assert.deepStrictEqual(offered(root), [
            CALCULIX,
            '//pub/feature/cae/code_aster:fea',
            ELMER,
            '//pub/feature/cae/moose:fea',
        ]);
        assert.strictEqual(solvers(root).value, CALCULIX);
        assert.strictEqual(analyseButton(root).textContent, 'Analyse');
        // What the scenario says it is, under the toolbar, as a simulation's is.
        assert.strictEqual(root.find('cae-desc')[0].textContent, 'A full shelf on it');

        // 'dropped' names Elmer, and says nothing of itself.
        rows(root)[1].fire('click');
        assert.strictEqual(solvers(root).value, ELMER);
        assert.strictEqual(root.find('cae-desc')[0].hidden, true);
    });

    test('choosing another solver runs the scenario with it, and its answer is kept beside the first', () => {
        const { root, view, runs } = pane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', ran('loaded'));
        assert.strictEqual(mark(rows(root)[0]).textContent, '✓');

        choose(root, ELMER);
        assert.deepStrictEqual(runs, [
            ['loaded', undefined],
            ['loaded', ELMER],
        ]);
        view.showRun('fea', 'loaded', ran('loaded', 1, null, ELMER), ELMER);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✗');
        assert.strictEqual(view.state().scenarios[0].implementation, ELMER);

        // Back to the one it runs with unasked: that answer is still here, and
        // nothing is run again.
        choose(root, CALCULIX);
        assert.strictEqual(runs.length, 2);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✓');

        // Analyse runs it afresh, with whatever is chosen - and the one it runs
        // with unasked is no override.
        analyseButton(root).fire('click');
        assert.deepStrictEqual(runs[2], ['loaded', undefined]);
        assert.strictEqual(analyseButton(root).disabled, true);
    });

    test('any solver may be named, not only the ones offered, and Analyse takes what is typed', () => {
        const { root, view, runs } = pane();
        view.setScenarios(listed());
        view.start();

        choose(root, '//acme/cae/nastran:fea');
        assert.deepStrictEqual(runs[runs.length - 1], ['loaded', '//acme/cae/nastran:fea']);
        assert.strictEqual(solvers(root).value, '//acme/cae/nastran:fea');

        // Typed and not entered: "Analyse" runs it with that, once.
        solvers(root).value = '//acme/cae/abaqus:fea';
        analyseButton(root).fire('click');
        assert.deepStrictEqual(runs[runs.length - 1], ['loaded', '//acme/cae/abaqus:fea']);
        assert.strictEqual(runs.length, 3);
    });

    test('Remeshed with is unticked for a scenario that names no remesh, the first plugin in its disabled field', () => {
        const { root, view, remeshes } = pane();
        view.setScenarios(listed());
        view.start();
        assert.strictEqual(remeshBox(root).checked, false);
        assert.strictEqual(remeshField(root).value, REMESH_PLUGINS[0]);
        assert.strictEqual(remeshField(root).disabled, true);
        assert.deepStrictEqual(offered(root, 1), [QUADWILD]);
        // Run as the scenario says, which is not to be remeshed: nothing is asked of it.
        assert.deepStrictEqual(remeshes, [undefined]);
    });

    test('ticking Remeshed with runs the scenario remeshed, and its answer is kept beside the first', () => {
        const { root, view, remeshes, result } = pane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', ran('loaded'));
        assert.strictEqual(mark(rows(root)[0]).textContent, '✓');

        tick(root, true);
        assert.deepStrictEqual(remeshes, [undefined, QUADWILD]);
        assert.strictEqual(remeshField(root).disabled, false);
        assert.strictEqual(mark(rows(root)[0]).textContent, '…');
        assert.strictEqual(view.state().scenarios[0].remesh, QUADWILD);
        view.showRun('fea', 'loaded', ran('loaded', 1), undefined, QUADWILD);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✗');

        // Unticked: the answer meshed as it is is still here, and nothing is run again.
        tick(root, false);
        assert.deepStrictEqual(remeshes, [undefined, QUADWILD]);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✓');
        assert.strictEqual(remeshField(root).disabled, true);
        assert.strictEqual(result.last?.kind, 'render');
        assert.strictEqual(view.state().scenarios[0].remesh, null);

        // And ticked again, the remeshed one.
        tick(root, true);
        assert.strictEqual(remeshes.length, 2);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✗');
    });

    test('a scenario that names a remesh is ticked with it in the field, and unticking runs it as it is', () => {
        const own = `${QUADWILD};quadSize=2`;
        const data = listed();
        data.analyses.fea[0].remesh = own;
        const { root, view, remeshes } = pane();
        view.setScenarios(data);
        view.start();
        assert.strictEqual(remeshBox(root).checked, true);
        assert.strictEqual(remeshField(root).value, own);
        assert.strictEqual(remeshField(root).disabled, false);
        // Its own first, as itself, since it carries parameters; then the ones registered.
        assert.deepStrictEqual(offered(root, 1), [own, QUADWILD]);
        // Its own is no override: the daemon reads it from the scenario.
        assert.deepStrictEqual(remeshes, [undefined]);

        tick(root, false);
        assert.deepStrictEqual(remeshes, [undefined, false]);
        // Another scenario says no remesh and is asked none.
        view.showRun('fea', 'loaded', ran('loaded'), undefined, false);
        rows(root)[1].fire('click');
        assert.deepStrictEqual(remeshes, [undefined, false, undefined]);
        assert.strictEqual(remeshBox(root).checked, false);
    });

    test('any remesh plugin may be named in Remeshed with, parameters and all, and Analyse takes what is typed', () => {
        const { root, view, remeshes } = pane();
        view.setScenarios(listed());
        view.start();
        tick(root, true);

        const field = remeshField(root);
        field.value = `${QUADWILD};quadSize=1`;
        field.fire('blur');
        assert.deepStrictEqual(remeshes, [undefined, QUADWILD, `${QUADWILD};quadSize=1`]);
        assert.strictEqual(view.state().scenarios[0].remesh, `${QUADWILD};quadSize=1`);

        // Typed and not entered: "Analyse" runs it with that.
        field.value = '//acme/remesh/instant:quads';
        analyseButton(root).fire('click');
        assert.deepStrictEqual(remeshes[remeshes.length - 1], '//acme/remesh/instant:quads');
    });

    test('the remesh plugins a scenario is offered, and which of them is in the field unasked', () => {
        const spelt = (own: string | null) =>
            remeshChoices(own).map((choice) => [choice.value, choice.configured] as [string, boolean]);
        assert.deepStrictEqual(spelt(null), [[QUADWILD, true]]);
        assert.deepStrictEqual(spelt(QUADWILD), [[QUADWILD, true]]);
        assert.deepStrictEqual(spelt(`${QUADWILD};quadSize=2`), [
            [`${QUADWILD};quadSize=2`, true],
            [QUADWILD, false],
        ]);
    });

    test('another list forgets what Remeshed with was set to, as it forgets the solvers chosen', () => {
        const { root, view } = pane();
        view.setScenarios(listed());
        view.start();
        tick(root, true);
        view.setScenarios(listed());
        assert.strictEqual(remeshBox(root).checked, false);
        assert.strictEqual(remeshField(root).disabled, true);
    });

    test('an answer is the one of the solver it was asked with', () => {
        const { root, view, result, runs } = pane();
        view.setScenarios(listed());
        view.start();

        // Another chosen before the first run is back: two solvers in flight
        // over one scenario.
        choose(root, ELMER);
        assert.deepStrictEqual(runs, [
            ['loaded', undefined],
            ['loaded', ELMER],
        ]);

        // The first to finish is not the one chosen last, and is not shown as its answer.
        view.showRun('fea', 'loaded', ran('loaded'));
        assert.strictEqual(mark(rows(root)[0]).textContent, '…');
        assert.strictEqual(result.last?.kind, 'busy');
        view.showRun('fea', 'loaded', ran('loaded', 3, null, ELMER), ELMER);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✗');
        assert.strictEqual(mark(rows(root)[0]).title, 'Found 3 things');
    });

    test('the solvers a scenario is offered, and which of them it runs with unasked', () => {
        const marked = (choices: { value: string; configured: boolean }[]) =>
            choices.filter((choice) => choice.configured).map((choice) => choice.value);

        // Its own, rooted: that one exactly.
        assert.deepStrictEqual(marked(implementationChoices('fea', ELMER, CALCULIX)), [ELMER]);
        // Its own, relative to its package: matched by the package it names.
        assert.deepStrictEqual(marked(implementationChoices('fea', 'moose:fea', CALCULIX)), [
            '//pub/feature/cae/moose:fea',
        ]);
        // A package alone means the analysis's file type in it.
        assert.deepStrictEqual(marked(implementationChoices('cfd', 'openfoam', null)), [
            '//pub/feature/cae/openfoam:cfd',
        ]);
        // None of its own: the configured default.
        assert.deepStrictEqual(marked(implementationChoices('thermal', null, '//pub/feature/cae/elmer:thermal')), [
            '//pub/feature/cae/elmer:thermal',
        ]);
        // Somebody else's, or the package's own: offered as itself, first.
        const own = implementationChoices('fea', ':fea', CALCULIX);
        assert.deepStrictEqual([own[0].value, own[0].configured], [':fea', true]);
        assert.deepStrictEqual(marked(implementationChoices('fea', '//acme/cae/calculix:fea', null)), [
            '//acme/cae/calculix:fea',
        ]);
        // Nothing known at all: the default PartCAD ships configured, which is
        // the first registered -- so the field is never empty.
        const unknown = implementationChoices('dynamic', null, null);
        assert.deepStrictEqual([unknown[0].value, unknown[0].configured], ['//pub/feature/cae/elmer:dynamic', true]);
        assert.strictEqual(unknown.length, 3);
    });

    test('a scenario a show asked for is selected instead of the first, and only once', () => {
        const { view, runs } = pane();

        view.request('fea', 'dropped');
        view.setScenarios(listed());
        assert.strictEqual(view.current?.scenario, 'dropped');
        view.start();
        assert.deepStrictEqual(runs, [['dropped', undefined]]);

        // The next list, with nothing asked, opens on the first again.
        view.setScenarios(listed());
        assert.strictEqual(view.current?.scenario, 'loaded');

        // A name the part does not declare selects the first, as no request does.
        view.request('fea', 'misspelt');
        view.setScenarios(listed());
        assert.strictEqual(view.current?.scenario, 'loaded');
    });

    test('a section that cannot be read is said in a tab of one analysis, with nothing listed', () => {
        const { root, view, result, runs } = pane('cfd');
        const why = "//examples/feature_cae:pipe: 'cfd:' cannot be read: 'load' is not a force";
        view.setScenarios(listed({ errors: { cfd: why } }));
        view.start();

        assert.deepStrictEqual(result.last, { kind: 'error', text: why });
        assert.strictEqual(rows(root).length, 0);
        assert.deepStrictEqual(runs, []);
    });

    test('a part that declares nothing for the analysis says so, and runs nothing', () => {
        const { view, result, runs } = pane('cfd');
        view.setScenarios(listed());
        view.start();

        assert.strictEqual(result.last?.text, "This part declares no CFD scenarios: it has no 'cfd:' section.");
        assert.deepStrictEqual(runs, []);
    });

    test('says which scenario is on screen and how each went, for pc ide state', () => {
        const { view } = pane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', ran('loaded', 1));

        assert.deepStrictEqual(view.state(), {
            selected: { analysis: 'fea', scenario: 'loaded' },
            scenarios: [
                { analysis: 'fea', name: 'loaded', implementation: CALCULIX, remesh: null, verdict: 'failed' },
                { analysis: 'fea', name: 'dropped', implementation: ELMER, remesh: null, verdict: null },
                {
                    analysis: 'thermal',
                    name: 'sunlit',
                    implementation: '//pub/feature/cae/elmer:thermal',
                    remesh: null,
                    verdict: null,
                },
            ],
        });
    });

    test('another list forgets the runs and the solvers chosen, as the Dynamics tab does', () => {
        const { root, view, runs } = pane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', ran('loaded'));
        choose(root, ELMER);

        // The part shown again - an edit saved - or another one: its answers
        // are asked afresh, with the solver each runs with unasked.
        view.setBusy('Asking PartCAD what this declares under fea:…');
        view.setScenarios(listed({ object: '//examples/feature_cae:plate' }));
        assert.strictEqual(view.has('fea', 'loaded'), false);
        assert.strictEqual(solvers(root).value, CALCULIX);
        view.start();
        assert.deepStrictEqual(runs[runs.length - 1], ['loaded', undefined]);
    });

    test('a daemon from before scenarios answers with the model at the top level, which is still drawn', () => {
        const { view, result } = pane();
        view.setScenarios(listed());
        view.start();

        const legacy: CaeData = {
            object: BRACKET,
            analysis: 'fea',
            implementation: CALCULIX,
            filepath: '/tmp/bracket.fea.png',
            extension: 'png',
            content: PNG,
            findings: [],
        };
        view.showRun('fea', 'loaded', legacy);
        assert.strictEqual(result.last?.kind, 'render');
        assert.strictEqual(result.last?.data?.filepath, '/tmp/bracket.fea.png');
    });

    test('a scenario is selected on the tabs that list them, as pc ide view --scenario says', () => {
        // What a show's 'scenario' can name a scenario on, and the group each
        // tab is opened in: 'dynamic' and 'thermal' are the FEA tab's.
        assert.deepStrictEqual(SCENARIO_TABS, ['fea', 'dynamic', 'thermal', 'cfd', 'dynamics', 'simulation']);
        for (const tab of ANALYSIS_TABS) {
            assert.strictEqual(groupOf(tab), 'analysis');
            assert.strictEqual(tabOf(tab), tab);
        }
        assert.deepStrictEqual(
            ['dynamic', 'thermal'].map((analysis) => [tabOf(analysis), groupOf(analysis)]),
            [
                ['fea', 'analysis'],
                ['fea', 'analysis'],
            ],
        );
        // What each is called away from the list: a requirement's banner.
        assert.deepStrictEqual((['fea', 'dynamic', 'thermal', 'cfd', 'warpage'] as AnalysisId[]).map(analysisName), [
            'Static FEA',
            'Dynamic FEA',
            'Thermal FEA',
            'CFD',
            'Warpage',
        ]);
    });
    // ---- Sections ---------------------------------------------------------
    //
    // The view panel's section sliders, on an analysis tab. The cut is
    // PartCAD's - the scenario asked again with the section, which reads the
    // result rather than solving it - and until it is drawn the whole result is
    // clipped to the section; what is happening is said under the sliders.

    /** A pane that records what it asks to cut and what it says under the sliders. */
    function cutPane(): {
        root: FakeElement;
        view: AnalysisView;
        result: FakeResult;
        runs: [string, string | undefined][];
        asked: [string, string | undefined, Section][];
        notes: [string | undefined, boolean][];
    } {
        const root = new FakeElement('div');
        const result = new FakeResult();
        const runs: [string, string | undefined][] = [];
        const asked: [string, string | undefined, Section][] = [];
        const notes: [string | undefined, boolean][] = [];
        const view = new AnalysisView(
            root as unknown as HTMLElement,
            'fea',
            {
                onRun: (_analysis, scenario, implementation) => runs.push([scenario, implementation]),
                onCut: (_analysis, scenario, implementation, section) =>
                    asked.push([scenario, implementation, section]),
                // A cut under way is a 'working' line, said by a banner: what it says is what counts here.
                onSectionNote: (note, error) =>
                    notes.push([
                        typeof note === 'string' || note === undefined ? note : (note.textContent ?? ''),
                        error,
                    ]),
            },
            () => result,
        );
        return { root, view, result, runs, asked, notes };
    }

    /**
     * A scenario's 3D answer: a glTF PartCAD can cut, or not, or - undefined -
     * from a PartCAD that does not say; cut solid unless 'solid' says otherwise.
     */
    function meshed(scenario: string, sectionable: boolean | undefined, section?: Section, solid = true): CaeRunData {
        const run = ran(scenario);
        const entry = run.analyses[0];
        entry.extension = 'glb';
        entry.filepath = `/tmp/bracket.fea.${scenario}.glb`;
        entry.content = new TextEncoder().encode(section ? `cut ${JSON.stringify(section)}` : 'glTF');
        if (sectionable !== undefined) {
            entry.sectionable = sectionable;
            entry.solid = sectionable && solid;
        }
        if (section !== undefined) {
            entry.section = section;
        }
        return run;
    }

    const HALF: Section = { x: [0, 5] };

    test('a result that keeps its volume is cut to the section, once, and drawn in place of the whole', () => {
        const { view, result, asked, notes } = cutPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        assert.strictEqual(result.renders, 1);
        assert.strictEqual(view.sectionable, true);
        assert.strictEqual(view.uncut, undefined);

        view.setSection(HALF);
        assert.deepStrictEqual(asked, [['loaded', undefined, HALF]]);
        // Clipped to the section while PartCAD cuts it, and said so.
        assert.deepStrictEqual(result.clips[result.clips.length - 1], {
            min: [0, -Infinity, -Infinity],
            max: [5, Infinity, Infinity],
        });
        assert.match(notes[notes.length - 1][0] ?? '', /^Cutting \(x 0 to 5 mm\)…/);
        // Solid: the preview draws a grey where the cut face will be.
        assert.strictEqual(result.solids[result.solids.length - 1], true);
        // Not drawn afresh: the view stays where it was looked at from.
        assert.strictEqual(result.renders, 1);

        view.showCut('fea', 'loaded', undefined, HALF, meshed('loaded', true, HALF));
        const cut = result.cuts[result.cuts.length - 1];
        assert.deepStrictEqual(cut?.section, HALF);
        assert.strictEqual(result.clips[result.clips.length - 1], null);
        assert.deepStrictEqual(notes[notes.length - 1], [undefined, false]);

        // The same section again asks nothing; the whole result again draws it.
        view.setSection({ x: [0, 5] });
        assert.strictEqual(asked.length, 1);
        view.setSection(null);
        assert.strictEqual(result.cuts[result.cuts.length - 1], null);
        assert.strictEqual(result.clips[result.clips.length - 1], null);
        assert.strictEqual(result.renders, 1);
    });

    test('another scenario selected with a section set is cut to it as well', () => {
        const { root, view, asked } = cutPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        view.setSection(HALF);
        // Run with the solver it names itself, which is asked for by naming none.
        view.showRun('fea', 'dropped', meshed('dropped', true));
        // Not on screen yet: nothing is cut of it until it is.
        assert.deepStrictEqual(
            asked.map(([scenario]) => scenario),
            ['loaded'],
        );
        rows(root)[1].fire('click');
        assert.deepStrictEqual(asked[1], ['dropped', undefined, HALF]);
    });

    test('one cut of a run is asked at a time, and one the sliders have since left is not drawn', () => {
        const { view, result, asked, notes } = cutPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        view.setSection(HALF);
        view.setSection({ x: [1, 5] });
        view.setSection({ x: [2, 5] });
        // The first is out: the others wait for it rather than run beside it.
        assert.strictEqual(asked.length, 1);
        assert.match(notes[notes.length - 1][0] ?? '', /^Cutting \(x 2 to 5 mm\)…/);

        view.showCut('fea', 'loaded', undefined, HALF, meshed('loaded', true, HALF));
        assert.strictEqual(result.cuts.length, 0);
        // Back, it makes room for the one the sliders are at now, and only it.
        assert.deepStrictEqual(asked[1], ['loaded', undefined, { x: [2, 5] }]);
        assert.strictEqual(asked.length, 2);
        view.showCut('fea', 'loaded', undefined, { x: [2, 5] }, meshed('loaded', true, { x: [2, 5] }));
        assert.deepStrictEqual(result.cuts[0]?.section, { x: [2, 5] });
    });

    test('a cut that failed outright makes room for the next one too', () => {
        const { view, asked } = cutPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        view.setSection(HALF);
        view.setSection({ x: [1, 5] });
        view.showCutError('fea', 'loaded', undefined, HALF, 'PartCAD is not connected.');
        assert.deepStrictEqual(asked[1], ['loaded', undefined, { x: [1, 5] }]);
    });

    test('a result kept as its outside alone is cut hollow, and clipped as it will be cut', () => {
        const { view, result, asked, notes } = cutPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true, undefined, false));
        assert.strictEqual(view.sectionable, true);

        view.setSection(HALF);
        assert.strictEqual(asked.length, 1);
        // No grey where a cut face would be: there will not be one.
        assert.strictEqual(result.solids[result.solids.length - 1], false);

        view.showCut('fea', 'loaded', undefined, HALF, meshed('loaded', true, HALF, false));
        assert.deepStrictEqual(result.cuts[0]?.section, HALF);
        assert.deepStrictEqual(notes[notes.length - 1], [
            `Cut hollow: ${CALCULIX} draws the outside of the part alone, so the cut shows its shell, ` +
                'coloured as its surface is.',
            false,
        ]);
    });

    test('a cut that could not be made says why, once, and the whole result is drawn, as the 3D view draws it', () => {
        const { view, result, notes } = cutPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        view.setSection(HALF);

        const refused = meshed('loaded', true);
        refused.analyses[0].section_error = 'Nothing of the result lies inside this section';
        const said = notices.length;
        view.showCut('fea', 'loaded', undefined, HALF, refused);
        // Reported as a warning - PartCAD refused - and nothing under the sliders.
        assert.deepStrictEqual(notices.slice(said), [
            {
                title: 'The result was not cut (x 0 to 5 mm)',
                text: 'Nothing of the result lies inside this section',
                level: 'warning',
            },
        ]);
        assert.deepStrictEqual(notes[notes.length - 1], [undefined, false]);
        // Not clipped to a box that holds none of it: the whole result.
        assert.strictEqual(result.clips[result.clips.length - 1], null);
        assert.strictEqual(result.cuts.length, 0);

        view.setSection({ x: [1, 5] });
        view.showCut('fea', 'loaded', undefined, { x: [1, 5] }, meshed('loaded', true, { x: [1, 5] }));
        assert.deepStrictEqual(result.cuts[result.cuts.length - 1]?.section, { x: [1, 5] });
        view.setSection({ x: [2, 5] });
        view.showCutError('fea', 'loaded', undefined, { x: [2, 5] }, 'PartCAD is not connected.');
        assert.deepStrictEqual(notices[notices.length - 1], {
            title: 'The result was not cut (x 2 to 5 mm)',
            text: 'PartCAD is not connected.',
            level: 'error',
        });
        // Nor the cut of the section the sliders have left.
        assert.strictEqual(result.cuts[result.cuts.length - 1], null);
        assert.strictEqual(result.clips[result.clips.length - 1], null);

        // Drawn again - the whole result, then that section again - it is not said again.
        const told = notices.length;
        view.setSection(null);
        view.setSection({ x: [2, 5] });
        assert.strictEqual(notices.length, told);
    });

    test('a slider moved clips the result as it will be cut, and let go where it was draws what the tab holds', () => {
        const { view, result, asked } = cutPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true, undefined, false));
        view.setSection(HALF);
        view.showCut('fea', 'loaded', undefined, HALF, meshed('loaded', true, HALF, false));
        assert.deepStrictEqual(result.cuts[result.cuts.length - 1]?.section, HALF);

        // Moved: a hollow result is previewed hollow.
        assert.strictEqual(view.preview({ min: [1, -Infinity, -Infinity], max: [5, Infinity, Infinity] }), true);
        assert.strictEqual(result.solids[result.solids.length - 1], false);
        // Let go where it was: the cut it holds is drawn again, not the preview.
        const cuts = result.cuts.length;
        assert.strictEqual(view.preview(null), true);
        assert.strictEqual(result.clips[result.clips.length - 1], null);
        assert.strictEqual(result.cuts.length, cuts);
        assert.strictEqual(asked.length, 1);

        // With a cut still on its way, let go where it was is clipped to it again.
        view.setSection({ x: [2, 5] });
        view.preview({ min: [3, -Infinity, -Infinity], max: [5, Infinity, Infinity] });
        view.preview(null);
        assert.deepStrictEqual(result.clips[result.clips.length - 1], {
            min: [2, -Infinity, -Infinity],
            max: [5, Infinity, Infinity],
        });
        assert.strictEqual(asked.length, 2);
    });

    test('a cut that arrives while a slider is moved leaves the drag clipped until it is let go', () => {
        const { view, result, asked } = cutPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true, undefined, false));
        view.setSection(HALF);
        // Moved on before the cut of the section it left is back.
        const dragged: Bounds = { min: [1, -Infinity, -Infinity], max: [3, Infinity, Infinity] };
        view.preview(dragged);
        view.showCut('fea', 'loaded', undefined, HALF, meshed('loaded', true, HALF, false));
        // That cut is drawn, and the drag's clip stays over it.
        assert.deepStrictEqual(result.cuts[result.cuts.length - 1]?.section, HALF);
        assert.deepStrictEqual(result.clips[result.clips.length - 1], dragged);
        assert.strictEqual(result.solids[result.solids.length - 1], false);

        // Let go where the section was: the cut it holds, unclipped.
        view.preview(null);
        assert.strictEqual(result.clips[result.clips.length - 1], null);

        // Let go somewhere else: clipped to where it was let go while that is cut.
        view.preview(dragged);
        view.setSection({ x: [2, 4] });
        assert.deepStrictEqual(result.clips[result.clips.length - 1], {
            min: [2, -Infinity, -Infinity],
            max: [4, Infinity, Infinity],
        });
        assert.strictEqual(asked.length, 2);
    });

    test('a view that cannot clip draws the whole result while the next cut is made, not the last one', () => {
        const { view, result } = cutPane();
        result.canClip = false;
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        view.setSection(HALF);
        view.showCut('fea', 'loaded', undefined, HALF, meshed('loaded', true, HALF));
        assert.deepStrictEqual(result.cuts[result.cuts.length - 1]?.section, HALF);
        assert.strictEqual(view.preview({ min: [1, -Infinity, -Infinity], max: [5, Infinity, Infinity] }), false);

        view.setSection({ x: [1, 5] });
        assert.strictEqual(result.cuts[result.cuts.length - 1], null);
        view.showCut('fea', 'loaded', undefined, { x: [1, 5] }, meshed('loaded', true, { x: [1, 5] }));
        assert.deepStrictEqual(result.cuts[result.cuts.length - 1]?.section, { x: [1, 5] });
    });

    test('a cut that cannot be drawn is a cut that failed: the whole result, why, and not asked again', () => {
        const { view, result, asked, notes } = cutPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        view.setSection(HALF);
        view.showCut('fea', 'loaded', undefined, HALF, meshed('loaded', true, HALF));
        const cuts = result.cuts.length;
        result.cutFailed?.(new Error('no mesh in it'));
        assert.strictEqual(notices[notices.length - 1].text, 'The cut could not be drawn: Error: no mesh in it');
        assert.deepStrictEqual(notes[notes.length - 1], [undefined, false]);
        assert.strictEqual(result.clips[result.clips.length - 1], null);
        assert.strictEqual(result.cuts.length, cuts);
        view.preview(null);
        assert.strictEqual(asked.length, 1);
        assert.strictEqual(result.cuts.length, cuts);
    });

    test('a model PartCAD cannot cut is drawn whole whatever the section says, and says why', () => {
        const { view, result, asked, notes } = cutPane();
        view.setScenarios(listed());
        view.start();
        const unreadable = meshed('loaded', false);
        unreadable.analyses[0].section_error = "This result's glTF keeps its data in a file beside it";
        view.showRun('fea', 'loaded', unreadable);
        assert.strictEqual(view.sectionable, false);
        assert.strictEqual(view.uncut, "this result's glTF keeps its data in a file beside it");

        view.setSection(HALF);
        assert.deepStrictEqual(asked, []);
        assert.strictEqual(result.clips[result.clips.length - 1], null);
        assert.deepStrictEqual(notes[notes.length - 1], [
            "Drawn whole: this result's glTF keeps its data in a file beside it.",
            false,
        ]);
    });

    test('a run afresh is cut afresh', () => {
        const { root, view, asked, runs } = cutPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        view.setSection(HALF);
        view.showCut('fea', 'loaded', undefined, HALF, meshed('loaded', true, HALF));
        assert.strictEqual(asked.length, 1);

        // "Analyse": the scenario runs again, and what was cut of the last run is not of this one.
        analyseButton(root).fire('click');
        assert.strictEqual(runs.length, 2);
        view.showRun('fea', 'loaded', meshed('loaded', true));
        assert.strictEqual(asked.length, 2);
    });

    test("a run afresh whose cut fails again says so again: the last one's failure was not of this one", () => {
        const { root, view } = cutPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        view.setSection(HALF);
        const said = notices.length;
        view.showCutError('fea', 'loaded', undefined, HALF, 'The solver crashed.');
        assert.strictEqual(notices.length, said + 1);

        analyseButton(root).fire('click');
        view.showRun('fea', 'loaded', meshed('loaded', true));
        view.showCutError('fea', 'loaded', undefined, HALF, 'The solver crashed.');
        assert.strictEqual(notices.length, said + 2);
    });

    test('why a result is drawn whole, or cut hollow, reads as a clause to follow a colon', () => {
        const entry: CaeData = { object: BRACKET, analysis: 'fea', findings: [], implementation: ELMER };
        assert.strictEqual(uncutReason(entry), 'this PartCAD cannot cut an analysis result: update PartCAD to cut one');
        assert.strictEqual(uncutReason({ ...entry, sectionable: false }), 'PartCAD cannot cut this result');
        assert.strictEqual(
            uncutReason({
                ...entry,
                sectionable: false,
                // eslint-disable-next-line @typescript-eslint/naming-convention
                section_error: "A '.png' result is drawn as it is: PartCAD cuts a glTF or an STL result",
            }),
            "a '.png' result is drawn as it is: PartCAD cuts a glTF or an STL result",
        );
        // A name stays as it is spelled.
        assert.strictEqual(
            // eslint-disable-next-line @typescript-eslint/naming-convention
            uncutReason({ ...entry, sectionable: false, section_error: 'STL files with colours are not read' }),
            'STL files with colours are not read',
        );
        assert.strictEqual(
            hollowReason(ELMER),
            `${ELMER} draws the outside of the part alone, so the cut shows its shell, coloured as its surface is`,
        );
        assert.strictEqual(
            hollowReason(null),
            'this result is the outside of the part alone, so the cut shows its shell, coloured as its surface is',
        );
    });

    // ---- Drawn otherwise ---------------------------------------------------
    //
    // The controls beside the result (B2, 10.2 item 4): another field, step,
    // range or deformation, or a video - a question to 'cae.render' about the
    // run on screen, which only the pane knows: the analysis, the scenario, the
    // solver and the remesh it ran with. What they are enabled by is what the
    // result's types read, asked once a run.

    /** A result that records what the pane hands it for its controls. */
    class DrawingResult extends FakeResult {
        public onDraw: ((ask: CaeDrawAsk) => void) | undefined;
        public readonly drawn: [CaeDrawAsk, CaeDrawData | undefined, string | undefined][] = [];
        public readonly told: (TypeReads | undefined)[] = [];
        public readonly sectioned: (Record<string, [number, number]> | null)[] = [];

        public showDrawn(ask: CaeDrawAsk, answer: CaeDrawData | undefined, error?: string): void {
            this.drawn.push([ask, answer, error]);
        }

        public setReads(reads: TypeReads | undefined): void {
            this.told.push(reads);
        }

        public setSectioned(section: Record<string, [number, number]> | null): void {
            this.sectioned.push(section);
        }
    }

    function drawPane(): {
        root: FakeElement;
        view: AnalysisView;
        result: DrawingResult;
        draws: [AnalysisId, string, string | undefined, RemeshAsk, CaeDrawAsk][];
        asked: [AnalysisId, string, string | undefined][];
    } {
        const root = new FakeElement('div');
        const result = new DrawingResult();
        const draws: [AnalysisId, string, string | undefined, RemeshAsk, CaeDrawAsk][] = [];
        const asked: [AnalysisId, string, string | undefined][] = [];
        const view = new AnalysisView(
            root as unknown as HTMLElement,
            'fea',
            {
                onRun: () => undefined,
                onCut: () => undefined,
                onDraw: (analysis, scenario, implementation, remesh, ask) =>
                    draws.push([analysis, scenario, implementation, remesh, ask]),
                onReads: (analysis, scenario, implementation) => asked.push([analysis, scenario, implementation]),
            },
            () => result,
        );
        return { root, view, result, draws, asked };
    }

    const GLB_READS = new TypeReads({
        formats: [{ name: 'glb', type: 'glb', verb: 'render', reads: ['field', 'range', 'deformation', 'step'] }],
    });

    test("a run on screen asks once what its result's types read, and hands the answer to its controls", () => {
        const { root, view, result, asked } = drawPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        assert.deepStrictEqual(asked, [['fea', 'loaded', undefined]]);
        // Asked, and not known yet: the controls say so.
        assert.deepStrictEqual(result.told, [undefined]);
        view.setReads('fea', 'loaded', undefined, GLB_READS);
        assert.strictEqual(result.told.at(-1), GLB_READS);

        // Another scenario, then back: asked of the other, and the first handed what is known.
        rows(root)[1].fire('click');
        view.showRun('fea', 'dropped', meshed('dropped', true));
        rows(root)[0].fire('click');
        assert.deepStrictEqual(asked, [
            ['fea', 'loaded', undefined],
            ['fea', 'dropped', undefined],
        ]);
        assert.strictEqual(result.told.at(-1), GLB_READS);

        // The answer for a scenario not on screen is kept for it, and not handed over.
        const told = result.told.length;
        view.setReads('fea', 'dropped', undefined, new TypeReads(undefined));
        assert.strictEqual(result.told.length, told);
    });

    test('another solver is another run, whose types are asked of again', () => {
        const { root, view, asked } = drawPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        choose(root, ELMER);
        view.showRun('fea', 'loaded', meshed('loaded', true), ELMER);
        assert.deepStrictEqual(asked, [
            ['fea', 'loaded', undefined],
            ['fea', 'loaded', ELMER],
        ]);
    });

    test('what the types of an object no longer on screen read is let go of', () => {
        const { view, result, asked } = drawPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        view.setBusy('Waiting for PartCAD…');
        const told = result.told.length;
        view.setReads('fea', 'loaded', undefined, GLB_READS);
        assert.strictEqual(result.told.length, told);
        // And asked again once it is back.
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        assert.strictEqual(asked.length, 2);
    });

    test('a choice of its controls asks for the run on screen: its analysis, scenario, solver and remesh', () => {
        const { root, view, result, draws } = drawPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        assert.ok(result.onDraw, 'the pane hands its result a way to ask');
        result.onDraw({ format: 'glb', field: 'von_mises' });
        assert.deepStrictEqual(draws, [['fea', 'loaded', undefined, undefined, { format: 'glb', field: 'von_mises' }]]);

        choose(root, ELMER);
        view.showRun('fea', 'loaded', meshed('loaded', true), ELMER);
        tick(root, true);
        view.showRun('fea', 'loaded', meshed('loaded', true), ELMER, QUADWILD);
        result.onDraw({ format: 'webm', step: 2 });
        assert.deepStrictEqual(draws[1], ['fea', 'loaded', ELMER, QUADWILD, { format: 'webm', step: 2 }]);
    });

    test('what a choice drew is drawn only while its run is the one on screen', () => {
        const { root, view, result } = drawPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        const ask: CaeDrawAsk = { format: 'glb', field: 'von_mises' };
        const answer: CaeDrawData = { exports: [{ stem: 'bracket.fea.loaded', files: [{ name: 'x.glb' }] }] };
        view.showDrawn('fea', 'loaded', undefined, undefined, ask, answer);
        assert.deepStrictEqual(result.drawn, [[ask, answer, undefined]]);
        view.showDrawn('fea', 'loaded', undefined, undefined, ask, undefined, 'PartCAD could not draw it');
        assert.deepStrictEqual(result.drawn[1], [ask, undefined, 'PartCAD could not draw it']);

        // Of another solver's run, or of a remeshed one: not this run.
        view.showDrawn('fea', 'loaded', ELMER, undefined, ask, answer);
        view.showDrawn('fea', 'loaded', undefined, QUADWILD, ask, answer);
        // Of another scenario, or another analysis.
        view.showDrawn('fea', 'dropped', undefined, undefined, ask, answer);
        view.showDrawn('thermal', 'loaded', undefined, undefined, ask, answer);
        assert.strictEqual(result.drawn.length, 2);
        // And after another is selected, the first's is let go of.
        rows(root)[1].fire('click');
        view.showDrawn('fea', 'loaded', undefined, undefined, ask, answer);
        assert.strictEqual(result.drawn.length, 2);
    });

    test('a result cut to a section is told the section it is cut to, as it is asked, and told when it is cleared', () => {
        // Review D9: its controls send it with each choice, so it is the
        // request itself, not a flag that disables them.
        const { view, result } = drawPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', true));
        assert.deepStrictEqual(result.sectioned, [null]);
        view.setSection(HALF);
        assert.deepStrictEqual(result.sectioned.at(-1), sectionRequest(HALF));
        assert.ok(result.sectioned.at(-1) !== null);
        view.setSection(null);
        assert.strictEqual(result.sectioned.at(-1), null);
    });

    test('a result PartCAD cannot cut is coloured as its controls say whatever the section', () => {
        const { view, result } = drawPane();
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', meshed('loaded', false));
        view.setSection(HALF);
        assert.ok(result.sectioned.every((section) => section === null));
    });

    test('"Save to ..." saves the run on screen, remeshed as it is', () => {
        const saved: [string, string | undefined, RemeshAsk][] = [];
        const root = new FakeElement('div');
        const view = new AnalysisView(
            root as unknown as HTMLElement,
            'fea',
            {
                onRun: () => undefined,
                onSave: (_analysis, scenario, implementation, _section, _ran, remesh) =>
                    saved.push([scenario, implementation, remesh]),
            },
            () => new FakeResult(),
        );
        view.setScenarios(listed());
        view.start();
        view.showRun('fea', 'loaded', ran('loaded'));
        tick(root, true);
        view.showRun('fea', 'loaded', ran('loaded'), undefined, QUADWILD);
        root.find('cae-save')[0].fire('click');
        assert.deepStrictEqual(saved, [['loaded', undefined, QUADWILD]]);
    });

    /** A flow asked from two sides, as 'cae.analyze' answers it: every point, and the model of one of them. */
    function blown(point: string | null = null): CaeRunData {
        const answer = ran('gale');
        const at = (name: string, drag: number) => ({
            point: name,
            results: [{ name: 'drag', label: 'Drag', unit: 'N', value: drag }],
            findings: name === 'yaw=90' ? [{ message: 'it lets go' }] : [],
        });
        Object.assign(answer.analyses[0], {
            analysis: 'cfd',
            point,
            points: [at('yaw=0', 24), at('yaw=90', 12)],
            validation: { holds: true, expression: 'max(drag) < 100' },
        });
        return answer;
    }

    /** The CFD tab with a sweep in it, and everything it asks for with the point it asks at. */
    function swept() {
        const root = new FakeElement('div');
        const result = new FakeResult();
        const asked: [string, ...unknown[]][] = [];
        const view = new AnalysisView(
            root as unknown as HTMLElement,
            'cfd',
            {
                onRun: (_analysis, scenario, _implementation, _remesh, point) => asked.push(['run', scenario, point]),
                onCut: (_analysis, scenario, _implementation, _section, _remesh, point) =>
                    asked.push(['cut', scenario, point]),
                onDraw: (_analysis, scenario, _implementation, _remesh, ask, point) =>
                    asked.push(['draw', scenario, point, ask.format]),
                onSave: (_analysis, scenario, _implementation, _section, _ran, _remesh, point) =>
                    asked.push(['save', scenario, point]),
            },
            () => result,
        );
        const declared = ['gale', 'calm'].map((name) => ({ name, implementation: null, features: [] }));
        view.setScenarios(listed({ analyses: { fea: [], dynamic: [], thermal: [], cfd: declared } }));
        view.start();
        return { root, view, result, asked };
    }

    test('the points of a sweep are rows under its scenario, each with a model of its own', () => {
        const { root, view, result, asked } = swept();
        assert.deepStrictEqual(names(root), ['gale', 'calm']);
        view.showRun('cfd', 'gale', blown());

        assert.deepStrictEqual(names(root), ['gale', 'yaw=0', 'yaw=90', 'calm']);
        assert.deepStrictEqual(
            rows(root).map((row) => row.className.split(' ').includes('scenario-under')),
            [false, true, true, false],
        );
        // One verdict over all of them, and none of a point's own.
        assert.deepStrictEqual(
            rows(root).map((row) => mark(row).textContent),
            ['✓', '•', '•', ''],
        );
        assert.deepStrictEqual(
            rows(root).map((row) => mark(row).title),
            ['Ran, and its validation holds', 'Measured', 'Found one thing here', 'Not run yet'],
        );
        assert.deepStrictEqual(asked, [['run', 'gale', undefined]]);

        rows(root)[2].fire('click');
        assert.deepStrictEqual(asked.at(-1), ['run', 'gale', 'yaw=90']);
        assert.strictEqual(result.last?.text, 'Fetching the model at yaw=90…');
        // The points and the verdict stay while that is fetched, and it is the point that is selected.
        assert.deepStrictEqual(names(root), ['gale', 'yaw=0', 'yaw=90', 'calm']);
        assert.strictEqual(mark(rows(root)[0]).textContent, '✓');
        const chosen = () => rows(root).map((row) => row.attributes['aria-selected'] === 'true');
        assert.deepStrictEqual(chosen(), [false, false, true, false]);
        view.showRun('cfd', 'gale', blown('yaw=90'), undefined, undefined, false, 'yaw=90');
        assert.strictEqual(result.last?.data?.point, 'yaw=90');
        assert.deepStrictEqual(view.state().selected, { analysis: 'cfd', scenario: 'gale', point: 'yaw=90' });

        // Back to the scenario, and to the point again: neither is asked twice.
        const count = asked.length;
        rows(root)[0].fire('click');
        assert.strictEqual(result.last?.data?.point, null);
        assert.deepStrictEqual(view.state().selected, { analysis: 'cfd', scenario: 'gale' });
        // Picked in the table of the results, which is the same.
        (result as CaeResultView).onPoint?.('yaw=90');
        assert.deepStrictEqual(chosen(), [false, false, true, false]);
        assert.strictEqual(asked.length, count);
    });

    test('what is cut, coloured and saved of a sweep is the point on screen, the first where none is chosen', () => {
        const { root, view, result, asked } = swept();
        view.showRun('cfd', 'gale', blown());
        const ask: CaeDrawAsk = { format: 'glb', field: 'pressure' };
        (result as CaeResultView).onDraw?.(ask);
        root.find('cae-save')[0].fire('click');
        assert.deepStrictEqual(asked.slice(1), [
            ['draw', 'gale', 'yaw=0', 'glb'],
            ['save', 'gale', 'yaw=0'],
        ]);
        rows(root)[2].fire('click');
        const answer = blown('yaw=90');
        answer.analyses[0].sectionable = true;
        view.showRun('cfd', 'gale', answer, undefined, undefined, false, 'yaw=90');
        view.setSection(HALF);
        root.find('cae-save')[0].fire('click');
        assert.deepStrictEqual(asked.slice(4), [
            ['cut', 'gale', 'yaw=90'],
            ['save', 'gale', 'yaw=90'],
        ]);
        // A cut of it is drawn, and one of another point is not.
        const cut = blown('yaw=90');
        Object.assign(cut.analyses[0], { section: sectionRequest(HALF), sectionable: true, solid: true });
        view.showCut('cfd', 'gale', undefined, HALF, cut, undefined, 'yaw=0');
        assert.ok(result.cuts.every((drawn) => drawn === null));
        view.showCut('cfd', 'gale', undefined, HALF, cut, undefined, 'yaw=90');
        assert.strictEqual(result.cuts.at(-1), cut.analyses[0]);
    });

    test('"Analyse" asks for a sweep again, and for its other models as they are looked at', () => {
        const { root, view, asked } = swept();
        view.showRun('cfd', 'gale', blown());
        rows(root)[1].fire('click');
        view.showRun('cfd', 'gale', blown('yaw=0'), undefined, undefined, false, 'yaw=0');
        analyseButton(root).fire('click');
        view.showRun('cfd', 'gale', blown('yaw=0'), undefined, undefined, false, 'yaw=0');
        const count = asked.length;
        rows(root)[0].fire('click');
        assert.deepStrictEqual(asked.slice(count), [['run', 'gale', undefined]]);
    });
});
