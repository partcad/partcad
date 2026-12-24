//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Analysis tabs - FEA and CFD - as what a part declares for each: its
// scenarios, the one selected, and what each of them came back with. The third,
// Warpage, has no scenarios and is 'warpage.ts'; the strip all three are on, and
// what the shell asks of each ('AnalysisPane'), are here.
//
// A part's 'fea:' section, like its 'dynamic:', 'thermal:' and 'cfd:', is a map
// of named scenarios, the way 'qual: sim:' is a map of named simulations: one
// set of boundary conditions each - fixed here, loaded there - and the
// requirement feature it demonstrates. So each tab is laid out and behaves like
// the Dynamics tab ('simulation.ts'), with the same list ('scenarioList.ts'):
// one row per scenario on the left, in the order the section declares them, and
// the first selected when the tab opens.
//
// The FEA tab lists three sections - the static ('fea:'), the dynamic
// ('dynamic:') and the thermal ('thermal:') - because all three are finite
// element analyses of the part's solid: one mesh of it, the boundary conditions
// on its ports, one kind of field drawn over it. Each is a group of the list,
// Static, Dynamic and Thermal, which folds away; a scenario is run by its own
// analysis ('pc cae dynamic -f <name>'), with the solvers that analysis has,
// and two sections may each have one called 'loaded'. CFD is a tab of its own:
// what it meshes is the fluid, not the part. The sections stay three in
// 'partcad.yaml', and 'pc cae' three commands: an analysis is what a solver
// implements, and a part declares the ones it is held to. Selecting one runs it - 'pc cae
// <analysis> -f <name>' - the first time it is looked at for this object, and
// the right of the pane shows what came back: the model the solver wrote and
// what it found ('cae.ts'), or, where the scenario produced nothing, the
// sentence that says why, in the model's place. Before each name is how its run
// went: a green ✓ when it ran and found nothing, a red ✗ when it found
// something, a red ! when it could not run, … while it runs, and an empty slot
// before it has.
//
// Over the model is the Dynamics tab's toolbar, doing for a scenario what that
// one does for a simulation: "Analysed by" names the solver, "Analyse" runs it
// afresh, and "Save" after it opens "Save to ..." for the scenario on screen
// ('saveTo.ts'). It is the field both name a package in ('packagePicker.ts'): filled in with the solver the scenario runs
// with when nobody says otherwise - its own 'implementation:', or failing that
// the configured default, the order 'pc cae' resolves them in - offering the
// others registered at '//pub/feature/cae' for the analysis beside it, and
// taking any other name typed into it. Another than its own runs the scenario
// with that one ('pc cae <analysis> --implementation'), the way another plugin
// runs a simulation with it. Beside it, "Remeshed with" says whether the part is
// remade by a remesh plugin before it is meshed, and with which: a box, ticked
// for a scenario that says 'remesh:' and unticked otherwise, and the same kind
// of field, enabled while the box is ticked, filled in with the scenario's own
// remesh or else the first registered at '//pub/feature/remesh'. Ticking it,
// unticking it or choosing another runs the scenario that way ('pc cae
// <analysis> --remesh', '--no-remesh'). Under the toolbar is what the scenario
// says it is ('desc:'), as under the Dynamics tab's.
//
// A run is minutes of daemon time the first time - the solver is installed into
// a sandbox - so each answer is kept for as long as the object is on screen, per
// scenario, per implementation and per remesh, as the Dynamics tab keeps its answers per
// simulation and plugin: going back to one already run shows it rather than
// starting a solver again.
//
// A flow around the object may be asked at several points ('stream: {yaw: [0, 45]}'):
// one scenario, one verdict over all of them, and each a run of its own with a
// model of its own. Once it has answered, its points are rows under the scenario,
// and rows of the table the results are drawn as; selecting one in either puts
// its model on screen, which PartCAD has already - the scenario itself shows the
// first's.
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

import { reportMessage } from './banners';
import { CaeDrawAsk } from './caeControls';
import { el, Waiting, working } from './dom';
import {
    ANALYSES_ON,
    ANALYSIS_SUBJECTS,
    ANALYSIS_LABELS,
    ANALYSIS_TABS,
    ANALYSIS_TAB_LABELS,
    AnalysisId,
    AnalysisTabId,
    CAE_IMPLEMENTATIONS,
    CaeData,
    CaeDrawData,
    CaeListData,
    CaePoint,
    CaeRunData,
    CaeScenario,
    REMESH_PLUGINS,
    analysisName,
} from './messages';
import { PackageChoice, PackagePicker, quickChoices, unaskedChoice } from './packagePicker';
import { RunsPane } from './runsPane';
import { ScenarioGroup, ScenarioRow, Verdict, firstSelected } from './scenarioList';
import { Bounds, Section, clipBox, describeSection, sameSection, sectionRequest } from './section';
import { TypeReads } from './reads';
import { TabSpec } from './tabs';

/**
 * The bands the selected scenario's answer is drawn in: the model and the
 * findings. 'cae.ts' is the one that draws them; a test hands in one of its own.
 */
export interface CaeResultView {
    /** A sentence where the model would be: something is on its way ('working'), or there is nothing to show. */
    setBusy(text: Waiting): void;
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
    /** A point of a sweep picked in the table of its results; set by the analysis view. */
    onPoint?: ((point: string) => void) | undefined;
    /** Asked for whenever its controls are changed: the run drawn otherwise ('cae.render'); set by the analysis view. */
    onDraw?: ((ask: CaeDrawAsk) => void) | undefined;
    /** "Stop" pressed while what was asked is still being drawn: take it back (review D8); set by the analysis view. */
    onStopDraw?: (() => void) | undefined;
    /** What a choice of its controls drew, or why not. */
    showDrawn?(ask: CaeDrawAsk, answer: CaeDrawData | undefined, error?: string, stopped?: boolean): void;
    /** What the result's types read, once known: what its controls are enabled by. */
    setReads?(reads: TypeReads | undefined): void;
    /**
     * The section the result is drawn cut to, as it is asked for ('sectionRequest'), or null for none: each choice
     * of its controls is drawn cut to it (review D9).
     */
    setSectioned?(section: Record<string, [number, number]> | null): void;
    /** Show where one named feature of the result is, by fading every other; null for none of them. */
    highlight?(feature: string | null): void;
}

/**
 * What a run is remeshed with, as the toolbar asks for it: a remesh plugin's
 * full name, parameters and all; false for none ('--no-remesh'); undefined for
 * what the scenario says itself ('remesh:'), which is what is asked until
 * "Remeshed with" says otherwise.
 */
