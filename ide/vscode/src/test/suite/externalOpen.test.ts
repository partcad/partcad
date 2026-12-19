//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What `pc ide open --json` says, read: the steps on standard error as they
// come, and the result on standard output -- including every way of there
// being none.
//

import * as assert from 'assert';

import {
    OpenFailed,
    OpenFailure,
    commandUnknown,
    downloadOf,
    logTail,
    readOpenAnswer,
    stepOf,
} from '../../common/externalOpen';

function failureOf(run: Parameters<typeof readOpenAnswer>[0]): OpenFailure {
    try {
        readOpenAnswer(run);
    } catch (e) {
        assert.ok(e instanceof OpenFailed, `${e}`);
        return e.failure;
    }
    assert.fail('the run was read as a success');
}

suite('What `pc ide open` says', () => {
    test('a step is a JSON line of its own on standard error', () => {
        assert.strictEqual(
            stepOf('{"step": "Starting the container for FreeCAD (freecad/freecad)..."}'),
            'Starting the container for FreeCAD (freecad/freecad)...',
        );
    });

    test('nothing else on standard error is a step', () => {
        // The log of a conversion shares the stream.
        assert.strictEqual(stepOf('2026-10-02T14:31:01.816Z INFO:partcad:Converting'), undefined);
        assert.strictEqual(stepOf('{"level": "info"}'), undefined);
        assert.strictEqual(stepOf('{not json'), undefined);
        assert.strictEqual(stepOf(''), undefined);
    });

    test('how far an image has downloaded is a JSON line of its own too', () => {
        const line = JSON.stringify({
            download: {
                image: 'linuxserver/freecad:latest',
                downloaded: 300,
                total: 700,
                layers: 4,
                layersDone: 1,
                fraction: 0.4,
                finished: false,
            },
        });
        assert.deepStrictEqual(downloadOf(line), {
            image: 'linuxserver/freecad:latest',
            downloaded: 300,
            total: 700,
            layers: 4,
            layersDone: 1,
            fraction: 0.4,
            finished: false,
            failed: false,
        });
        assert.strictEqual(stepOf(line), undefined);
        assert.strictEqual(downloadOf(line.replace('"finished":false', '"failed":true'))?.failed, true);
        assert.strictEqual(downloadOf('{"step": "one"}'), undefined);
    });

    test('a download report is read defensively', () => {
        // A bar is drawn from it: nothing in it may be out of range or missing.
        const read = downloadOf('{"download": {"image": "x", "fraction": 7, "total": "lots"}}');
        assert.ok(read);
        assert.strictEqual(read.fraction, 1);
        assert.strictEqual(read.total, 0);
        assert.strictEqual(read.finished, false);
        assert.strictEqual(downloadOf('{"download": {"fraction": 0.5}}'), undefined);
    });

    test('the log a failure keeps is its end, without the steps', () => {
        const stderr = [
            '{"step": "one"}',
            'first',
            '',
            'second',
            '{"download": {"image": "x", "fraction": 0.5}}',
            '{"step": "two"}',
            'third',
        ].join('\n');
        assert.strictEqual(logTail(stderr), 'first\nsecond\nthird');
        assert.strictEqual(logTail(stderr, 2), 'second\nthird');
    });

    test('an open that worked is read with its steps', () => {
        const outcome = readOpenAnswer({
            stdout: JSON.stringify({
                ok: true,
                method: 'native',
                detail: 'FreeCAD is installed on this machine (/usr/bin/freecad).',
                changed: false,
                exitCode: 0,
                steps: ['Opening /w/x.step in FreeCAD, installed on this machine (/usr/bin/freecad).'],
            }),
            stderr: '',
            status: null,
            steps: [],
        });
        assert.strictEqual(outcome.method, 'native');
        assert.strictEqual(outcome.exitCode, 0);
        assert.deepStrictEqual(outcome.steps, [
            'Opening /w/x.step in FreeCAD, installed on this machine (/usr/bin/freecad).',
        ]);
    });

    test('a failure carries what was being tried, beside the reason', () => {
        const failure = failureOf({
            stdout: JSON.stringify({
                ok: false,
                error: 'pull access denied',
                method: 'docker',
                attempted: 'FreeCAD is not installed on this machine, so PartCAD tried to run it in a container.',
                command: null,
                container: null,
                exitCode: null,
                steps: ['FreeCAD is not installed on this machine, so PartCAD runs it in a container.'],
            }),
            stderr: '{"step": "FreeCAD is not installed on this machine, so PartCAD runs it in a container."}\nWARN: x\n',
            status: 1,
            steps: ['ignored: the JSON has the steps'],
        });
        assert.strictEqual(failure.error, 'pull access denied');
        assert.strictEqual(failure.method, 'docker');
        assert.ok(failure.attempted?.includes('in a container'));
        assert.deepStrictEqual(failure.steps, [
            'FreeCAD is not installed on this machine, so PartCAD runs it in a container.',
        ]);
        assert.strictEqual(failure.status, 1);
        assert.strictEqual(failure.log, 'WARN: x');
    });

    test('a `pc` that printed no result is reported with how it ended and what it said', () => {
        // It used to read as "update PartCAD", whatever had happened.
        const failure = failureOf({
            stdout: '',
            stderr: 'Traceback (most recent call last):\nKeyError: OSType\n',
            status: 1,
            steps: ['Starting the container for FreeCAD (freecad/freecad)...'],
        });
        assert.strictEqual(failure.error, 'pc adhoc ide open exited with status 1 and printed no result.');
        assert.ok(failure.log?.includes('KeyError: OSType'));
        assert.deepStrictEqual(failure.steps, ['Starting the container for FreeCAD (freecad/freecad)...']);
    });

    test('a `pc` that could not be run says so', () => {
        const failure = failureOf({ stdout: '', stderr: '', status: 'ENOENT', steps: [] });
        assert.strictEqual(failure.error, 'pc adhoc ide open could not be run (ENOENT) and printed no result.');
    });

    test('a `pc` too old to know the command is told to update', () => {
        const failure = failureOf({
            stdout: '',
            stderr: "Usage: pc [OPTIONS] COMMAND [ARGS]...\nError: No such command 'ide'.\n",
            status: 2,
            steps: [],
        });
        assert.ok(failure.error.includes('update PartCAD'));
    });

    test('a `pc` without `pc adhoc ide open` is told apart, to be asked again as `pc ide open`', () => {
        // PartCAD's command loader, for a group it has but a command it has not.
        const loader = { stdout: '', stderr: "Error: Unknown command: 'ide'. Try `--help`.\n", status: 1, steps: [] };
        assert.strictEqual(commandUnknown(loader), true);
        // click's own words, for a group it has not either.
        const click = { stdout: '', stderr: "Error: No such command 'adhoc'.\n", status: 2, steps: [] };
        assert.strictEqual(commandUnknown(click), true);
        assert.ok(failureOf(loader).error.includes('update PartCAD'));
    });

    test('a `pc` that has the command is not asked again, whatever it says', () => {
        // A failure is a result: the JSON says why, and the reason may mention anything.
        const answered = {
            stdout: '{"ok": false, "path": "x.step", "error": "Unknown command in the file"}',
            stderr: 'Unknown command',
            status: 1,
            steps: [],
        };
        assert.strictEqual(commandUnknown(answered), false);
        assert.strictEqual(commandUnknown({ stdout: '', stderr: 'Segmentation fault' }), false);
    });

    test('a failure from a `pc` that reports no attempt is read as it was', () => {
        const failure = failureOf({
            stdout: '{"ok": false, "tool": "freecad", "path": "x.step", "error": "FreeCAD was not found on this machine."}',
            stderr: '',
            status: 1,
            steps: [],
        });
        assert.strictEqual(failure.error, 'FreeCAD was not found on this machine.');
        // Absent, not null: that `pc` did not say no route was chosen.
        assert.strictEqual(failure.method, undefined);
        assert.deepStrictEqual(failure.steps, []);
    });
});
