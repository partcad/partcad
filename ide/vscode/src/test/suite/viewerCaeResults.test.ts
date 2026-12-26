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

import { displayUnit, drawPoints, drawResults, formatNumber, resultValue, rowsOf } from '../../webview/caeResults';
import { CaeData, CaeResultRow } from '../../webview/messages';

/** The few DOM members the band is drawn with. */
class FakeElement {
    public children: FakeElement[] = [];
    public className = '';
    public hidden = false;
    public title = '';
    public tabIndex = -1;
    public readonly dataset: Record<string, string> = {};
    private text = '';
    private readonly listeners: Record<string, (event?: unknown) => void> = {};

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

    public addEventListener(name: string, handler: (event?: unknown) => void): void {
        this.listeners[name] = handler;
    }

    /** Raise an event the way the user would. */
    public fire(name: string, event?: unknown): void {
        this.listeners[name]?.(event);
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

    test('a vector is said without what the arithmetic left of the axes it has nothing along', () => {
        const row: CaeResultRow = { name: 'force', label: 'Force', unit: 'N', values: [3.9e-15, 63.92, -1e-12] };
        assert.strictEqual(resultValue(row), '0, 63.92, 0 N');
        assert.strictEqual(resultValue({ ...row, values: [0, 1e-12] }), '0, 1×10⁻¹² N');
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

    test('a sweep is a table: a row a point, what the criteria read first, and the point on screen marked', () => {
        const band = new FakeElement('div');
        const at = (point: string, drag: number, lift?: number) => ({
            point,
            results: [
                { name: 'drag', label: 'Drag', unit: 'N', of: ['drag'], value: drag },
                { name: 'cd', label: 'Drag coefficient', unit: '', of: ['cd'], value: 1.2 },
                ...(lift === undefined ? [] : [{ name: 'lift', label: 'Lift', unit: 'N', of: ['lift'], value: lift }]),
            ],
        });
        const picked: string[] = [];
        drawPoints(
            band as unknown as HTMLElement,
            [at('yaw=0', 24.5), at('yaw=90', 12.25, 3)],
            'yaw=90',
            [{ name: 'slips', expression: 'max(cd) < 1', holds: false, reads: ['cd'] }],
            [{ name: 'method', label: 'Method', unit: '', value: 'screening' }],
            (point) => picked.push(point),
        );
        assert.strictEqual(band.hidden, false);
        const [table, quality] = band.children;
        const [head, body] = table.children;
        assert.deepStrictEqual(
            head.children[0].children.map((cell) => [cell.textContent, cell.className]),
            [
                ['At', ''],
                ['Drag coefficient', 'cae-result-fails'],
                ['Drag, N', ''],
                ['Lift, N', ''],
            ],
        );
        assert.deepStrictEqual(
            body.children.map((row) => [row.className, ...row.children.map((cell) => cell.textContent)]),
            [
                ['cae-point', 'yaw=0', '1.2', '24.5', '—'],
                ['cae-point selected', 'yaw=90', '1.2', '12.25', '3'],
            ],
        );
        assert.strictEqual(quality.className, 'cae-results-list cae-quality');
        body.children[0].fire('click');
        body.children[1].fire('keydown', { key: 'Enter', preventDefault: () => undefined });
        body.children[1].fire('keydown', { key: 'a', preventDefault: () => undefined });
        assert.deepStrictEqual(picked, ['yaw=0', 'yaw=90']);
    });

    /* eslint-disable @typescript-eslint/naming-convention -- a member is called what its assembly calls it. */
    const bodies: CaeResultRow = {
        name: 'bodies',
        label: 'Of each member',
        unit: '',
        of: ['bodies'],
        value: {
            plate: { force: [0.00032806044, -1e-14, -0.02209014471], moment: [-0.0000203378, 0, 0] },
            'link#3': { force: [0.006877406806, 0, -0.192034910297] },
        },
        columns: [
            { name: 'force', label: 'Force', unit: 'N' },
            { name: 'moment', label: 'Moment', unit: 'N*m' },
        ],
    };
    /* eslint-enable @typescript-eslint/naming-convention */
    const BORNE = [
        ['', 'Force, N', 'Moment, N·m'],
        ['plate', '3.281×10⁻⁴, 0, -0.02209', '-2.034×10⁻⁵, 0, 0'],
        ['link#3', '0.006877, 0, -0.192', '—'],
    ];
    const read = (table: FakeElement): string[][] =>
        table.children.flatMap((part) => part.children.map((line) => line.children.map((cell) => cell.textContent)));

    test('what each member bears is a row a member, its numbers rounded as every other, and never JSON', () => {
        const band = new FakeElement('div');
        const drag: CaeResultRow = { name: 'drag', label: 'Drag', unit: 'N', of: ['drag'], value: 1 };
        const criteria = [{ name: 'light', expression: '...', holds: false, reads: ['bodies.plate.force[2]'] }];
        drawResults(band as unknown as HTMLElement, [drag, bodies], criteria);
        const [, item] = band.children[0].children;
        assert.strictEqual(item.className, 'cae-result cae-result-fails cae-result-members');
        assert.strictEqual(item.children[0].textContent, 'Of each member:');
        assert.deepStrictEqual(read(item.children[1].children[0]), BORNE);
        // A daemon that does not say what the columns are is shown as it was.
        assert.ok(resultValue({ ...bodies, columns: undefined }).startsWith('{"plate"'));
    });

    test("a sweep has no column of them: the drawn point's are under it, and say which point's they are", () => {
        const band = new FakeElement('div');
        const drag: CaeResultRow = { name: 'drag', label: 'Drag', unit: 'N', of: ['drag'], value: 1 };
        const points = [
            { point: 'yaw=0', results: [drag, { ...bodies, value: {} }] },
            { point: 'yaw=90', results: [drag, bodies] },
        ];
        drawPoints(band as unknown as HTMLElement, points, 'yaw=90', [], [], () => undefined);
        const [table, list] = band.children;
        assert.deepStrictEqual(
            table.children[0].children[0].children.map((cell) => cell.textContent),
            ['At', 'Drag, N'],
        );
        const [item] = list.children;
        assert.strictEqual(item.children[0].textContent, 'Of each member, at yaw=90:');
        assert.deepStrictEqual(read(item.children[1].children[0]), BORNE);
    });

    test('a margin nothing works against is words, and its column keeps the unit of the points that have a number', () => {
        const band = new FakeElement('div');
        const words = { value: 'none, at any speed', unit: '', endless: true };
        const row = { name: 'liftoff_speed', label: 'Lift-off speed', unit: 'm/s', of: ['liftoff_speed'], value: 12 };
        drawPoints(
            band as unknown as HTMLElement,
            [
                { point: 'yaw=0', results: [{ ...row, ...words }] },
                { point: 'yaw=90', results: [row] },
            ],
            'yaw=0',
            [],
            [],
            () => undefined,
        );
        const [head, body] = band.children[0].children;
        assert.strictEqual(head.children[0].children[1].textContent, 'Lift-off speed, m/s');
        assert.deepStrictEqual(
            body.children.map((line) => line.children[1].textContent),
            ['none, at any speed', '12'],
        );
        assert.strictEqual(resultValue({ ...row, ...words }), 'none, at any speed');
    });
});
