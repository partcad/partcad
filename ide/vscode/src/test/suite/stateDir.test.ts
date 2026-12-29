//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// `partcad.internalStateDir`: what the service is started with, what is refused,
// what `pc` is understood to have answered, and what the notice offering another
// folder says and when.
//

import * as assert from 'assert';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';

import { serviceArgs } from '../../common/backend';
import { getInternalStateDirFromSetting } from '../../common/settings';
import {
    freeBytes,
    gigabytes,
    parseStateDirReport,
    partcadHome,
    STATE_DIR_ENV,
    STATE_DIR_OPTION,
    StateDirNotAbsolute,
    stateDirArgs,
    stateDirEnvValue,
} from '../../common/stateDir';
import { dataFolderNotice, failureOf, offersDataFolder } from '../../dataFolder';

suite('Where PartCAD keeps its data', () => {
    const data = path.resolve('/data/partcad');

    test('the names are the ones PartCAD reads', () => {
        // `pc --internal-state-dir` and `partcad_utils.user_config`'s variable;
        // nothing to import across the two languages, so stated in both.
        assert.strictEqual(STATE_DIR_OPTION, '--internal-state-dir');
        assert.strictEqual(STATE_DIR_ENV, 'PC_INTERNAL_STATE_DIR');
    });

    test('the service is started with the directory the setting names', () => {
        const args = serviceArgs('partcad', undefined, data);
        const at = args.indexOf('--internal-state-dir');
        assert.ok(at >= 0, `not in ${JSON.stringify(args)}`);
        assert.strictEqual(args[at + 1], data);
    });

    test('an empty setting passes nothing, leaving the directory to PartCAD', () => {
        assert.ok(!serviceArgs('partcad', undefined, '').includes('--internal-state-dir'));
        assert.deepStrictEqual(stateDirArgs(''), []);
        assert.deepStrictEqual(stateDirArgs('   '), []);
        assert.deepStrictEqual(stateDirArgs(undefined), []);
    });

    test('nothing in the settings sets it to begin with', () => {
        assert.strictEqual(getInternalStateDirFromSetting('partcad'), '');
    });

    test('a relative path is refused, not passed on', () => {
        for (const relative of ['partcad-data', path.join('.', 'data'), '~/partcad']) {
            assert.throws(() => stateDirArgs(relative), StateDirNotAbsolute, relative);
            assert.throws(() => serviceArgs('partcad', undefined, relative), StateDirNotAbsolute, relative);
            assert.strictEqual(stateDirEnvValue(relative), undefined, relative);
        }
        assert.match(new StateDirNotAbsolute('partcad-data').message, /not an absolute path/);
    });

    test("pc's answer is read from its JSON line", () => {
        const answer = JSON.stringify({ path: data, origin: 'config' });
        assert.deepStrictEqual(parseStateDirReport(`${answer}\n`), { path: data, origin: 'config' });
        // Anything before it is passed over.
        assert.deepStrictEqual(parseStateDirReport(`a warning\r\n${answer}\r\n`), { path: data, origin: 'config' });
        assert.strictEqual(parseStateDirReport(''), undefined);
        assert.strictEqual(parseStateDirReport(data), undefined, 'without --json it is only a path');
        assert.strictEqual(parseStateDirReport(JSON.stringify({ path: 'relative', origin: 'flag' })), undefined);
    });

    test("pc's answer says which shop is in use, where that pc knows of more than one", () => {
        const answer = { path: data, origin: 'config', shop: 'lab' };
        assert.deepStrictEqual(parseStateDirReport(JSON.stringify(answer)), answer);
        const refused = { ...answer, shopProblem: "'a/b' cannot be the alias of a shop" };
        assert.deepStrictEqual(parseStateDirReport(JSON.stringify(refused)), refused);
        assert.deepStrictEqual(parseStateDirReport(JSON.stringify({ ...answer, shop: null, shopProblem: null })), {
            path: data,
            origin: 'config',
        });
    });

    test("pc's answer is read as pc prints it, indented over several lines", () => {
        // What `pc system get internal-state-dir --json` writes: Python's
        // `json.dumps(..., indent=2)`, which this reproduces line for line.
        const printed = JSON.stringify(
            { path: data, origin: 'env', configured: null, freeBytes: 123456789, daemonProblem: null },
            null,
            2,
        );
        assert.ok(printed.split('\n').length > 3, 'the test has to be about several lines');
        assert.deepStrictEqual(parseStateDirReport(`${printed}\n`), { path: data, origin: 'env' });
        assert.deepStrictEqual(parseStateDirReport(`INFO: something first\r\n${printed.replace(/\n/g, '\r\n')}\r\n`), {
            path: data,
            origin: 'env',
        });
        // An object nested in the answer is not mistaken for it.
        const nested = JSON.stringify({ path: data, origin: 'flag', extra: { path: 'x' } }, null, 2);
        assert.deepStrictEqual(parseStateDirReport(nested), { path: data, origin: 'flag' });
    });

    test('with nothing to say otherwise, it is ~/.partcad', () => {
        assert.strictEqual(
            partcadHome(path.resolve('/home/someone')),
            path.join(path.resolve('/home/someone'), '.partcad'),
        );
    });

    test('the room left is asked of the nearest folder that exists', async () => {
        const root = fs.mkdtempSync(path.join(os.tmpdir(), 'partcad-state-'));
        try {
            // Not compared with the root's own: other processes write to the
            // same disk between the two questions.
            const free = await freeBytes(path.join(root, 'not', 'yet', 'made'));
            assert.ok(typeof free === 'number' && free >= 0, `${free}`);
        } finally {
            fs.rmSync(root, { recursive: true, force: true });
        }
    });
});

