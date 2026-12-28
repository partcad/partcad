//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Analysis group's Warpage tab: how far printing a part on a filament
// printer leaves each of its faces and edges from where the design has it, and
// whether that is within the design's tolerance.
//
// It is an analysis like the ones beside it - 'pc cae warpage', a solver
// implements it, "Analysed by" names which - and differs from them in three
// ways, which are why it has a view of its own rather than being one more list
// of scenarios ('analysis.ts'):
//
//   * there are no scenarios. What it is solved for is how the part is made -
//     its material and its 'manufacturing: fff:' section - of which there is
//     one. The line under the toolbar says what that states, and what it does
//     not, and "Edit" opens the section: this is the documentation of the
//     process, not of a test of it, so the tab has no fields of its own for it.
//   * what is listed down the left is the answer: every face and every edge,
//     the furthest out of its tolerance first, "0.26 / 0.20" of a millimetre
//     and a ✓ or a ✗. Selecting one shows where it is, by fading the others.
//   * it is not run by looking at it. A run follows the print bead by bead and
//     can take hours, so the tab shows what the last one answered for the part
//     as it stands - which is asked for, and not solved ('stored') - and waits
//     for "Analyse".
//
// The model is the design, each point of it coloured by the share of its
// tolerance that is used there. The comparison is PartCAD's and not the
// solver's ('partcad.warpage'), so it means the same thing whichever solver ran.
// Beside it are the legend and the controls of every other analysis: the print
// drawn bent as many times as far as it is, say. Each draws the last answer
// again ('cae.render') and runs nothing, whatever has changed since.
//
// Free of three.js and of the host, as 'analysis.ts' is, so that it is tested
// outside a browser: the model is drawn by the 'CaeResultView' it is handed.
//

import {
    AnalysisCallbacks,
    AnalysisPane,
    AnalysisState,
    CaeResultView,
    entryOf,
    implementationChoices,
    lockedHint,
    RemeshAsk,
} from './analysis';
import { CaeDrawAsk } from './caeControls';
import { displayUnit } from './caeResults';
import { el, empty, Waiting, working } from './dom';
import {
    AnalysisId,
    CaeData,
    CaeDrawData,
    CaeListData,
    CaeRunData,
    CaeScenario,
    ProcessRow,
    WarpageFeature,
} from './messages';
import { PackageChoice, PackagePicker, unaskedChoice } from './packagePicker';
import { TypeReads } from './reads';
import { ScenarioList, ScenarioRow, Verdict } from './scenarioList';

/** The analysis, as 'pc cae' and the daemon name it. */
const WARPAGE: AnalysisId = 'warpage';

/** Where a part says how it is printed: what "Edit" opens. */
export const PROCESS_SECTION = ['manufacturing', 'fff'];

/** What is said where the model would be, before there is one. */
const NOT_RUN =
    'This part has not been analysed as it is now. Press "Analyse" to run it: ' +
    'the solver follows the whole print, which can take hours.';

export interface WarpageCallbacks {
    /**
     * Run the analysis with this implementation - undefined: the part's own, or
     * failing that the configured default - or, 'stored', only ask what it last
     * answered. The answer comes back through 'showRun' or 'showRunError'.
     */
    onRun: (scenario: string, implementation: string | undefined, stored: boolean) => void;
    /** Draw what it last answered otherwise, as the result's controls ask: 'AnalysisCallbacks.onDraw'. */
    onDraw?: (scenario: string, implementation: string | undefined, ask: CaeDrawAsk) => void;
    /** Take back what is being drawn. */
    onStopDraw?: (scenario: string, implementation: string | undefined) => void;
    /** Ask what the result's file types read; answered through 'setReads'. */
    onReads?: (scenario: string, implementation: string | undefined) => void;
    /** Open the part's declaration where it says how it is printed. */
    onEdit: () => void;
    /** An answer arrived and could not be drawn: the pane says so, and this is for the log. */
    onFailure?: AnalysisCallbacks['onFailure'];
}

/** What is known of the run with one implementation. */
type RunState =
    /** Asked what it last answered. */
    | { state: 'asking' }
    /** Asked, and it has never been run for the part as it is. */
    | { state: 'unrun' }
    | { state: 'running' }
    | { state: 'done'; entry: CaeData }
    | { state: 'failed'; error: string };

