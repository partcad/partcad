//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What each criterion of a scenario decided by, on the values it decided by:
// the state a run ended in, a line of JSON a row, green where every criterion
// that read it holds and red where one that does not did (section 5.4 of
// docs/design/analysis-framework.md) - and the same of its bodies, which the 3D
// view colours.
//
// PartCAD says of each criterion what it read, as paths ('CriterionData.reads',
// "after.bodies.block.pos[2]", written by 'partcad.validation.path_text'); a path
// covers everything under it, and one row can hold several of them (a vector is
// one line). Nothing is evaluated here.
//

import { el } from './dom';
import { CriterionData } from './messages';

/** What the criteria that read a value came to: all hold, one does not, or none read it. */
export type Judged = 'holds' | 'fails' | undefined;

/** A path as its steps: 'after.bodies["base/leg.1"].pos[2]' is after, bodies, base/leg.1, pos, 2. */
export function pathSteps(path: string): string[] {
    const steps: string[] = [];
    const step = /\[("(?:[^"\\]|\\.)*"|\d+)\]|([^.[\]]+)/g;
    for (let found = step.exec(path); found !== null; found = step.exec(path)) {
        steps.push(found[2] ?? (found[1].startsWith('"') ? (JSON.parse(found[1]) as string) : found[1]));
    }
    return steps;
}

/** Whether 'path' is 'under' or something in it. */
function within(path: string[], under: string[]): boolean {
    return under.length <= path.length && under.every((step, index) => path[index] === step);
}

/** Whether a criterion that read 'read' read what is at 'at' - 'at' itself, what holds it, or something in it. */
function touches(read: string[], at: string[]): boolean {
    return within(at, read) || within(read, at);
}

/** What 'criteria' came to of what is at 'at': see 'Judged'. 'reads' says whether a read counts. */
function judge(
    criteria: readonly CriterionData[],
    at: string[],
    reads: (read: string[], at: string[]) => boolean,
): Judged {
    const readers = criteria.filter((criterion) => (criterion.reads ?? []).some((read) => reads(pathSteps(read), at)));
    return readers.length === 0 ? undefined : readers.every((criterion) => criterion.holds) ? 'holds' : 'fails';
}

/** What the criteria came to of the measurements 'names': read by their names, or out of 'measurements'. */
export function judgeMeasured(criteria: readonly CriterionData[], names: readonly string[]): Judged {
    return judge(criteria, [...names], (read) => {
        const at = read[0] === 'measurements' ? read.slice(1) : read;
        return at.length === 0 || names.includes(at[0]);
    });
}

/** The names a run's readings have of the state: what a body or a joint may have been read out of. */
const READINGS = ['before', 'after'];

/** The steps of a path past the reading it is in - "before", "after", "result.samples[3]" - or undefined for no reading. */
function inReading(steps: string[]): string[] | undefined {
    if (READINGS.includes(steps[0])) {
        return steps.slice(1);
    }
    if (steps[0] === 'result' && READINGS.includes(steps[1] ?? '')) {
        return steps.slice(2);
    }
    if (steps[0] === 'result' && steps[1] === 'samples') {
        return steps.slice(3);
    }
    return undefined;
}

/**
 * What the criteria came to of each body named, by its name: read anywhere in a
 * reading - where it was, where it ended, a sample between - and undefined for
 * one no criterion is about. 'joints' says which bodies a joint is between, for
 * a criterion that reads the joint.
 */
export function judgeBodies(
    criteria: readonly CriterionData[],
    bodies: readonly string[],
    joints: Record<string, readonly string[]> = {},
): Map<string, Judged> {
    return new Map(
        bodies.map((body) => [
            body,
            judge(criteria, [body], (read, [name]) => {
                const at = inReading(read);
                if (at === undefined) {
                    return false;
                }
                if (at.length === 0 || (at[0] === 'bodies' && (at.length === 1 || at[1] === name))) {
                    // The whole of a reading, all of its bodies, or this one.
                    return true;
                }
                return at[0] === 'joints' && at.length > 1 && (joints[at[1]] ?? []).includes(name);
            }),
        ]),
    );
}

