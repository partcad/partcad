//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What the Analysis tabs draw on a result besides its colours ('caeMarks.ts'):
// a condition where the daemon's 'boundary' says it lands, pointing the way a
// load pulls, and a finding pinned where it says it is - its 'at', never a
// place guessed from the words of its 'where' - numbered as the list numbers
// it; a limit's peak pinned where it says, unless a finding is pinned there.
//

/* eslint-disable @typescript-eslint/naming-convention -- the daemon's records, as it spells them */

import * as assert from 'assert';
import * as fs from 'fs';
import * as path from 'path';

import { conditionMarks, figures, findingMarks, MAX_MARKS } from '../../webview/caeMarks';
import { CaeFinding } from '../../webview/messages';

/** An answer the daemon gave, as it gave it ('src/test/fixtures/daemon/README.md' says how each was recorded). */
function recorded(name: string): Record<string, unknown> {
    const file = path.join(__dirname, '..', '..', '..', 'src', 'test', 'fixtures', 'daemon', name);
    return JSON.parse(fs.readFileSync(file, 'utf8')) as Record<string, unknown>;
}

/** The two records 'cae.analyze' answers for the cantilever of feature_cae's 'tip-load'. */
const CANTILEVER = [
    {
        port: 'root',
        interface: '//pub/examples/partcad/feature_cae:beam-root',
        interface_label: 'beam-root',
        instance: '',
        owner: '',
        location: [[-50, 0, 0], [0, 0, 1], 0.0],
        fix: true,
        load: 0.0,
    },
    {
        port: 'tip',
        interface: '//pub/examples/partcad/feature_cae:beam-tip',
        interface_label: 'beam-tip',
        instance: '',
        owner: '',
        location: [[50, 0, 0], [0, 0, 1], 0.0],
        fix: false,
        load: 100.0,
    },
];