suite('The notice offering another data folder', () => {
    const folder = path.resolve('/home/someone/.partcad');

    test('it says where, how much room there is, and why that matters', () => {
        assert.strictEqual(
            dataFolderNotice(folder, 42.4 * 1024 ** 3),
            `PartCAD keeps sandboxes and caches in ${folder} (42 GB free); they can grow to tens of GB.`,
        );
        assert.strictEqual(gigabytes(1.25 * 1024 ** 3), '1.3');
    });

    test('where the room is unknown it is not mentioned', () => {
        assert.strictEqual(
            dataFolderNotice(folder, undefined),
            `PartCAD keeps sandboxes and caches in ${folder}; they can grow to tens of GB.`,
        );
    });

    test('it is offered only where nothing chose the folder, once, and with notifications on', () => {
        const unchosen = { stated: '', origin: 'default', offered: false, notifications: 'always' };
        assert.strictEqual(offersDataFolder(unchosen), true);
        assert.strictEqual(offersDataFolder({ ...unchosen, stated: folder }), false);
        for (const origin of ['flag', 'env', 'config', 'fallback']) {
            assert.strictEqual(offersDataFolder({ ...unchosen, origin }), false, origin);
        }
        assert.strictEqual(offersDataFolder({ ...unchosen, offered: true }), false);
        for (const notifications of ['off', 'onError', 'onWarning']) {
            assert.strictEqual(offersDataFolder({ ...unchosen, notifications }), false, notifications);
        }
    });

    test("a refusal is shown as pc's own error line", () => {
        const failed = new Error(
            'pc system set internal-state-dir /x failed: Command failed: pc --no-ansi system set internal-state-dir /x\n' +
                '2026-12-09T10:00:00.000Z INFO:partcad:stopping the daemons\n' +
                '2026-12-09T10:00:00.100Z ERROR:partcad:/x is not writable\n' +
                '2026-12-09T10:00:00.200Z DONE: system set: 0.2s\n',
        );
        assert.strictEqual(failureOf(failed), '/x is not writable');
        assert.strictEqual(failureOf(new Error('Error: Invalid value for DIRECTORY')), 'Invalid value for DIRECTORY');
    });
});
