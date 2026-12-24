//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// One pane for a list of runs (docs/design/export-and-render.md, 10.2 item 5):
// what the Analysis tabs and the Dynamics tab have in common, which was a
// copy in each of them.
//
// A list of what the object declares beside a toolbar over the page of the one
// selected: a field naming who runs it ("Analysed by", "Simulated by") with
// what it runs with unasked in it, the button that runs it afresh, and "Save".
// Each row is run once for the object with what its field says, the first time
// it is on screen, and every answer is kept by which run it is - the row and
// who ran it, and whatever else the pane says makes a run another one - so that
// choosing another implementation runs again, and choosing the first back shows
// the first answer without running anything. A row is marked by how its run
// went; what the page shows of a run, and what else is asked of it, is the
// pane's own.
//

import { el } from './dom';
import { PackageChoice, PackagePicker, unaskedChoice } from './packagePicker';
import { ScenarioGroup, ScenarioList, ScenarioRow } from './scenarioList';

/** What a pane's toolbar is made of: the field naming who runs it, the button that runs it, and "Save". */
export interface RunsPaneParts {
    /** The list's kind ('cae', 'simulation'), which its rows' classes are named by ('<kind>-item'). */
    kind: 'cae' | 'simulation';
    /** The toolbar's class, beside 'render-header'. */
    toolbarClass: string;
    /** The field: what it is called where it is read, what it says it is for, and its class. */
    label: string;
    pickerTitle: string;
    pickerClass: string;
    /** The button that runs the one on screen afresh: its words, what it says it does, and its class. */
    runText: string;
    runTitle: string;
    runClass: string;
    /** "Save"'s class. */
    saveClass: string;
}

/** What is known of a run: asked and not answered yet, answered, or not even started. */
export interface RunLike {
    state: 'running' | 'done' | 'failed';
}

/** What "Save" says of the run on screen: what it saves, and why there is nothing to save yet. */
export interface SaveSays {
    save: string;
    nothingYet: string;
}

export abstract class RunsPane<State extends RunLike> {
    protected readonly list: ScenarioList;
    /**
     * The toolbar, made once and kept: an answer arriving redraws the page under
     * it, and must not take the field away from somebody typing a name into it.
     */
    protected readonly toolbar: HTMLElement;
    /** Who runs the row on screen: a combo box of what it can be run with ('packagePicker.ts'). */
    protected readonly picker: PackagePicker;
    /** Runs the row on screen afresh, with what the field says. */
    protected readonly runButton: HTMLButtonElement;
    /** "Save", after the button that runs (10.1): the run on screen, saved through "Save to ...". */
    protected readonly saveButton: HTMLButtonElement;
    /** The row selected, which is the one on screen. */
    protected selected: string | undefined;
    /** What is known of each run, by which run it is ('runKey'). */
    protected readonly runs = new Map<string, State>();
    /** Who each row is to be run by, as chosen or typed; absent, whoever runs it unasked. */
    protected readonly chosen = new Map<string, string>();
    /** The runs taken back before they were answered, by which run they are ('forgetRun'), until run again. */
    protected readonly stoppedRuns = new Set<string>();
    /** What the page of a run taken back says: that it was, and which button runs it again. */
    protected readonly stoppedText: string;

    protected constructor(parts: RunsPaneParts) {
        this.stoppedText = `Stopped before it was answered: "${parts.runText}" runs it again.`;
        this.list = new ScenarioList(parts.kind, (row) => this.select(row));
        this.toolbar = el('div', `render-header ${parts.toolbarClass}`);
        this.picker = new PackagePicker({
            label: parts.label,
            title: parts.pickerTitle,
            className: parts.pickerClass,
            onCommit: (value) => this.choose(value),
        });
        // The label where a person reads it; the field where they type a name.
        this.toolbar.appendChild(el('span', 'render-label', parts.label));
        this.toolbar.appendChild(this.picker.element);

        this.runButton = el('button', `render-save ${parts.runClass}`, parts.runText);
        this.runButton.type = 'button';
        this.runButton.title = parts.runTitle;
        // Pressed without leaving the field, so that a name typed and not yet
        // entered is the one it runs with, once.
        this.runButton.addEventListener('mousedown', (event?: { preventDefault?: () => void }) =>
            event?.preventDefault?.(),
        );
        this.runButton.addEventListener('click', () => this.afresh());

        this.saveButton = el('button', `render-save ${parts.saveClass}`, 'Save');
        this.saveButton.type = 'button';
        this.saveButton.disabled = true;
        this.saveButton.addEventListener('click', () => this.save());
    }

