//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What an analysis worked out, as the band above its model: 'Key: value unit'.
//
// A run's numbers are what the analysis was asked for - the peak stress, the
// natural frequencies, the temperature the part runs at - and they stay on
// screen for as long as its model does, beside the colours they explain. They
// arrive as data ('partcad.cae.results'): a label, and a value, a range or a list
// of values, in a unit. So they are drawn here as the answer rather than as the
// sentence an implementation wrote for the log, which PartCAD still logs, as INFO,
// and which this tab does not show.
//
// A daemon older than the rows sends the measurements alone, by name; those are
// shown by name, without a unit, rather than not at all.
//
// Free of three.js, so that it is tested outside a browser; 'cae.ts' puts it on
// screen.
//

import { CaeData, CaePoint, CaeResultRow, CriterionData } from './messages';
import { judgeMeasured } from './stateView';

/** The superscript digits, in order. */
const SUPERSCRIPT_DIGITS = '⁰¹²³⁴⁵⁶⁷⁸⁹';

/**
 * A number as the band says it: four significant figures, as 'pc cae' says one,
 * in plain digits between a thousandth and a million and as a power of ten
 * outside them ('1.551×10⁻⁶'), which is where flow rates in m^3/s and Reynolds
 * numbers live.
 */
export function formatNumber(value: number): string {
    if (!Number.isFinite(value)) {
        return String(value);
    }
    if (value === 0) {
        return '0';
    }
    const size = Math.abs(value);
    if (size >= 1e-3 && size < 1e6) {
        return String(Number(value.toPrecision(4)));
    }
    const [mantissa, exponent] = value.toExponential(3).split('e');
    const power = String(Number(exponent))
        .split('')
        .map((character) => (character === '-' ? '⁻' : (SUPERSCRIPT_DIGITS[Number(character)] ?? character)))
        .join('');
    return `${String(Number(mantissa))}×10${power}`;
}

/** A unit as it is read: 'C' as '°C', 'm^3/s' as 'm³/s', 'W/(m^2*K)' as 'W/(m²·K)'. */
export function displayUnit(unit: string): string {
    if (unit === 'C' || unit === 'F') {
        return `°${unit}`;
    }
    return unit.replace(/\^2/g, '²').replace(/\^3/g, '³').replace(/\*/g, '·');
}

/** What a row says after its label: the value, the range or the values, then the unit. */
export function resultValue(row: CaeResultRow): string {
    let said: string;
    if (row.range !== undefined) {
        said = `${formatNumber(row.range[0])} – ${formatNumber(row.range[1])}`;
    } else if (row.values !== undefined) {
        // What is nothing beside the largest of them is the arithmetic's, not the run's: a force
        // along Y has an X of 10⁻¹⁵ N.
        const nothing = 1e-9 * Math.max(...row.values.map(Math.abs));
        said = row.values.map((each) => formatNumber(Math.abs(each) < nothing ? 0 : each)).join(', ');
    } else if (typeof row.value === 'number') {
        said = formatNumber(row.value);
    } else if (typeof row.value === 'string') {
        said = row.value;
    } else {
        said = JSON.stringify(row.value) ?? '';
    }
    const unit = row.unit ? displayUnit(row.unit) : '';
    return unit ? `${said} ${unit}` : said;
}

/** What a row of several numbers of each member says, by the member's name, or undefined for any other row. */
function membersOf(row: CaeResultRow): [string, Record<string, unknown>][] | undefined {
    if (row.columns === undefined || typeof row.value !== 'object' || row.value === null) {
        return undefined;
    }
    return Object.entries(row.value).map(([member, said]) => [member, (said ?? {}) as Record<string, unknown>]);
}

/** A table with a row per member of an assembly and a column per thing said of each: the force on it, its moment. */
function membersTable(row: CaeResultRow, members: [string, Record<string, unknown>][]): HTMLElement {
    const columns = row.columns ?? [];
    const table = document.createElement('table');
    table.className = 'cae-members';
    const heading = table.appendChild(document.createElement('thead')).appendChild(document.createElement('tr'));
    heading.appendChild(document.createElement('th'));
    for (const column of columns) {
        heading.appendChild(document.createElement('th')).textContent = headed(column.label, column.unit);
    }
    const body = table.appendChild(document.createElement('tbody'));
    for (const [member, said] of members) {
        const line = body.appendChild(document.createElement('tr'));
        line.appendChild(document.createElement('th')).textContent = member;
        for (const column of columns) {
            const value = said[column.name];
            const numbers = Array.isArray(value) && value.every((each) => typeof each === 'number');
            line.appendChild(document.createElement('td')).textContent =
                value === undefined
                    ? '—'
                    : resultValue({ ...column, unit: '', ...(numbers ? { values: value as number[] } : { value }) });
        }
    }
    return table;
}

/** What a column of numbers is headed with: what they are, and their unit once for all of them. */
function headed(label: string, unit: string): string {
    return unit ? `${label}, ${displayUnit(unit)}` : label;
}

/** A measurement's name in words, for a daemon too old to say what it is called. */
function inWords(name: string): string {
    const text = name
        .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
        .replace(/[_-]+/g, ' ')
        .trim()
        .toLowerCase();
    return text ? text.charAt(0).toUpperCase() + text.slice(1) : name;
}

/** The rows a run is shown with: PartCAD's, or - from a daemon older than them - each measurement by name. */
export function rowsOf(data: CaeData): CaeResultRow[] {
    if (data.results !== undefined) {
        return data.results;
    }
    return Object.entries(data.measurements ?? {}).map(([name, value]) => {
        const numbers = Array.isArray(value) && value.length > 0 && value.every((each) => typeof each === 'number');
        return numbers
            ? { name, label: inWords(name), unit: '', of: [name], values: value as number[] }
            : { name, label: inWords(name), unit: '', of: [name], value };
    });
}

