//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Analysis tabs - FEA, Dynamic FEA, Heat Transfer and CFD - as what a part
// declares for each: its scenarios, the one selected, and what each of them
// came back with.
//
// A part's 'fea:' section, like its 'dynamic:', 'thermal:' and 'cfd:', is a map
// of named scenarios, the way 'qual: sim:' is a map of named simulations: one
// set of boundary conditions each - fixed here, loaded there - and the
// requirement feature it demonstrates. So each tab is laid out and behaves like
// the Simulation tab ('simulation.ts'), with the same list ('scenarioList.ts'):
// one row per scenario on the left, in the order the section declares them, and
// the first selected when the tab opens. Selecting one runs it - 'pc cae
// <analysis> -f <name>' - the first time it is looked at for this object, and
// the right of the pane shows what came back: the model the solver wrote and
// what it found ('cae.ts'), or, where the scenario produced nothing, the
// sentence that says why, in the model's place. Before each name is how its run
// went: a green ✓ when it ran and found nothing, a red ✗ when it found
// something, a red ! when it could not run, … while it runs, and an empty slot
// before it has.
//
// Over the model is the Simulation tab's toolbar - which is the Draft tab's -
// doing for a scenario what that one does for a simulation: "Analysed by" names
// the solver, and "Analyse" runs it afresh. It is the field all three name a
// package in ('packagePicker.ts'): filled in with the solver the scenario runs
// with when nobody says otherwise - its own 'implementation:', or failing that
// the configured default, the order 'pc cae' resolves them in - offering the
// others registered at '//pub/feature/cae' for the analysis beside it, and
// taking any other name typed into it. Another than its own runs the scenario
// with that one ('pc cae <analysis> --implementation'), the way another plugin
// runs a simulation with it. Under the toolbar is what the scenario says it is ('desc:'), as under
// the Simulation tab's.
//
// A run is minutes of daemon time the first time - the solver is installed into
// a sandbox - so each answer is kept for as long as the object is on screen, per
// scenario and per implementation, as the Simulation tab keeps its answers per
// simulation and plugin: going back to one already run shows it rather than
// starting a solver again.
//
// A result can be cut, with the section sliders of the view panel beside it: the
// section is the tab's, kept from scenario to scenario of the object on screen,
// and each scenario's result is cut to it by PartCAD - 'pc cae <analysis> -f
// <name>' asked again with the section, which reads the result rather than
// solving it again, and cuts the volume the result keeps, or its surface, hollow,
// when it keeps none ('CaeData.solid'). Until the cut arrives the whole result is
// drawn clipped to the section, as it is while a slider is moved; under the
// sliders is what is happening, how it was cut, or why it could not be. One cut
// of a run is asked at a time: sliders let go of again while one is out ask for
// theirs when it is back, so a solver is never run twice at once for a cut.
//
// This file draws none of a result itself and knows nothing of three.js: what an
// answer looks like is the 'CaeResultView' it is handed, which 'cae.ts'
// implements. That split is what lets the extension host's test suite, which has
// no WebGL, exercise everything here.
//

import { el } from './dom';
import {
    ANALYSIS_LABELS,
    ANALYSIS_TABS,
    AnalysisTabId,
    CAE_IMPLEMENTATIONS,
    CaeData,
    CaeListData,
    CaeRunData,
    CaeScenario,
} from './messages';
import { PackageChoice, PackagePicker, quickChoices, unaskedChoice } from './packagePicker';
import { ScenarioList, Verdict, firstSelected } from './scenarioList';
import { Bounds, Section, clipBox, describeSection, sameSection, sectionRequest } from './section';
import { TabSpec } from './tabs';

/**
 * The bands the selected scenario's answer is drawn in: the model and the
 * findings. 'cae.ts' is the one that draws them; a test hands in one of its own.
 */
