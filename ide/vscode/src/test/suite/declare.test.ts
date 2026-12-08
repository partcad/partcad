//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Declaring an object whose name the package has already.
//

import * as assert from 'assert';

import { declare, EXISTS, isExistsRefusal, USAGE_ERROR } from '../../common/declare';

function refusal(message: string, code?: string) {
    return Object.assign(new Error(message), { code: USAGE_ERROR, data: code ? { code } : undefined });
}

function recording(answer: boolean) {
    const asked: string[] = [];
    const failures: string[] = [];
    return {
        asked,
        failures,
        ui: {
            confirmReplace: async (message: string) => {
                asked.push(message);
                return answer;
            },
            reportFailure: async (message: string) => {
                failures.push(message);
            },
        },
    };
}

suite('Declaring an object whose name is taken', () => {
    test('a name that is free is declared without a question', async () => {
        const sent: boolean[] = [];
        const ui = recording(true);
        assert.strictEqual(await declare(async (replace) => sent.push(replace), ui.ui), 'declared');
        assert.deepStrictEqual(sent, [false]);
        assert.deepStrictEqual(ui.asked, []);
    });

    test('a taken name is asked about, and sent again with replace', async () => {
        const sent: boolean[] = [];
        const ui = recording(true);
        const ok = await declare(async (replace) => {
            sent.push(replace);
            if (!replace) {
                throw refusal("ERROR: '//' already declares the part 'bracket': say '--replace' to replace it", EXISTS);
            }
        }, ui.ui);
        assert.strictEqual(ok, 'declared');
        assert.deepStrictEqual(sent, [false, true]);
        assert.deepStrictEqual(ui.asked, ["'//' already declares the part 'bracket': say '--replace' to replace it"]);
        assert.deepStrictEqual(ui.failures, []);
    });

    test('declining replaces nothing', async () => {
        const sent: boolean[] = [];
        const ui = recording(false);
        const ok = await declare(async (replace) => {
            sent.push(replace);
            throw refusal('taken', EXISTS);
        }, ui.ui);
        assert.strictEqual(ok, 'refused');
        assert.deepStrictEqual(sent, [false]);
        assert.deepStrictEqual(ui.failures, []);
    });

    test('any other failure is reported, and not asked about', async () => {
        const ui = recording(true);
        const ok = await declare(async () => {
            throw refusal("ERROR: Can't add files outside of the package");
        }, ui.ui);
        assert.strictEqual(ok, 'refused');
        assert.deepStrictEqual(ui.asked, []);
        assert.deepStrictEqual(ui.failures, ["Can't add files outside of the package"]);
        assert.strictEqual(isExistsRefusal({ code: -32603, data: { code: EXISTS } }), false);
    });

    test('a request that got no answer may have been declared, and says so', async () => {
        // The connection closed after the service wrote the declaration and
        // before it answered: nothing says the object was not added, so the
        // caller keeps what it wrote for it.
        const ui = recording(true);
        const ok = await declare(async () => {
            throw new Error('Connection is closed.');
        }, ui.ui);
        assert.strictEqual(ok, 'unknown');
        assert.deepStrictEqual(ui.asked, []);
        assert.strictEqual(ui.failures.length, 1);
        assert.match(ui.failures[0], /may have been added/);
    });
});
