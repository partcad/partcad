//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What the Analysis tabs draw on a result besides its colours: where each
// boundary condition is, and where each finding is about.
//
// Both are the daemon's answer, and only what it says. A condition is drawn
// where 'boundary' says it lands - each record a port of the part, its
// location a point and an axis in PartCAD's frame (millimetres, Z up), the
// role that matched it under its own key: 'fix', 'load' (newtons, with the
// vector as 'force' where the part gave one, and pulling straight down where
// it gave a magnitude), 'temperature', 'heat',
// 'convection', 'flow', 'speed', 'outlet'. A finding is pinned where it says it is: 'at', the
// point PartCAD's verdicts write ('cae_support.verdict'), and nowhere for a
// finding whose 'where' is only words - a label is not a place, and a pin
// guessed from one would be a place nobody said. A limit of the result that
// says where its peak is ('at') is pinned too, unless a finding pins the same
// point already.
//
// This module is the data and the words; 'cae.ts' draws them. Kept apart from
// three.js so that what is drawn where is tested as data.
//

import { CaeFinding } from './messages';

/** A point or a direction, in PartCAD's frame. */
export type Point = [number, number, number];

/** What a mark is of, which is how it is drawn and in which colour. */
export type MarkKind = 'fix' | 'load' | 'temperature' | 'heat' | 'convection' | 'flow' | 'outlet' | 'finding' | 'peak';

export interface Mark {
    kind: MarkKind;
    /** Where it is, in PartCAD's frame and millimetres. */
    at: Point;
    /**
     * Which way it points, a unit vector in PartCAD's frame: a load's arrow
     * points the way the force pulls; a fixture, a temperature and the rest
     * stand on the port's axis.
     */
    direction?: Point;
    /** What the list beside the model calls it: 'root: fixed', 'tip: 100 N'. */
    label: string;
    /** For a finding: its severity, which is its colour. */
    severity?: string;
    /** For a pin: its number, as the findings list says it. */
    number?: number;
}

/** The colour each kind of mark is drawn in, as CSS and as three takes it. */
export const MARK_COLORS: Record<MarkKind, number> = {
    fix: 0x2f6fd6,
    load: 0xd6342f,
    temperature: 0xe08a1e,
    heat: 0xe0541e,
    convection: 0x1e9ee0,
    flow: 0xd6342f,
    outlet: 0x2fa84f,
    finding: 0xe0b01e,
    peak: 0x8e44ad,
};

/** A finding's pin, by its severity: an error red, a warning amber, the rest grey. */
export function pinColor(severity: string | undefined): number {
    switch ((severity ?? '').toLowerCase()) {
        case 'error':
        case 'critical':
            return 0xd6342f;
        case 'warning':
            return 0xe0b01e;
        default:
            return 0x8a8a8a;
    }
}

/** A colour as CSS takes it. */
export function cssColor(color: number): string {
    return `#${color.toString(16).padStart(6, '0')}`;
}

/** At most this many marks of each list are drawn: a result is read, and a forest of arrows hides it. */
export const MAX_MARKS = 64;

function finite(value: unknown): value is number {
    return typeof value === 'number' && Number.isFinite(value);
}

function point(value: unknown): Point | undefined {
    if (!Array.isArray(value) || value.length !== 3 || !value.every(finite)) {
        return undefined;
    }
    return [value[0], value[1], value[2]];
}

function unit(vector: Point): Point | undefined {
    const length = Math.hypot(...vector);
    if (!(length > 0)) {
        return undefined;
    }
    return [vector[0] / length, vector[1] / length, vector[2] / length];
}

/** A number as a label says it: four figures, and no trailing zeros. */
export function figures(value: number): string {
    if (value === 0) {
        return '0';
    }
    return String(Number(value.toPrecision(4)));
}

/**
 * What a port is called in the list: its interface's label, as the scenario
 * names it, and the instance where it is one of several - the port's own name
 * only where there is no label.
 */
function portName(record: Record<string, unknown>): string {
    const text = (key: string): string => (typeof record[key] === 'string' ? (record[key] as string) : '');
    const label = text('interface_label') || text('port');
    const instance = text('instance');
    if (label && instance && instance !== label) {
        return `${label} ${instance}`;
    }
    return label || instance || 'a port';
}

/**
 * The marks of an analysis's boundary conditions: one per role that lands on
 * a port, where the port is. A record that says no place, or a role that is
 * not set ('fix: false', 'load: 0'), draws nothing.
 */