export interface CaeResultView {
    /** A sentence where the model would be: something is on its way, or there is nothing to show. */
    setBusy(text: string): void;
    /** Why there is no model, where the model would be. */
    showError(message: string): void;
    /** A scenario's model, and what it found. */
    render(data: CaeData): void;
    /** The pane came on screen: a canvas that had no size while hidden has one again. */
    resize(): void;
    /**
     * Draw the scenario's result cut to a section in place of the whole one
     * 'render' drew - or, null, the whole one again - from where it is looked at.
     * 'failed' is told when the cut cannot be drawn, and the whole result is
     * drawn in its place.
     */
    renderCut?(data: CaeData | null, failed?: (error: unknown) => void): void;
    /**
     * Clip the whole result to a box - PartCAD's frame, millimetres - or stop
     * (null); whether it could. 'solid' is how it will be cut: with its inside,
     * or hollow (false).
     */
    clip?(box: Bounds | null, solid?: boolean): boolean;
}

export interface AnalysisCallbacks {
    /**
     * Run this scenario, with this implementation or -- undefined -- the one
     * the scenario names, and failing that the configured default; the answer
     * comes back through 'showRun' or 'showRunError', quoting both back.
     */
    onRun: (scenario: string, implementation: string | undefined) => void;
    /**
     * Cut this scenario's result to 'section': the same run asked again with the
     * section, answered through 'showCut' or 'showCutError', quoting all three back.
     */
    onCut?: (scenario: string, implementation: string | undefined, section: Section) => void;
    /** What is said under the section sliders: "Cutting…", why a cut failed, or nothing. */
    onSectionNote?: (note: string | undefined, error: boolean) => void;
    /** An answer arrived and could not be drawn: the pane says so, and this is for the log. */
    onFailure?: (message: string) => void;
}

/** What is known about one scenario's run, with one implementation - or one cut of it. */
type RunState =
    { state: 'running' } | { state: 'done'; entry: CaeData | undefined } | { state: 'failed'; error: string };

/** What the panel knows about what the part on screen declares: the answer, 'failed', or undefined while it is asked. */
export type CaeListState = CaeListData | 'failed' | undefined;

/** Whether the object a show is about is one that is analysed: a part, of a package the daemon can be asked about. */
export function isAnalysed(message: { package?: string | null; kind?: string | null } | undefined): boolean {
    return Boolean(message?.package) && message?.kind === 'part';
}

/**
 * The Analysis strip for an object: FEA, Dynamic FEA, Heat Transfer and CFD,
 * all four always shown, in the order and under the names 'ANALYSIS_TABS' and
 * 'ANALYSIS_LABELS' give them, each enabled while the part declares at least one
 * scenario for it.
 *
 * What a part declares is asked of the daemon on every show ('cae.list', a
 * read of its configuration, nothing run), so until it has answered every tab
 * is disabled and says it is asking, and if it could not answer every tab says
 * that. A section that is there and cannot be read is the exception the other
 * way: its tab is enabled, with nothing to list, because the sentence saying
 * what is wrong with it is what the tab is then for.
 *
 * Only a part is analysed. An assembly is a set of parts that each have
 * boundary conditions of their own, and a load on the whole of one says nothing
 * about which member carries it - so 'pc cae' takes a part, and so does this.
 */
export function analysisTabSpecs(
    message: { package?: string | null; kind?: string | null } | undefined,
    list: CaeListState,
    panes: Record<AnalysisTabId, HTMLElement>,
): TabSpec[] {
    const analysed = isAnalysed(message);
    const state = message === undefined ? undefined : list;
    const known = state !== undefined && state !== 'failed' ? state : undefined;
    return ANALYSIS_TABS.map((id) => {
        const label = ANALYSIS_LABELS[id];
        const declared = known?.analyses?.[id]?.length ?? 0;
        const unreadable = Boolean(known?.errors?.[id]);
        let hint: string;
        if (!message?.package) {
            hint = 'PartCAD did not say which package this belongs to';
        } else if (!analysed) {
            hint = 'Only a part is analysed';
        } else if (state === undefined) {
            hint = `Asking PartCAD what this declares under ${id}:…`;
        } else if (state === 'failed') {
            hint = 'PartCAD could not say what this analyses';
        } else {
            hint = `This part declares no ${label} scenarios: it has no '${id}:' section`;
        }
        return {
            id,
            label,
            pane: panes[id],
            disabled: !analysed || known === undefined || (declared === 0 && !unreadable),
            hint,
        };
    });
}

/** What the Analysis group's own tab says when none of its tabs applies. */
export function analysisGroupHint(
    message: { package?: string | null; kind?: string | null } | undefined,
    list: CaeListState,
): string {
    if (isAnalysed(message) && list === undefined) {
        return 'Asking PartCAD what this part analyses…';
    }
    if (isAnalysed(message) && list === 'failed') {
        return 'PartCAD could not say what this analyses';
    }
    return 'No engineering analysis configurations are defined for this object';
}