/** The bodies of a state, by name, that say where they are. */
export function posedBodies(state: unknown): string[] {
    const bodies = (state as { bodies?: Record<string, { pos?: unknown } | null> } | null | undefined)?.bodies;
    if (typeof bodies !== 'object' || bodies === null || Array.isArray(bodies)) {
        return [];
    }
    return Object.keys(bodies).filter((name) => Array.isArray(bodies[name]?.pos));
}

/**
 * The bodies each joint of a state is between, as the loads of its bodies say:
 * each body names, under 'loads', the joints that act on it.
 */
export function jointEnds(state: unknown): Record<string, string[]> {
    const ends: Record<string, string[]> = {};
    const bodies = (state as { bodies?: Record<string, { loads?: unknown } | null> } | null | undefined)?.bodies ?? {};
    for (const [name, body] of Object.entries(bodies)) {
        for (const load of Array.isArray(body?.loads) ? (body.loads as { joint?: unknown }[]) : []) {
            if (typeof load?.joint === 'string' && !(ends[load.joint] ?? []).includes(name)) {
                (ends[load.joint] ??= []).push(name);
            }
        }
    }
    return ends;
}

/**
 * The joints the criteria read that no body's loads name, in the order they are
 * read: which bodies one is between is not known, so it colours none. An engine
 * that reports no loads - Gazebo cannot read them - leaves every joint so.
 */
export function endlessJoints(criteria: readonly CriterionData[], joints: Record<string, readonly string[]>): string[] {
    const found = new Set<string>();
    for (const criterion of criteria) {
        for (const read of criterion.reads ?? []) {
            const at = inReading(pathSteps(read));
            if (at !== undefined && at[0] === 'joints' && at.length > 1 && (joints[at[1]] ?? []).length === 0) {
                found.add(at[1]);
            }
        }
    }
    return [...found];
}

/** How long a line an array of plain values may be put on, at most. */
const INLINE_WIDTH = 100;

/** A value written on a line of its own: a plain one, an empty container, or a short array of plain ones. */
function inline(value: unknown): string | undefined {
    if (typeof value !== 'object' || value === null) {
        return JSON.stringify(value);
    }
    const entries = Array.isArray(value) ? value : Object.keys(value);
    if (entries.length === 0) {
        return Array.isArray(value) ? '[]' : '{}';
    }
    if (Array.isArray(value) && value.every((entry) => typeof entry !== 'object' || entry === null)) {
        const line = `[${value.map((entry) => JSON.stringify(entry)).join(', ')}]`;
        return line.length <= INLINE_WIDTH ? line : undefined;
    }
    return undefined;
}

/** Which of a state's containers are folded away, by path; kept by whoever draws it, so that a redraw keeps them. */
export type Folded = Set<string>;

/** How deep containers start out open: the state, its bodies, and each body, but not what is in one ('loads'). */
const OPEN_DEPTH = 3;

/**
 * A state as rows, each a line of its JSON: coloured by the criteria that read
 * it, and faded where 'chosen' - a criterion - did not. A container's row folds
 * what is in it, and says the worst of it while it is folded.
 */