export type RemeshAsk = string | false | undefined;

export interface AnalysisCallbacks {
    /**
     * Draw the run of this scenario otherwise than the run drew it - another
     * field, step, range or deformation, or as a video - from its record,
     * never running it ('cae.render'); answered through 'showDrawn'.
     */
    onDraw?: (
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        remesh: RemeshAsk,
        ask: CaeDrawAsk,
        point?: string,
    ) => void;
    /** Take back what is being drawn of the run of this scenario ('onDraw'): "Stop" pressed before it came. */
    onStopDraw?: (
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        remesh: RemeshAsk,
        point?: string,
    ) => void;
    /** Ask what the result's file types read ('output.formats'); answered through 'setReads'. */
    onReads?: (analysis: AnalysisId, scenario: string, implementation: string | undefined) => void;
    /**
     * Run this scenario of this analysis, with this implementation or --
     * undefined -- the one the scenario names, and failing that the configured
     * default, remeshed as 'remesh' asks, with the model of 'point' of a sweep
     * or - undefined - of its first; the answer comes back through 'showRun' or
     * 'showRunError', quoting all five back.
     */
    onRun: (
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        remesh?: RemeshAsk,
        point?: string,
    ) => void;
    /**
     * "Save to ..." for the scenario on screen: its run's files, as a file type
     * and to a place the user chooses (docs/design/export-and-render.md, 10.1).
     * 'ran' is false while it has no run to save, which the host says.
     */
    onSave?: (
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        section: Section | null,
        ran: boolean,
        remesh?: RemeshAsk,
        point?: string,
    ) => void;
    /**
     * Cut this scenario's result to 'section': the same run asked again with the
     * section, answered through 'showCut' or 'showCutError', quoting all six back.
     */
    onCut?: (
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        section: Section,
        remesh?: RemeshAsk,
        point?: string,
    ) => void;
    /** What is said under the section sliders: a cut under way ('working'), why a cut failed, or nothing. */
    onSectionNote?: (note: Waiting | undefined, error: boolean) => void;
    /** An answer arrived and could not be drawn: the pane says so, and this is for the log. */
    onFailure?: (message: string) => void;
}

/** What is known about one scenario's run, with one implementation - or one cut of it. */
type RunState =
    { state: 'running' } | { state: 'done'; entry: CaeData | undefined } | { state: 'failed'; error: string };

/** What the panel knows about what the part on screen declares: the answer, 'failed', or undefined while it is asked. */
export type CaeListState = CaeListData | 'failed' | undefined;

/** A scenario, by the analysis whose section declares it and the name it is declared under there. */
export interface ScenarioRef {
    analysis: AnalysisId;
    scenario: string;
}

/** What an Analysis tab shows, for 'pc ide state' (see 'AnalysisView.state'). */
export interface AnalysisState {
    /** With the point of its sweep whose model is on screen, where one was selected. */
    selected: (ScenarioRef & { point?: string }) | null;
    scenarios: {
        analysis: AnalysisId;
        name: string;
        implementation: string | null;
        remesh: string | null;
        verdict: string | null;
    }[];
    /** On the Warpage tab: the face or edge selected. */
    feature?: string | null;
}

/** What the shell ('viewer.ts') asks of an Analysis tab: 'AnalysisView', or the Warpage tab's own. */
export interface AnalysisPane {
    state(): AnalysisState;
    request(analysis: AnalysisId | undefined, scenario?: string): void;
    /** Select a scenario the list holds, as clicking it does; false where it holds none of that name. */
    openScenario(analysis: AnalysisId, scenario: string): boolean;
    setBusy(text: Waiting): void;
    showError(message: string): void;
    setScenarios(data: CaeListData): void;
    start(): void;
    /** 'stored': this answers a question about the last run, which ran nothing. */
    showRun(
        analysis: AnalysisId,
        scenario: string,
        data: CaeRunData | CaeData | undefined,
        implementation?: string,
        remesh?: RemeshAsk,
        stored?: boolean,
        point?: string,
    ): void;
    showRunError(
        analysis: AnalysisId,
        scenario: string,
        error: string,
        implementation?: string,
        remesh?: RemeshAsk,
        stored?: boolean,
        point?: string,
    ): void;
    showCut(
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        section: Section,
        data: CaeRunData | CaeData | undefined,
        remesh?: RemeshAsk,
        point?: string,
    ): void;
    showCutError(
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        section: Section,
        error: string,
        remesh?: RemeshAsk,
        point?: string,
    ): void;
    setSection(section: Section | null): void;
    preview(box: Bounds | null): boolean;
    readonly sectionable: boolean | undefined;
    readonly uncut: string | undefined;
    resize(): void;
    /**
     * A run taken back before it was answered (review D2): not said to be running
     * any more, and run again by "Analyse". 'stored': it only asked what was last
     * answered, which a run started since is not taken back with.
     */
    stopped(
        analysis: AnalysisId,
        scenario: string,
        implementation?: string,
        remesh?: RemeshAsk,
        stored?: boolean,
        point?: string,
    ): void;
    /** What the result's types read, once known: what its controls are enabled by. A tab with none has no such method. */
    setReads?(
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        reads: TypeReads | undefined,
    ): void;
    /** What a choice of the result's controls drew, or why not. A tab with none has no such method. */
    showDrawn?(
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        remesh: RemeshAsk,
        ask: CaeDrawAsk,
        answer: CaeDrawData | undefined,
        error?: string,
        stopped?: boolean,
        point?: string,
    ): void;
}

/**
 * What each group of the FEA tab is, when its heading is pointed at: the
 * question it asks and the command that asks it.
 */
const GROUP_DESCS: Record<AnalysisId, string> = {
    fea: "linear static stress and deflection under load, the part's 'fea:' scenarios: 'pc cae fea'",
    dynamic: "natural frequencies and mode shapes, the part's 'dynamic:' scenarios: 'pc cae dynamic'",
    thermal: "steady heat transfer, the part's 'thermal:' scenarios: 'pc cae thermal'",
    cfd: "flow through or around the part, its 'cfd:' scenarios: 'pc cae cfd'",
    dynamics: "what the object does once it is placed in a world, its 'dynamics:' scenarios: 'pc cae dynamics'",
    warpage: "how far printing the part leaves it from its design: 'pc cae warpage'",
};