/**
 * The solvers a scenario can be run with, and which of them it runs with when
 * nobody says otherwise: 'pluginChoices' ('simulation.ts'), for an analysis.
 *
 * The ones '//pub/feature/cae' registers for the analysis, always. The one the
 * scenario runs with unasked is its own 'implementation:', or failing that the
 * configured default ('cae.defaults'), and that is the one marked. A name
 * rooted at '//' says which package it is, so it has to be that one exactly; a
 * relative one ('calculix:fea', the package the part's own package imported
 * under that name) is matched by its last package name, since every one of
 * them calls its file type after the analysis and that alone names nothing.
 * One that is neither is offered as itself, first - a package's own solver,
 * ':fea'. When nobody could say what the configured default is, it is taken to
 * be the one PartCAD ships configured, which is the first registered.
 */
export function implementationChoices(
    analysis: AnalysisTabId,
    own: string | null | undefined,
    configured: string | null | undefined,
): PackageChoice[] {
    const known = CAE_IMPLEMENTATIONS[analysis];
    const unasked = own || configured || known[0];
    const spelt = (spec: string) => (spec.includes(':') ? spec : `${spec}:${analysis}`);
    return quickChoices(
        known,
        unasked,
        (value, named) => (named.startsWith('//') ? value === spelt(named) : value.endsWith(`/${spelt(named)}`)),
        own ? `What this scenario names: ${own}` : `The configured default: ${unasked}`,
        own ? 'named by the scenario' : 'the configured default',
    );
}

/**
 * One analysis tab: the list of the part's scenarios for that analysis down the
 * left, and on the right the selected one under the Simulation tab's toolbar,
 * in the bands its answer is drawn in.
 *
 * It owns its pane for the life of the panel, as every analysis did before it
 * had scenarios: the bands hold a 3D view, and a GPU context is not something
 * to make again on every show. Fetching is the shell's job ('viewer.ts'), the
 * same as for every other tab.
 */
export class AnalysisView {
    /** What the analysis is called on its tab, which is what the pane calls it too. */
    private readonly label: string;
    private readonly list = new ScenarioList('cae', (name) => this.select(name));
    /**
     * The Simulation tab's toolbar, made once and kept: an answer arriving
     * redraws what is under it, and must not take the field away from somebody
     * typing a solver's name.
     */
    private readonly toolbar = el('div', 'render-header cae-toolbar');
    private readonly picker: PackagePicker;
    private readonly analyse = el('button', 'render-save cae-run', 'Analyse');
    /** What the selected scenario says it is, under the toolbar. */
    private readonly desc = el('p', 'simulation-desc cae-desc');
    private readonly result: CaeResultView;
    /** What the part declares for this analysis, in the order it declares it. */
    private scenarios: CaeScenario[] = [];
    /** What the analysis runs under when neither the user nor the scenario says. */
    private configured: string | undefined;
    private selected: string | undefined;
    /** The scenario a show asked for, to select instead of the first once the list is known; see 'request'. */
    private requested: string | undefined;
    /** What is known of each run, by scenario and implementation (see 'key'). */
    private readonly runs = new Map<string, RunState>();
    /** The implementation each scenario is to be run with, by name, as chosen or typed; absent, the one it runs with unasked. */
    private readonly chosen = new Map<string, string>();
    /** What the tab's result is cut to, as its view panel says; null for the whole of it. */
    private section: Section | null = null;
    /**
     * Where a section slider is being moved to, until it is let go: what the
     * result stays clipped to whatever arrives meanwhile - a cut of the section
     * it left does not end the drag.
     */
    private dragging: Bounds | null = null;
    /** What is known of each cut of the section above, by run (see 'cutKey'); forgotten when the section changes. */
    private readonly cuts = new Map<string, RunState>();
    /** The cut each run has out, by run (see 'key'), whatever section it is of: one at a time. */
    private readonly cutting = new Map<string, string>();
    /** The answer whose model the band holds, and the cut drawn over it: what 'present' leaves be when it is asked again. */
    private drawn: CaeData | undefined;
    private drawnCut: CaeData | null = null;

