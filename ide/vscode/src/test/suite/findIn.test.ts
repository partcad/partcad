//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// "Find in..." on an object that names a vendor and an SKU: on which rows it
// is, that nobody is asked before it is used, and what is asked then -- with
// the editor replaced by a record of what was put up and what was run.
//

import * as assert from 'assert';
import * as fs from 'fs';
import * as path from 'path';
import * as vscode from 'vscode';

import { REQUEST_CANCELLED } from '../../common/cancellation';
import { FindInUi, ObjectToFind, SupplierItem, findIn, orderedBy, supplierItem } from '../../findIn';
import {
    ITEM_TYPE_ASSEMBLY,
    ITEM_TYPE_INTERFACE,
    ITEM_TYPE_PART,
    ITEM_TYPE_SKETCH,
    PartcadItem,
} from '../../PartcadItem';

type MenuEntry = { command?: string; submenu?: string; when?: string };

const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', '..', 'package.json'), 'utf8'));
const menus: Record<string, MenuEntry[]> = manifest.contributes.menus;

const SOLD = { vendor: 'acme', sku: 'M3-10' };
const SCREW: ObjectToFind = { name: 'screw', pkg: '//pub/std', config: SOLD };
const STORES = ['//east:store', '//west:store;currency=EUR'];
/** What `pc supply open` comes to for a supplier with no inventory to open. */
const NOTHING_TO_OPEN = { outcome: 'unsupported' };
/** The line of a cart the daemon answers about. */
const LINE = '//pub/std:screw#1';

function row(itemType: string, extra: object): PartcadItem {
    return new PartcadItem(undefined, 'screw', '//', { name: 'screw', type: 'step', ...extra }, undefined, itemType);
}

/** Whether the Explorer's menu has "Find in..." on ``item``. */
function offered(item: PartcadItem): boolean {
    const entry = menus['view/item/context'].find((menu) => menu.command === 'partcad.findIn');
    const pattern = /^view == partcadExplorer && viewItem =~ \/(.*)\/$/.exec(entry?.when ?? '');
    assert.ok(pattern, entry?.when);
    return new RegExp(pattern[1]).test(item.contextValue ?? '');
}

/**
 * The daemon and the editor: ``answers`` are what it says, in turn; ``choose``
 * is what the user does with the list, and ``agree`` whether they press the
 * button they are offered.
 */
function harness(
    answers: (unknown | Error)[],
    choose: (items: SupplierItem[]) => SupplierItem | undefined = (items) => items[0],
    agree = true,
) {
    const recorded = {
        ran: [] as { command: string; args: any }[],
        titles: [] as string[],
        listed: [] as SupplierItem[],
        progress: [] as string[],
        said: [] as [string, string][],
        offered: [] as [string, string][],
        links: [] as string[],
    };
    const ui: FindInUi = {
        pick: async (title, suppliers) => {
            recorded.titles.push(title);
            recorded.listed = await suppliers;
            return recorded.listed.length ? choose(recorded.listed) : undefined;
        },
        info: (message) => recorded.said.push(['info', message]),
        warn: (message) => recorded.said.push(['warning', message]),
        error: (message) => recorded.said.push(['error', message]),
        offer: async (message, action) => {
            recorded.offered.push([action, message]);
            return agree;
        },
        openLink: async (url) => recorded.links.push(url),
        progress: (title, task) => {
            recorded.progress.push(title);
            return task();
        },
        run: async (command, args) => {
            recorded.ran.push({ command, args });
            const answer = answers.shift();
            if (answer instanceof Error) {
                throw answer;
            }
            return answer;
        },
    };
    return { recorded, ui };
}

suite('The Explorer\'s "Find in..."', () => {
    test('is on the parts and the assemblies that declare a vendor and an SKU, and on nothing else', () => {
        assert.ok(offered(row(ITEM_TYPE_PART, SOLD)));
        assert.ok(offered(row(ITEM_TYPE_ASSEMBLY, SOLD)));
        // An SKU of digits alone is a number in YAML.
        assert.ok(offered(row(ITEM_TYPE_PART, { vendor: 'acme', sku: 912830 })));

        for (const half of [{}, { vendor: 'acme' }, { sku: 'M3-10' }, { vendor: '', sku: 'M3-10' }, { sku: null }]) {
            assert.ok(!offered(row(ITEM_TYPE_PART, half)), JSON.stringify(half));
        }
        assert.ok(!offered(row(ITEM_TYPE_SKETCH, SOLD)));
        assert.ok(!offered(row(ITEM_TYPE_INTERFACE, SOLD)));
    });

    test('leaves the value every other menu compares as it was', () => {
        const sold = row(ITEM_TYPE_PART, SOLD).contextValue;
        assert.strictEqual(sold, `${row(ITEM_TYPE_PART, {}).contextValue};findIn`);
        assert.ok(/^part(;|$)/.test(sold ?? ''), sold);
    });

    test('is a command of the menu alone, paused while an object is edited elsewhere', () => {
        const command = manifest.contributes.commands.find((entry: any) => entry.command === 'partcad.findIn');
        assert.strictEqual(command?.title, 'Find in...');
        assert.strictEqual(command?.enablement, '!partcad.editingExternally');
        assert.strictEqual(menus.commandPalette.find((menu) => menu.command === 'partcad.findIn')?.when, 'false');
    });

    test('reads what an object is ordered by off its own declaration', () => {
        assert.strictEqual(orderedBy(SOLD), 'acme M3-10');
        assert.strictEqual(orderedBy({ vendor: 'acme', sku: 912830 }), 'acme 912830');
        assert.strictEqual(orderedBy({ vendor: 'acme' }), undefined);
        assert.strictEqual(orderedBy(undefined), undefined);
    });
});

