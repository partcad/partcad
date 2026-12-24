//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What an analysis worked out, as the band above its model ('caeResults.ts'):
// 'Key: value unit', from the rows PartCAD sends ('partcad.cae.results'). These
// are the rules that make a number read as one: four significant figures, a
// power of ten only where plain digits would not do, a unit as it is written on
// paper, a range as one thing, and the band gone when there is nothing in it.
//

import * as assert from 'assert';

import { displayUnit, drawResults, formatNumber, resultValue, rowsOf } from '../../webview/caeResults';
import { CaeData, CaeResultRow } from '../../webview/messages';

/** The few DOM members the band is drawn with. */
class FakeElement {
    public children: FakeElement[] = [];
    public className = '';
    public hidden = false;
    public title = '';
    public readonly dataset: Record<string, string> = {};
    private text = '';

    constructor(public readonly tagName: string) {}

    public get textContent(): string {
        return this.text + this.children.map((child) => child.textContent).join('');
    }

    public set textContent(text: string) {
        this.children = [];
        this.text = text;
    }

    public appendChild(child: FakeElement): FakeElement {
        this.children.push(child);
        return child;
    }

    public append(...children: FakeElement[]): void {
        children.forEach((child) => this.appendChild(child));
    }
}

function cae(data: Partial<CaeData>): CaeData {
    return { object: '//pkg:cantilever', analysis: 'thermal', findings: [], ...data };
}

suite('What an analysis worked out, above its model', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tagName: string) => new FakeElement(tagName),
        };
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test('a number has four significant figures, and a power of ten only outside a thousandth to a million', () => {
        assert.strictEqual(formatNumber(58.2812), '58.28');
        assert.strictEqual(formatNumber(813.25), '813.3');
        assert.strictEqual(formatNumber(5208), '5208');
        assert.strictEqual(formatNumber(40), '40');
        assert.strictEqual(formatNumber(0.1655), '0.1655');
        assert.strictEqual(formatNumber(0), '0');
        assert.strictEqual(formatNumber(-21.04), '-21.04');
        assert.strictEqual(formatNumber(1.5512e-6), '1.551×10⁻⁶');
        assert.strictEqual(formatNumber(2.5e8), '2.5×10⁸');
    });

    test('a unit is written as on paper', () => {
        assert.strictEqual(displayUnit('C'), '°C');
        assert.strictEqual(displayUnit('m^3/s'), 'm³/s');
        assert.strictEqual(displayUnit('W/(m^2*K)'), 'W/(m²·K)');
        assert.strictEqual(displayUnit('MPa'), 'MPa');
    });

    test('a value, a range or a list of values, then the unit', () => {
        const value: CaeResultRow = {
            name: 'peak_von_mises',
            label: 'Peak von Mises stress',
            unit: 'MPa',
            value: 58.28,
        };
        assert.strictEqual(resultValue(value), '58.28 MPa');
        const range: CaeResultRow = { name: 'temperature', label: 'Temperature', unit: 'C', range: [21, 85.31] };
        assert.strictEqual(resultValue(range), '21 – 85.31 °C');
        const values: CaeResultRow = {
            name: 'frequencies',
            label: 'Natural frequencies',
            unit: 'Hz',
            values: [813.25, 1650, 4571.9],
        };
        assert.strictEqual(resultValue(values), '813.3, 1650, 4572 Hz');
        assert.strictEqual(
            resultValue({ name: 'reynolds', label: 'Reynolds number', unit: '', value: 1.777 }),
            '1.777',
        );
        assert.strictEqual(
            resultValue({ name: 'solver', label: 'Solver', unit: '', value: 'ElmerSolver 9.0' }),
            'ElmerSolver 9.0',
        );
        assert.strictEqual(resultValue({ name: 'mesh', label: 'Mesh', unit: '', value: { cells: 3 } }), '{"cells":3}');
    });

    test("the band is a 'Key: value unit' per row, its tooltip what it is, and gone when there are none", () => {
        const band = new FakeElement('div');
        drawResults(band as unknown as HTMLElement, [
            {
                name: 'temperature',
                label: 'Temperature',
                unit: 'C',
                desc: 'the lowest and the highest temperature anywhere in the part',
                range: [21, 85.3],
            },
            { name: 'heat_input', label: 'Heat input', unit: 'W', value: 5 },
        ]);
        assert.strictEqual(band.hidden, false);
        const [list] = band.children;
        assert.strictEqual(list.tagName, 'dl');
        assert.deepStrictEqual(
            list.children.map((item) => item.children.map((part) => [part.tagName, part.textContent])),
            [
                [
                    ['dt', 'Temperature:'],
                    ['dd', '21 – 85.3 °C'],
                ],
                [
                    ['dt', 'Heat input:'],
                    ['dd', '5 W'],
                ],
            ],
        );
        assert.strictEqual(list.children[0].title, 'the lowest and the highest temperature anywhere in the part');
        assert.strictEqual(list.children[0].dataset.name, 'temperature');

        drawResults(band as unknown as HTMLElement, []);
        assert.strictEqual(band.hidden, true);
        assert.strictEqual(band.children.length, 0);
    });

    test('a number is coloured by the criteria that read it, and what says it can be trusted is apart', () => {
        const band = new FakeElement('div');
        const rows: CaeResultRow[] = [
            { name: 'cd', label: 'Drag coefficient', unit: '', of: ['cd'], value: 0.41 },
            { name: 'temperature', label: 'Temperature', unit: 'C', of: ['min_t', 'peak_t'], range: [20, 85] },
            { name: 'lift', label: 'Lift', unit: 'N', value: 3 },
        ];
        const criteria = [
            { name: 'slips', expression: 'cd < 0.4', holds: false, reads: ['cd'] },
            { name: 'cool', expression: '...', holds: true, reads: ['measurements.peak_t', 'mass'] },
        ];
        drawResults(band as unknown as HTMLElement, rows, criteria, [
            { name: 'cells', label: 'Cells', unit: '', value: 120000 },
        ]);
        const [numbers, quality] = band.children;
        assert.deepStrictEqual(
            numbers.children.map((item) => item.className),
            ['cae-result cae-result-fails', 'cae-result cae-result-holds', 'cae-result'],
        );
        assert.strictEqual(quality.className, 'cae-results-list cae-quality');
        assert.deepStrictEqual(
            quality.children.map((item) => item.className),
            ['cae-result'],
        );
    });

    test("PartCAD's rows are shown as they are; an older daemon's measurements by name, without a unit", () => {
        const rows: CaeResultRow[] = [{ name: 'reaction', label: 'Reaction force', unit: 'N', value: 49 }];
        assert.strictEqual(rowsOf(cae({ results: rows, measurements: { reaction: 49 } })), rows);
        // As PartCAD names them, which is not how TypeScript would.
        // eslint-disable-next-line @typescript-eslint/naming-convention
        const measurements = { peak_temperature: 85.3, frequencies: [813.25, 1650] };
        assert.deepStrictEqual(rowsOf(cae({ measurements })), [
            { name: 'peak_temperature', label: 'Peak temperature', unit: '', of: ['peak_temperature'], value: 85.3 },
            { name: 'frequencies', label: 'Frequencies', unit: '', of: ['frequencies'], values: [813.25, 1650] },
        ]);
        assert.deepStrictEqual(rowsOf(cae({})), []);
        // PartCAD measured nothing it could name: nothing to show, not the measurements underneath.
        assert.deepStrictEqual(rowsOf(cae({ results: [], measurements: { stray: 1 } })), []);
    });
});