    constructor(
        root: HTMLElement,
        private readonly analysis: AnalysisTabId,
        private readonly callbacks: AnalysisCallbacks,
        result: (host: HTMLElement) => CaeResultView,
    ) {
        this.label = ANALYSIS_LABELS[analysis];
        root.classList.add('cae');

        // The label where a person reads it, the id where they would type it:
        // 'pc cae thermal' is the command, "Heat Transfer" is what it does.
        this.picker = new PackagePicker({
            label: 'Analysed by',
            title: `The implementation that runs this ${this.label} scenario: 'pc cae ${analysis} --implementation'`,
            className: 'cae-implementation',
            onCommit: (implementation) => this.choose(implementation),
        });
        this.toolbar.appendChild(el('span', 'render-label', 'Analysed by'));
        this.toolbar.appendChild(this.picker.element);
        this.analyse.type = 'button';
        this.analyse.title = 'Run this scenario afresh, with the implementation named';
        // Pressed without leaving the field, so that a name typed and not yet
        // entered is the one it runs with, once.
        this.analyse.addEventListener('mousedown', (event?: { preventDefault?: () => void }) =>
            event?.preventDefault?.(),
        );
        this.analyse.addEventListener('click', () => this.afresh());
        this.toolbar.appendChild(this.analyse);

        const body = el('div', 'cae-body');
        const main = el('div', 'cae-main');
        main.appendChild(this.toolbar);
        main.appendChild(this.desc);
        main.appendChild(body);
        root.append(this.list.element, main);
        this.result = result(body);

        this.setBusy('Waiting for PartCAD…');
    }

    /** The scenario selected, which is the one on screen. */
    public get current(): string | undefined {
        return this.selected;
    }

    /**
     * What the tab shows, for 'pc ide state': the scenarios listed, which one is
     * selected, which implementation each is set to run with, and how each run
     * went so far -- 'running', 'passed' (found nothing), 'failed' (found
     * something), 'error' (could not run), or null for one not run yet.
     */
    public state(): {
        selected: string | null;
        scenarios: { name: string; implementation: string | null; verdict: string | null }[];
    } {
        return {
            selected: this.selected ?? null,
            scenarios: this.scenarios.map((scenario) => {
                const verdict = verdictOf(this.runState(scenario.name)).state;
                return {
                    name: scenario.name,
                    implementation: this.implementationOf(scenario.name) || null,
                    verdict: verdict === 'unrun' ? null : verdict,
                };
            }),
        };
    }

    /** Whether this scenario has been asked for with the implementation it is set to, and its answer is kept or awaited. */
    public has(scenario: string): boolean {
        return this.runs.has(this.key(scenario, this.override(scenario)));
    }

    /** The quick choices of a scenario's "Analysed by". */
    private choices(scenario: string): PackageChoice[] {
        return implementationChoices(
            this.analysis,
            this.scenarios.find((entry) => entry.name === scenario)?.implementation,
            this.configured,
        );
    }

    /** The implementation a scenario is set to run with: the one it runs with unasked, unless another was chosen or typed. */
    private implementationOf(scenario: string): string {
        return this.chosen.get(scenario) ?? unaskedChoice(this.choices(scenario))?.value ?? '';
    }

    /** What to ask the daemon to run a scenario with: undefined while that is the one it runs with unasked. */
    private override(scenario: string): string | undefined {
        const unasked = unaskedChoice(this.choices(scenario));
        const implementation = this.implementationOf(scenario);
        return unasked?.configured && implementation === unasked.value ? undefined : implementation || undefined;
    }

    /** A solver was chosen or typed into "Analysed by": run the scenario on screen with it, unless it has. */
    private choose(implementation: string): void {
        if (this.selected === undefined) {
            return;
        }
        this.chosen.set(this.selected, implementation);
        this.drawList();
        this.showSelected();
        this.start();
    }

    /** "Analyse": the scenario on screen, afresh, with what "Analysed by" says. */
    private afresh(): void {
        if (this.selected === undefined) {
            return;
        }
        const typed = this.picker.value;
        if (typed !== '') {
            this.chosen.set(this.selected, typed);
        }
        this.run(this.selected);
    }

