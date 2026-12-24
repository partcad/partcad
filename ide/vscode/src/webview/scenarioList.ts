//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The list down the left of a tab that runs what an object declares: the
// Dynamics tab's simulations, and each Analysis tab's scenarios.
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
// A tab that lists more than one section - the FEA tab, whose scenarios are
// its part's static, dynamic and thermal ones - hands the list its groups as
// well, and the list is then a tree: a heading per section, which folds its
// rows away and opens them again, and the rows under it, driven from the
// keyboard as a tree is (the arrows walk what is open; Left folds a heading,
// or goes up to it from a row; Right opens one). Each section keeps its own
// names, so a row is told apart by the 'name' the tab gives it, which is not
// what it says ('label').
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
    /** The 'id' of the group the row is drawn under, when the list is drawn with groups. */
    group?: string;
    /** The row it is a part of, and is drawn indented under: a point of a sweep, under its scenario. */
    under?: string;
}

/**
 * A heading the rows are drawn under: a section of what the object declares,
 * on a tab that lists more than one ('draw').
 */
export interface ScenarioGroup {
    /** What a row names in its 'group'. */
    id: string;
    label: string;
    /** What the heading's tooltip says it is. */
    desc?: string;
}

export class ScenarioList {
    /** The column the list is drawn in, which the pane puts down its left. */
    public readonly element: HTMLElement;
    private readonly items: HTMLElement;
    private rows: ScenarioRow[] = [];
    /**
     * The groups folded away, by id: the reader's to choose, and kept from one
     * drawing to the next - and from one object to the next, as a tree in an
     * editor keeps what was folded.
     */
    private readonly folded = new Set<string>();
    /** Every heading and row the reader can reach, in the order drawn: what the arrow keys walk. */
    private reachable: { element: HTMLElement; group?: string; row?: string }[] = [];
    /** What the list was last drawn with, so that folding or opening a group can draw it again. */
    private drawn: { selected: string | undefined; groups: ScenarioGroup[] | undefined } = {
        selected: undefined,
        groups: undefined,
    };

    /**
     * 'prefix' is the pane's own: the column is '<prefix>-list', a row
     * 'build-item <prefix>-item', its mark '<prefix>-mark <prefix>-<state>', a
     * group's heading 'scenario-group <prefix>-group'. 'onSelect' is a click on
     * a row, or Enter, Space or an arrow key on one.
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

    /**
     * Draw the rows again, with 'selected' marked as the one on screen - under
     * a heading per group, in the order 'groups' gives them, when there are
     * groups. A row newly selected opens its group if it was folded: what is
     * put on screen is not hidden in the list. Folding that group away again is
     * the reader's to do, and drawing again - a run answering - keeps it folded.
     */
    public draw(rows: ScenarioRow[], selected: string | undefined, groups?: ScenarioGroup[]): void {
        const reveal = selected !== this.drawn.selected;
        this.rows = rows;
        this.drawn = { selected, groups };
        // Drawing again replaces the rows, and the focus with them: a run
        // answering, or Enter on a row, would otherwise drop it on the page
        // and the user would have to Tab back into the list.
        const focused = this.focused();
        empty(this.items);
        this.reachable = [];
        if (groups === undefined || groups.length === 0) {
            this.items.setAttribute('role', 'listbox');
            for (const entry of rows) {
                this.items.appendChild(this.row(entry, selected, 'option'));
            }
        } else {
            this.items.setAttribute('role', 'tree');
            const held = rows.find((entry) => entry.name === selected)?.group;
            if (reveal && held !== undefined) {
                this.folded.delete(held);
            }
            for (const group of groups) {
                this.items.appendChild(this.heading(group, rows.filter((entry) => entry.group === group.id).length));
                const under = el('div', `scenario-group-rows ${this.prefix}-group-rows`);
                under.setAttribute('role', 'group');
                under.hidden = this.folded.has(group.id);
                for (const entry of rows.filter((candidate) => candidate.group === group.id)) {
                    under.appendChild(this.row(entry, selected, 'treeitem', under.hidden));
                }
                this.items.appendChild(under);
            }
        }
        if (focused !== undefined) {
            this.focus(focused);
        }
    }

