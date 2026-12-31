//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// "My Shops": the rows it shows, the menus they answer to, and what its
// commands ask and write.
//

/* eslint-disable @typescript-eslint/naming-convention */

import * as assert from 'assert';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as vscode from 'vscode';

import { addShop, describeShop, putTool, shopAliases, shopName, writeChoices } from '../../common/shops';
import { chooseShop, fallbackStateDir, resolvedStateDir, setStateDirResolution } from '../../common/stateDir';
import { TOOL_KINDS, toolKind } from '../../common/toolKinds';
import { TOOL_TOKEN, PartcadItem } from '../../PartcadItem';
import { keep } from '../../common/quotes';
import {
    HintRow,
    listedTools,
    PartcadShops,
    QuotesRow,
    ShopRow,
    ShopsHost,
    splitObject,
    ToolRow,
    ToolsRow,
} from '../../PartcadShops';

const root = path.join(__dirname, '..', '..', '..');
const manifest = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
const contributes = manifest.contributes;

/** The commands a context menu offers on a row of the view, inline or not. */
function offered(contextValue: string, inline = false): string[] {
    return contributes.menus['view/item/context']
        .filter((item: { group: string }) => item.group.startsWith('inline') === inline)
        .filter(({ when }: { when: string }) => {
            const pattern = /^view == partcadShops && viewItem =~ \/(.*)\/$/.exec(when)?.[1];
            return pattern !== undefined && new RegExp(pattern).test(contextValue);
        })
        .map((item: { command: string }) => item.command.replace('partcad.shops.', ''));
}