    /**
     * Select this scenario rather than the first when the list next arrives,
     * or - undefined - the first, as opening the tab by hand does.
     *
     * What a show asks for ('pc ide view --analysis-fea --scenario <name>'),
     * said before the list is asked for and kept until it arrives: every show
     * says, so a request this object could not honour does not linger for the
     * next one. A name the part does not declare selects the first.
     */
    public request(scenario: string | undefined): void {
        this.requested = scenario;
    }

    /** Nothing to list: a different object, or one still being asked about. */
    public setBusy(text: string): void {
        this.scenarios = [];
        this.selected = undefined;
        this.runs.clear();
        this.chosen.clear();
        this.cuts.clear();
        // Nothing asked before this is answered: the host drops what is out when
        // another show arrives, which is what this is the start of.
        this.cutting.clear();
        this.list.draw([], undefined);
        this.list.element.hidden = true;
        this.hideToolbar();
        this.busy(text);
    }

    /**
     * What the result is cut to, as the view panel's section sliders say -
     * null for the whole of it: the selected scenario's result is cut to it, and
     * every other's as it is selected.
     */
    public setSection(section: Section | null): void {
        // Let go: whatever it was let go at is what is drawn now.
        this.dragging = null;
        if (sameSection(section, this.section)) {
            return;
        }
        this.section = section;
        // Kept are the cuts still out, which are waited for before another is
        // asked of the same run.
        this.cuts.clear();
        this.showSelected();
    }

    /** What the tab's result is cut to; null for the whole of it. */
    public get currentSection(): Section | null {
        return this.section;
    }

    /**
     * A section slider is being moved: the result clipped to 'box' as it will
     * be cut - with its inside, or hollow - without PartCAD being asked; or,
     * null, it was let go where the section already was, and what the tab holds
     * for that section is drawn again: the cut, or the result clipped while it
     * is cut, or the whole of it. Whether the view could clip.
     */
    public preview(box: Bounds | null): boolean {
        this.dragging = box;
        if (box !== null) {
            return this.result.clip?.(box, this.drawn?.solid !== false) ?? false;
        }
        if (!this.presentAgain()) {
            this.result.clip?.(null);
        }
        return true;
    }

    /**
     * Whether the result on screen can be cut: true, false for one PartCAD
     * cannot read, undefined for one from a PartCAD that cannot cut one - or
     * when no result is on screen.
     */
    public get sectionable(): boolean | undefined {
        return this.drawn?.sectionable;
    }

    /** Why the result on screen cannot be cut, as 'uncutReason' says it; undefined when it can, or none is on screen. */
    public get uncut(): string | undefined {
        return this.drawn === undefined || this.drawn.sectionable === true ? undefined : uncutReason(this.drawn);
    }

    /**
     * A cut's answer: 'pc cae <analysis> -f <name>' asked again with
     * 'section', for the scenario run with 'implementation'. Kept only while
     * the tab's section is still that one.
     */
    public showCut(
        scenario: string,
        implementation: string | undefined,
        section: Section,
        data: CaeRunData | CaeData | undefined,
    ): void {
        const entries =
            data === undefined || data === null
                ? []
                : Array.isArray((data as CaeRunData).analyses)
                  ? (data as CaeRunData).analyses
                  : [data as CaeData];
        const entry = entries.find((candidate) => candidate.scenario === scenario) ?? entries[0];
        this.cutAnswered(scenario, implementation, section, { state: 'done', entry });
    }

    /** A cut PartCAD could not even start. */
    public showCutError(scenario: string, implementation: string | undefined, section: Section, error: string): void {
        this.cutAnswered(scenario, implementation, section, { state: 'failed', error });
    }

    /** What the part declares could not be had: the tab says why, in the model's place. */
    public showError(message: string): void {
        this.setBusy('');
        this.requested = undefined;
        this.failure(message);
    }