    /** One row: its mark, its name, its chips. */
    private row(entry: ScenarioRow, selected: string | undefined, role: string, hidden = false): HTMLElement {
        const row = el('div', `build-item ${this.prefix}-item`);
        row.setAttribute('role', role);
        row.tabIndex = 0;
        row.dataset.name = entry.name;
        if (role === 'treeitem') {
            row.classList.add('scenario-grouped');
            row.setAttribute('aria-level', '2');
        }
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
        row.addEventListener('keydown', (event: KeyboardEvent) => this.onKey(event, { row: entry.name }));
        if (!hidden) {
            this.reachable.push({ element: row, group: entry.group, row: entry.name });
        }
        return row;
    }

    /** A group's heading: the arrow saying whether it is open, its name, and how many rows are under it. */
    private heading(group: ScenarioGroup, count: number): HTMLElement {
        const open = !this.folded.has(group.id);
        const heading = el('div', `scenario-group ${this.prefix}-group`);
        heading.setAttribute('role', 'treeitem');
        heading.setAttribute('aria-level', '1');
        heading.setAttribute('aria-expanded', String(open));
        heading.tabIndex = 0;
        heading.dataset.group = group.id;
        heading.appendChild(el('span', 'scenario-twisty', open ? '▾' : '▸'));
        heading.appendChild(el('span', 'build-title', group.label));
        heading.appendChild(el('span', 'scenario-count', String(count)));
        heading.title = group.desc ? `${group.label}: ${group.desc}` : group.label;
        heading.addEventListener('click', () => this.fold(group.id, open));
        heading.addEventListener('keydown', (event: KeyboardEvent) => this.onKey(event, { group: group.id }));
        this.reachable.push({ element: heading, group: group.id });
        return heading;
    }

    /** Fold a group away, or open it again, and keep the focus on its heading. */
    private fold(group: string, fold: boolean): void {
        if (fold) {
            this.folded.add(group);
        } else {
            this.folded.delete(group);
        }
        this.draw(this.rows, this.drawn.selected, this.drawn.groups);
        this.focus({ group });
    }

    /**
     * Enter or Space selects a row, or folds or opens a heading; the arrow keys
     * move through what is open, as a listbox's - or a tree's - do: a row moved
     * to is selected, a heading only focused. Left from a row goes up to its
     * heading; Left on a heading folds it, Right opens it.
     */
    private onKey(event: KeyboardEvent, at: { group?: string; row?: string }): void {
        if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            if (at.row !== undefined) {
                this.onSelect(at.row);
            } else if (at.group !== undefined) {
                this.fold(at.group, !this.folded.has(at.group));
            }
            return;
        }
        if (at.group !== undefined && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) {
            event.preventDefault();
            const open = !this.folded.has(at.group);
            if (event.key === 'ArrowLeft' && open) {
                this.fold(at.group, true);
            } else if (event.key === 'ArrowRight' && !open) {
                this.fold(at.group, false);
            }
            return;
        }
        if (at.row !== undefined && event.key === 'ArrowLeft') {
            const group = this.rows.find((entry) => entry.name === at.row)?.group;
            if (group !== undefined) {
                event.preventDefault();
                this.focus({ group });
            }
            return;
        }
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') {
            return;
        }
        event.preventDefault();
        const index = this.reachable.findIndex((item) =>
            at.row !== undefined ? item.row === at.row : item.row === undefined && item.group === at.group,
        );
        const next = this.reachable[index + (event.key === 'ArrowDown' ? 1 : -1)];
        if (next === undefined) {
            return;
        }
        if (next.row !== undefined) {
            // Selecting draws the list again, so the row to focus is looked up
            // afterwards rather than kept from before.
            this.onSelect(next.row);
            this.focus({ row: next.row });
        } else {
            this.focus({ group: next.group });
        }
    }

    /** The heading or row that has the focus, if one does. */
    private focused(): { group?: string; row?: string } | undefined {
        const active = typeof document === 'undefined' ? null : document.activeElement;
        const item = this.reachable.find((candidate) => candidate.element === active);
        return item === undefined ? undefined : item.row !== undefined ? { row: item.row } : { group: item.group };
    }

    /** Focus a row or a heading, looked up by what it is drawn for rather than by a selector it would have to escape. */
    private focus(at: { group?: string; row?: string }): void {
        const item = this.reachable.find((candidate) =>
            at.row !== undefined
                ? candidate.row === at.row
                : candidate.row === undefined && candidate.group === at.group,
        );
        item?.element.focus?.();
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
