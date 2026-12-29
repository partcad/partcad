//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The legend of an analysis (docs/design/export-and-render.md, 5.1) beside its
// model on the Analysis tabs: what it is of, the verdict, the material, the
// findings no row above says - and the colour bar the model is coloured by,
// with its ends, the step or mode, the deformation and the limit marked.
//
// Nothing of it is composed here. The rows are the daemon's ('legend', composed
// by 'operations.result_legend' as a picture's are), and what is said beside
// the bar is the drawing process's ('bar', 'scale_said.said', in the words a
// picture says it in): a tab and 'pc cae render' of one run say the same. What
// this draws that a picture draws too is the ramp, PartCAD's own
// ('cae_support._RAMP'), which a test holds this copy to.
//

import { el } from './dom';
import { CaeData } from './messages';

/** PartCAD's ramp, from the low end to the high: 'cae_support._RAMP', each channel nought to one. */
export const RAMP: readonly (readonly [number, number, number])[] = [
    [0.23, 0.3, 0.75],
    [0.3, 0.65, 0.9],
    [0.45, 0.85, 0.55],
    [0.98, 0.85, 0.25],
    [0.9, 0.35, 0.15],
];

/** The ramp as CSS draws it, low on the left: its stops evenly spaced, as 'colours_for' spaces them. */
export function rampGradient(): string {
    const stops = RAMP.map((rgb, index) => {
        const [r, g, b] = rgb.map((channel) => Math.round(channel * 255));
        return `rgb(${r}, ${g}, ${b}) ${(index * 100) / (RAMP.length - 1)}%`;
    });
    return `linear-gradient(to right, ${stops.join(', ')})`;
}

/** One row of a legend, as the daemon composes it: its words, and what they are ('passed', 'failed', 'title', ...). */
export interface LegendRow {
    text: string;
    role?: string;
}

/** What is said beside the colour bar: its two ends, where its limit is marked (nought to one), the rows above it. */
export interface LegendBar {
    ends?: string[] | null;
    mark?: number | null;
    rows?: LegendRow[];
}

/** The rows of a list the daemon sent, each with words; anything else left out. */
function rowsOf(value: unknown): LegendRow[] {
    if (!Array.isArray(value)) {
        return [];
    }
    return value
        .filter((row) => typeof row === 'object' && row !== null && typeof (row as LegendRow).text === 'string')
        .map((row) => ({ text: (row as LegendRow).text, role: String((row as LegendRow).role ?? 'line') }));
}

/** A role as a class can say it: letters alone. */
function roleClass(role: string | undefined): string {
    return `cae-legend-${(role ?? 'line').replace(/[^a-z]/gi, '') || 'line'}`;
}

/**
 * Draw the legend of 'data' into 'host': its rows, and the colour bar where
 * the model is one PartCAD coloured. Answers whether it drew anything - an
 * answer from a daemon that sends no legend draws none.
 */
export function drawLegend(host: HTMLElement, data: CaeData): boolean {
    const rows = rowsOf(data.legend);
    const bar = (data.bar ?? null) as LegendBar | null;
    if (rows.length === 0 && bar === null) {
        return false;
    }
    const legend = el('div', 'cae-legend');
    for (const row of rows) {
        legend.appendChild(el('div', `cae-legend-row ${roleClass(row.role)}`, row.text));
    }
    if (bar !== null) {
        for (const row of rowsOf(bar.rows)) {
            legend.appendChild(el('div', `cae-legend-row ${roleClass(row.role)}`, row.text));
        }
        const ends = Array.isArray(bar.ends) && bar.ends.length === 2 ? bar.ends.map(String) : null;
        const strip = el('div', 'cae-legend-bar');
        strip.style.background = rampGradient();
        const mark = typeof bar.mark === 'number' && bar.mark >= 0 && bar.mark <= 1 ? bar.mark : null;
        if (mark !== null) {
            // The limit, across the bar where it falls: what the row above it names.
            const marker = el('div', 'cae-legend-mark');
            marker.style.left = `${(mark * 100).toFixed(2)}%`;
            strip.appendChild(marker);
        }
        legend.appendChild(strip);
        if (ends !== null) {
            const under = el('div', 'cae-legend-ends');
            under.appendChild(el('span', 'cae-legend-low', ends[0]));
            under.appendChild(el('span', 'cae-legend-high', ends[1]));
            legend.appendChild(under);
        }
    }
    host.appendChild(legend);
    return true;
}