    /**
     * What the part declares, for every analysis: this tab lists its own. The
     * first scenario is selected, as a list opened for the first time always is
     * - or the one a show asked for (see 'request'); the runs of the last object
     * are forgotten.
     */
    public setScenarios(data: CaeListData): void {
        const error = data.errors?.[this.analysis];
        this.configured = data.defaults?.[this.analysis] || undefined;
        this.scenarios = error ? [] : (data.analyses?.[this.analysis] ?? []);
        this.runs.clear();
        this.chosen.clear();
        this.selected = firstSelected(
            this.scenarios.map((scenario) => scenario.name),
            this.requested,
        );
        this.requested = undefined;
        this.list.element.hidden = this.scenarios.length === 0;
        this.drawList();
        if (error) {
            // Enabled all the same, so that this can be read: the section is
            // there, and what is wrong with it is the answer.
            this.hideToolbar();
            this.failure(error);
            return;
        }
        if (this.selected === undefined) {
            this.hideToolbar();
            this.busy(`This part declares no ${this.label} scenarios: it has no '${this.analysis}:' section.`);
            return;
        }
        this.showSelected();
    }

    /**
     * The tab came on screen, or a scenario was selected: run the selected one,
     * unless it has run or is running already.
     */
    public start(): void {
        if (this.selected !== undefined && !this.has(this.selected)) {
            this.run(this.selected);
        }
    }

    /**
     * A run's answer: 'pc cae <analysis> -f <name> --json' for one scenario, run
     * with 'implementation' (undefined: its own). A daemon from before analyses
     * had scenarios answers with the one model at the top level, which is read
     * as the entry it would now be.
     */
    public showRun(scenario: string, data: CaeRunData | CaeData | undefined, implementation?: string): void {
        const entries =
            data === undefined || data === null
                ? []
                : Array.isArray((data as CaeRunData).analyses)
                  ? (data as CaeRunData).analyses
                  : [data as CaeData];
        const entry = entries.find((candidate) => candidate.scenario === scenario) ?? entries[0];
        this.answered(scenario, implementation, { state: 'done', entry });
    }

    /** A run PartCAD could not even start: the request failed rather than the scenario. */
    public showRunError(scenario: string, error: string, implementation?: string): void {
        this.answered(scenario, implementation, { state: 'failed', error });
    }

    public resize(): void {
        this.result.resize();
    }

    private key(scenario: string, implementation: string | undefined): string {
        return `${scenario}\u0000${implementation ?? ''}`;
    }

    /** Which cut of which run: the run's key and the section, as the request carries it. */
    private cutKey(scenario: string, implementation: string | undefined, section: Section): string {
        return `${this.key(scenario, implementation)}\u0000${JSON.stringify(sectionRequest(section))}`;
    }

    /** What is known of the run a scenario is set to, with the implementation it is set to. */
    private runState(scenario: string): RunState | undefined {
        return this.runs.get(this.key(scenario, this.override(scenario)));
    }

    private run(scenario: string): void {
        const implementation = this.override(scenario);
        this.runs.set(this.key(scenario, implementation), { state: 'running' });
        // A run afresh is a result afresh, and what was cut of the last one is not of it.
        if (this.section !== null) {
            this.cuts.delete(this.cutKey(scenario, implementation, this.section));
        }
        this.drawList();
        if (scenario === this.selected) {
            this.showSelected();
        }
        this.callbacks.onRun(scenario, implementation);
    }

    private answered(scenario: string, implementation: string | undefined, state: RunState): void {
        this.runs.set(this.key(scenario, implementation), state);
        this.drawList();
        if (scenario === this.selected) {
            this.showSelected();
        }
    }

    private cutAnswered(scenario: string, implementation: string | undefined, section: Section, state: RunState): void {
        const key = this.cutKey(scenario, implementation, section);
        const run = this.key(scenario, implementation);
        if (this.cutting.get(run) === key) {
            this.cutting.delete(run);
        }
        // Asked for a section the sliders have since moved off, or of a run
        // since run afresh, nothing on screen is waiting for it - but another
        // cut of the run may be, which can be asked now that this one is back.
        if (this.cuts.has(key)) {
            this.cuts.set(key, state);
        }
        if (scenario === this.selected) {
            this.showSelected();
        }
    }

    private select(scenario: string): void {
        this.selected = scenario;
        this.drawList();
        this.showSelected();
        this.start();
    }

    private drawList(): void {
        this.list.draw(
            this.scenarios.map((scenario) => ({
                name: scenario.name,
                desc: scenario.desc,
                verdict: verdictOf(this.runState(scenario.name)),
            })),
            this.selected,
        );
    }

    private hideToolbar(): void {
        this.toolbar.hidden = true;
        this.desc.hidden = true;
    }