suite('Digital Thread Analysis marks', () => {
    test('a fixture is drawn where it is held and a load where it lands, pulling straight down', () => {
        const marks = conditionMarks(CANTILEVER);
        assert.deepStrictEqual(
            marks.map((mark) => [mark.kind, mark.at, mark.label]),
            [
                ['fix', [-50, 0, 0], 'beam-root: fixed'],
                ['load', [50, 0, 0], 'beam-tip: 100 N'],
            ],
        );
        // A magnitude is applied straight down, whatever the port's axis.
        assert.deepStrictEqual(marks[1].direction, [0, 0, -1]);
    });

    test("a load is drawn the way the daemon says - a flow's drive into its inlet - and never guessed (review D7)", () => {
        // The pipe of 'examples/feature_cae' and a J-shaped tube, each inlet's frame written along the flow or
        // out of the surface: the daemon says the inward normal of the surface at the port, from the geometry.
        const inlet = (axis: number[], direction?: number[]) => ({
            interface_label: 'inlet',
            location: [[0, 0, -50], axis, 0],
            load: 0.005,
            ...(direction === undefined ? {} : { direction }),
        });
        for (const axis of [
            [0, 0, 1],
            [0, 0, -1],
        ]) {
            const [pipe] = conditionMarks([inlet(axis, [0, 0, 1])], 'cfd');
            assert.deepStrictEqual(pipe.direction, [0, 0, 1], `written ${axis}`);
            assert.strictEqual(pipe.label, 'inlet: 0.005 N');
            // The J's inlet on its short leg's top: into the fluid is down, whatever the middle of the part says.
            const [tube] = conditionMarks([inlet(axis, [0, 0, -1])], 'cfd');
            assert.deepStrictEqual(tube.direction, [0, 0, -1], `written ${axis}`);
        }
        // A daemon that said nothing of it: no direction - drawn without an arrow - rather than a guess.
        assert.strictEqual(conditionMarks([inlet([0, 0, 1])], 'cfd')[0].direction, undefined);
        // A static load given as a magnitude still pulls straight down, as the solvers apply it.
        assert.deepStrictEqual(conditionMarks([inlet([0, 0, 1])], 'fea')[0].direction, [0, 0, -1]);
    });

    test("the cantilever's load is drawn the way the daemon said it, recorded (review D7)", () => {
        const answer = recorded('cae-analyze-overload.json');
        const marks = conditionMarks(answer.boundary, String(answer.analysis));
        const load = marks.find((mark) => mark.kind === 'load');
        assert.ok(load);
        assert.deepStrictEqual(load.direction, [0, 0, -1]);
    });

    test("a load with a direction points the way its 'force' pulls, and says its magnitude", () => {
        const [mark] = conditionMarks([
            {
                interface_label: 'hook',
                location: [[0, 0, 10], [0, 0, 1], 0],
                fix: false,
                load: 50,
                force: [0, 30, 40],
            },
        ]);
        assert.strictEqual(mark.kind, 'load');
        assert.deepStrictEqual(mark.direction, [0, 0.6, 0.8]);
        assert.strictEqual(mark.label, 'hook: 50 N');
    });

    test('a role that is not set draws nothing, and a record that says no place draws nothing', () => {
        assert.deepStrictEqual(
            conditionMarks([
                { location: [[0, 0, 0], [0, 0, 1], 0], fix: false, load: 0, outlet: false },
                { fix: true, load: 5 },
                { location: 'here', fix: true },
                { location: [[0, Number.NaN, 0]], fix: true },
                null,
                'a port',
            ]),
            [],
        );
        assert.deepStrictEqual(conditionMarks(undefined), []);
        assert.deepStrictEqual(conditionMarks({ fix: true }), []);
    });

    test("a thermal scenario's conditions and an outlet are each said in their own words", () => {
        const at = [[1, 2, 3], [0, 1, 0], 0];
        const marks = conditionMarks([
            {
                interface_label: 'm3-screw',
                instance: 'left',
                location: at,
                temperature: 40,
                heat: null,
                convection: null,
            },
            { interface_label: 'hook', location: at, temperature: null, heat: 2, convection: 12.5 },
            { interface_label: 'duct', location: at, fix: false, load: 0, outlet: true },
            { interface_label: 'inlet', location: at, fix: false, load: 0, flow: 0.0025 },
            { interface_label: 'fan', location: at, fix: false, load: 0, speed: 3 },
        ]);
        assert.deepStrictEqual(
            marks.map((mark) => [mark.kind, mark.label]),
            [
                ['temperature', 'm3-screw left: held at 40 °C'],
                ['heat', 'hook: 2 W in'],
                ['convection', 'hook: cooled at 12.5 W/(m²·K)'],
                ['outlet', 'duct: outlet'],
                ['flow', 'inlet: 0.0025 m³/s in'],
                ['flow', 'fan: 3 m/s in'],
            ],
        );
        // Standing on the port's axis.
        assert.deepStrictEqual(marks[0].direction, [0, 1, 0]);
    });

    test('a forest of conditions is drawn to a bound', () => {
        const many = Array.from({ length: MAX_MARKS + 10 }, (_, k) => ({
            port: `p${k}`,
            location: [[k, 0, 0], [0, 0, 1], 0],
            fix: true,
        }));
        assert.strictEqual(conditionMarks(many).length, MAX_MARKS);
    });

    test("a finding is pinned where its 'at' says, numbered as the list numbers it, and not from its words", () => {
        const marks = findingMarks([
            { message: 'The part yields', severity: 'error', where: 'peak von Mises stress', at: [50, 0, 5] },
            { message: 'Displacement is high', severity: 'warning', where: 'the tip' },
            { message: 'Mesh is coarse', severity: 'info', at: [0, 0, 0] },
        ]);
        assert.deepStrictEqual(
            marks.map((mark) => [mark.kind, mark.number, mark.at, mark.severity]),
            [
                ['finding', 1, [50, 0, 5], 'error'],
                ['finding', 3, [0, 0, 0], 'info'],
            ],
        );
    });

    test('a limit that says where its peak is is pinned, unless a finding is pinned there already', () => {
        const marks = findingMarks(
            [{ message: 'The part yields', severity: 'error', at: [50, 0, 5] }],
            [
                { field: 'von_mises', quantity: 'von Mises stress', peak: 312.5, unit: 'MPa', at: [50, 0, 5] },
                { field: 'displacement', quantity: 'displacement', peak: 1.25, unit: 'mm', at: [50, 0, -5] },
                { field: 'temperature', peak: 80 },
            ],
        );
        assert.deepStrictEqual(
            marks.map((mark) => [mark.kind, mark.label]),
            [
                ['finding', 'The part yields'],
                ['peak', 'displacement: peak 1.25 mm'],
            ],
        );
    });

    test("an overloaded run's finding is pinned where its record says the peak is (review D1)", () => {
        // CalculiX's answer to the cantilever pulled by 500 N: the yield finding says its peak and its quantity
        // and no place, and the limit on that quantity says where its peak is - which the answer used to drop.
        const answer = recorded('cae-analyze-overload.json');
        const scale = answer.scale as { limits: { at?: unknown }[] };
        assert.deepStrictEqual(scale.limits[0].at, [-41.161643238254044, 0.004390003417933386, 5.0]);
        const marks = findingMarks(answer.findings as CaeFinding[], scale.limits);
        assert.deepStrictEqual(
            marks.map((mark) => [mark.kind, mark.number, mark.at, mark.severity]),
            [['finding', 1, [-41.161643238254044, 0.004390003417933386, 5.0], 'error']],
        );
        // Not pinned twice: the limit's own peak pin is where the finding is pinned already.
        assert.strictEqual(marks.filter((mark) => mark.kind === 'peak').length, 0);
    });

    test('a finding is pinned at a peak of its own quantity only, and only where it says it is about a peak', () => {
        const limits = [{ field: 'von_mises', quantity: 'von Mises stress', peak: 291, at: [1, 2, 3] }];
        const marks = findingMarks(
            [
                { message: 'Moves too far', severity: 'warning', quantity: 'displacement', peak: 2 },
                { message: 'Coarse mesh', severity: 'info', quantity: 'von Mises stress' },
                { message: 'Yields', severity: 'error', quantity: 'Von Mises Stress', peak: 2.9e8 },
            ],
            limits,
        );
        assert.deepStrictEqual(
            marks.map((mark) => [mark.kind, mark.number, mark.at]),
            [['finding', 3, [1, 2, 3]]],
        );
    });

    test('a number is said in four figures', () => {
        assert.strictEqual(figures(100), '100');
        assert.strictEqual(figures(0.123456), '0.1235');
        assert.strictEqual(figures(123456), '123500');
        assert.strictEqual(figures(0), '0');
    });
});