/**
 * Draw 'rows' into 'band' - a definition list, a term and its value per row, the
 * tooltip saying what it is - and show the band only when there is a row to show.
 *
 * A row a criterion of the scenario's 'validation:' read is green where every one
 * that did holds, and red where one does not ('stateView.ts'). 'quality' - what
 * says whether the numbers can be trusted: how many cells, how far the residual
 * fell - is a second, quieter list under them.
 */
export function drawResults(
    band: HTMLElement,
    rows: CaeResultRow[],
    criteria: readonly CriterionData[] = [],
    quality: CaeResultRow[] = [],
): void {
    band.textContent = '';
    band.hidden = rows.length === 0 && quality.length === 0;
    if (rows.length > 0) {
        band.appendChild(listOf(rows, 'cae-results-list', criteria));
    }
    if (quality.length > 0) {
        band.appendChild(listOf(quality, 'cae-results-list cae-quality', []));
    }
}

/**
 * Draw a sweep into 'band': a table with a row per point and a column per thing
 * measured, the row of 'drawn' - the point whose model is on screen - marked, and
 * each a click, or Enter, away from its model ('onPick').
 *
 * What the scenario's criteria read comes first, its heading green or red as a row
 * of the results is ('drawResults'): a criterion is over every point, so it is the
 * column that holds or does not, and no one number in it.
 *
 * What is said of each member of an assembly is a table already, and no cell of one:
 * the drawn point's is under the sweep, as the model on screen is that point's.
 */
export function drawPoints(
    band: HTMLElement,
    points: CaePoint[],
    drawn: string,
    criteria: readonly CriterionData[],
    quality: CaeResultRow[],
    onPick: (point: string) => void,
): void {
    band.textContent = '';
    band.hidden = false;
    const columns = new Map<string, CaeResultRow>();
    for (const point of points) {
        for (const row of point.results ?? []) {
            if (membersOf(row) !== undefined) {
                continue;
            }
            // The unit is the number's: a margin without end is words at this point, and has none.
            if (!columns.has(row.name) || (columns.get(row.name)?.endless && !row.endless)) {
                columns.set(row.name, row);
            }
        }
    }
    const judged = new Map(
        [...columns.values()].map((row) => [row.name, judgeMeasured(criteria, row.of ?? [row.name])]),
    );
    const ordered = [...columns.values()].sort(
        (a, b) => Number(judged.get(b.name) !== undefined) - Number(judged.get(a.name) !== undefined),
    );

    const table = document.createElement('table');
    table.className = 'cae-points';
    const heading = table.appendChild(document.createElement('thead')).appendChild(document.createElement('tr'));
    heading.appendChild(document.createElement('th')).textContent = 'At';
    for (const column of ordered) {
        const cell = heading.appendChild(document.createElement('th'));
        const verdict = judged.get(column.name);
        cell.className = verdict === undefined ? '' : `cae-result-${verdict}`;
        cell.dataset.name = column.name;
        cell.textContent = headed(column.label, column.unit);
        if (column.desc) {
            cell.title = column.desc;
        }
    }
    const body = table.appendChild(document.createElement('tbody'));
    for (const point of points) {
        const line = body.appendChild(document.createElement('tr'));
        line.className = point.point === drawn ? 'cae-point selected' : 'cae-point';
        line.dataset.point = point.point;
        line.tabIndex = 0;
        line.title = `Show the model at ${point.point}`;
        line.appendChild(document.createElement('th')).textContent = point.point;
        const rows = new Map((point.results ?? []).map((row) => [row.name, row]));
        for (const column of ordered) {
            const row = rows.get(column.name);
            // A number a point has none of - a margin where the object is not lifted - is said to be none.
            line.appendChild(document.createElement('td')).textContent =
                row === undefined ? '—' : resultValue({ ...row, unit: '' });
        }
        line.addEventListener('click', () => onPick(point.point));
        line.addEventListener('keydown', (event: KeyboardEvent) => {
            if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault();
                onPick(point.point);
            }
        });
    }
    band.appendChild(table);
    const members = (points.find((point) => point.point === drawn)?.results ?? []).filter((row) => membersOf(row));
    if (members.length > 0) {
        const named = members.map((row) => ({ ...row, label: `${row.label}, at ${drawn}` }));
        band.appendChild(listOf(named, 'cae-results-list', criteria));
    }
    if (quality.length > 0) {
        band.appendChild(listOf(quality, 'cae-results-list cae-quality', []));
    }
}

function listOf(rows: CaeResultRow[], className: string, criteria: readonly CriterionData[]): HTMLElement {
    const list = document.createElement('dl');
    list.className = className;
    for (const row of rows) {
        const item = document.createElement('div');
        const judged = judgeMeasured(criteria, row.of ?? [row.name]);
        item.className = `cae-result${judged === undefined ? '' : ` cae-result-${judged}`}`;
        item.dataset.name = row.name;
        if (row.desc) {
            item.title = row.desc;
        }
        const term = document.createElement('dt');
        term.className = 'cae-result-label';
        term.textContent = `${row.label}:`;
        const value = document.createElement('dd');
        value.className = 'cae-result-value';
        const members = membersOf(row);
        if (members === undefined) {
            value.textContent = resultValue(row);
        } else {
            item.className += ' cae-result-members';
            value.appendChild(membersTable(row, members));
        }
        item.append(term, value);
        list.appendChild(item);
    }
    return list;
}