/** The sections a tab lists, as they would be written in 'partcad.yaml': "'fea:', 'dynamic:' or 'thermal:'". */
function sections(tab: AnalysisTabId): string {
    const written = ANALYSES_ON[tab].map((analysis) => `'${analysis}:'`);
    return written.length === 1 ? written[0] : `${written.slice(0, -1).join(', ')} or ${written[written.length - 1]}`;
}

/** The kinds of object an Analysis tab is for: what any of the analyses it lists is asked of ('ANALYSIS_SUBJECTS'). */
export function subjectsOf(tab: AnalysisTabId): string[] {
    return [...new Set(ANALYSES_ON[tab].flatMap((analysis) => ANALYSIS_SUBJECTS[analysis]))];
}

/**
 * Whether the object a show is about is one that is analysed, on 'tab' or on
 * any: of a kind the analysis is asked of, in a package the daemon can be asked
 * about.
 */
export function isAnalysed(
    message: { package?: string | null; kind?: string | null } | undefined,
    tab?: AnalysisTabId,
): boolean {
    const kind = message?.kind ?? '';
    return (
        Boolean(message?.package) &&
        (tab === undefined ? ANALYSIS_TABS : [tab]).some((each) => subjectsOf(each).includes(kind))
    );
}

/** Why a tab is not for an object of another kind: "Only a part is analysed by FEA". */
export function notAskedHint(tab: AnalysisTabId): string {
    const nouns = subjectsOf(tab).map((kind) => (/^[aeiou]/.test(kind) ? `an ${kind}` : `a ${kind}`));
    const how = { fea: 'by FEA', cfd: 'by CFD', dynamics: 'by dynamics', warpage: 'for warpage' }[tab];
    const subjects = nouns.length > 1 ? `${nouns.slice(0, -1).join(', ')} or ${nouns[nouns.length - 1]}` : nouns[0];
    return `Only ${subjects} is analysed ${how}`;
}

/**
 * The Analysis strip for an object: FEA, CFD, Dynamics and Warpage, all always shown, in
 * the order and under the names 'ANALYSIS_TABS' and 'ANALYSIS_TAB_LABELS' give
 * them, each enabled while the part declares at least one scenario of an analysis
 * it lists - FEA, of any of 'fea:', 'dynamic:' and 'thermal:'. Warpage is enabled
 * for a part printed on a filament printer, which declares nothing more for it;
 * for any other it says why it is not, which is the daemon's to know ('locked').
 *
 * What a part declares is asked of the daemon on every show ('cae.list', a
 * read of its configuration, nothing run), so until it has answered every tab
 * is disabled and says it is asking, and if it could not answer every tab says
 * that. A section that is there and cannot be read is the exception the other
 * way: its tab is enabled, whatever else it lists, because the sentence saying
 * what is wrong with it is what the tab is then for.
 *
 * What each tab is for is the kinds of object its analyses are asked of
 * ('ANALYSIS_SUBJECTS'): a structural analysis is a part's, since a load on the
 * whole of an assembly says nothing about which member carries it, and a flow
 * is asked of an assembly as well, and what happens in a world of a scene too. A
 * tab that is not for the object says so.
 */
