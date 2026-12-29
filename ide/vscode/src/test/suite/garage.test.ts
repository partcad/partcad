//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The garage: where the Build vs Buy choices are kept - in the internal state
// directory - and the file name each object's choices go under, which the CLI
// has to arrive at too, from Python.
//

// The keys below are PartCAD object names ('//pkg:arm', ':gear'), which no
// naming convention is going to describe.
/* eslint-disable @typescript-eslint/naming-convention */

import * as assert from 'assert';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';

import {
    bvbPath,
    escapeName,
    readAllChoices,
    readChoices,
    readDefaultTools,
    withWorkshop,
    writeChoices,
} from '../../common/garage';
import {
    currentGarage,
    fallbackStateDir,
    partcadHome,
    resolvedStateDir,
    setStateDirResolution,
} from '../../common/stateDir';

suite('The garage', () => {
    // An internal state directory, as the backend reports one.
    let home: string;

    setup(() => {
        home = fs.mkdtempSync(path.join(os.tmpdir(), 'partcad-garage-'));
    });

    teardown(() => {
        fs.rmSync(home, { recursive: true, force: true });
    });

    test("an object's name is escaped as Python's quote(name, safe='') escapes it", () => {
        // Both expected values are what 'urllib.parse.quote' prints: the CLI
        // reads these files, and a file it cannot name is a choice it ignores.
        assert.strictEqual(escapeName('//pub/robots:arm'), '%2F%2Fpub%2Frobots%3Aarm');
        assert.strictEqual(escapeName("//pkg:a b*(x)!'~_.-é"), '%2F%2Fpkg%3Aa%20b%2A%28x%29%21%27~_.-%C3%A9');
    });

    test('the choices are kept under <internal state dir>/garage/default/bvb', () => {
        assert.strictEqual(
            bvbPath('//pkg:arm', home),
            path.join(home, 'garage', 'default', 'bvb', '%2F%2Fpkg%3Aarm.json'),
        );
    });

    test('with the default internal state directory that is ~/.partcad/garage/default/bvb, as it always was', () => {
        const user = path.resolve('/home/someone');
        assert.strictEqual(
            bvbPath('//pkg:arm', partcadHome(user)),
            path.join(user, '.partcad', 'garage', 'default', 'bvb', '%2F%2Fpkg%3Aarm.json'),
        );
    });

    test('unless told otherwise, the directory is the one the backend reported', async () => {
        setStateDirResolution(Promise.resolve({ path: home, origin: 'config' }));
        try {
            assert.strictEqual((await resolvedStateDir()).path, home);
            writeChoices('//pkg:arm', { '//pkg:bracket': 'buy' });
            assert.ok(fs.existsSync(path.join(home, 'garage', 'default', 'bvb', '%2F%2Fpkg%3Aarm.json')));
            assert.deepStrictEqual(readChoices('//pkg:arm'), { '//pkg:bracket': 'buy' });
            assert.deepStrictEqual(Object.keys(readAllChoices()), ['//pkg:arm']);
        } finally {
            // Back to what a window that has not started a backend knows.
            setStateDirResolution(undefined);
        }
        assert.deepStrictEqual(await resolvedStateDir(), fallbackStateDir());
    });

    test('what is written is read back, with the object it is for', () => {
        writeChoices('//pkg:arm', { '//pkg:bracket': 'build', '//pkg:motor': 'buy' }, home);

        assert.deepStrictEqual(readChoices('//pkg:arm', home), { '//pkg:bracket': 'build', '//pkg:motor': 'buy' });
        const stored = JSON.parse(fs.readFileSync(bvbPath('//pkg:arm', home), 'utf8'));
        assert.strictEqual(stored.object, '//pkg:arm');
        // Nothing left beside it from the write.
        assert.deepStrictEqual(fs.readdirSync(path.dirname(bvbPath('//pkg:arm', home))), ['%2F%2Fpkg%3Aarm.json']);
    });

    test('no file, a broken file and a value that is neither choice all read as no choice', () => {
        assert.deepStrictEqual(readChoices('//pkg:none', home), {});

        fs.mkdirSync(path.dirname(bvbPath('//pkg:broken', home)), { recursive: true });
        fs.writeFileSync(bvbPath('//pkg:broken', home), '{ not json');
        assert.deepStrictEqual(readChoices('//pkg:broken', home), {});

        fs.writeFileSync(
            bvbPath('//pkg:odd', home),
            JSON.stringify({ object: '//pkg:odd', choices: { '//pkg:a': 'steal', '//pkg:b': 'build' } }),
        );
        assert.deepStrictEqual(readChoices('//pkg:odd', home), { '//pkg:b': 'build' });
    });

    test("every object's choices are read by the name its file says, as 'pc bom' reads them", () => {
        assert.deepStrictEqual(readAllChoices(home), {});

        writeChoices('//pkg:arm', { '//pkg:bracket': 'build' }, home);
        writeChoices('//pkg:leg', { '//pkg:motor': 'buy' }, home);
        fs.writeFileSync(path.join(path.dirname(bvbPath('//pkg:arm', home)), 'broken.json'), '{ not json');

        assert.deepStrictEqual(readAllChoices(home), {
            '//pkg:arm': { '//pkg:bracket': 'build' },
            '//pkg:leg': { '//pkg:motor': 'buy' },
        });
    });

    test('another garage than the default one is read and written where PartCAD says it is in use', async () => {
        setStateDirResolution(Promise.resolve({ path: home, origin: 'default', garage: 'shop' }));
        try {
            await resolvedStateDir();
            assert.strictEqual(currentGarage(), 'shop');
            writeChoices('//pkg:arm', { '//pkg:bracket': 'build' });
            assert.ok(fs.existsSync(path.join(home, 'garage', 'shop', 'bvb', '%2F%2Fpkg%3Aarm.json')));
            assert.ok(!fs.existsSync(path.join(home, 'garage', 'default')));
        } finally {
            setStateDirResolution(undefined);
        }
        assert.strictEqual(currentGarage(), 'default');
    });

    suite('Its tools', () => {
        // As 'pc manuf tools add' writes them.
        function keep(content: string): void {
            const garage = path.join(home, 'garage', 'default');
            fs.mkdirSync(garage, { recursive: true });
            fs.writeFileSync(path.join(garage, 'tools.json'), content);
        }

        const TOOLS = JSON.stringify({
            tools: [
                { object: '//shop:old', type: '3d-printer' },
                { object: '//shop:mini', type: '3d-printer', default: true },
                { object: '//shop:ph2', type: 'driver', default: true },
                { object: '//shop:vise', type: 'holder', default: false },
            ],
        });

        test('are read as the default of each type', () => {
            keep(TOOLS);
            assert.deepStrictEqual(readDefaultTools(home), { '3d-printer': '//shop:mini', driver: '//shop:ph2' });
        });

        test('are none where there is no list, or none that can be read', () => {
            assert.deepStrictEqual(readDefaultTools(home), {});
            for (const broken of ['{', '[]', 'null', '{"tools": 3}', '{"tools": [null, {"default": true}]}']) {
                keep(broken);
                assert.deepStrictEqual(readDefaultTools(home), {}, broken);
            }
        });

        test('are sent, with the choices, to what makes something or judges how it is made', () => {
            keep(TOOLS);
            writeChoices('//pkg:arm', { '//pkg:bracket': 'build' }, home);
            assert.deepStrictEqual(withWorkshop('cam.settings', { object: 'arm' }, home), {
                object: 'arm',
                bvb: { '//pkg:arm': { '//pkg:bracket': 'build' } },
                tools: { '3d-printer': '//shop:mini', driver: '//shop:ph2' },
            });
        });

        test('are sent as none, and not left out, by a garage that has none', () => {
            // Left out, they say that whoever asks knows of no printers.
            assert.deepStrictEqual(withWorkshop('qual.report', {}, home), { bvb: {}, tools: {} });
        });

        test('are not sent over what a request says itself, nor to anything else', () => {
            keep(TOOLS);
            const said = { bvb: {}, tools: { '3d-printer': '//shop:old' } };
            assert.deepStrictEqual(withWorkshop('cae.analyze', said, home), said);
            const params = { package: '//pkg' };
            assert.strictEqual(withWorkshop('list.parts', params, home), params);
        });
    });
});