suite('My Shops', () => {
    let home: string;
    let view: PartcadShops;
    let told: { shop: number; quotes: number; shown: string[] };

    setup(async () => {
        home = fs.mkdtempSync(path.join(os.tmpdir(), 'partcad-shops-view-'));
        setStateDirResolution(Promise.resolve({ path: home, origin: 'config' }));
        await resolvedStateDir();
        told = { shop: 0, quotes: 0, shown: [] };
        view = new PartcadShops('partcad', {
            shopChanged: () => (told.shop += 1),
            reveal: async () => undefined,
            showQuotes: (shop) => told.shown.push(shop),
            quotesChanged: () => (told.quotes += 1),
        } as ShopsHost);
        chooseShop(undefined);
    });

    teardown(async () => {
        view.dispose();
        chooseShop(undefined);
        setStateDirResolution(Promise.resolve(fallbackStateDir()));
        await resolvedStateDir();
        fs.rmSync(home, { recursive: true, force: true });
    });

    const shops = async () => (await view.getChildren()) as ShopRow[];
    /** The two rows under a shop, and the ones under the first of them. */
    const within = async (shop: ShopRow) => (await view.getChildren(shop)) as [ToolsRow, QuotesRow];
    const toolsOf = async (shop: ShopRow) => await view.getChildren((await within(shop))[0]);

    test('sits between the Explorer and the Inspector', () => {
        const views = contributes.views['partcad-container'].map((one: { id: string }) => one.id);
        const at = views.indexOf(PartcadShops.viewType);
        assert.deepStrictEqual(views.slice(at - 1, at + 2), ['partcadExplorer', 'partcadShops', 'partcadInspector']);
    });

    test('starts with "My garage", in use and with a row that asks for its tools', async () => {
        const [garage, ...others] = await shops();
        assert.deepStrictEqual(others, []);
        assert.strictEqual(garage.label, 'My garage');
        assert.strictEqual(garage.description, 'in use · default');
        assert.strictEqual(garage.collapsibleState, vscode.TreeItemCollapsibleState.Expanded);
        const [hint] = await toolsOf(garage);
        assert.ok(hint instanceof HintRow);
        assert.strictEqual(hint.command?.command, 'partcad.shops.addTool');
        assert.strictEqual((hint.command?.arguments?.[0] as ToolsRow).shop.alias, 'default');
    });

    test('shows each shop by its name, with its alias, and the one in use apart', async () => {
        addShop('lab', { name: 'The lab', desc: 'Two *printers*' }, home);
        addShop('attic', {}, home);
        putTool('//pkg:mini', '3d-printer', 'lab', undefined, home);
        chooseShop('lab');
        const rows = await shops();
        assert.deepStrictEqual(
            rows.map((row) => [row.label, row.description, row.contextValue]),
            [
                ['My garage', 'default', 'shop;other'],
                ['attic', '', 'shop;other;named'],
                ['The lab', 'in use · lab', 'shop;inUse;named'],
            ],
        );
        assert.deepStrictEqual(
            rows.map((row) => row.collapsibleState),
            [
                vscode.TreeItemCollapsibleState.Collapsed,
                vscode.TreeItemCollapsibleState.Collapsed,
                vscode.TreeItemCollapsibleState.Expanded,
            ],
        );
        // What somebody typed is text to the hover, and not Markdown.
        assert.ok((rows[2].tooltip as vscode.MarkdownString).value.includes('Two \\*printers\\*'));
    });

    test('lists tools by type, the default of each first and starred', async () => {
        putTool('//pkg:ph2', 'driver', 'default', undefined, home);
        putTool('//pkg:mini', '3d-printer', 'default', undefined, home);
        putTool('//pkg:big', '3d-printer', 'default', true, home);
        putTool('//pkg:odd', 'plasma-torch', 'default', undefined, home);
        const [garage] = await shops();
        const tools = (await toolsOf(garage)) as ToolRow[];
        assert.deepStrictEqual(
            tools.map((row) => [row.label, row.description, row.contextValue]),
            [
                ['big', '3D printer · //pkg', 'tool;default'],
                ['mini', '3D printer · //pkg', 'tool;other'],
                ['ph2', 'Driver · //pkg', 'tool;default'],
                // A type this extension is too old to know of.
                ['odd', 'plasma-torch · //pkg', 'tool;default'],
            ],
        );
        assert.deepStrictEqual(
            tools.map((row) => view.provideFileDecoration(row.resourceUri as vscode.Uri)?.badge),
            ['★', undefined, '★', '★'],
        );
        assert.strictEqual(view.provideFileDecoration(vscode.Uri.file('/work/partcad.yaml')), undefined);
        assert.strictEqual(tools[0].command?.command, 'partcad.shops.showTool');
        const parent = view.getParent(tools[0]) as ToolsRow;
        assert.strictEqual(parent.id, (await within(garage))[0].id);
        assert.strictEqual((view.getParent(parent) as ShopRow).id, garage.id);
        assert.strictEqual(view.getParent(garage), undefined);
    });

    /** Quotes in a shop, as they are kept when a daemon answers. */
    const quoted = (shop: string, ...statuses: string[]) =>
        keep(
            statuses.map((status, n) => ({ id: `0000000${n}`, provider: '//x3d:x3d', items: [], status })),
            shop,
            {},
            home,
        );

    test('has the tools and the quotes of each shop under it, and opens the quotes', async () => {
        addShop('lab', {}, home);
        putTool('//pkg:mini', '3d-printer', 'lab', undefined, home);
        quoted('lab', 'completed', 'pending', 'connecting', 'failed');
        const [garage, lab] = await shops();
        const row = (one: ToolsRow | QuotesRow) => [one.label, one.description, one.contextValue, one.collapsibleState];
        const { Expanded, None } = vscode.TreeItemCollapsibleState;
        assert.deepStrictEqual((await within(garage)).map(row), [
            ['Tools', '', 'tools', Expanded],
            ['Quotes', '', 'quotes', None],
        ]);
        const [tools, quotes] = await within(lab);
        assert.deepStrictEqual([tools, quotes].map(row), [
            ['Tools', '1', 'tools', Expanded],
            ['Quotes', '4 · 2 still to come', 'quotes', None],
        ]);
        assert.match((lab.tooltip as vscode.MarkdownString).value, /\$\(tag\) 4 quotes\n/);
        assert.strictEqual((view.getParent(quotes) as ShopRow).id, lab.id);

        // Selecting the row runs its command: the quotes of that shop, or of the one in use from the palette.
        assert.strictEqual(quotes.command?.command, 'partcad.shops.showQuotes');
        const { showQuotes } = view as unknown as Record<string, (row?: unknown) => Promise<void>>;
        await showQuotes.call(view, quotes.command?.arguments?.[0]);
        await showQuotes.call(view);
        assert.deepStrictEqual(told.shown, ['lab', 'default']);
    });

    test('follows the quotes, which change nothing about how a thing is made', async () => {
        const commands = view as unknown as { watch(root: string): void; seen(path: string): void };
        fs.mkdirSync(path.join(home, 'shops'), { recursive: true });
        commands.watch(path.join(home, 'shops'));
        const seen = async (...file: string[]) => {
            told.shop = told.quotes = 0;
            commands.seen(path.join(home, 'shops', ...file));
            await new Promise((resolve) => setTimeout(resolve, 300));
            return [told.quotes, told.shop];
        };
        assert.deepStrictEqual(await seen('default', 'quotes', '00000000.json'), [1, 0]);
        assert.deepStrictEqual(await seen('default', 'tools.json'), [1, 1]);
        assert.deepStrictEqual(await seen('lab', 'tools.json'), [1, 0]);
        assert.deepStrictEqual(await seen('default', 'quotes', '00000000.json.12.tmp'), [0, 0]);
    });

    test('says what is lost with a shop that is removed', async () => {
        const window = vscode.window as unknown as Record<string, unknown>;
        const { showWarningMessage } = window;
        const asked: string[] = [];
        window.showWarningMessage = async (_question: string, { detail }: { detail: string }) =>
            void asked.push(detail);
        try {
            addShop('lab', {}, home);
            const { remove } = view as unknown as Record<string, (row: unknown) => Promise<void>>;
            await remove.call(view, (await shops())[1]);
            putTool('//pkg:mini', '3d-printer', 'lab', undefined, home);
            quoted('lab', 'completed');
            await remove.call(view, (await shops())[1]);
        } finally {
            window.showWarningMessage = showWarningMessage;
        }
        assert.deepStrictEqual(asked, ['It is empty.', 'This removes its list of 1 tool and 1 quote, for good.']);
    });

    test('says so when the workspace names a shop this computer does not have', async () => {
        chooseShop('makerspace');
        const [warning, garage] = await view.getChildren();
        assert.ok(warning instanceof HintRow);
        assert.match(`${warning.label}`, /'makerspace', which is not on this computer/);
        assert.strictEqual(warning.command?.command, 'partcad.shops.select');
        assert.strictEqual((garage as ShopRow).shop.alias, 'default');
    });

    test('does what was asked about where it was asked, whatever directory is in use by then', async () => {
        const other = fs.mkdtempSync(path.join(os.tmpdir(), 'partcad-shops-other-'));
        const window = vscode.window as unknown as Record<string, unknown>;
        const { showWarningMessage, createInputBox } = window;
        /** PartCAD is restarted with its data elsewhere, and the view has heard of it. */
        const moved = async () => {
            setStateDirResolution(Promise.resolve({ path: other, origin: 'flag' }));
            await resolvedStateDir();
            await new Promise((resolve) => setTimeout(resolve, 0));
            await shops();
        };
        const commands = view as unknown as Record<string, (row: unknown) => Promise<void>>;
        try {
            for (const directory of [home, other]) {
                addShop('lab', { name: 'The lab' }, directory);
            }
            const lab = (await shops())[1];
            const box = { value: '', onDidChangeValue: () => undefined, onDidHide: () => undefined };
            window.createInputBox = () => ({
                ...box,
                dispose: () => undefined,
                show: () => undefined,
                onDidAccept(this: { value: string }, accept: () => void) {
                    void moved().then(() => {
                        this.value = 'The attic';
                        accept();
                    });
                },
            });
            await commands.rename(lab);
            assert.deepStrictEqual([shopName('lab', home), shopName('lab', other)], ['The attic', 'The lab']);

            setStateDirResolution(Promise.resolve({ path: home, origin: 'config' }));
            window.showWarningMessage = async () => {
                await moved();
                return 'Remove';
            };
            await commands.remove(lab);
            assert.deepStrictEqual([shopAliases(home), shopAliases(other)], [['default'], ['default', 'lab']]);
        } finally {
            Object.assign(window, { showWarningMessage, createInputBox });
            fs.rmSync(other, { recursive: true, force: true });
        }
    });

    test('says once what is wrong with the shop PartCAD is configured with, and works in the default one', async () => {
        const window = vscode.window as unknown as Record<string, unknown>;
        const { showWarningMessage } = window;
        const said: string[] = [];
        window.showWarningMessage = async (message: string) => void said.push(message);
        const commands = view as unknown as Record<string, () => void>;
        try {
            const shopProblem = "The 'shop' option of the user configuration: 'a/b' cannot be the alias of a shop";
            setStateDirResolution(Promise.resolve({ path: home, origin: 'config', shop: 'default', shopProblem }));
            for (let n = 0; n < 2; n++) {
                commands.reread();
                await resolvedStateDir();
                await new Promise((resolve) => setTimeout(resolve, 0));
            }
            assert.deepStrictEqual(said, [shopProblem]);
            assert.strictEqual((await shops())[0].description, 'in use · default');
        } finally {
            window.showWarningMessage = showWarningMessage;
        }
    });

    test('offers on each row what can be done to it', async () => {
        addShop('lab', {}, home);
        const [garage, lab] = await shops();
        assert.deepStrictEqual(offered(garage.contextValue as string), ['addTool', 'showQuotes', 'rename', 'describe']);
        assert.deepStrictEqual(offered(lab.contextValue as string), [
            'use',
            'addTool',
            'showQuotes',
            'rename',
            'describe',
            'changeAlias',
            'remove',
        ]);
        assert.deepStrictEqual(offered(lab.contextValue as string, true), ['use', 'rename']);
        assert.deepStrictEqual([offered('tools'), offered('tools', true)], [['addTool'], ['addTool']]);
        assert.deepStrictEqual([offered('quotes'), offered('quotes', true)], [['showQuotes'], []]);
        assert.deepStrictEqual(offered('tool;default'), ['showTool', 'copyToolPath', 'clearDefault', 'removeTool']);
        assert.deepStrictEqual(offered('tool;other'), ['showTool', 'copyToolPath', 'makeDefault', 'removeTool']);
        assert.deepStrictEqual(offered('hint'), []);
        // And no menu of another view reaches into this one.
        for (const { when, command } of contributes.menus['view/item/context']) {
            assert.match(when ?? '', /^\(?view == partcad|^view =~/, command);
        }
    });

    test('has a command behind every entry, and every one is registered', async () => {
        const declared = contributes.commands
            .map((one: { command: string }) => one.command)
            .filter((command: string) => command.startsWith('partcad.shops.'));
        const registered = await vscode.commands.getCommands(true);
        for (const command of declared) {
            assert.ok(registered.includes(command), command);
        }
        for (const items of Object.values(contributes.menus) as { command?: string }[][]) {
            for (const { command } of items) {
                if (command?.startsWith('partcad.shops.')) {
                    assert.ok(declared.includes(command), command);
                }
            }
        }
    });

    test('counts the choices kept in a shop', async () => {
        writeChoices('//pkg:arm', { '//pkg:bracket': 'buy' }, home);
        writeChoices('//pkg:leg', {}, home);
        const [garage] = await shops();
        assert.strictEqual(garage.shop.choices, 1);
        assert.match((garage.tooltip as vscode.MarkdownString).value, /choices for 1 object\n/);
        describeShop('default', { name: 'The shed' }, home);
        assert.strictEqual((await shops())[0].label, 'The shed');
    });

    test('draws each type of tool with an icon of its own, in both themes', () => {
        for (const { name } of TOOL_KINDS) {
            for (const theme of ['light', 'dark']) {
                assert.ok(fs.existsSync(path.join(root, 'resources', theme, `tool-${name}.svg`)), `${theme} ${name}`);
            }
        }
        assert.strictEqual(toolKind('plasma-torch').label, 'plasma-torch');
        assert.deepStrictEqual(
            listedTools([
                { object: '//p:a', type: 'holder', default: true },
                { object: '//p:b', type: 'cnc', default: false },
            ]).map((tool) => tool.object),
            ['//p:b', '//p:a'],
        );
        assert.deepStrictEqual(splitObject('//pub/std:screw;len=3'), { pkg: '//pub/std', name: 'screw;len=3' });
    });

    test('is offered an object of the Explorer only where it says it is a tool', () => {
        const entry = contributes.menus['view/item/context'].find(
            (item: { command: string }) => item.command === 'partcad.shops.addObject',
        );
        const pattern = new RegExp(/viewItem =~ \/(.*)\//.exec(entry.when)?.[1] ?? '^$');
        const row = (config: object) =>
            new PartcadItem(
                '/pkg',
                'ph2',
                '//pkg',
                { name: 'ph2', type: 'step', ...config } as never,
                undefined,
                'part',
            ).contextValue;
        assert.ok(row({ tool: { type: 'driver' } })?.endsWith(TOOL_TOKEN));
        assert.match(row({ tool: { type: 'driver' } }) ?? '', pattern);
        assert.doesNotMatch(row({}) ?? '', pattern);
    });
});