/** A length in millimetres, to the digits a tolerance is written with; more where fewer would say both are the same. */
function millimetres(value: number, limit?: number | null): string {
    for (let digits = 2; digits < 5; digits++) {
        const said = value.toFixed(digits);
        // Not '0.20 / 0.20' of one that is out, nor '0.00' of one that moved.
        const same = limit !== undefined && limit !== null && value > limit && Number(said) <= limit;
        if (!same && (value === 0 || Number(said) !== 0)) {
            return said;
        }
    }
    return value.toFixed(5);
}

/** '0.26 / 0.20': how far out a feature is, and what it is allowed; a dash for what nobody knows. */
export function featureNumbers(feature: WarpageFeature): string {
    const deviation = feature.deviation === null ? '–' : millimetres(feature.deviation, feature.tolerance);
    return feature.tolerance === null ? `${deviation} mm` : `${deviation} / ${millimetres(feature.tolerance)}`;
}

/** Whether a feature is within its tolerance, as the mark before its row. */
export function featureVerdict(feature: WarpageFeature): Verdict {
    if (feature.within === true) {
        return { state: 'passed', mark: '✓', label: 'Within its tolerance' };
    }
    if (feature.within === false) {
        return { state: 'failed', mark: '✗', label: 'Out of tolerance' };
    }
    return {
        state: 'ran',
        mark: '?',
        label:
            feature.deviation === null
                ? 'Not judged: nothing is printed there'
                : 'Not judged: the design states no tolerance',
    };
}

/** What a feature's row says when it is pointed at. */
function featureDesc(feature: WarpageFeature): string {
    const what = feature.geometry ? `${feature.label} (${feature.geometry})` : feature.label;
    const out = feature.deviation === null ? 'nothing is printed there' : `${feature.deviation.toFixed(4)} mm out`;
    const allowed = feature.tolerance === null ? 'no tolerance is stated' : `${feature.tolerance} mm allowed`;
    return `${what}: ${out}, ${allowed}`;
}

/** A figure of the process as it is read: '60 C' as '60 °C'. */
function processValue(row: ProcessRow): string {
    const [, number, unit] = /^(\S+) (\S+)$/.exec(row.value ?? '') ?? [];
    return row.name === 'material' || unit === undefined ? (row.value ?? '') : `${number} ${displayUnit(unit)}`;
}

/**
 * The Warpage tab: the design's faces and edges down the left, and on the right
 * the Analysis tabs' toolbar, how the part is printed, and the result.
 */
export class WarpageView implements AnalysisPane {
    private readonly list = new ScenarioList('cae', (feature) => this.select(feature));
    private readonly toolbar = el('div', 'render-header cae-toolbar');
    private readonly picker: PackagePicker;
    private readonly analyse = el('button', 'render-save cae-run', 'Analyse');
    /** How the part is printed: a figure each, and the button that opens where they are stated. */
    private readonly process = el('div', 'cae-process');
    /** How many faces and edges are out of tolerance. */
    private readonly summary = el('p', 'simulation-desc cae-desc cae-summary');
    private readonly result: CaeResultView;
    /** What the part declares of it: its one entry, or none while nobody has said. */
    private declared: CaeScenario | undefined;
    /** The implementation it runs with when neither the user nor the part says. */
    private configured: string | undefined;
    /** The implementation chosen or typed; undefined for the one it runs with unasked. */
    private chosen: string | undefined;
    /** What is known of each run, by the implementation it is asked with ('' for the part's own). */
    private readonly runs = new Map<string, RunState>();
    /** The face or edge selected. */
    private selected: string | undefined;
    /** The answer the band holds the model of, so that it is not framed afresh each time the pane is drawn. */
    private drawn: CaeData | undefined;
    /** What the result's types read, by the implementation, once asked ('onReads'): undefined while asked. */
    private readonly reads = new Map<string, TypeReads | undefined>();