    /**
     * The toolbar's end: whatever else a pane puts in it, then the two buttons -
     * one group, so that a toolbar too narrow for one line wraps them together
     * and "Save" is after the button that runs, never on a line of its own.
     * Called once, by the pane's constructor, when what it puts in is made.
     */
    protected endToolbar(...between: HTMLElement[]): void {
        for (const element of between) {
            this.toolbar.appendChild(element);
        }
        const actions = el('span', 'render-actions');
        actions.appendChild(this.runButton);
        actions.appendChild(this.saveButton);
        this.toolbar.appendChild(actions);
    }

    // ---- What a pane says of its rows ----------------------------------------

    /** Whether 'row' is one that runs - not a row saying why there is none, and not no row. */
    protected abstract isRun(row: string | undefined): row is string;

    /** The quick choices of a row's field: what it can be run with, and which it runs with unasked. */
    protected abstract choices(row: string): PackageChoice[];

    /** The rows of the list, each marked by how its run went ('runState'). */
    protected abstract rows(): ScenarioRow[];

    /** The groups the rows are drawn under, where the list has any. */
    protected groups(_rows: ScenarioRow[]): ScenarioGroup[] | undefined {
        return undefined;
    }

    /** Draw the page of the row selected, or what to say in its place. */
    protected abstract showSelected(): void;

    /** Ask the daemon for the run of 'row' as it is set: marked running, and on screen as such, already. */
    protected abstract ask(row: string): void;

    /** "Save": the run on screen, saved through "Save to ...". */
    protected abstract save(): void;

    /** What else "the button that runs it" takes from the toolbar, besides the field: the remesh, say. */
    protected typed(_row: string): void {}

    /** What else a run asked afresh lets go of, before it is drawn as running: what was drawn of the last one. */
    protected beforeRun(_row: string, _key: string): void {}

    /** What else an answer of 'key' lets go of: what was drawn of the run it replaces. */
    protected answeredRun(_row: string, _key: string): void {}

    /** What else is asked of the row on screen once it is set to its run, or its run answers. */
    protected follow(_row: string): void {}

    // ---- Shared ---------------------------------------------------------------

    /** Who 'row' is set to be run by: as chosen or typed, or whoever runs it unasked. */
    protected valueOf(row: string): string {
        return this.chosen.get(row) ?? unaskedChoice(this.choices(row))?.value ?? '';
    }

    /** What to ask the daemon to run 'row' with: undefined while that is whoever runs it unasked. */
    protected override(row: string): string | undefined {
        const unasked = unaskedChoice(this.choices(row));
        const value = this.valueOf(row);
        return unasked?.configured && value === unasked.value ? undefined : value || undefined;
    }

    /** Which run of 'row' it is set to: the row and who runs it - and, where a pane says so, what else. */
    protected runKey(row: string): string {
        return `${row}\u0000${this.override(row) ?? ''}`;
    }

    /** What is known of the run 'row' is set to. */
    protected runState(row: string): State | undefined {
        return this.runs.get(this.runKey(row));
    }

    /** Whether 'row' has been asked for as it is set to be run, and its answer is kept or awaited. */
    protected hasRun(row: string): boolean {
        return this.runs.has(this.runKey(row));
    }