export function stateRows(
    state: unknown,
    root: string,
    criteria: readonly CriterionData[],
    options: { chosen?: CriterionData; toggled?: Folded; onToggle?: (path: string, open: boolean) => void } = {},
): HTMLElement {
    const view = el('div', 'state-rows');
    view.setAttribute('role', 'tree');
    const toggled = options.toggled ?? new Set<string>();

    const row = (host: HTMLElement, depth: number, text: string, judged: Judged, read: boolean): HTMLElement => {
        const line = el('div', `state-row${judged === undefined ? '' : ` state-${judged}`}`);
        if (options.chosen !== undefined && !read) {
            line.classList.add('state-faded');
        }
        line.style.setProperty('--depth', String(depth));
        line.setAttribute('role', 'treeitem');
        line.appendChild(el('span', 'state-text', text));
        host.appendChild(line);
        return line;
    };

    const draw = (
        host: HTMLElement,
        key: string | undefined,
        value: unknown,
        at: string[],
        comma: string,
        /** Whether what holds it was opened by hand: what is in it is then open too. */
        inside = false,
    ): void => {
        const depth = at.length - 1;
        const label = key === undefined ? '' : `${JSON.stringify(key)}: `;
        const chosen = options.chosen === undefined ? [] : [options.chosen];
        const line = inline(value);
        if (line !== undefined) {
            row(
                host,
                depth,
                `${label}${line}${comma}`,
                judge(criteria, at, touches),
                judge(chosen, at, touches) !== undefined,
            );
            return;
        }
        const list = Array.isArray(value);
        const entries = Object.entries(value as object);
        const path = JSON.stringify(at);
        // As it starts out, unless it was clicked.
        const starts = inside || depth < OPEN_DEPTH;
        const open = toggled.has(path) ? !starts : starts;
        const [begin, end] = list ? ['[', ']'] : ['{', '}'];
        const head = row(
            host,
            depth,
            open ? `${label}${begin}` : `${label}${begin} … ${end}${comma}`,
            // What was read whole, or - folded - the worst of what is in it.
            judge(criteria, at, open ? (read, here) => within(here, read) : touches),
            judge(chosen, at, touches) !== undefined,
        );
        const fold = el('button', 'state-fold', open ? '▾' : '▸');
        fold.type = 'button';
        fold.title = open ? 'Fold it away' : `Show the ${entries.length} in it`;
        fold.setAttribute('aria-expanded', String(open));
        fold.addEventListener('click', () => options.onToggle?.(path, !open));
        head.insertBefore(fold, head.firstChild);
        head.setAttribute('aria-expanded', String(open));
        if (!open) {
            return;
        }
        entries.forEach(([name, entry], index) => {
            const more = index + 1 < entries.length ? ',' : '';
            draw(host, list ? undefined : name, entry, [...at, name], more, depth >= OPEN_DEPTH);
        });
        row(host, depth, `${end}${comma}`, undefined, true).classList.add('state-end');
    };

    draw(view, undefined, state, [root], '');
    return view;
}

/**
 * A scenario's criteria, a row each: whether it holds, its name, what it says
 * and - for one that does not - why. Choosing one singles out what it read, and
 * choosing it again nothing.
 */
export function criteriaRows(
    criteria: readonly CriterionData[],
    chosen: string | undefined,
    onChoose: (name: string | undefined) => void,
): HTMLElement {
    const list = el('div', 'criteria');
    list.setAttribute('role', 'listbox');
    list.setAttribute('aria-label', 'Criteria');
    for (const criterion of criteria) {
        const on = criterion.name === chosen;
        const row = el('button', `criterion ${criterion.holds ? 'criterion-holds' : 'criterion-fails'}`);
        row.type = 'button';
        row.dataset.criterion = criterion.name;
        row.classList.toggle('current', on);
        row.setAttribute('role', 'option');
        row.setAttribute('aria-selected', String(on));
        row.title = on ? 'Show all of it again' : 'Single out what this one read';
        const mark = el('span', 'criterion-mark', criterion.holds ? '✓' : '✗');
        mark.setAttribute('role', 'img');
        mark.setAttribute('aria-label', criterion.holds ? 'Holds' : 'Does not hold');
        row.appendChild(mark);
        if (criterion.name !== '' && !/^\d+$/.test(criterion.name)) {
            row.appendChild(el('span', 'criterion-name', criterion.name));
        }
        row.appendChild(el('code', 'criterion-text', oneLine(criterion.expression)));
        if (criterion.written !== undefined && oneLine(criterion.written) !== oneLine(criterion.expression)) {
            row.appendChild(el('span', 'criterion-written', `written: ${oneLine(criterion.written)}`));
        }
        if (criterion.problem) {
            row.appendChild(el('span', 'criterion-problem', criterion.problem));
        }
        row.addEventListener('click', () => onChoose(on ? undefined : criterion.name));
        list.appendChild(row);
    }
    return list;
}

/** An expression on one line, as the command line prints it. */
function oneLine(text: string): string {
    return text.trim().replace(/\s+/g, ' ');
}
