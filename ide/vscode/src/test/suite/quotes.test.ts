//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The quotes a shop keeps: what is read, what a daemon is sent of them, and what is kept of
// what it answers. PartCAD's own ('partcad_utils.quotes') reads and writes the same files, so
// both are held to one sample, 'tests/partcad_utils/data/shop_quotes.json', and the cases
// here have twins in 'tests/partcad_utils/test_quotes.py'.
//

import * as assert from 'assert';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';

import { sameDirectory } from '../../common/loadedPackage';
import {
    askForOneAgain,
    askForQuotes,
    forget,
    keep,
    KEPT_FOR,
    loadQuotes,
    now,
    Quote,
    quotesDirectory,
    replaced,
    toAskAgain,
    toSend,
} from '../../common/quotes';
import { shopAliases, ShopError } from '../../common/shops';

const SAMPLE_FILE = path.join(
    __dirname,
    '..',
    '..',
    '..',
    '..',
    '..',
    'tests',
    'partcad_utils',
    'data',
    'shop_quotes.json',
);

suite('The quotes of a shop', () => {
    const sample = JSON.parse(fs.readFileSync(SAMPLE_FILE, 'utf8'));
    const NOW: number = sample.now;
    const PENDING = '00000000000000b2';
    const FAILED = '00000000000000d4';
    let home: string;
    let directory: string;

    setup(() => {
        home = fs.mkdtempSync(path.join(os.tmpdir(), 'partcad-quotes-'));
        directory = quotesDirectory('default', home);
        fs.mkdirSync(directory, { recursive: true });
        for (const [name, content] of Object.entries(sample.files)) {
            fs.writeFileSync(path.join(directory, name), JSON.stringify(content));
        }
        fs.writeFileSync(path.join(directory, '00000000000000f9.json'), '{');
    });

    teardown(() => fs.rmSync(home, { recursive: true, force: true }));

    const load = () => loadQuotes('default', home, NOW);
    const kept = (name: string) => JSON.parse(fs.readFileSync(path.join(directory, name), 'utf8'));

    test('what has run out is removed, and what is no quote is passed over', () => {
        const before = fs.readdirSync(directory);
        assert.deepStrictEqual(
            load().map((quote) => quote.id),
            sample.read,
        );
        const after = fs.readdirSync(directory);
        assert.deepStrictEqual(
            before.filter((name) => !after.includes(name)),
            sample.removed,
        );
    });

    test('a shop with none has none, and is not made by asking', () => {
        assert.deepStrictEqual(loadQuotes('lab', home), []);
        assert.deepStrictEqual(shopAliases(home), ['default']);
    });

    test('what a daemon is sent of them', () => {
        const quotes = load();
        assert.deepStrictEqual(toSend(quotes, NOW), sample.sent);
        const pending = quotes.find((quote) => quote.id === PENDING) as Quote;
        assert.deepStrictEqual(toAskAgain(pending, NOW), sample.askedAgain);
        // And of one that has just failed, that it is not to be tried again.
        const sent = toSend(quotes, NOW, true);
        assert.deepStrictEqual(sent[FAILED], { ...sample.sent[FAILED], stands: true, error: 'there is no API key' });
        assert.deepStrictEqual(sent[PENDING], sample.sent[PENDING]);
    });

    test('what is kept of an answer', () => {
        const file = path.join(directory, '00000000000000a1.json');
        const unchanged = fs.readFileSync(file, 'utf8');
        const about = { workspace: '/work/robot', objects: ['//:kit'] };
        const quotes = keep(sample.records, 'default', about, home, NOW);
        assert.deepStrictEqual(
            quotes.map((quote) => quote.id),
            sample.records.map((record: { id: string }) => record.id),
        );
        for (const [name, content] of Object.entries(sample.written)) {
            assert.deepStrictEqual(kept(name), content);
        }
        assert.strictEqual(fs.readFileSync(file, 'utf8'), unchanged);
        assert.ok(!fs.readdirSync(directory).some((name) => name.endsWith('.tmp')));
    });

    test('they are for their owner alone to read', function () {
        if (process.platform === 'win32') {
            this.skip();
        }
        keep(sample.records.slice(0, 1), 'lab', {}, home, NOW);
        const inLab = quotesDirectory('lab', home);
        const mode = (file: string) => fs.statSync(file).mode & 0o777;
        assert.strictEqual(mode(inLab), 0o700);
        assert.strictEqual(mode(path.join(inLab, `${PENDING}.json`)), 0o600);
    });

    test('an id is no path', () => {
        for (const id of ['', '../tools', 'notes', '0000000G', undefined]) {
            assert.throws(() => forget(id as string, 'default', home), ShopError);
            assert.throws(() => keep([{ ...sample.records[0], id }], 'default', {}, home), ShopError);
        }
        forget('00000000000000ff', 'default', home);
    });

    test('what is no longer what it was asked for is replaced, and a quote stands', () => {
        const [pending, , , done] = load();
        const other = [{ ...pending, id: '00000000000000aa' }];
        assert.ok(!replaced(pending, [pending], 'default', home) && !replaced(pending, [], 'default', home));
        assert.ok(replaced(pending, other, 'default', home) && replaced(done, other, 'default', home));
        const left = fs.readdirSync(directory);
        assert.ok(left.includes(`${done.id}.json`) && !left.includes(`${pending.id}.json`));
    });

    // From here on by the clock on the wall, by which all of the sample has long run out.
    const record = { id: PENDING, provider: '//x3d:x3d', items: [{ name: '//:knob', count: 1 }], state: { ticket: 7 } };
    const place = () => ({ shop: 'lab', stateDir: home, workspace: '/work/robot' });

    test('a request goes with what is kept, and what comes of it is kept and shown to nobody', async () => {
        const asked: Record<string, any>[] = [];
        const ask = async (params: Record<string, unknown>) => {
            asked.push(params);
            const status = asked.length > 2 ? 'failed' : 'pending';
            return { items: [], retryAfter: 60, records: [{ ...record, status, retryAfter: 60, error: 'no key' }] };
        };
        const params = { package: '//', object: 'kit' };
        for (const how of [undefined, 'more', 'anew', 'more'] as const) {
            const answer = await askForQuotes(ask, params, place(), ['//:kit'], how);
            assert.deepStrictEqual(answer, { items: [], retryAfter: 60 });
        }
        assert.deepStrictEqual(asked[0], { ...params, quotes: {} });
        const second = asked[1].quotes[PENDING];
        assert.deepStrictEqual([second.status, second.state], ['pending', { ticket: 7 }]);
        assert.deepStrictEqual(
            asked.map((sent) => sent.refresh),
            [undefined, undefined, true, undefined],
        );
        // It failed in the third, and the fourth is the same one asked again by itself.
        assert.strictEqual(asked[3].quotes[PENDING].stands, true);
        const [quote] = loadQuotes('lab', home);
        assert.deepStrictEqual([quote.workspace, quote.objects], ['/work/robot', ['//:kit']]);
        assert.ok(Math.abs(quote.expires - now() - KEPT_FOR) < 60);

        // A daemon from before there was anything to keep.
        assert.deepStrictEqual(await askForQuotes(async () => ({ items: [1] }), params, place(), []), { items: [1] });
        assert.strictEqual(await askForQuotes(async () => null, params, place(), []), null);
    });

    test('one is asked for again, and is another where it is of something else now', async () => {
        const [quote] = keep([{ ...record, status: 'pending', retryAfter: 0 }], 'lab', { objects: ['//:kit'] }, home);
        const asked: any[] = [];
        const answers = [
            { ...record, status: 'pending', retryAfter: 0 },
            { ...record, id: '00000000000000cc', status: 'completed', answer: { price: 5 } },
        ];
        const ask = async (params: any) => {
            asked.push(params);
            return { quotes: {}, records: [answers[asked.length - 1]] };
        };
        const again = await askForOneAgain(ask, quote, place(), false);
        assert.deepStrictEqual([again.replaced, again.quotes[0].asked], [false, quote.asked]);
        const other = await askForOneAgain(ask, quote, place(), true);
        assert.deepStrictEqual([other.replaced, other.quotes[0].objects], [true, ['//:kit']]);
        assert.deepStrictEqual(
            asked.map((sent) => [sent.quote.id, sent.quote.state, sent.refresh]),
            [
                [PENDING, { ticket: 7 }, false],
                [PENDING, { ticket: 7 }, true],
            ],
        );
        assert.deepStrictEqual(
            loadQuotes('lab', home).map((one) => one.id),
            ['00000000000000cc'],
        );
    });

    test('a directory is the same one by any of its names', () => {
        const link = path.join(home, 'link');
        fs.symlinkSync(directory, link, 'junction');
        assert.ok(sameDirectory(directory, link) && sameDirectory(`${directory}${path.sep}`, directory));
        assert.ok(!sameDirectory(directory, home) && !sameDirectory('/not/here', '/nor/here'));
    });
});