export function analysisTabSpecs(
    message: { package?: string | null; kind?: string | null } | undefined,
    list: CaeListState,
    panes: Record<AnalysisTabId, HTMLElement>,
): TabSpec[] {
    const state = message === undefined ? undefined : list;
    const known = state !== undefined && state !== 'failed' ? state : undefined;
    return ANALYSIS_TABS.map((id) => {
        const label = ANALYSIS_TAB_LABELS[id];
        const analyses = ANALYSES_ON[id];
        const analysed = isAnalysed(message, id);
        const declared = analyses.reduce((sum, analysis) => sum + (known?.analyses?.[analysis]?.length ?? 0), 0);
        // An analysis that is not for this part is not opened by a section for it,
        // however wrong: the section is not what stands in the way.
        const unreadable = analyses.some(
            (analysis) => Boolean(known?.errors?.[analysis]) && !known?.locked?.[analysis],
        );
        let hint: string;
        if (!message?.package) {
            hint = 'PartCAD did not say which package this belongs to';
        } else if (!analysed) {
            hint = notAskedHint(id);
        } else if (state === undefined) {
            hint = askingHint(id);
        } else if (state === 'failed') {
            hint = 'PartCAD could not say what this analyses';
        } else if (id === 'warpage') {
            hint = lockedHint(state);
        } else if (id === 'dynamics' && !(state.asked ?? []).includes('dynamics')) {
            // Said by a PartCAD that says which analyses an object is asked: an older one has no such analysis.
            hint = 'This PartCAD does not analyse dynamics: see Dynamics under Qualification, or update PartCAD';
        } else {
            hint = `This ${message.kind} declares no ${label} scenarios: it has no ${sections(id)} section`;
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

/** What an Analysis tab says while PartCAD is asked whether it applies. */
export function askingHint(tab: AnalysisTabId): string {
    return tab === 'warpage'
        ? 'Asking PartCAD how this is printed…'
        : `Asking PartCAD what this declares under ${ANALYSES_ON[tab].map((analysis) => `${analysis}:`).join(', ')}…`;
}

/** Why the Warpage tab is not for the part on screen; what an older PartCAD, which has no such analysis, comes to. */
export function lockedHint(data: Pick<CaeListData, 'locked'>): string {
    if (data.locked === undefined) {
        return 'This PartCAD does not analyse warpage: update PartCAD to use this tab';
    }
    const reason = data.locked.warpage;
    return reason ? `Only a filament print is analysed for warpage: ${reason}` : 'There is nothing to analyse here';
}

/** What the Analysis group's own tab says when none of its tabs applies. */
export function analysisGroupHint(
    message: { package?: string | null; kind?: string | null } | undefined,
    list: CaeListState,
): string {
    if (isAnalysed(message) && list === undefined) {
        return `Asking PartCAD what this ${message?.kind} analyses…`;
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
    analysis: AnalysisId,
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
 * The remesh plugins "Remeshed with" offers a scenario, and which of them is
 * in the field until another is chosen: the ones '//pub/feature/remesh'
 * registers ('REMESH_PLUGINS'), always, and the scenario's own 'remesh:' -
 * first, as itself, when it is none of them, or carries parameters - or
 * failing that the first registered.
 */
export function remeshChoices(own: string | null | undefined): PackageChoice[] {
    const unasked = own || REMESH_PLUGINS[0];
    return quickChoices(
        REMESH_PLUGINS,
        unasked,
        (value, named) => value === named,
        own ? `What this scenario names: ${own}` : `The remesh plugin offered first: ${unasked}`,
        own ? 'named by the scenario' : undefined,
    );
}

/**
 * One analysis tab: the list of the part's scenarios for the analyses it shows
 * down the left - under a group each, Static, Dynamic and Thermal, on the FEA
 * tab - and on the right the selected one under the Dynamics tab's toolbar,
 * in the bands its answer is drawn in.
 *
 * It owns its pane for the life of the panel, as every analysis did before it
 * had scenarios: the bands hold a 3D view, and a GPU context is not something
 * to make again on every show. Fetching is the shell's job ('viewer.ts'), the
 * same as for every other tab.
 */
export class AnalysisView extends RunsPane<RunState> implements AnalysisPane {
    /** The analyses this tab lists, in the order it lists them: one group each, when there is more than one. */
    private readonly analyses: AnalysisId[];
    /** "Remeshed with": whether the scenario is remeshed before it is meshed, and the field naming with which. */
    private readonly remeshBox = el('input', 'cae-remesh-on');
    private readonly remeshPicker: PackagePicker;
    /** What the selected scenario says it is, under the toolbar. */
    private readonly desc = el('p', 'simulation-desc cae-desc');
    private readonly result: CaeResultView;
    /** What each run's result's types read, by the run's key, once asked ('onReads'): undefined while asked. */
    private readonly reads = new Map<string, TypeReads | undefined>();
    /** What the part declares for these analyses, analysis by analysis, each in the order it declares them. */
    private scenarios: (ScenarioRef & { declared: CaeScenario })[] = [];
    /** Why a section the part has cannot be read, by analysis: a row of its own, under its group. */
    private unreadable: Partial<Record<AnalysisId, string>> = {};
    /** What each analysis runs under when neither the user nor the scenario says. */
    private configured: Partial<Record<AnalysisId, string>> = {};
    /** What a show asked to select instead of the first once the list is known; see 'request'. */
    private requested: { analysis: AnalysisId; scenario: string | undefined } | undefined;
    /** Whether each scenario is to be remeshed, by row, as ticked; absent, as it says itself ('remesh:'). */
    private readonly remeshOn = new Map<string, boolean>();
    /** What each run that is a sweep came to at each point, by the run's key with no point. */
    private readonly sweeps = new Map<string, CaePoint[]>();
    /** The point of each scenario's sweep that is selected; absent, the scenario itself. */
    private readonly pointChosen = new Map<string, string>();
    /** The remesh plugin each scenario is to be remeshed with, by row, as chosen or typed; absent, its own or the first. */
    private readonly remeshChosen = new Map<string, string>();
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
    /**
     * The cuts whose failure has been said, by the key 'cuts' keeps them under:
     * a cut that could not be made is an action that failed - a slider let go -
     * and is said once, as an error or a warning, not each time the scenario is drawn.
     */
    private readonly toldCuts = new Set<string>();
    /** The cut each run has out, by run (see 'key'), whatever section it is of: one at a time. */
    private readonly cutting = new Map<string, string>();
    /** The answer whose model the band holds, and the cut drawn over it: what 'present' leaves be when it is asked again. */
    private drawn: CaeData | undefined;
    private drawnCut: CaeData | null = null;

    constructor(
        root: HTMLElement,
        private readonly tab: AnalysisTabId,
        private readonly callbacks: AnalysisCallbacks,
        result: (host: HTMLElement) => CaeResultView,
    ) {
        // The label where a person reads it, the id where they would type it:
        // 'pc cae thermal' is the command, "Thermal" is what the group says.
        super({
            kind: 'cae',
            toolbarClass: 'cae-toolbar',
            label: 'Analysed by',
            pickerTitle: pickerTitleOf(ANALYSES_ON[tab][0]),
            pickerClass: 'cae-implementation',
            runText: 'Analyse',
            runTitle: 'Run this scenario afresh, with the implementation named, remeshed as the toolbar says',
            runClass: 'cae-run',
            saveClass: 'cae-save',
        });
        this.analyses = ANALYSES_ON[tab];
        root.classList.add('cae');

        // The box and its words are one label, so that a click on either ticks it.
        this.remeshBox.type = 'checkbox';
        this.remeshBox.title =
            "Remake the part with a remesh plugin before it is meshed: 'pc cae <analysis> --remesh'; " +
            "unticked, it is meshed as it is ('--no-remesh')";
        this.remeshBox.addEventListener('change', () => this.tickRemesh(this.remeshBox.checked));
        const remeshLabel = el('label', 'render-label cae-remesh-label');
        remeshLabel.appendChild(this.remeshBox);
        remeshLabel.appendChild(el('span', undefined, 'Remeshed with'));
        this.remeshPicker = new PackagePicker({
            label: 'Remeshed with',
            title:
                "The remesh plugin the part is remade by before it is meshed ('pc cae <analysis> --remesh'), " +
                "parameters after it as ';<param>=<value>,...'",
            className: 'cae-remesh',
            onCommit: (plugin) => this.chooseRemesh(plugin),
        });
        this.endToolbar(remeshLabel, this.remeshPicker.element);

        const body = el('div', 'cae-body');
        const main = el('div', 'cae-main');
        main.appendChild(this.toolbar);
        main.appendChild(this.desc);
        main.appendChild(body);
        root.append(this.list.element, main);
        this.result = result(body);
        // Its controls draw the run on screen otherwise, which only this
        // knows: the scenario, the implementation and the remesh selected.
        this.result.onDraw = (ask) => this.draw(ask);
        this.result.onStopDraw = () => this.stopDraw();
        this.result.onPoint = (point) => {
            if (this.selected !== undefined) {
                this.select(pointKey(this.selected, point));
            }
        };

        this.setBusy(working('Waiting for PartCAD…'));
    }

    /** The scenario selected, which is the one on screen. */
    public get current(): ScenarioRef | undefined {
        const row = this.row(this.selected);
        return row === undefined ? undefined : { analysis: row.analysis, scenario: row.scenario };
    }

    /**
     * What the tab shows, for 'pc ide state': the scenarios listed, each with
     * the analysis it is of, which one is selected, which implementation each
     * is set to run with, and how each run went so far -- 'running', 'passed'
     * (found nothing, or its validation holds), 'failed' (it does not, or it
     * found something), 'error' (could not run), or null for one not run yet.
     */
    public state(): AnalysisState {
        const point = this.selected === undefined ? undefined : this.pointOf(this.selected);
        return {
            selected: this.current === undefined ? null : { ...this.current, ...(point && { point }) },
            scenarios: this.scenarios.map((entry) => {
                const row = rowKey(entry);
                const verdict = verdictOf(this.runState(row)).state;
                return {
                    analysis: entry.analysis,
                    name: entry.scenario,
                    implementation: this.valueOf(row) || null,
                    remesh: this.remeshedOf(row) ? this.remeshPluginOf(row) : null,
                    verdict: verdict === 'unrun' ? null : verdict,
                };
            }),
        };
    }

    /** Whether this scenario has been asked for with the implementation it is set to, and its answer is kept or awaited. */
    public has(analysis: AnalysisId, scenario: string): boolean {
        const row = rowKey({ analysis, scenario });
        return this.runs.has(this.key(row, this.override(row), this.remeshOverride(row)));
    }

    /** What the toolbar's field says it is, for a scenario of 'analysis'. */
    /** The scenario a row is, or undefined for one that is not a scenario - or no row. */
    private row(key: string | undefined): (ScenarioRef & { declared: CaeScenario }) | undefined {
        return key === undefined ? undefined : this.scenarios.find((entry) => rowKey(entry) === key);
    }

    /** The analysis whose section cannot be read, when 'key' is the row saying so. */
    private unreadableRow(key: string | undefined): AnalysisId | undefined {
        return this.analyses.find((analysis) => this.unreadable[analysis] && key === unreadableKey(analysis));
    }

    protected isRun(key: string | undefined): key is string {
        return this.row(key) !== undefined;
    }

    /** The quick choices of a scenario's "Analysed by". */
    protected choices(key: string): PackageChoice[] {
        const row = this.row(key);
        const analysis = row?.analysis ?? this.analyses[0];
        return implementationChoices(analysis, row?.declared.implementation, this.configured[analysis]);
    }

    /** "Analyse" takes the remesh plugin typed into "Remeshed with" as well, where it is ticked. */
    protected typed(key: string): void {
        const remesh = this.remeshPicker.value;
        if (this.remeshedOf(key) && remesh !== '') {
            this.remeshChosen.set(key, remesh);
        }
    }

    /** The quick choices of a scenario's "Remeshed with". */
    private remeshChoicesOf(key: string): PackageChoice[] {
        return remeshChoices(this.row(key)?.declared.remesh);
    }

    /** Whether a scenario is set to be remeshed: as ticked, or as it says itself. */
    private remeshedOf(key: string): boolean {
        return this.remeshOn.get(key) ?? Boolean(this.row(key)?.declared.remesh);
    }

    /** The remesh plugin in a scenario's "Remeshed with", ticked or not: as chosen or typed, or its own, or the first. */
    private remeshPluginOf(key: string): string {
        return this.remeshChosen.get(key) ?? unaskedChoice(this.remeshChoicesOf(key))?.value ?? REMESH_PLUGINS[0];
    }

    /** What to ask the daemon to remesh a scenario with: undefined while that is what it says itself. */
    private remeshOverride(key: string): RemeshAsk {
        const own = this.row(key)?.declared.remesh || undefined;
        if (!this.remeshedOf(key)) {
            return own === undefined ? undefined : false;
        }
        const plugin = this.remeshPluginOf(key);
        return plugin === own ? undefined : plugin;
    }

    /** "Remeshed with" was ticked or unticked: run the scenario on screen that way, unless it has been. */
    private tickRemesh(on: boolean): void {
        if (this.row(this.selected) === undefined) {
            return;
        }
        this.remeshOn.set(this.selected!, on);
        this.drawList();
        this.showSelected();
        this.start();
    }

    /** A remesh plugin was chosen or typed into "Remeshed with": run the scenario on screen with it, unless it has. */
    private chooseRemesh(plugin: string): void {
        if (this.row(this.selected) === undefined) {
            return;
        }
        this.remeshChosen.set(this.selected!, plugin);
        this.drawList();
        this.showSelected();
        this.start();
    }

    /**
     * Select this scenario of 'analysis' rather than the first when the list
     * next arrives - or the first of 'analysis', when 'scenario' is undefined or
     * names none of them; or, with no analysis, the first of the tab, as opening
     * it by hand does.
     *
     * What a show asks for ('pc ide view --analysis-dynamic --scenario <name>'),
     * said before the list is asked for and kept until it arrives: every show
     * says, so a request this object could not honour does not linger for the
     * next one.
     */
    public request(analysis: AnalysisId | undefined, scenario?: string): void {
        this.requested =
            analysis !== undefined && this.analyses.includes(analysis) ? { analysis, scenario } : undefined;
    }

    /** Select a scenario of one of the tab's analyses, as clicking it does; false where the list holds none of that name. */
    public openScenario(analysis: AnalysisId, scenario: string): boolean {
        return this.open(rowKey({ analysis, scenario }));
    }

    /** Nothing to list: a different object, or one still being asked about. */
    public setBusy(text: Waiting): void {
        this.scenarios = [];
        this.unreadable = {};
        this.selected = undefined;
        this.runs.clear();
        this.reads.clear();
        this.chosen.clear();
        this.remeshOn.clear();
        this.sweeps.clear();
        this.pointChosen.clear();
        this.remeshChosen.clear();
        this.cuts.clear();
        this.toldCuts.clear();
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
        this.toldCuts.clear();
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
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        section: Section,
        data: CaeRunData | CaeData | undefined,
        remesh?: RemeshAsk,
        point?: string,
    ): void {
        const entry = entryOf(scenario, data);
        const row = rowKey({ analysis, scenario });
        this.cutAnswered(row, implementation, section, { state: 'done', entry }, remesh, point);
    }

    /** A cut PartCAD could not even start. */
    public showCutError(
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        section: Section,
        error: string,
        remesh?: RemeshAsk,
        point?: string,
    ): void {
        const row = rowKey({ analysis, scenario });
        this.cutAnswered(row, implementation, section, { state: 'failed', error }, remesh, point);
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
     *
     * A section that cannot be read is listed too, on a tab that groups its
     * analyses: a row under its group saying so, which shows why when it is
     * selected. On a tab of one analysis there is nothing else to list, and the
     * tab says why straight away.
     */
    public setScenarios(data: CaeListData): void {
        this.scenarios = [];
        this.unreadable = {};
        this.configured = {};
        for (const analysis of this.analyses) {
            this.configured[analysis] = data.defaults?.[analysis] || undefined;
            const error = data.errors?.[analysis];
            if (error) {
                this.unreadable[analysis] = error;
                continue;
            }
            for (const declared of data.analyses?.[analysis] ?? []) {
                this.scenarios.push({ analysis, scenario: declared.name, declared });
            }
        }
        this.runs.clear();
        this.reads.clear();
        this.chosen.clear();
        this.remeshOn.clear();
        this.sweeps.clear();
        this.pointChosen.clear();
        this.remeshChosen.clear();
        const keys = this.rows().map((row) => row.name);
        const requested = this.requested;
        this.requested = undefined;
        if (requested !== undefined) {
            const within = this.rows()
                .filter((row) => row.group === requested.analysis)
                .map((row) => row.name);
            const named = requested.scenario === undefined ? undefined : rowKey(requested as ScenarioRef);
            this.selected = firstSelected(within, named) ?? keys[0];
        } else {
            this.selected = keys[0];
        }
        this.list.element.hidden = keys.length === 0;
        this.drawList();
        if (this.selected === undefined) {
            this.hideToolbar();
            const error = this.analyses.map((analysis) => this.unreadable[analysis]).find(Boolean);
            if (error) {
                // A tab of one analysis whose section cannot be read: there is
                // nothing to list, and why is what the tab shows.
                this.failure(error);
                return;
            }
            this.busy(
                `This part declares no ${ANALYSIS_TAB_LABELS[this.tab]} scenarios: it has no ${sections(this.tab)} section.`,
            );
            return;
        }
        this.showSelected();
    }

    /**
     * A run's answer: 'pc cae <analysis> -f <name> --json' for one scenario, run
     * with 'implementation' (undefined: its own). A daemon from before analyses
     * had scenarios answers with the one model at the top level, which is read
     * as the entry it would now be.
     */
    public showRun(
        analysis: AnalysisId,
        scenario: string,
        data: CaeRunData | CaeData | undefined,
        implementation?: string,
        remesh?: RemeshAsk,
        _stored?: boolean,
        point?: string,
    ): void {
        const row = rowKey({ analysis, scenario });
        const entry = entryOf(scenario, data);
        // Every answer has every point, whichever's model came with it.
        this.sweeps.set(this.key(row, implementation, remesh), entry?.points ?? []);
        this.answered(row, implementation, { state: 'done', entry }, remesh, point);
    }

    /** A run taken back before it was answered (review D2): not said to be running, and run again by "Analyse". */
    public stopped(
        analysis: AnalysisId,
        scenario: string,
        implementation?: string,
        remesh?: RemeshAsk,
        _stored?: boolean,
        point?: string,
    ): void {
        const row = rowKey({ analysis, scenario });
        this.forgetRun(row, this.key(row, implementation, remesh, point));
    }

    /** A run PartCAD could not even start: the request failed rather than the scenario. */
    public showRunError(
        analysis: AnalysisId,
        scenario: string,
        error: string,
        implementation?: string,
        remesh?: RemeshAsk,
        _stored?: boolean,
        point?: string,
    ): void {
        this.answered(rowKey({ analysis, scenario }), implementation, { state: 'failed', error }, remesh, point);
    }

    public resize(): void {
        this.result.resize();
    }

    /**
     * Which run: the scenario, the implementation and the remesh it is asked
     * with, and the point of a sweep whose model it is asked for. No plugin is
     * called '\u0001'.
     */
    private key(row: string, implementation: string | undefined, remesh?: RemeshAsk, point?: string): string {
        const remeshed = remesh === undefined ? '' : remesh === false ? '\u0001' : remesh;
        return `${row}\u0000${implementation ?? ''}\u0000${remeshed}\u0000${point ?? ''}`;
    }

    /** The points of the sweep 'row' is, as it is set to be run; none until it has answered, nor for one that is none. */
    private sweepOf(row: string): CaePoint[] {
        return this.sweeps.get(this.key(row, this.override(row), this.remeshOverride(row))) ?? [];
    }

    /** The point of 'row''s sweep selected, while it has one of that name; undefined for the scenario itself. */
    private pointOf(row: string): string | undefined {
        const chosen = this.pointChosen.get(row);
        return this.sweepOf(row).some((each) => each.point === chosen) ? chosen : undefined;
    }

    /** The point whose model is on screen: the one selected, or the first; undefined for no sweep. */
    private modelledPoint(row: string): string | undefined {
        return this.pointOf(row) ?? this.sweepOf(row)[0]?.point;
    }

    /** Which cut of which run: the run's key and the section, as the request carries it. */
    private cutKey(
        row: string,
        implementation: string | undefined,
        section: Section,
        remesh?: RemeshAsk,
        point?: string,
    ): string {
        return `${this.key(row, implementation, remesh, point)}\u0000${JSON.stringify(sectionRequest(section))}`;
    }

    /** Which run a scenario is set to: with the implementation and the remesh it is set to, and the point selected. */
    protected runKey(row: string): string {
        return this.key(row, this.override(row), this.remeshOverride(row), this.pointOf(row));
    }

    /** A row of the list: a scenario, or a point under one, which selects that scenario at that point. */
    protected select(row: string): void {
        const at = row.indexOf('\u0000');
        const scenario = at < 0 ? row : row.slice(0, at);
        if (at < 0) {
            this.pointChosen.delete(scenario);
        } else {
            this.pointChosen.set(scenario, row.slice(at + 1));
        }
        super.select(scenario);
    }

    protected listed(): string | undefined {
        const point = this.selected === undefined ? undefined : this.pointOf(this.selected);
        return point === undefined ? this.selected : pointKey(this.selected!, point);
    }

    /** "Analyse" asks for all of a sweep again: what the other points' models came with is of the run before. */
    protected afresh(): void {
        const row = this.selected;
        if (row !== undefined) {
            const others = this.key(row, this.override(row), this.remeshOverride(row));
            for (const key of [...this.runs.keys()]) {
                if (key.startsWith(others) && this.runs.get(key)?.state !== 'running') {
                    this.runs.delete(key);
                }
            }
        }
        super.afresh();
    }

    /** A run afresh is a result afresh, and what was cut of the last one is not of it - nor its failure, if it failed. */
    protected beforeRun(row: string): void {
        if (this.section !== null) {
            const cut = this.cutKey(row, this.override(row), this.section, this.remeshOverride(row), this.pointOf(row));
            this.cuts.delete(cut);
            this.toldCuts.delete(cut);
        }
    }

    protected ask(row: string): void {
        const scenario = this.row(row);
        if (scenario !== undefined) {
            this.callbacks.onRun(
                scenario.analysis,
                scenario.scenario,
                this.override(row),
                this.remeshOverride(row),
                this.pointOf(row),
            );
        }
    }

    private answered(
        row: string,
        implementation: string | undefined,
        state: RunState,
        remesh?: RemeshAsk,
        point?: string,
    ): void {
        this.answer(row, this.key(row, implementation, remesh, point), state);
    }

    private cutAnswered(
        row: string,
        implementation: string | undefined,
        section: Section,
        state: RunState,
        remesh?: RemeshAsk,
        point?: string,
    ): void {
        const key = this.cutKey(row, implementation, section, remesh, point);
        const run = this.key(row, implementation, remesh, point);
        if (this.cutting.get(run) === key) {
            this.cutting.delete(run);
        }
        // Asked for a section the sliders have since moved off, or of a run
        // since run afresh, nothing on screen is waiting for it - but another
        // cut of the run may be, which can be asked now that this one is back.
        if (this.cuts.has(key)) {
            this.cuts.set(key, state);
        }
        if (row === this.selected) {
            this.showSelected();
        }
    }

    /** What is being drawn of the run on screen, taken back: "Stop" pressed before the video came. */
    private stopDraw(): void {
        const row = this.selected;
        const scenario = row === undefined ? undefined : this.row(row);
        if (row !== undefined && scenario !== undefined) {
            this.callbacks.onStopDraw?.(
                scenario.analysis,
                scenario.scenario,
                this.override(row),
                this.remeshOverride(row),
                this.modelledPoint(row),
            );
        }
    }

    /** The run on screen drawn otherwise, as the result's controls ask: from its record, never run. */
    private draw(ask: CaeDrawAsk): void {
        const row = this.selected;
        const scenario = row === undefined ? undefined : this.row(row);
        if (row === undefined || scenario === undefined) {
            return;
        }
        this.callbacks.onDraw?.(
            scenario.analysis,
            scenario.scenario,
            this.override(row),
            this.remeshOverride(row),
            ask,
            this.modelledPoint(row),
        );
    }

    /** What 'onDraw' drew of a run - drawn where that run is still the one on screen, and otherwise let go of. */
    public showDrawn(
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        remesh: RemeshAsk,
        ask: CaeDrawAsk,
        answer: CaeDrawData | undefined,
        error?: string,
        stopped = false,
        point?: string,
    ): void {
        const row = this.selected;
        const selected = row === undefined ? undefined : this.row(row);
        if (
            row === undefined ||
            selected?.analysis !== analysis ||
            selected.scenario !== scenario ||
            this.key(row, this.override(row), this.remeshOverride(row), this.modelledPoint(row)) !==
                this.key(row, implementation, remesh, point)
        ) {
            return;
        }
        this.result.showDrawn?.(ask, answer, error, stopped);
    }

    /** What a run's result's types read ('onReads'): kept for the run, and handed to its view while it is on screen. */
    public setReads(
        analysis: AnalysisId,
        scenario: string,
        implementation: string | undefined,
        reads: TypeReads | undefined,
    ): void {
        const row = rowKey({ analysis, scenario });
        if (this.row(row) === undefined) {
            // Of an object no longer on screen.
            return;
        }
        this.reads.set(this.key(row, implementation), reads);
        if (row === this.selected && this.override(row) === implementation) {
            this.result.setReads?.(reads);
        }
    }

    /** "Save to ..." for the scenario on screen. */
    protected save(): void {
        const row = this.selected;
        const scenario = row === undefined ? undefined : this.row(row);
        if (row === undefined || scenario === undefined) {
            return;
        }
        this.callbacks.onSave?.(
            scenario.analysis,
            scenario.scenario,
            this.override(row),
            this.section,
            this.runState(row)?.state === 'done',
            this.remeshOverride(row),
            this.modelledPoint(row),
        );
    }

    /**
     * What the list draws: a row per scenario, analysis by analysis, and a row
     * for each section that cannot be read - grouped by analysis on a tab that
     * lists more than one.
     */
    protected rows(): ScenarioRow[] {
        const rows: ScenarioRow[] = [];
        for (const analysis of this.analyses) {
            const error = this.unreadable[analysis];
            if (error) {
                if (this.analyses.length > 1) {
                    rows.push({
                        name: unreadableKey(analysis),
                        label: `'${analysis}:' cannot be read`,
                        desc: error,
                        verdict: { state: 'error', mark: '!', label: 'Cannot be read' },
                        group: analysis,
                    });
                }
                continue;
            }
            for (const entry of this.scenarios.filter((candidate) => candidate.analysis === analysis)) {
                const key = rowKey(entry);
                rows.push({
                    name: key,
                    label: entry.scenario,
                    desc: entry.declared.desc,
                    // Over every point, so what it answered with while another's model is asked for.
                    verdict: verdictOf(
                        this.runs.get(this.key(key, this.override(key), this.remeshOverride(key))) ??
                            this.runState(key),
                    ),
                    group: analysis,
                });
                rows.push(
                    ...this.sweepOf(key).map((each) => ({
                        name: pointKey(key, each.point),
                        label: each.point,
                        desc: `${entry.scenario}, at this point of its sweep`,
                        verdict: pointVerdict(each),
                        under: key,
                        group: analysis,
                    })),
                );
            }
        }
        return rows;
    }

    /** The groups the list is drawn under: an analysis each with something to list, on a tab that lists several. */
    protected groups(rows: ScenarioRow[]): ScenarioGroup[] | undefined {
        if (this.analyses.length < 2) {
            return undefined;
        }
        return this.analyses
            .filter((analysis) => rows.some((row) => row.group === analysis))
            .map((analysis) => ({ id: analysis, label: ANALYSIS_LABELS[analysis], desc: GROUP_DESCS[analysis] }));
    }

    private hideToolbar(): void {
        this.toolbar.hidden = true;
        this.desc.hidden = true;
    }

    /**
     * The Dynamics tab's toolbar, for a scenario: which solver runs it, and
     * the button that runs it afresh -- and under it what the scenario says it
     * is, as under a simulation's.
     */
    private drawToolbar(row: string, scenario: ScenarioRef & { declared: CaeScenario }): void {
        this.picker.retitle(pickerTitleOf(scenario.analysis));
        this.drawActions(row, {
            save: "Save to ...: this scenario's run, as a file type and to a place of your choosing",
            nothingYet: 'Nothing to save yet: analyse this scenario first',
        });
        // The field says the remesh it would be, ticked or not, and is enabled while it is.
        const remeshed = this.remeshedOf(row);
        this.remeshBox.checked = remeshed;
        this.remeshPicker.set(this.remeshPluginOf(row), this.remeshChoicesOf(row));
        this.remeshPicker.disabled = !remeshed;

        const desc = scenario.declared.desc?.trim() ?? '';
        this.desc.textContent = desc;
        this.desc.hidden = desc === '';
    }

    protected showSelected(): void {
        const row = this.selected;
        const unreadable = this.unreadableRow(row);
        if (unreadable !== undefined) {
            // Selected all the same, so that this can be read: the section is
            // there, and what is wrong with it is the answer.
            this.hideToolbar();
            this.failure(this.unreadable[unreadable]!);
            return;
        }
        const scenario = this.row(row);
        if (scenario === undefined) {
            return;
        }
        this.drawToolbar(row!, scenario);
        const state = this.runState(row!);
        if (state === undefined && this.wasStopped(row!)) {
            this.busy(this.stoppedText);
        } else if (state === undefined) {
            this.busy('Select this tab to run the analysis.');
        } else if (state.state === 'running') {
            const point = this.pointOf(row!);
            this.busy(working(point === undefined ? 'Running the analysis…' : `Fetching the model at ${point}…`));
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
            this.present(row!, state.entry);
        }
    }

    /** A sentence in the model's place, and nothing to cut. */
    private busy(text: Waiting): void {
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
    private present(row: string, entry: CaeData): void {
        const scenario = this.row(row);
        if (scenario === undefined) {
            return;
        }
        if (this.drawn !== entry) {
            try {
                this.result.render(entry);
            } catch (e: unknown) {
                this.failure(`Failed to display this: ${e}`);
                this.callbacks.onFailure?.(
                    `failed to render the '${scenario.analysis}' scenario '${scenario.scenario}': ${e}`,
                );
                return;
            }
            this.drawn = entry;
            this.drawnCut = null;
            // What its types read, which its controls are enabled by: asked
            // once a run, of the implementation it ran with.
            const implementation = this.override(row);
            const readKey = this.key(row, implementation);
            if (!this.reads.has(readKey)) {
                this.reads.set(readKey, undefined);
                this.callbacks.onReads?.(scenario.analysis, scenario.scenario, implementation);
            }
            this.result.setReads?.(this.reads.get(readKey));
        }
        const section = this.section;
        this.result.setSectioned?.(
            section !== null && entry.sectionable === true ? (sectionRequest(section) ?? null) : null,
        );
        if (section === null || entry.sectionable !== true) {
            this.drawCut(null);
            this.unclip(entry);
            this.callbacks.onSectionNote?.(section === null ? undefined : `Drawn whole: ${uncutReason(entry)}.`, false);
            return;
        }
        const implementation = this.override(row);
        const remesh = this.remeshOverride(row);
        const run = this.key(row, implementation, remesh, this.pointOf(row));
        const point = this.pointOf(row);
        const key = this.cutKey(row, implementation, section, remesh, point);
        let cut = this.cuts.get(key);
        if (cut === undefined) {
            cut = { state: 'running' };
            this.cuts.set(key, cut);
        }
        if (cut.state === 'running' && !this.cutting.has(run)) {
            // Asked once its run has no other cut out: one that is out is waited
            // for, and this one asked when it is back ('cutAnswered').
            this.cutting.set(run, key);
            this.callbacks.onCut?.(scenario.analysis, scenario.scenario, implementation, section, remesh, point);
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
            // Not cut, and not going to be: the whole result - as the 3D view
            // draws an object it could not cut - and why, as a message the
            // first time it is drawn so: letting go of a slider is an action,
            // and this is what came of it. PartCAD saying there is nothing to
            // cut is a refusal rather than a failure.
            this.drawCut(null);
            this.unclip(entry);
            this.callbacks.onSectionNote?.(undefined, false);
            if (!this.toldCuts.has(key)) {
                this.toldCuts.add(key);
                const refused = cut.state !== 'failed' && Boolean(answer?.section_error);
                reportMessage({
                    title: `The result was not cut (${describeSection(section)})`,
                    text:
                        cut.state === 'failed'
                            ? cut.error
                            : answer?.section_error || answer?.error || 'PartCAD sent no cut of this result.',
                    level: refused ? 'warning' : 'error',
                });
            }
            return;
        }
        // Not cut yet: the whole result, clipped to what was asked. A view that
        // cannot clip (the painter) draws the whole result meanwhile, not a cut
        // of the section the sliders have left.
        if (this.result.clip?.(this.dragging ?? clipBox(section), entry.solid !== false) === false) {
            this.drawCut(null);
        }
        this.callbacks.onSectionNote?.(
            working(`Cutting (${describeSection(section)})… PartCAD cuts the result and draws it again.`),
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

/**
 * The row a scenario is listed as: its analysis and its name, which two
 * sections of one part may share ('loaded' under 'fea:' and under 'thermal:').
 * An analysis is a word with no ':' in it, so the two cannot run together.
 */
/** What "Analysed by" says it is for, of a scenario of 'analysis'. */
function pickerTitleOf(analysis: AnalysisId): string {
    return `The implementation that runs this ${analysisName(analysis)} scenario: 'pc cae ${analysis} --implementation'`;
}

function rowKey(ref: ScenarioRef): string {
    return `${ref.analysis}:${ref.scenario}`;
}

/** The row a point of a scenario's sweep is listed as, under its scenario's. No analysis is named with a '\u0000'. */
function pointKey(row: string, point: string): string {
    return `${row}\u0000${point}`;
}

/** How a point is marked: it is measured and not judged, what a scenario comes to being over all of them. */
function pointVerdict(point: CaePoint): Verdict {
    const found = point.findings?.length ?? 0;
    return {
        state: 'ran',
        mark: '•',
        label: found > 0 ? `Found ${found === 1 ? 'one thing' : `${found} things`} here` : 'Measured',
    };
}

/** The row saying a section cannot be read: its analysis and no name, which no scenario has. */
function unreadableKey(analysis: AnalysisId): string {
    return `${analysis}:`;
}

/**
 * The entry for 'scenario' in a run's answer: the one of that name, or the
 * first. A daemon from before analyses had scenarios answers with the one model
 * at the top level, which is read as the entry it would now be.
 */
export function entryOf(scenario: string, data: CaeRunData | CaeData | undefined): CaeData | undefined {
    const entries =
        data === undefined || data === null
            ? []
            : Array.isArray((data as CaeRunData).analyses)
              ? (data as CaeRunData).analyses
              : [data as CaeData];
    return entries.find((candidate) => candidate.scenario === scenario) ?? entries[0];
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