    /**
     * The Simulation tab's toolbar, for a scenario: which solver runs it, and
     * the button that runs it afresh -- and under it what the scenario says it
     * is, as under a simulation's.
     */
    private drawToolbar(scenario: CaeScenario): void {
        this.toolbar.hidden = false;
        this.picker.set(this.implementationOf(scenario.name), this.choices(scenario.name));
        this.analyse.disabled = this.runState(scenario.name)?.state === 'running';

        const desc = scenario.desc?.trim() ?? '';
        this.desc.textContent = desc;
        this.desc.hidden = desc === '';
    }

    private showSelected(): void {
        const scenario = this.scenarios.find((entry) => entry.name === this.selected);
        if (scenario === undefined) {
            return;
        }
        this.drawToolbar(scenario);
        const state = this.runState(scenario.name);
        if (state === undefined) {
            this.busy('Select this tab to run the analysis.');
        } else if (state.state === 'running') {
            this.busy('Running the analysis…');
        } else if (state.state === 'failed') {
            this.failure(state.error);
        } else if (state.entry === undefined) {
            this.failure('PartCAD ran nothing for this scenario.');
        } else if (state.entry.error) {
            // The scenario's own answer, and the one the tab is for: which
            // implementation was asked, what it said, and which machine it did
            // not work on.
            this.failure(state.entry.error);
        } else {
            this.present(scenario.name, state.entry);
        }
    }

    /** A sentence in the model's place, and nothing to cut. */
    private busy(text: string): void {
        this.drawn = undefined;
        this.drawnCut = null;
        this.result.setBusy(text);
        this.callbacks.onSectionNote?.(undefined, false);
    }

    /** Why there is no model, in its place, and nothing to cut. */
    private failure(message: string): void {
        this.drawn = undefined;
        this.drawnCut = null;
        this.result.showError(message);
        this.callbacks.onSectionNote?.(undefined, false);
    }

    /**
     * A scenario's result, whole or cut to the tab's section: drawn once, and
     * left be when nothing about it changed, so that the view is not framed
     * afresh every time the list is redrawn.
     *
     * With a section, the cut is asked for the first time it is wanted, and
     * until it is drawn the whole result is clipped to the section instead.
     */
    private present(scenario: string, entry: CaeData): void {
        if (this.drawn !== entry) {
            try {
                this.result.render(entry);
            } catch (e: unknown) {
                this.failure(`Failed to display this: ${e}`);
                this.callbacks.onFailure?.(`failed to render the '${this.analysis}' tab: ${e}`);
                return;
            }
            this.drawn = entry;
            this.drawnCut = null;
        }
        const section = this.section;
        if (section === null || entry.sectionable !== true) {
            this.drawCut(null);
            this.unclip(entry);
            this.callbacks.onSectionNote?.(section === null ? undefined : `Drawn whole: ${uncutReason(entry)}.`, false);
            return;
        }
        const implementation = this.override(scenario);
        const run = this.key(scenario, implementation);
        const key = this.cutKey(scenario, implementation, section);
        let cut = this.cuts.get(key);
        if (cut === undefined) {
            cut = { state: 'running' };
            this.cuts.set(key, cut);
        }
        if (cut.state === 'running' && !this.cutting.has(run)) {
            // Asked once its run has no other cut out: one that is out is waited
            // for, and this one asked when it is back ('cutAnswered').
            this.cutting.set(run, key);
            this.callbacks.onCut?.(scenario, implementation, section);
        }
        const answer = cut.state === 'done' ? cut.entry : undefined;
        if (answer?.content && answer.section && !answer.error) {
            this.drawCut(answer, key);
            this.unclip(entry);
            this.callbacks.onSectionNote?.(
                answer.solid === false
                    ? `Cut hollow: ${hollowReason(answer.implementation ?? entry.implementation)}.`
                    : undefined,
                false,
            );
            return;
        }
        if (cut.state !== 'running') {
            // Not cut, and not going to be: the whole result, and why - as the
            // 3D view draws an object it could not cut.
            this.drawCut(null);
            this.unclip(entry);
            this.callbacks.onSectionNote?.(
                cut.state === 'failed'
                    ? cut.error
                    : answer?.section_error || answer?.error || 'PartCAD sent no cut of this result.',
                true,
            );
            return;
        }
        // Not cut yet: the whole result, clipped to what was asked. A view that
        // cannot clip (the painter) draws the whole result meanwhile, not a cut
        // of the section the sliders have left.
        if (this.result.clip?.(this.dragging ?? clipBox(section), entry.solid !== false) === false) {
            this.drawCut(null);
        }
        this.callbacks.onSectionNote?.(
            `Cutting (${describeSection(section)})… PartCAD cuts the result and draws it again.`,
            false,
        );
    }