    constructor(
        root: HTMLElement,
        private readonly callbacks: WarpageCallbacks,
        result: (host: HTMLElement) => CaeResultView,
    ) {
        root.classList.add('cae');

        this.picker = new PackagePicker({
            label: 'Analysed by',
            title: `The implementation that runs this analysis: 'pc cae ${WARPAGE} --implementation'`,
            className: 'cae-implementation',
            onCommit: (implementation) => this.choose(implementation),
        });
        this.toolbar.appendChild(el('span', 'render-label', 'Analysed by'));
        this.toolbar.appendChild(this.picker.element);
        this.analyse.type = 'button';
        this.analyse.title =
            `Simulate the print and compare it with the design: 'pc cae ${WARPAGE}'. ` + 'It can take hours';
        // As the other Analysis tabs' button: a name typed and not yet entered is the one it runs with.
        this.analyse.addEventListener('mousedown', (event?: { preventDefault?: () => void }) =>
            event?.preventDefault?.(),
        );
        this.analyse.addEventListener('click', () => this.run());
        this.toolbar.appendChild(this.analyse);

        const body = el('div', 'cae-body');
        const main = el('div', 'cae-main');
        main.append(this.toolbar, this.process, this.summary, body);
        root.append(this.list.element, main);
        this.result = result(body);
        this.result.onDraw = (ask) => this.drawAgain(ask);
        this.result.onStopDraw = () => {
            if (this.declared !== undefined) {
                this.callbacks.onStopDraw?.(this.declared.name, this.override());
            }
        };

        this.setBusy(working('Waiting for PartCAD…'));
    }

    /** For 'pc ide state': as every Analysis tab says it, and which face or edge is selected. */
    public state(): AnalysisState {
        const run = this.runState();
        const verdict =
            run?.state === 'running'
                ? 'running'
                : run?.state === 'failed'
                  ? 'error'
                  : run?.state === 'done'
                    ? run.entry.findings.length > 0
                        ? 'failed'
                        : 'passed'
                    : null;
        const name = this.declared?.name;
        return {
            selected: name === undefined ? null : { analysis: WARPAGE, scenario: name },
            scenarios:
                name === undefined
                    ? []
                    : [
                          {
                              analysis: WARPAGE,
                              name,
                              implementation: this.implementation() || null,
                              remesh: null,
                              verdict,
                          },
                      ],
            feature: this.selected ?? null,
        };
    }

    /** There is one thing here to select, and it is. */
    public request(): void {}

    public openScenario(): boolean {
        return true;
    }

    public setBusy(text: Waiting): void {
        this.declared = undefined;
        this.chosen = undefined;
        this.selected = undefined;
        this.runs.clear();
        this.reads.clear();
        this.toolbar.hidden = true;
        this.process.hidden = true;
        this.busy(text);
    }

    public showError(message: string): void {
        this.setBusy('');
        this.failure(message);
    }

    /** What the part declares has arrived: how it is printed is shown, and nothing is asked until the tab is looked at. */
    public setScenarios(data: CaeListData): void {
        this.setBusy('');
        this.configured = data.defaults?.[WARPAGE] || undefined;
        const locked = data.locked?.[WARPAGE];
        const error = data.errors?.[WARPAGE];
        this.declared = data.analyses?.[WARPAGE]?.[0];
        if (this.declared === undefined || locked) {
            this.declared = undefined;
            if (error) {
                this.failure(error);
            } else {
                this.busy(lockedHint(data));
            }
            return;
        }
        this.drawProcess(data.process ?? []);
        this.draw();
    }

    /** The tab came on screen: ask what was last answered, once for each implementation. */
    public start(): void {
        if (this.declared === undefined || this.runState() !== undefined) {
            return;
        }
        this.runs.set(this.key(), { state: 'asking' });
        this.draw();
        this.callbacks.onRun(this.declared.name, this.override(), true);
    }

    public showRun(
        _analysis: AnalysisId,
        scenario: string,
        data: CaeRunData | CaeData | undefined,
        implementation?: string,
        _remesh?: RemeshAsk,
        stored?: boolean,
    ): void {
        const entry = entryOf(scenario, data);
        // A run started since the last one was asked for goes on, whatever that
        // comes to: only its own answer ends it.
        if ((stored || entry?.not_run) && !this.asking(implementation)) {
            return;
        }
        if (entry?.not_run) {
            this.answered(implementation, { state: 'unrun' });
            return;
        }
        this.answered(
            implementation,
            entry === undefined
                ? { state: 'failed', error: 'PartCAD ran nothing for this part.' }
                : entry.error
                  ? { state: 'failed', error: entry.error }
                  : { state: 'done', entry },
        );
    }

    public showRunError(
        _analysis: AnalysisId,
        _scenario: string,
        error: string,
        implementation?: string,
        _remesh?: RemeshAsk,
        stored?: boolean,
    ): void {
        if (stored && !this.asking(implementation)) {
            return;
        }
        this.answered(implementation, { state: 'failed', error });
    }