suite('Finding an object at its suppliers', () => {
    test('the suppliers are listed without any being asked, and the one picked is opened on the object', async () => {
        const { recorded, ui } = harness(
            [{ [LINE]: STORES }, { outcome: 'opened', browser: 'Firefox', message: '20 in stock' }],
            (items) => items.find((item) => item.supplier === STORES[1]),
        );

        await findIn({ ...SCREW, root: '/work/partcad.yaml' }, ui);

        assert.deepStrictEqual(recorded.titles, ['Find screw (acme M3-10) in...']);
        assert.deepStrictEqual(recorded.listed, [
            { label: 'store', description: '//east', supplier: '//east:store' },
            { label: 'store;currency=EUR', description: '//west', supplier: '//west:store;currency=EUR' },
        ]);
        assert.deepStrictEqual(
            recorded.ran.map(({ command }) => command),
            ['partcad.supplyFindList', 'partcad.supplyOpen'],
        );
        assert.deepStrictEqual(recorded.ran[0].args.objects, ['//pub/std:screw']);
        assert.deepStrictEqual(recorded.ran[1].args, {
            provider: '//west:store;currency=EUR',
            object: '//pub/std:screw',
            root: '/work/partcad.yaml',
        });
        assert.deepStrictEqual(recorded.progress, ['Opening screw at store;currency=EUR (//west)']);
        assert.deepStrictEqual(recorded.said, [
            ['info', "Opened 'screw' at store;currency=EUR (//west) in Firefox. 20 in stock"],
        ]);
    });

    test('an inventory that is no page is told in its own words', async () => {
        const { recorded, ui } = harness([{ [LINE]: STORES }, { outcome: 'said', message: 'Drawer 5' }]);

        await findIn(SCREW, ui);

        assert.deepStrictEqual(recorded.said, [['info', 'store (//east): Drawer 5']]);
    });

    test('a supplier with no inventory to open is asked whether it has it', async () => {
        for (const [has, said] of [
            [[STORES[0]], "store (//east) has 'screw'."],
            [[], "store (//east) does not have 'screw'."],
        ] as [string[], string][]) {
            const { recorded, ui } = harness([{ [LINE]: STORES }, NOTHING_TO_OPEN, { [LINE]: has }]);

            await findIn(SCREW, ui);

            assert.strictEqual(recorded.ran[2].command, 'partcad.supplyFind');
            assert.deepStrictEqual(recorded.ran[2].args, { objects: ['//pub/std:screw'], provider: STORES[0] });
            assert.strictEqual(recorded.progress[1], 'Looking for screw at store (//east)');
            assert.deepStrictEqual(recorded.said, [['info', said]]);
        }
    });

    test('a supplier that wants a login is opened once the user has logged in', async () => {
        const wanted = { outcome: 'login', provider: '//east:store', message: 'no API key' };
        const { recorded, ui } = harness([
            { [LINE]: STORES },
            wanted,
            true,
            { outcome: 'opened', browser: 'Firefox', message: '' },
        ]);

        await findIn({ ...SCREW, root: '/work' }, ui);

        assert.deepStrictEqual(recorded.offered, [['Log In', 'store (//east) wants you to log in first: no API key']]);
        assert.deepStrictEqual(
            recorded.ran.slice(1).map(({ command, args }) => [command, args.plugin ?? args.provider, args.root]),
            [
                ['partcad.supplyOpen', '//east:store', '/work'],
                ['partcad.login', '//east:store', '/work'],
                ['partcad.supplyOpen', '//east:store', '/work'],
            ],
        );
        assert.deepStrictEqual(recorded.said, [['info', "Opened 'screw' at store (//east) in Firefox."]]);

        // Not now: nothing more is asked, and nothing is said about a choice the user made.
        const declined = harness([{ [LINE]: STORES }, wanted], undefined, false);
        await findIn(SCREW, declined.ui);
        assert.strictEqual(declined.recorded.ran.length, 2);
        assert.deepStrictEqual(declined.recorded.said, []);

        // A login that failed, and one the supplier is not satisfied with, end there.
        const failed = harness([{ [LINE]: STORES }, wanted, false]);
        await findIn(SCREW, failed.ui);
        assert.strictEqual(failed.recorded.ran.length, 3);
        assert.strictEqual(failed.recorded.said[0][0], 'error');
        const refused = harness([{ [LINE]: STORES }, wanted, true, wanted]);
        await findIn(SCREW, refused.ui);
        assert.strictEqual(refused.recorded.ran.length, 4);
        assert.deepStrictEqual(refused.recorded.said, [
            ['error', 'store (//east) does not take the login: no API key'],
        ]);
    });

    test('a page PartCAD has no browser for is offered as a link', async () => {
        const url = 'https://east.example/M3-10';
        const { recorded, ui } = harness([{ [LINE]: STORES }, { outcome: 'failed', error: 'no display', url }]);
        await findIn(SCREW, ui);
        assert.deepStrictEqual(recorded.offered, [
            ['Open Link', "Could not open 'screw' at store (//east): no display"],
        ]);
        assert.deepStrictEqual(recorded.links, [url]);

        // Nothing to open: said, and that is all.
        const nowhere = harness([{ [LINE]: STORES }, { outcome: 'failed', error: 'the server is down' }]);
        await findIn(SCREW, nowhere.ui);
        assert.deepStrictEqual(nowhere.recorded.offered, []);
        assert.deepStrictEqual(nowhere.recorded.said, [
            ['error', "Could not open 'screw' at store (//east): the server is down"],
        ]);
    });

    test('nobody to look for it at is said, with what to do about it', async () => {
        const { recorded, ui } = harness([{ [LINE]: [] }]);

        await findIn(SCREW, ui);

        assert.strictEqual(recorded.ran.length, 1);
        assert.strictEqual(recorded.said.length, 1);
        assert.strictEqual(recorded.said[0][0], 'warning');
        assert.ok(recorded.said[0][1].includes("under 'suppliers:' in the 'partcad.yaml' of //pub/std"));
    });

    test('a list that is closed asks no supplier, and stops being looked up', async () => {
        const { recorded, ui } = harness([]);
        let token: vscode.CancellationToken | undefined;
        ui.run = (command, args: any) => {
            recorded.ran.push({ command, args });
            token = args.cancellation;
            return new Promise((_resolve, reject) =>
                token?.onCancellationRequested(() =>
                    reject(Object.assign(new Error('Request cancelled'), { code: REQUEST_CANCELLED })),
                ),
            );
        };
        // Closed before the answer.
        ui.pick = async (_title, suppliers) => {
            suppliers.catch(() => undefined);
            return undefined;
        };

        await findIn(SCREW, ui);

        assert.strictEqual(recorded.ran.length, 1);
        assert.ok(token?.isCancellationRequested);
        assert.deepStrictEqual(recorded.said, []);
    });

    test('what fails is said, for the list and for the supplier', async () => {
        const list = harness([new Error('the connection was lost')]);
        await findIn(SCREW, list.ui);
        assert.deepStrictEqual(list.recorded.said, [
            ['error', "Could not look up who 'screw' can be looked for at: the connection was lost"],
        ]);

        // A service from before it could list them refuses, and is not asked to search instead.
        const older = harness([Object.assign(new Error('Method not found: supply.find.list'), { code: -32601 })]);
        await findIn(SCREW, older.ui);
        assert.strictEqual(older.recorded.ran.length, 1);
        assert.strictEqual(older.recorded.said.length, 1);
        assert.ok(older.recorded.said[0][1].includes('Update it, or restart it'), older.recorded.said[0][1]);

        // No package loaded, or a supplier that is gone: said in the output, and answered with nothing.
        const supplier = harness([{ [LINE]: STORES }, NOTHING_TO_OPEN, null]);
        await findIn(SCREW, supplier.ui);
        assert.strictEqual(supplier.recorded.said.length, 1);
        assert.strictEqual(supplier.recorded.said[0][0], 'error');
        assert.ok(supplier.recorded.said[0][1].startsWith("Could not look for 'screw' at store (//east): "));
    });

    test("the editor's own list closes itself when there is nobody to list", async () => {
        // The default list, which 'harness' stands in for above.
        const { recorded, ui } = harness([{ [LINE]: [] }]);
        const { pick: _pick, ...rest } = ui;
        await findIn(SCREW, rest);
        assert.strictEqual(recorded.said[0]?.[0], 'warning');
    });

    test('a line nobody has is none, whichever way the service says so', async () => {
        const { recorded, ui } = harness([{ [LINE]: {} }]);

        await findIn(SCREW, ui);

        assert.deepStrictEqual(recorded.listed, []);
        assert.strictEqual(recorded.said[0]?.[0], 'warning');
    });

    test('a supplier is shown by its name, with its package beside it', () => {
        assert.deepStrictEqual(supplierItem('//:shop'), { label: 'shop', description: '//', supplier: '//:shop' });
        assert.deepStrictEqual(supplierItem('shop'), { label: 'shop', supplier: 'shop' });
    });
});
