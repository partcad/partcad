//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The list down the left of a tab that runs what an object declares: the
// Multibody tab's simulations, and each Analysis tab's scenarios.
//
// Both are the same thing - a name per entry of a section, in the order the
// section declares them, one of them selected, and before each name a mark
// saying how its last run went - so both are this one widget, laid out and
// drawn like the Build tab's list ('build-item'), and driven from the keyboard
// as a listbox is. What differs is what a run is and what decides its verdict,
// which stay with each pane: this only draws the verdict it is handed, under
// the pane's own class names ('simulation-mark', 'cae-mark', ...), so that each
// pane's rows are still told apart by what they are of.
//
// A row is told apart by the 'name' the tab gives it, which is not always what
// it says ('label').
//

import { el, empty } from './dom';

/**
 * How a run went, as far as the list says: not run yet, running, or one of how
 * it came out. 'ran' is a run with nothing to check it against - a simulation
 * with no 'validation:' - which an analysis never is: an analysis that found
 * nothing has passed.
 */
export type VerdictState = 'unrun' | 'running' | 'passed' | 'failed' | 'error' | 'ran';

/** A verdict as a row shows it: the symbol before the name, and what it means, for its tooltip. */
export interface Verdict {
    state: VerdictState;
    mark: string;
    label: string;
}

/** One row: what the section declares it under, what it says it is, and how its last run went. */
export interface ScenarioRow {
    /** What the row is selected and focused by, and what 'onSelect' is handed. */
    name: string;
    /**
     * What the row says, where that is not its name: a revision by the first
     * eight characters of its commit id, on the Revisions tab, which two
     * commits can share - the full id is the name.
     */
    label?: string;
    desc?: string | null;
    verdict: Verdict;
    /**
     * A few words after the name, each a chip: how a revision changed an
     * object, on the Revisions tab, which lists commits with this widget.
     */
    chips?: string[];
    /** The row it is a part of, and is drawn indented under: a point of a sweep, under its scenario. */
    under?: string;
}

export class ScenarioList {
    /** The column the list is drawn in, which the pane puts down its left. */
    public readonly element: HTMLElement;
    private readonly items: HTMLElement;
    /** Every row, in the order drawn: what the arrow keys walk. */
    private reachable: { element: HTMLElement; row: string }[] = [];

    /**
     * 'prefix' is the pane's own: the column is '<prefix>-list', a row
     * 'build-item <prefix>-item', its mark '<prefix>-mark <prefix>-<state>'.
     * 'onSelect' is a click on a row, or Enter, Space or an arrow key on one.
     */
    constructor(
        private readonly prefix: string,
        private readonly onSelect: (name: string) => void,
    ) {
        this.element = el('div', `${prefix}-list`);
        this.items = el('div', `${prefix}-items`);
        this.items.setAttribute('role', 'listbox');
        this.element.append(this.items);
    }

    /** Draw the rows again, with 'selected' marked as the one on screen. */
    public draw(rows: ScenarioRow[], selected: string | undefined): void {
        // Drawing again replaces the rows, and the focus with them: a run
        // answering, or Enter on a row, would otherwise drop it on the page
        // and the user would have to Tab back into the list.
        const focused = this.focused();
        empty(this.items);
        this.reachable = [];
        for (const entry of rows) {
            this.items.appendChild(this.row(entry, selected));
        }
        if (focused !== undefined) {
            this.focus(focused);
        }
    }

    /** One row: its mark, its name, its chips. */
    private row(entry: ScenarioRow, selected: string | undefined): HTMLElement {
        const row = el('div', `build-item ${this.prefix}-item`);
        row.setAttribute('role', 'option');
        row.tabIndex = 0;
        row.dataset.name = entry.name;
        row.classList.toggle('scenario-under', entry.under !== undefined);
        const isSelected = entry.name === selected;
        row.classList.toggle('selected', isSelected);
        row.setAttribute('aria-selected', String(isSelected));
        // The verdict, before the name, in its colour: an empty slot of the
        // same width for one not run yet, so that the names stay in a column.
        const mark = el('span', `${this.prefix}-mark ${this.prefix}-${entry.verdict.state}`, entry.verdict.mark);
        mark.title = entry.verdict.label;
        row.appendChild(mark);
        const label = entry.label ?? entry.name;
        row.appendChild(el('span', 'build-title', label));
        if (entry.chips !== undefined && entry.chips.length > 0) {
            const chips = row.appendChild(el('span', `scenario-chips ${this.prefix}-chips`));
            for (const word of entry.chips) {
                chips.appendChild(el('span', 'scenario-chip', word));
            }
        }
        row.title = entry.desc?.trim() ? `${label}: ${entry.desc.trim()}` : label;
        row.addEventListener('click', () => this.onSelect(entry.name));
        row.addEventListener('keydown', (event: KeyboardEvent) => this.onKey(event, entry.name));
        this.reachable.push({ element: row, row: entry.name });
        return row;
    }

    /**
     * Enter or Space selects a row; the arrow keys move through them, as a
     * listbox's do: a row moved to is selected.
     */
    private onKey(event: KeyboardEvent, row: string): void {
        if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            this.onSelect(row);
            return;
        }
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') {
            return;
        }
        event.preventDefault();
        const index = this.reachable.findIndex((item) => item.row === row);
        const next = this.reachable[index + (event.key === 'ArrowDown' ? 1 : -1)];
        if (next === undefined) {
            return;
        }
        // Selecting draws the list again, so the row to focus is looked up
        // afterwards rather than kept from before.
        this.onSelect(next.row);
        this.focus(next.row);
    }

    /** The row that has the focus, if one does. */
    private focused(): string | undefined {
        const active = typeof document === 'undefined' ? null : document.activeElement;
        return this.reachable.find((candidate) => candidate.element === active)?.row;
    }

    /** Focus a row, looked up by what it is drawn for rather than by a selector it would have to escape. */
    private focus(row: string): void {
        this.reachable.find((candidate) => candidate.row === row)?.element.focus?.();
    }
}

/**
 * Which entry a list opens on: the one asked for from outside the panel, when
 * the section declares it, and otherwise the first - which is what opening the
 * tab by hand selects.
 */
export function firstSelected(names: string[], requested: string | undefined): string | undefined {
    return requested !== undefined && names.includes(requested) ? requested : names[0];
}