    /**
     * A run, or a question about the last one, taken back before it was answered
     * (review D2): forgotten, so that the tab says neither that it is running nor
     * that it is asking, and "Analyse" runs it again. A question taken back after
     * a run was started goes on being the run, as an answer to it would.
     */
    public stopped(
        _analysis: AnalysisId,
        _scenario: string,
        implementation?: string,
        _remesh?: RemeshAsk,
        stored?: boolean,
    ): void {
        if (stored && !this.asking(implementation)) {
            return;
        }
        this.runs.delete(implementation ?? '');
        this.draw();
    }

    /** What 'onDraw' drew: shown while the answer it was drawn of is still the one on screen. */
    public showDrawn(
        _analysis: AnalysisId,
        _scenario: string,
        implementation: string | undefined,
        _remesh: RemeshAsk,
        ask: CaeDrawAsk,
        answer: CaeDrawData | undefined,
        error?: string,
        stopped = false,
    ): void {
        if (this.drawn !== undefined && this.key() === (implementation ?? '')) {
            this.result.showDrawn?.(ask, answer, error, stopped);
        }
    }

    /** What the result's types read ('onReads'): kept for the implementation, and handed to its result on screen. */
    public setReads(
        _analysis: AnalysisId,
        _scenario: string,
        implementation: string | undefined,
        reads: TypeReads | undefined,
    ): void {
        const key = implementation ?? '';
        if (!this.reads.has(key)) {
            // Asked of an object no longer on screen.
            return;
        }
        this.reads.set(key, reads);
        if (this.drawn !== undefined && this.key() === key) {
            this.result.setReads?.(reads);
        }
    }

    // A result here is the design's faces and edges, each drawn whole so that it
    // can be told apart: there is nothing inside them to cut to.
    public showCut(): void {}
    public showCutError(): void {}
    public setSection(): void {}
    public preview(): boolean {
        return true;
    }

    public get sectionable(): boolean | undefined {
        return this.drawn === undefined ? undefined : false;
    }

    public get uncut(): string | undefined {
        return this.drawn === undefined
            ? undefined
            : 'what is drawn is the faces and edges of the design, which have no inside to cut';
    }

    public resize(): void {
        this.result.resize();
    }

    private choices(): PackageChoice[] {
        return implementationChoices(WARPAGE, this.declared?.implementation, this.configured);
    }

    /** The implementation the field names. */
    private implementation(): string {
        return this.chosen ?? unaskedChoice(this.choices())?.value ?? '';
    }

    /** What to ask the daemon to run it with: undefined while that is the one it runs with unasked. */
    private override(): string | undefined {
        const unasked = unaskedChoice(this.choices());
        const implementation = this.implementation();
        return unasked?.configured && implementation === unasked.value ? undefined : implementation || undefined;
    }

    private key(): string {
        return this.override() ?? '';
    }

    private runState(): RunState | undefined {
        return this.declared === undefined ? undefined : this.runs.get(this.key());
    }

    /** Another implementation was named: what it last answered is shown, and it is not run until "Analyse". */
    private choose(implementation: string): void {
        if (this.declared === undefined) {
            return;
        }
        this.chosen = implementation;
        this.draw();
        this.start();
    }

    private run(): void {
        if (this.declared === undefined || this.runState()?.state === 'running') {
            return;
        }
        if (this.picker.value !== '') {
            this.chosen = this.picker.value;
        }
        this.runs.set(this.key(), { state: 'running' });
        this.draw();
        this.callbacks.onRun(this.declared.name, this.override(), false);
    }

    /** Whether what 'implementation' last answered is still being asked for, and nothing has been run since. */
    private asking(implementation: string | undefined): boolean {
        return this.runs.get(implementation ?? '')?.state === 'asking';
    }

    private answered(implementation: string | undefined, state: RunState): void {
        this.runs.set(implementation ?? '', state);
        this.draw();
    }

    /**
     * The answer drawn otherwise, as the result's controls ask. What is drawn
     * then has no face or edge of its own to single out, so none is selected.
     */
    private drawAgain(ask: CaeDrawAsk): void {
        if (this.declared === undefined || this.drawn === undefined) {
            return;
        }
        if (this.selected !== undefined) {
            this.selected = undefined;
            this.drawList();
            this.result.highlight?.(null);
        }
        this.callbacks.onDraw?.(this.declared.name, this.override(), ask);
    }

