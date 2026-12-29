//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The legend of 5.1 beside an analysis's model ('caeLegend.ts'): the rows the
// daemon composed, each in its role, then what is said beside the colour bar -
// its rows, the bar in PartCAD's ramp, the limit marked where it falls and the
// two ends under it. Nothing is composed here: a tab with no legend from its
// daemon draws none.
//

import * as assert from 'assert';

import { drawLegend, RAMP, rampGradient } from '../../webview/caeLegend';
import { CaeData } from '../../webview/messages';

/** The few DOM members the legend is drawn with. */
class FakeElement {
    public children: FakeElement[] = [];
    public className = '';
    public hidden = false;
    public readonly style: Record<string, string> = {};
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

    /** Every element under this one, depth first. */
    public all(): FakeElement[] {
        return this.children.flatMap((child) => [child, ...child.all()]);
    }
}

function cae(data: Partial<CaeData>): CaeData {
    return { object: '//p:cantilever', analysis: 'fea', findings: [], ...data };
}

function drawn(data: CaeData): FakeElement | undefined {
    const host = new FakeElement('div');
    return drawLegend(host as unknown as HTMLElement, data) ? host : undefined;
}

suite('The legend beside an analysis', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tagName: string) => new FakeElement(tagName),
        };
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test("the daemon's rows, each in its role, then the bar's rows, the bar and its ends", () => {
        const host = drawn(
            cae({
                legend: [
                    { text: "//p:cantilever - FEA 'tip-load'", role: 'title' },
                    { text: 'Analysed by CalculiX (//pub/cae/calculix:fea)', role: 'subtitle' },
                    { text: 'Passed: the validation holds', role: 'passed' },
                    { text: 'Material held: steel - von Mises stress peaks at 120 MPa', role: 'passed' },
                ],
                bar: {
                    ends: ['0 MPa', '250 MPa'],
                    mark: 0.8,
                    rows: [
                        { text: 'Colour: von Mises stress (MPa), from nought to its yield strength', role: 'line' },
                        { text: 'Marked on the bar: its yield strength, 200 MPa', role: 'note' },
                    ],
                },
            }),
        )!;
        const all = host.all();
        const rows = all.filter((one) => one.className.startsWith('cae-legend-row'));
        assert.deepStrictEqual(
            rows.map((row) => [row.className, row.textContent]),
            [
                ['cae-legend-row cae-legend-title', "//p:cantilever - FEA 'tip-load'"],
                ['cae-legend-row cae-legend-subtitle', 'Analysed by CalculiX (//pub/cae/calculix:fea)'],
                ['cae-legend-row cae-legend-passed', 'Passed: the validation holds'],
                ['cae-legend-row cae-legend-passed', 'Material held: steel - von Mises stress peaks at 120 MPa'],
                ['cae-legend-row cae-legend-line', 'Colour: von Mises stress (MPa), from nought to its yield strength'],
                ['cae-legend-row cae-legend-note', 'Marked on the bar: its yield strength, 200 MPa'],
            ],
        );
        const bar = all.find((one) => one.className === 'cae-legend-bar')!;
        assert.strictEqual(bar.style.background, rampGradient());
        assert.strictEqual(bar.children[0].className, 'cae-legend-mark');
        assert.strictEqual(bar.children[0].style.left, '80.00%');
        const ends = all.find((one) => one.className === 'cae-legend-ends')!;
        assert.deepStrictEqual(
            ends.children.map((end) => end.textContent),
            ['0 MPa', '250 MPa'],
        );
    });

    test('a bar with no limit on it is marked nowhere, and one that names nothing has no ends', () => {
        const host = drawn(
            cae({
                legend: [{ text: 'Failed: 1 error', role: 'failed' }],
                bar: {
                    ends: null,
                    mark: null,
                    rows: [{ text: 'Colour scale: low to high, ...; it names no quantity or unit', role: 'note' }],
                },
            }),
        )!;
        const all = host.all();
        assert.ok(all.some((one) => one.className === 'cae-legend-bar'));
        assert.ok(!all.some((one) => one.className === 'cae-legend-mark'));
        assert.ok(!all.some((one) => one.className === 'cae-legend-ends'));
        for (const mark of [1.5, -0.1, Number.NaN]) {
            const outside = drawn(cae({ bar: { ends: ['0', '1'], mark, rows: [] } }))!;
            assert.ok(!outside.all().some((one) => one.className === 'cae-legend-mark'), String(mark));
        }
    });

    test('a model the implementation drew has its rows and no bar; an older daemon, no legend at all', () => {
        const rows = drawn(
            cae({ legend: [{ text: 'Passed: FEA found nothing to report', role: 'passed' }], bar: null }),
        )!;
        assert.ok(!rows.all().some((one) => one.className === 'cae-legend-bar'));
        assert.strictEqual(drawn(cae({})), undefined);
        assert.strictEqual(drawn(cae({ legend: [] })), undefined);
        // A row with no words is no row; a role that is no word is a line.
        const odd = drawn(cae({ legend: [{ role: 'title' } as never, { text: 'x', role: 'p<a>ss' }] }))!;
        assert.deepStrictEqual(
            odd.all().map((one) => one.className),
            ['cae-legend', 'cae-legend-row cae-legend-pass'],
        );
    });

    test("the bar is PartCAD's ramp, low on the left, its stops evenly spaced", () => {
        assert.strictEqual(RAMP.length, 5);
        assert.strictEqual(
            rampGradient(),
            'linear-gradient(to right, rgb(59, 77, 191) 0%, rgb(77, 166, 230) 25%, rgb(115, 217, 140) 50%, ' +
                'rgb(250, 217, 64) 75%, rgb(230, 89, 38) 100%)',
        );
    });
});
