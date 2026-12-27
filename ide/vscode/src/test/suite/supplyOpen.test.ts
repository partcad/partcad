//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What `pc supply open --json` prints, read, and `pc login` run as a task.
//

import * as assert from 'assert';

import { runAsTask } from '../../common/loginTask';
import { readInventoryAnswer } from '../../common/supplyOpen';

/** One run of `pc supply open --json` that printed ``report``. */
function printed(report: unknown, stderr = '') {
    return readInventoryAnswer({ stdout: `${JSON.stringify(report)}\n`, stderr, status: 0 });
}

suite('Reading what pc supply open says', () => {
    test('a page that was opened, and an inventory that has none', () => {
        const url = 'https://a.example/1';
        assert.deepStrictEqual(printed({ ok: true, opened: true, browser: 'Firefox', url, message: '3 left' }), {
            outcome: 'opened',
            browser: 'Firefox',
            message: '3 left',
        });
        assert.deepStrictEqual(printed({ ok: true, opened: false, url: null, message: 'Drawer 5' }), {
            outcome: 'said',
            message: 'Drawer 5',
        });
    });

    test('what a supplier wants or lacks is told apart from a failure', () => {
        assert.deepStrictEqual(printed({ ok: false, provider: '//p:s', error: 'no key', login: true }), {
            outcome: 'login',
            provider: '//p:s',
            message: 'no key',
        });
        assert.deepStrictEqual(printed({ ok: false, error: 'has none', unsupported: true }), {
            outcome: 'unsupported',
        });
    });

    test('a failure says why, with what the supplier logged, and has a web page or no page at all', () => {
        assert.deepStrictEqual(printed({ ok: false, error: '//p:s failed', log: ['the server is down'] }), {
            outcome: 'failed',
            error: '//p:s failed: the server is down',
        });
        const url = 'https://a.example/1';
        assert.deepStrictEqual(printed({ ok: false, error: 'no display', url }), {
            outcome: 'failed',
            error: 'no display',
            url,
        });
        for (const other of ['file:///etc/passwd', 'vscode://x/y', 'https://a b', 7, null]) {
            assert.ok(!('url' in printed({ ok: false, error: 'no', url: other })), `${other}`);
        }
    });

    test('a pc from before the command has nothing to open with, and one that died is a failure', () => {
        const run = { stdout: '', status: 2 };
        assert.deepStrictEqual(readInventoryAnswer({ ...run, stderr: "Error: No such command 'open'." }), {
            outcome: 'unsupported',
        });
        const died = readInventoryAnswer({ ...run, stderr: 'Traceback' });
        assert.strictEqual(died.outcome, 'failed');
        assert.ok(died.outcome === 'failed' && died.error.includes('(2)'), JSON.stringify(died));
    });
});

suite('Logging in, as a task', () => {
    const [shell, flag] = process.platform === 'win32' ? ['cmd.exe', '/c'] : ['/bin/sh', '-c'];

    test('says whether what ran in the terminal succeeded', async function () {
        this.timeout(60000);
        const options = { cwd: __dirname };
        assert.strictEqual(await runAsTask('Log in to //p:good', shell, [flag, 'exit 0'], options), true);
        assert.strictEqual(await runAsTask('Log in to //p:bad', shell, [flag, 'exit 3'], options), false);
    });

    test('two at once each say how their own went', async function () {
        this.timeout(60000);
        const wait = process.platform === 'win32' ? 'ping -n 4 127.0.0.1 > nul &' : 'sleep 3;';
        const options = { cwd: __dirname };
        const both = async (one: string, other: string) =>
            Promise.all([
                runAsTask(one, shell, [flag, `${wait} exit 0`], options),
                runAsTask(other, shell, [flag, 'exit 3'], options),
            ]);
        // To two suppliers, and to one of the same name in two packages.
        assert.deepStrictEqual(await both('Log in to //p:slow', 'Log in to //p:quick'), [true, false]);
        assert.deepStrictEqual(await both('Log in to //p:same', 'Log in to //p:same'), [true, false]);
    });
});