export function conditionMarks(boundary: unknown, analysis?: string): Mark[] {
    if (!Array.isArray(boundary)) {
        return [];
    }
    const marks: Mark[] = [];
    for (const each of boundary) {
        if (marks.length >= MAX_MARKS) {
            break;
        }
        if (typeof each !== 'object' || each === null) {
            continue;
        }
        const record = each as Record<string, unknown>;
        const location = Array.isArray(record.location) ? record.location : undefined;
        const at = point(location?.[0]);
        if (at === undefined) {
            continue;
        }
        const axis = unit(point(location?.[1]) ?? [0, 0, 1]) ?? [0, 0, 1];
        const name = portName(record);
        if (record.fix === true) {
            marks.push({ kind: 'fix', at, direction: axis, label: `${name}: fixed` });
        }
        if (record.outlet === true) {
            marks.push({ kind: 'outlet', at, direction: axis, label: `${name}: outlet` });
        }
        const force = point(record.force);
        const load = record.load;
        if ((finite(load) && load !== 0) || (force !== undefined && unit(force) !== undefined)) {
            // The way it pulls, as the daemon says it is drawn ('direction',
            // 'partcad.cae.with_direction'): the vector the part gave, a
            // magnitude straight down as every implementation applies one, and
            // a flow's drive along the inward normal of the part's surface at
            // its inlet, worked out from the geometry (review D7). A daemon
            // from before says none: the vector, or straight down - and for a
            // flow's drive no direction at all, rather than a guess.
            const said = unit(point(record.direction) ?? [0, 0, 0]);
            const vector = force !== undefined ? unit(force) : undefined;
            const newtons = force !== undefined ? Math.hypot(...force) : Math.abs(load as number);
            const direction: Point | undefined =
                said ?? vector ?? (analysis === 'cfd' ? undefined : finite(load) && load < 0 ? [0, 0, 1] : [0, 0, -1]);
            marks.push({ kind: 'load', at, direction, label: `${name}: ${figures(newtons)} N` });
        }
        // How much comes in at an inlet, or how fast, where no force pushes it.
        for (const [key, unit_] of [
            ['flow', 'm³/s'],
            ['speed', 'm/s'],
        ] as const) {
            const value = record[key];
            if (finite(value)) {
                marks.push({ kind: 'flow', at, direction: axis, label: `${name}: ${figures(value)} ${unit_} in` });
            }
        }
        for (const [key, words] of [
            ['temperature', (v: number) => `held at ${figures(v)} °C`],
            ['heat', (v: number) => `${figures(v)} W in`],
            ['convection', (v: number) => `cooled at ${figures(v)} W/(m²·K)`],
        ] as const) {
            const value = record[key];
            if (finite(value)) {
                marks.push({ kind: key, at, direction: axis, label: `${name}: ${words(value)}` });
            }
        }
    }
    return marks;
}

/** Two points closer than this, in millimetres, are one place. */
const SAME_PLACE = 1e-6;

function samePlace(a: Point, b: Point): boolean {
    return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) <= SAME_PLACE;
}

/** What a quantity is called, as two spellings of it are compared: 'von Mises stress' and 'Von Mises Stress' are one. */
function quantityOf(value: unknown): string | undefined {
    return typeof value === 'string' && value.trim() !== '' ? value.trim().toLowerCase() : undefined;
}

/**
 * Where the result's limit on 'quantity' says its peak is: the first such
 * limit that says one, or undefined.
 */
function peakOf(quantity: string | undefined, limits: unknown): Point | undefined {
    if (quantity === undefined || !Array.isArray(limits)) {
        return undefined;
    }
    for (const each of limits) {
        if (typeof each === 'object' && each !== null) {
            const limit = each as Record<string, unknown>;
            const at = point(limit.at);
            if (at !== undefined && quantityOf(limit.quantity) === quantity) {
                return at;
            }
        }
    }
    return undefined;
}

/**
 * The pins of the findings that say where they are ('at'), numbered in the
 * order the findings are listed - the number the list puts beside each - and
 * of the result's limits that say where their peak is, where no finding is
 * pinned there already.
 *
 * A finding about a peak that says no place of its own - it says its 'peak'
 * and the 'quantity' it is of, as every solver package's verdict on a stress,
 * a displacement or a temperature does ('cae_support.verdict') - is pinned
 * where the result's limit on that quantity says the peak is: there is one
 * peak of a quantity, and the record says where (review D1). Never from the
 * words of its 'where'.
 */
export function findingMarks(findings: CaeFinding[], limits?: unknown): Mark[] {
    const marks: Mark[] = [];
    findings.forEach((finding, index) => {
        const at =
            point(finding.at) ?? (finite(finding.peak) ? peakOf(quantityOf(finding.quantity), limits) : undefined);
        if (at === undefined || marks.length >= MAX_MARKS) {
            return;
        }
        marks.push({
            kind: 'finding',
            at,
            label: String(finding.message ?? ''),
            severity: typeof finding.severity === 'string' ? finding.severity : undefined,
            number: index + 1,
        });
    });
    if (Array.isArray(limits)) {
        for (const each of limits) {
            if (marks.length >= MAX_MARKS || typeof each !== 'object' || each === null) {
                continue;
            }
            const limit = each as Record<string, unknown>;
            const at = point(limit.at);
            if (at === undefined || marks.some((mark) => samePlace(mark.at, at))) {
                continue;
            }
            const what = String(limit.quantity || limit.field || 'peak');
            const peak = finite(limit.peak)
                ? ` ${figures(limit.peak)}${limit.unit ? ` ${String(limit.unit)}` : ''}`
                : '';
            marks.push({ kind: 'peak', at, label: `${what}: peak${peak}` });
        }
    }
    return marks;
}
