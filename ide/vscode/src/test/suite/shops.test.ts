//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The shops: where they are kept - in the internal state directory - what may
// be the alias of one, and what is done to them and to their tools. The CLI
// reads and writes the same files from Python ('partcad_utils.shops'), so the
// cases here that name a path, an alias or what a file holds have twins in
// 'tests/partcad_utils/test_shops.py'.
//

// The keys below are PartCAD object names ('//pkg:arm', ':gear'), which no
// naming convention is going to describe.
/* eslint-disable @typescript-eslint/naming-convention */

import * as assert from 'assert';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';

import {
    addShop,
    aliasFor,
    aliasProblem,
    aliasTaken,
    bvbPath,
    changeAlias,
    describeShop,
    escapeName,
    freeAliasFor,
    nameProblem,
    putTool,
    readAllChoices,
    readChoices,
    readDefaultTools,
    readShop,
    readTools,
    removeShop,
    ShopError,
    shopAliases,
    shopName,
    takeTool,
    withWorkshop,
    writeChoices,
} from '../../common/shops';
import {
    chooseShop,
    currentShop,
    fallbackStateDir,
    onStateDirChanged,
    partcadHome,
    resolvedStateDir,
    setStateDirResolution,
} from '../../common/stateDir';

suite('The shop', () => {
    // An internal state directory, as the backend reports one.
    let home: string;

    setup(() => {
        home = fs.mkdtempSync(path.join(os.tmpdir(), 'partcad-shop-'));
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

    test('the choices are kept under <internal state dir>/shops/default/bvb', () => {
        assert.strictEqual(
            bvbPath('//pkg:arm', home),
            path.join(home, 'shops', 'default', 'bvb', '%2F%2Fpkg%3Aarm.json'),
        );
    });

    test('with the default internal state directory that is ~/.partcad/shops/default/bvb, as it always was', () => {
        const user = path.resolve('/home/someone');
        assert.strictEqual(
            bvbPath('//pkg:arm', partcadHome(user)),
            path.join(user, '.partcad', 'shops', 'default', 'bvb', '%2F%2Fpkg%3Aarm.json'),
        );
    });

    test('unless told otherwise, the directory is the one the backend reported', async () => {
        setStateDirResolution(Promise.resolve({ path: home, origin: 'config' }));
        try {
            assert.strictEqual((await resolvedStateDir()).path, home);
            writeChoices('//pkg:arm', { '//pkg:bracket': 'buy' });
            assert.ok(fs.existsSync(path.join(home, 'shops', 'default', 'bvb', '%2F%2Fpkg%3Aarm.json')));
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

    test('another shop than the default one is read and written where PartCAD says it is in use', async () => {
        setStateDirResolution(Promise.resolve({ path: home, origin: 'default', shop: 'lab' }));
        try {
            await resolvedStateDir();
            assert.strictEqual(currentShop(), 'lab');
            addShop('lab', {}, home);
            writeChoices('//pkg:arm', { '//pkg:bracket': 'build' });
            assert.ok(fs.existsSync(path.join(home, 'shops', 'lab', 'bvb', '%2F%2Fpkg%3Aarm.json')));
            assert.ok(!fs.existsSync(path.join(home, 'shops', 'default')));
        } finally {
            setStateDirResolution(undefined);
        }
        assert.strictEqual(currentShop(), 'default');
    });

    suite('Its tools', () => {
        // As 'pc manuf tools add' writes them.
        function keep(content: string): void {
            const shop = path.join(home, 'shops', 'default');
            fs.mkdirSync(shop, { recursive: true });
            fs.writeFileSync(path.join(shop, 'tools.json'), content);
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
            assert.deepStrictEqual(withWorkshop('assembly.guide', { object: 'arm' }, home), {
                object: 'arm',
                bvb: { '//pkg:arm': { '//pkg:bracket': 'build' } },
                tools: { '3d-printer': '//shop:mini', driver: '//shop:ph2' },
            });
        });

        test('are sent as none, and not left out, by a shop that has none', () => {
            // Left out, they say that whoever asks knows of no tools.
            assert.deepStrictEqual(withWorkshop('manufacturing.plan', {}, home), { bvb: {}, tools: {} });
        });

        test('are not sent over what a request says itself, nor to anything else', () => {
            keep(TOOLS);
            const said = { bvb: {}, tools: { '3d-printer': '//shop:old' } };
            assert.deepStrictEqual(withWorkshop('assembly.guide', said, home), said);
            const params = { package: '//pkg' };
            assert.strictEqual(withWorkshop('list.parts', params, home), params);
        });
    });

    suite('as they are managed', () => {
        const file = (...parts: string[]) => path.join(home, 'shops', ...parts);
        const read = (...parts: string[]) => JSON.parse(fs.readFileSync(file(...parts), 'utf8'));

        test('there is always the default one, called "My garage", before any file is written', () => {
            assert.deepStrictEqual(shopAliases(home), ['default']);
            assert.deepStrictEqual(readShop('default', home), {
                alias: 'default',
                name: 'My garage',
                tools: [],
                choices: 0,
            });
            assert.deepStrictEqual(fs.readdirSync(home), [], 'looking writes nothing');
        });

        test('a name is for people, and an alias is made of it', () => {
            for (const [name, alias] of [
                ['The lab, downstairs', 'the-lab-downstairs'],
                ['Café №2', 'cafe-no2'],
                ['  --  ', ''],
                ['Con', ''],
                ['工房', ''],
            ]) {
                assert.strictEqual(aliasFor(name), alias, name);
            }
            for (const name of ['  ', 'two\nlines', 'x'.repeat(81), 'a\u0007b']) {
                assert.ok(nameProblem(name), JSON.stringify(name));
            }
            assert.strictEqual(nameProblem('工房 №2'), undefined);
        });

        test('a name like one there is already gets an alias of its own, however long', () => {
            assert.strictEqual(freeAliasFor('The lab', home), 'the-lab');
            addShop('the-lab', {}, home);
            assert.strictEqual(freeAliasFor('The lab', home), 'the-lab-2');
            assert.strictEqual(freeAliasFor('工房', home), '', 'nothing to make one of');
            for (const length of [62, 63, 64, 70]) {
                const name = 'x'.repeat(length);
                addShop(freeAliasFor(name, home), {}, home);
                const next = freeAliasFor(name, home);
                assert.match(next, /^x+-\d$/);
                assert.strictEqual(aliasTaken(next, home), undefined, next);
            }
            // Cut where a word ends, it does not end in two dashes.
            addShop(`${'y'.repeat(61)}-zz`, {}, home);
            assert.strictEqual(freeAliasFor(`${'y'.repeat(61)} zz`, home), `${'y'.repeat(61)}-2`);
        });

        test('a list that cannot be read is not written over by what is changed in it', () => {
            fs.mkdirSync(file('default'), { recursive: true });
            for (const broken of ['{"tools": [{"object": "//pkg:mini"', '[]', '{"tools": 3}']) {
                fs.writeFileSync(file('default', 'tools.json'), broken);
                const refused = (error: Error) => error instanceof ShopError && /left as they are/.test(error.message);
                assert.throws(() => putTool('//pkg:ph2', 'driver', 'default', undefined, home), refused);
                assert.throws(() => takeTool('//pkg:mini', 'default', home), refused);
                assert.strictEqual(fs.readFileSync(file('default', 'tools.json'), 'utf8'), broken);
            }
        });

        test('a choice makes no shop: one that is not there is said not to be', () => {
            chooseShop('makerspace');
            try {
                assert.throws(
                    () => writeChoices('//pkg:arm', { '//pkg:bracket': 'buy' }, home),
                    /no shop 'makerspace'/,
                );
                assert.ok(!fs.existsSync(file('makerspace')));
            } finally {
                chooseShop(undefined);
            }
        });

        test('an alias that is no plain file name is no shop', () => {
            for (const alias of ['', '..', 'a/b', 'a\\b', '.hidden', '-x', 'CON', 'nul', 'x'.repeat(65), 'ü']) {
                assert.ok(aliasProblem(alias), JSON.stringify(alias));
                assert.throws(() => addShop(alias, {}, home), ShopError, alias);
                assert.throws(() => readShop(alias, home), ShopError, alias);
            }
        });

        test('one is made, described, given another alias and removed, in the files the CLI reads', () => {
            addShop('lab', { name: 'The lab' }, home);
            assert.deepStrictEqual(read('lab', 'shop.json'), { name: 'The lab' });
            assert.throws(() => addShop('LAB', {}, home), ShopError, 'one directory, where case is not told');
            assert.strictEqual(aliasTaken('LAB', home, 'lab'), undefined, 'but its own to have');

            describeShop('lab', { desc: 'Two printers' }, home);
            assert.deepStrictEqual(read('lab', 'shop.json'), { name: 'The lab', desc: 'Two printers' });
            describeShop('lab', { name: '', desc: '' }, home);
            assert.ok(!fs.existsSync(file('lab', 'shop.json')), 'nothing is said of it any more');
            assert.strictEqual(shopName('lab', home), 'lab');

            putTool('//pkg:mini', '3d-printer', 'lab', undefined, home);
            changeAlias('lab', 'attic', home);
            assert.deepStrictEqual(shopAliases(home), ['default', 'attic']);
            assert.strictEqual(readShop('attic', home).tools.length, 1);

            removeShop('attic', home);
            assert.deepStrictEqual(shopAliases(home), ['default']);
            assert.throws(() => describeShop('attic', { name: 'Gone' }, home), ShopError);
        });

        test('the default one keeps its alias and stays, and can be called something else', () => {
            assert.throws(() => changeAlias('default', 'attic', home), ShopError);
            assert.throws(() => removeShop('default', home), ShopError);
            describeShop('default', { name: 'The shed' }, home);
            assert.strictEqual(shopName('default', home), 'The shed');
        });

        test('a shop kept elsewhere through a link is let go of, and not emptied', () => {
            const elsewhere = path.join(home, 'elsewhere');
            fs.mkdirSync(elsewhere);
            fs.writeFileSync(path.join(elsewhere, 'tools.json'), '{}');
            fs.mkdirSync(file());
            // A junction, which is what Windows lets anybody make.
            fs.symlinkSync(elsewhere, file('linked'), 'junction');
            removeShop('linked', home);
            assert.deepStrictEqual(shopAliases(home), ['default']);
            assert.ok(fs.existsSync(path.join(elsewhere, 'tools.json')));
        });

        test('the first tool of a type is its default, and there is one at a time', () => {
            assert.strictEqual(putTool('//pkg:mini', '3d-printer', 'default', undefined, home), true);
            assert.strictEqual(putTool('//pkg:big', '3d-printer', 'default', undefined, home), false);
            assert.strictEqual(putTool('//pkg:ph2', 'driver', 'default', undefined, home), true);
            assert.strictEqual(putTool('//pkg:big', '3d-printer', 'default', true, home), true);
            assert.deepStrictEqual(read('default', 'tools.json'), {
                tools: [
                    { object: '//pkg:mini', type: '3d-printer', default: false },
                    { object: '//pkg:big', type: '3d-printer', default: true },
                    { object: '//pkg:ph2', type: 'driver', default: true },
                ],
            });

            // Another type than it was: what it was the default of has none, and it is not one of its own.
            assert.strictEqual(putTool('//pkg:big', 'cnc', 'default', undefined, home), false);
            assert.deepStrictEqual(readDefaultTools(home), { driver: '//pkg:ph2' });

            takeTool('//pkg:ph2', 'default', home);
            assert.deepStrictEqual(readDefaultTools(home), {}, 'no other is chosen for anybody');
        });

        test('a list somebody else wrote is read for what it holds, with one default of a type', () => {
            fs.mkdirSync(file('default'), { recursive: true });
            fs.writeFileSync(
                file('default', 'tools.json'),
                JSON.stringify({
                    tools: [
                        { object: '//a:b', type: 'saw', default: true },
                        { object: '//a:c', type: 'saw', default: true },
                        { object: '//a:b', type: 'cnc' },
                        { object: 7, type: 'saw' },
                        null,
                        'text',
                    ],
                }),
            );
            assert.deepStrictEqual(readTools(home), [
                { object: '//a:b', type: 'saw', default: true },
                { object: '//a:c', type: 'saw', default: false },
            ]);
        });

        test('what was kept when the directory was called garage is kept', () => {
            const former = path.join(home, 'garage', 'default', 'bvb');
            fs.mkdirSync(former, { recursive: true });
            fs.writeFileSync(
                path.join(former, `${escapeName('//pkg:top')}.json`),
                JSON.stringify({ object: '//pkg:top', choices: { '//pkg:arm': 'buy' } }),
            );
            assert.deepStrictEqual(readChoices('//pkg:top', home), { '//pkg:arm': 'buy' });
            assert.deepStrictEqual(fs.readdirSync(home), ['shops']);
        });
    });

    test('the one this window was told to work in is the one in use, whatever PartCAD is configured with', async () => {
        let told = 0;
        const listening = onStateDirChanged(() => (told += 1));
        setStateDirResolution(Promise.resolve({ path: home, origin: 'config', shop: 'lab' }));
        try {
            await resolvedStateDir();
            assert.strictEqual(currentShop(), 'lab');
            assert.strictEqual(told, 1);
            addShop('attic', {}, home);
            putTool('//pkg:mini', '3d-printer', 'attic');
            assert.deepStrictEqual(readDefaultTools(), {});
            chooseShop('attic');
            chooseShop('attic');
            assert.strictEqual(told, 2, 'the same one again is no change');
            assert.deepStrictEqual(readDefaultTools(), { '3d-printer': '//pkg:mini' });
            chooseShop(undefined);
            assert.strictEqual(currentShop(), 'lab');
        } finally {
            chooseShop(undefined);
            listening.dispose();
            // Back to what a window that has not started a backend knows.
            setStateDirResolution(Promise.resolve(fallbackStateDir()));
            await resolvedStateDir();
        }
    });
});