    /** A face or an edge was chosen: shown on the model, or - chosen again - no longer. */
    private select(feature: string): void {
        this.selected = this.selected === feature ? undefined : feature;
        this.drawList();
        this.result.highlight?.(this.selected ?? null);
    }

    private features(): WarpageFeature[] {
        const run = this.runState();
        return run?.state === 'done' ? (run.entry.features ?? []) : [];
    }

    private drawList(): void {
        const rows: ScenarioRow[] = this.features().map((feature) => ({
            name: feature.feature,
            label: feature.label,
            desc: featureDesc(feature),
            verdict: featureVerdict(feature),
            chips: [featureNumbers(feature)],
        }));
        this.list.element.hidden = rows.length === 0;
        this.list.draw(rows, this.selected);
    }

    /** How the part is printed: every figure the analysis is solved with, stated or not, and where they are stated. */
    private drawProcess(rows: ProcessRow[]): void {
        empty(this.process);
        this.process.hidden = rows.length === 0;
        this.process.appendChild(el('span', 'render-label', 'Process'));
        for (const row of rows) {
            const item = el('span', 'cae-process-figure');
            item.dataset.name = row.name;
            item.appendChild(el('span', 'cae-process-label', `${row.label}:`));
            if (row.value === null) {
                const missing = el('span', 'cae-process-missing', 'not stated');
                missing.title =
                    row.name === 'material'
                        ? "The part names no 'material:'"
                        : `The part's '${PROCESS_SECTION.join(': ')}:' states no '${row.name}:'`;
                item.appendChild(missing);
            } else {
                item.appendChild(el('span', 'cae-process-value', processValue(row)));
            }
            this.process.appendChild(item);
        }
        const edit = el('button', 'link-button cae-process-edit', 'Edit');
        edit.type = 'button';
        edit.title = `Open the part's '${PROCESS_SECTION.join(': ')}:' section, where this is stated`;
        edit.addEventListener('click', () => this.callbacks.onEdit());
        this.process.appendChild(edit);
    }

    private draw(): void {
        if (this.declared === undefined) {
            return;
        }
        const run = this.runState();
        this.toolbar.hidden = false;
        this.picker.set(this.implementation(), this.choices());
        this.analyse.disabled = run?.state === 'running';
        switch (run?.state) {
            case undefined:
                this.busy('Select this tab to see what this analysis last answered.');
                break;
            case 'asking':
                this.busy(working('Asking PartCAD what this analysis last answered…'));
                break;
            case 'unrun':
                this.busy(NOT_RUN);
                break;
            case 'running':
                this.busy(working('Running the analysis… The solver follows the whole print, which can take hours.'));
                break;
            case 'failed':
                this.failure(run.error);
                break;
            case 'done':
                this.present(run.entry);
                break;
        }
    }

    private busy(text: Waiting): void {
        this.clear();
        this.result.setBusy(text);
    }

    private failure(message: string): void {
        this.clear();
        this.result.showError(message);
    }

    /** Nothing to list, and nothing selected in it. */
    private clear(): void {
        this.drawn = undefined;
        this.selected = undefined;
        this.summary.hidden = true;
        this.drawList();
    }

    private present(entry: CaeData): void {
        if (this.drawn === entry) {
            return;
        }
        this.selected = undefined;
        this.drawList();
        this.summary.textContent = entry.summary ?? '';
        this.summary.hidden = !entry.summary;
        // A face or an edge out of tolerance is a row of the list, with the same
        // numbers: what is left for the band under the model is what is not one.
        const listed = new Set((entry.features ?? []).map((feature) => feature.feature));
        const findings = entry.findings.filter((finding) => !listed.has(String(finding.where ?? '')));
        try {
            this.result.render({ ...entry, findings });
        } catch (e: unknown) {
            this.failure(`Failed to display this: ${e}`);
            this.callbacks.onFailure?.(`failed to render the '${WARPAGE}' analysis: ${e}`);
            return;
        }
        this.drawn = entry;
        const key = this.key();
        if (!this.reads.has(key)) {
            this.reads.set(key, undefined);
            this.callbacks.onReads?.(this.declared?.name ?? '', this.override());
        }
        this.result.setReads?.(this.reads.get(key));
    }
}