    /**
     * The tab came on screen, or a row was selected, or set to another run: run
     * the one selected, unless it has run or is running already.
     */
    public start(): void {
        if (!this.isRun(this.selected)) {
            return;
        }
        if (!this.hasRun(this.selected)) {
            this.run(this.selected);
        }
        this.follow(this.selected);
    }

    /** Select a row by name, as clicking it does; false where the list holds none of that name, or is not in yet. */
    public open(row: string): boolean {
        if (!this.rows().some((each) => each.name === row)) {
            return false;
        }
        if (row !== this.selected) {
            this.select(row);
        }
        return true;
    }

    protected select(row: string): void {
        this.selected = row;
        this.drawList();
        this.showSelected();
        this.start();
    }

    /** A name was chosen or typed into the field: run the row on screen with it, unless it has been. */
    protected choose(value: string): void {
        if (!this.isRun(this.selected)) {
            return;
        }
        this.chosen.set(this.selected, value);
        this.drawList();
        this.showSelected();
        this.start();
    }

    /** The button: the row on screen, afresh, as the toolbar says - a name typed and not entered included. */
    protected afresh(): void {
        if (!this.isRun(this.selected)) {
            return;
        }
        const typed = this.picker.value;
        if (typed !== '') {
            this.chosen.set(this.selected, typed);
        }
        this.typed(this.selected);
        this.run(this.selected);
    }

    /** Run 'row' as it is set: marked running, drawn so, and asked for. */
    protected run(row: string): void {
        if (!this.isRun(row)) {
            return;
        }
        const key = this.runKey(row);
        this.stoppedRuns.delete(key);
        this.runs.set(key, { state: 'running' } as State);
        this.beforeRun(row, key);
        this.drawList();
        if (row === this.selected) {
            this.showSelected();
        }
        this.ask(row);
    }

    /** What came of the run 'key' of 'row': kept, and drawn where 'row' is on screen. */
    protected answer(row: string, key: string, state: State): void {
        this.runs.set(key, state);
        this.answeredRun(row, key);
        this.drawList();
        if (row === this.selected) {
            this.follow(row);
            this.showSelected();
        }
    }

    /**
     * The run 'key' of 'row' taken back before it was answered - the panel
     * moved on, or a newer request took its place (review D2): no longer said
     * to be running, nothing of it kept, and its page says so and which button
     * runs it again. Not run again by itself: the reader chose something else.
     * False where it was not running, which leaves everything as it was.
     */
    protected forgetRun(row: string, key: string): boolean {
        if (this.runs.get(key)?.state !== 'running') {
            return false;
        }
        this.runs.delete(key);
        this.stoppedRuns.add(key);
        this.drawList();
        if (row === this.selected) {
            this.showSelected();
        }
        return true;
    }

    /** Whether the run 'row' is set to was taken back before it was answered, and has not been run since. */
    protected wasStopped(row: string): boolean {
        return this.stoppedRuns.has(this.runKey(row));
    }

    protected drawList(): void {
        const rows = this.rows();
        this.list.draw(rows, this.listed(), this.groups(rows));
    }

    /** The row of the list the page on screen is of: the one selected - or one under it, where a pane lists such. */
    protected listed(): string | undefined {
        return this.selected;
    }

    /** Nothing listed: the list, and the toolbar over the page, put away. */
    protected clearList(): void {
        this.list.draw([], undefined);
        this.list.element.hidden = true;
        this.toolbar.hidden = true;
    }

    /** The toolbar's field and buttons for the run 'row' is set to: what "Save" says, as 'says' says it. */
    protected drawActions(row: string, says: SaveSays): void {
        this.toolbar.hidden = false;
        this.picker.set(this.valueOf(row), this.choices(row));
        const state = this.runState(row)?.state;
        this.runButton.disabled = state === 'running';
        // What there is to save: a run that ended with an answer.
        this.saveButton.disabled = state !== 'done';
        this.saveButton.title = state === 'done' ? says.save : says.nothingYet;
    }
}