    /** Stop clipping the result - but for a slider still being moved, whose clip stays until it is let go. */
    private unclip(entry: CaeData): void {
        if (this.dragging !== null) {
            this.result.clip?.(this.dragging, entry.solid !== false);
        } else {
            this.result.clip?.(null);
        }
    }

    /** What 'present' drew for the scenario on screen, drawn again; false when there is none. */
    private presentAgain(): boolean {
        if (this.selected === undefined || this.drawn === undefined) {
            return false;
        }
        this.present(this.selected, this.drawn);
        return true;
    }

    /**
     * The cut drawn over the whole result, or none: drawn only when it is
     * another one. One that cannot be drawn is a cut that failed ('key').
     */
    private drawCut(entry: CaeData | null, key?: string): void {
        if (this.drawnCut === entry) {
            return;
        }
        this.drawnCut = entry;
        this.result.renderCut?.(entry, (error: unknown) => {
            if (this.drawnCut !== entry || key === undefined) {
                return;
            }
            this.drawnCut = null;
            if (this.cuts.get(key)?.state === 'done') {
                this.cuts.set(key, { state: 'failed', error: `The cut could not be drawn: ${error}` });
            }
            this.presentAgain();
        });
    }
}

/** Why a result is drawn whole whatever the section sliders say: the sentence their tooltip says too. */
export function uncutReason(entry: CaeData | undefined): string {
    if (entry?.sectionable === undefined) {
        return 'this PartCAD cannot cut an analysis result: update PartCAD to cut one';
    }
    return entry.section_error ? clause(entry.section_error) : 'PartCAD cannot cut this result';
}

/** Why a cut shows a shell: the result is its outside alone. */
export function hollowReason(implementation: string | null | undefined): string {
    const by = implementation ? `${implementation} draws` : 'this result is';
    return `${by} the outside of the part alone, so the cut shows its shell, coloured as its surface is`;
}

/** A sentence PartCAD said, made a clause to follow a colon: its first word in lower case, unless it is a name. */
function clause(text: string): string {
    return /^[A-Z][a-z' ]/.test(text) ? text.charAt(0).toLowerCase() + text.slice(1) : text;
}

/** How a run is marked in the list: the symbol, and what it means. */
function verdictOf(state: RunState | undefined): Verdict {
    if (state === undefined) {
        return { state: 'unrun', mark: '', label: 'Not run yet' };
    }
    if (state.state === 'running') {
        return { state: 'running', mark: '…', label: 'Running' };
    }
    if (state.state === 'failed' || state.entry === undefined || state.entry.error) {
        return { state: 'error', mark: '!', label: 'Could not run' };
    }
    const validation = state.entry.validation;
    if (validation) {
        // The part said what it has to be ('validation:'), and that is the
        // verdict: a finding of one of the implementation's own thresholds is
        // listed under the model all the same, and does not decide. Any other
        // finding says the numbers are not to be trusted, and does - which the
        // daemon has already worked out, as 'ok', by the rule 'pc qual test'
        // judges by.
        if (!validation.holds) {
            return { state: 'failed', mark: '✗', label: 'Ran, and its validation does not hold' };
        }
        return state.entry.ok === false
            ? { state: 'failed', mark: '✗', label: 'Its validation holds, and it found something that is not a limit' }
            : { state: 'passed', mark: '✓', label: 'Ran, and its validation holds' };
    }
    const found = state.entry.findings?.length ?? 0;
    if (found > 0) {
        // A finding is what the analysis was asked about, so a run with one is a
        // run whose answer is "no" - what 'pc qual test' fails a part on.
        return { state: 'failed', mark: '✗', label: `Found ${found === 1 ? 'one thing' : `${found} things`}` };
    }
    return { state: 'passed', mark: '✓', label: 'Ran, and found nothing' };
}
