//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Quotes view: what it says of each quote and offers to do about it, and what its panel does
// when it is told to.
//

import * as assert from 'assert';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as vscode from 'vscode';

import { RequestCancelledError } from '../../common/cancellation';
import { setLoadedPackage } from '../../common/loadedPackage';
import { keep, loadQuotes, now, Quote } from '../../common/quotes';
import { addShop, describeShop, removeShop } from '../../common/shops';
import { fallbackStateDir, resolvedStateDir, setStateDirResolution } from '../../common/stateDir';
import { orderCommand, QuotesPanel, shownQuote } from '../../viewer/QuotesPanel';
import { duration } from '../../webview/format';
import type { FromQuotesView, QuotesMessage, ShownQuote } from '../../webview/quotesMessages';
import { QuotesView, Remembered, whatOf } from '../../webview/quotesView';
import { standIn } from './standIn';
import { removeTemporary } from './temporary';

/** Just enough of an element for 'dom.ts' and the view drawn with it. */
class FakeElement {
    static active: FakeElement | null = null;

    public children: FakeElement[] = [];
    public className = '';
    public id = '';
    public title = '';
    public type = '';
    public value = '';
    public placeholder = '';
    public hidden = false;
    public disabled = false;
    public readonly dataset: Record<string, string> = {};
    public readonly attributes: Record<string, string> = {};
    private readonly listeners: Record<string, () => void> = {};
    private own = '';

    constructor(public readonly tagName: string) {}

    public get textContent(): string {
        return this.own + this.children.map((child) => child.textContent).join('');
    }

    public set textContent(text: string) {
        this.own = text;
        this.children = [];
    }

    public appendChild(child: FakeElement): FakeElement {
        this.children.push(child);
        return child;
    }

    public append(...children: FakeElement[]): void {
        this.children.push(...children);
    }

    public replaceChildren(...children: FakeElement[]): void {
        this.children = children;
    }

    public setAttribute(name: string, value: string): void {
        this.attributes[name] = value;
    }

    public addEventListener(event: string, call: () => void): void {
        this.listeners[event] = call;
    }

    public focus(): void {
        FakeElement.active = this;
    }

    public act(event: string): void {
        assert.ok(!this.disabled, `${this.textContent} is disabled`);
        this.listeners[event]();
    }

    public all(wanted: (element: FakeElement) => boolean): FakeElement[] {
        return this.children.flatMap((child) => [...(wanted(child) ? [child] : []), ...child.all(wanted)]);
    }
}

const NOW = 1767100000;
const A = '0000000a';
const B = '0000000b';
const C = '0000000c';
const D = '0000000d';

function quote(id: string, status: ShownQuote['status'], more: Partial<ShownQuote> = {}): ShownQuote {
    return {
        id,
        provider: '//x3d:x3d',
        status,
        items: [
            { name: '//:knob', count: 2 },
            { name: '//parts:lid', count: 1 },
        ],
        objects: ['//:kit'],
        destination: 'Springfield, IL, 62701, US',
        message: '',
        error: '',
        updated: NOW - 300,
        expires: NOW + 86400,
        ...more,
    };
}

const DONE = quote(A, 'completed', { price: 12, currency: 'USD', cartId: 'x3d1.abc', message: 'Postage included' });
const WAITING = quote(B, 'pending', { askAt: NOW + 40, message: '30 of 45 are priced', provider: '//3dapi:3dapi' });
const READY = quote(C, 'connecting', { askAt: NOW - 1, items: [{ name: '//:base', count: 1 }] });
const FAILED = quote(D, 'failed', { error: 'there is no API key' });

function message(quotes: ShownQuote[], more: Partial<QuotesMessage> = {}): QuotesMessage {
    const shop = { alias: 'default', name: 'My garage', inUse: true };
    return { type: 'quotes', shop, now: NOW, quotes, asking: [], problems: {}, ...more };
}

suite('The Quotes view', () => {
    const globals = globalThis as unknown as { document?: unknown };
    let previous: unknown;
    let root: FakeElement;
    let sent: FromQuotesView[];
    let said: string[];
    let left: Remembered | undefined;
    let clock: number;

    setup(() => {
        previous = globals.document;
        globals.document = {
            createElement: (name: string) => new FakeElement(name),
            get activeElement() {
                return FakeElement.active;
            },
        };
        FakeElement.active = null;
        [root, sent, said, left] = [new FakeElement('main'), [], [], undefined];
        // The computer it is drawn on is an hour behind the one the quotes are kept on.
        clock = NOW - 3600;
    });

    teardown(() => {
        globals.document = previous;
    });

    function opened(remembered?: Remembered): QuotesView {
        return new QuotesView(
            root as unknown as HTMLElement,
            {
                send: (one) => sent.push(one),
                announce: (text) => said.push(text),
                remember: (state) => (left = state),
            },
            remembered,
            () => clock,
        );
    }

    const entries = () => root.all((node) => node.tagName === 'li');
    const buttons = (within: FakeElement = root) => within.all((node) => node.tagName === 'button');
    const button = (key: string) => {
        const found = buttons().filter((node) => node.dataset.key === key);
        assert.strictEqual(found.length, 1, key);
        return found[0];
    };
    const line = (entry: FakeElement, className: string) =>
        entry.all((node) => node.className.split(' ').includes(className)).map((node) => node.textContent);
    const actions = (entry: FakeElement) =>
        buttons(entry.all((node) => node.className === 'quote-actions')[0]).map(
            (node) => `${node.textContent}${node.className.includes('primary') ? '!' : ''}${node.disabled ? '-' : ''}`,
        );

    test('says how far each quote is in words, and offers first what comes next', () => {
        opened().show(message([DONE, WAITING, READY, FAILED]));
        assert.deepStrictEqual(
            entries().map((entry) => [
                line(entry, 'quote-second')[0],
                line(entry, 'quote-price')[0],
                line(entry, 'quote-said')[0],
                actions(entry),
            ]),
            [
                [
                    '✓Completed//x3d:x3dValid for 24 hours',
                    '$12.00',
                    undefined,
                    ['Copy Order Command!', 'Request Again', 'Remove'],
                ],
                [
                    '…Expecting a result//3dapi:3dapiCan be resumed in 40 seconds',
                    undefined,
                    '30 of 45 are priced',
                    ['Resume!-', 'Request Again', 'Remove'],
                ],
                [
                    '⇄Connecting//x3d:x3dCan be resumed now',
                    undefined,
                    undefined,
                    ['Resume!', 'Request Again', 'Remove'],
                ],
                ['✕Failed//x3d:x3d5 minutes ago', undefined, 'there is no API key', ['Request Again!', 'Remove']],
            ],
        );
        // Each button says what it is about, to somebody who hears it and nothing around it.
        assert.strictEqual(button(`resume ${C}`).attributes['aria-label'], 'Resume: base × 1, //x3d:x3d');
        for (const type of ['resume', 'again', 'remove'] as const) {
            button(`${type} ${C}`).act('click');
        }
        button(`copyOrder ${A}`).act('click');
        assert.deepStrictEqual(sent, [
            { type: 'resume', id: C, shop: 'default' },
            { type: 'again', id: C, shop: 'default' },
            { type: 'remove', id: C, shop: 'default' },
            { type: 'copyOrder', id: A, shop: 'default' },
        ]);
    });

    test('what a quote is of', () => {
        assert.strictEqual(whatOf(DONE), 'knob × 2, lid × 1');
        const items = ['a', 'b', 'c', 'd', 'e'].map((name) => ({ name: `//:${name}`, count: 1 }));
        assert.strictEqual(whatOf({ ...DONE, items }), 'a × 1, b × 1, c × 1 and 2 more');
        assert.deepStrictEqual([0.2, 89, 100, 7200, 170000, 600000].map(duration), [
            '1 second',
            '89 seconds',
            '2 minutes',
            '2 hours',
            '47 hours',
            '7 days',
        ]);
    });

    test('a time that comes changes what there is to do, and is said as it draws near', () => {
        const view = opened();
        view.show(message([WAITING, { ...DONE, expires: NOW + 60 }]));
        const [first] = entries();
        clock += 10;
        view.tick();
        assert.strictEqual(entries()[0], first);
        assert.match(line(first, 'quote-when')[0], /in 30 seconds$/);
        clock += 31;
        view.tick();
        assert.deepStrictEqual(actions(entries()[0]), ['Resume!', 'Request Again', 'Remove']);
        clock += 30;
        view.tick();
        assert.match(line(entries()[1], 'quote-second')[0], /^–Expired\/\/x3d:x3dRan out on /);
        // It can no longer be ordered.
        assert.deepStrictEqual(actions(entries()[1]), ['Request Again!', 'Remove']);
    });

    test('shows the ones that are looked for, and how many of each there are', () => {
        const view = opened();
        view.show(message([DONE, WAITING, READY, FAILED]));
        const filters = () => buttons().filter((node) => node.className === 'filter');
        assert.deepStrictEqual(
            filters().map((node) => node.textContent),
            ['All4', 'Completed1', 'In progress2', 'Failed1'],
        );
        button('filter progress').act('click');
        assert.strictEqual(entries().length, 2);
        assert.deepStrictEqual(
            filters().map((node) => node.attributes['aria-pressed']),
            ['false', 'false', 'true', 'false'],
        );
        const [search] = root.all((node) => node.tagName === 'input');
        search.value = 'BASE';
        search.act('input');
        assert.strictEqual(entries().length, 1);
        assert.deepStrictEqual(left, { shop: 'default', filter: 'progress', search: 'BASE', open: [] });
        search.value = 'nothing like it';
        search.act('input');
        assert.match(root.textContent, /None of the quotes in this shop match/);
        button('show all').act('click');
        assert.deepStrictEqual([entries().length, search.value], [4, '']);
    });

    test('goes on as it was left in the same shop, and afresh in another', () => {
        const remembered: Remembered = { shop: 'default', filter: 'completed', search: 'knob', open: [A] };
        const view = opened(remembered);
        view.show(message([DONE, WAITING]));
        assert.strictEqual(entries().length, 1);
        assert.strictEqual(button(`open ${A}`).attributes['aria-expanded'], 'true');
        const [details] = root.all((node) => node.className === 'quote-details');
        assert.ok(!details.hidden && details.id === button(`open ${A}`).attributes['aria-controls']);
        assert.match(details.textContent, /\/\/parts:lid1.*The supplier saysPostage includedDelivered toSpringfield/);
        assert.match(details.textContent, /Request id 0000000aCopy$/);
        view.show(message([DONE, WAITING], { shop: { alias: 'lab', name: 'The lab', inUse: false } }));
        assert.strictEqual(entries().length, 2);
        assert.match(root.textContent, /^QuotesThe lab · lab/);
        assert.strictEqual(button(`open ${A}`).attributes['aria-expanded'], 'false');
        button(`open ${A}`).act('click');
        assert.deepStrictEqual(left?.open, [A]);
    });

    test('one that is being asked for can be stopped, and what comes of it is said', () => {
        const view = opened();
        view.show(message([READY, WAITING]));
        button(`resume ${C}`).focus();
        view.show(message([READY, WAITING], { asking: [C] }));
        assert.deepStrictEqual(actions(entries()[0]), ['Stop']);
        assert.match(line(entries()[0], 'quote-second')[0], /Asking the supplier…$/);
        // The keyboard is where it was: on the button that took the place of the one pressed.
        assert.strictEqual(FakeElement.active?.dataset.key, `stop ${C}`);
        view.show(message([{ ...DONE, id: C }, WAITING]));
        assert.deepStrictEqual(said, ['knob × 2, lid × 1: Completed, $12.00']);
        assert.strictEqual(FakeElement.active?.dataset.key, `copyOrder ${C}`);

        view.show(message([READY, WAITING], { asking: [C] }));
        view.show(message([READY, WAITING], { problems: { [C]: 'it is no longer sold' } }));
        assert.strictEqual(said[1], 'base × 1: it is no longer sold');
        assert.deepStrictEqual(line(entries()[0], 'wrong'), ['it is no longer sold']);

        // And with the quote it was on gone, on the one that is there now.
        button(`remove ${C}`).focus();
        view.show(message([WAITING]));
        assert.strictEqual(FakeElement.active?.dataset.key, `open ${B}`);
    });

    test('several that can be gone on with are with one button, those of another package with none', () => {
        const other = { ...READY, id: A };
        const view = opened();
        view.show(message([READY, other, { ...READY, id: D, elsewhere: '/work/robot' }]));
        button('resume all').act('click');
        assert.deepStrictEqual(sent, [
            { type: 'resume', id: C, shop: 'default' },
            { type: 'resume', id: A, shop: 'default' },
        ]);
        assert.deepStrictEqual(actions(entries()[2]), ['Open That Folder', 'Remove']);
        assert.match(line(entries()[2], 'quote-said')[0], /^Requested in \/work\/robot, which is not/);

        const blocked = 'PartCAD is not connected';
        view.show(message([READY, other], { blocked }));
        assert.deepStrictEqual(actions(entries()[0]), ['Resume!-', 'Request Again-', 'Remove']);
        assert.strictEqual(button(`resume ${C}`).title, blocked);
        assert.ok(!buttons().some((node) => node.dataset.key === 'resume all'));
        assert.ok(root.textContent.includes(blocked));
    });

    test('a shop with none says how one comes to be there', () => {
        const view = opened();
        view.show(message([], { blocked: 'PartCAD is not connected' }));
        assert.match(root.textContent, /No quotes in My garage.*Buy tab.*pc supply quote <object>/);
        assert.ok(!root.children.some((node) => node.className === 'toolbar' && !node.hidden));
        view.tick();
    });
});

suite('The panel of the Quotes view', () => {
    const AGAIN = 'partcad.supplyQuoteAgain';
    const record = { provider: '//x3d:x3d', items: [{ name: '//:knob', count: 1 }] };
    let home: string;
    let package_: string;
    let quotes: QuotesPanel;
    let posted: QuotesMessage[];
    let send: (message: FromQuotesView) => void;
    let panel: Record<string, any>;
    let asked: { quote: Quote; shop: string; refresh: boolean; cancellation: vscode.CancellationToken }[];
    let answer: () => Promise<{ replaced: boolean }>;
    let service: vscode.Disposable;
    const window = vscode.window as unknown as Record<string, unknown>;
    const { showWarningMessage, createWebviewPanel } = window;

    /** A panel that remembers what it is told, in place of a tab of the editor. */
    function fakePanel(): Record<string, any> {
        const closed: (() => void)[] = [];
        return {
            title: '',
            viewColumn: vscode.ViewColumn.Two,
            revealed: 0,
            reveal(this: { revealed: number }) {
                this.revealed += 1;
            },
            onDidDispose: (call: () => void) => closed.push(call),
            dispose: () => closed.forEach((call) => call()),
            webview: {
                cspSource: 'csp:',
                asWebviewUri: (uri: vscode.Uri) => uri,
                onDidReceiveMessage: (call: typeof send) => (send = call),
                postMessage: async (one: QuotesMessage) => posted.push(one) > 0,
            },
        };
    }

    setup(async () => {
        home = fs.mkdtempSync(path.join(os.tmpdir(), 'partcad-quotes-view-'));
        package_ = path.join(home, 'robot');
        fs.mkdirSync(package_);
        setStateDirResolution(Promise.resolve({ path: home, origin: 'config' }));
        await resolvedStateDir();
        [posted, asked] = [[], []];
        answer = async () => ({ replaced: false });
        service = standIn(AGAIN, async (a) => {
            asked.push(a);
            return await answer();
        });
        setLoadedPackage(path.join(package_, 'partcad.yaml'));
        panel = fakePanel();
        window.createWebviewPanel = (...how: unknown[]) => Object.assign(panel, { how });
        quotes = new QuotesPanel(vscode.Uri.file('/extension'), () => vscode.ViewColumn.Three);
        keep(
            [
                { ...record, id: A, status: 'completed', answer: { price: 5, currency: 'USD', cartId: 'x1' } },
                { ...record, id: B, status: 'pending', retryAfter: 0, state: { cookie: 'secret' } },
            ],
            'default',
            { workspace: package_ },
            home,
        );
    });

    teardown(async () => {
        quotes.dispose();
        service.dispose();
        Object.assign(window, { showWarningMessage, createWebviewPanel });
        setLoadedPackage(undefined);
        setStateDirResolution(Promise.resolve(fallbackStateDir()));
        await resolvedStateDir();
        removeTemporary(home);
    });

    /** What the view is told next, once 'enough' holds of it. */
    async function told(enough: (message: QuotesMessage) => boolean = () => true): Promise<QuotesMessage> {
        for (let n = 0; n < 200; n++) {
            const found = posted.findIndex(enough);
            if (found >= 0) {
                return posted.splice(0, found + 1)[found];
            }
            await new Promise((resolve) => setTimeout(resolve, 10));
        }
        throw new Error('The view was not told');
    }

    test('opens beside the Digital Thread on one shop, and is told no more than a person is to see', async () => {
        quotes.show('default');
        const shown = await told();
        assert.deepStrictEqual(panel.how[2], { viewColumn: vscode.ViewColumn.Three, preserveFocus: false });
        assert.strictEqual(panel.title, 'Quotes: My garage');
        assert.deepStrictEqual(shown.shop, { alias: 'default', name: 'My garage', inUse: true });
        assert.deepStrictEqual(
            shown.quotes.map((one) => [one.id, one.status, one.price, one.elsewhere]),
            [
                [A, 'completed', 5, undefined],
                [B, 'pending', undefined, undefined],
            ],
        );
        assert.ok(!JSON.stringify(shown).includes('secret') && shown.blocked === undefined);
        assert.match(panel.webview.html, /default-src 'none'; style-src csp:; script-src 'nonce-/);

        // Another shop is shown in the same tab.
        addShop('lab', { name: 'The lab' }, home);
        quotes.show('lab');
        assert.deepStrictEqual((await told()).quotes, []);
        assert.deepStrictEqual([panel.title, panel.revealed], ['Quotes: The lab', 1]);
        describeShop('lab', { name: 'The attic' }, home);
        quotes.refresh();
        assert.strictEqual((await told()).shop.name, 'The attic');
        assert.strictEqual(quotes.place?.viewColumn, vscode.ViewColumn.Two);
        // And one that is there no more leaves nothing to show.
        removeShop('lab', home);
        quotes.refresh();
        await new Promise((resolve) => setTimeout(resolve, 50));
        assert.strictEqual(quotes.place?.viewColumn, undefined);
    });

    test('says what stands in the way of asking', async () => {
        setLoadedPackage(path.join(home, 'elsewhere', 'partcad.yaml'));
        quotes.show('default');
        assert.deepStrictEqual(
            (await told()).quotes.map((one) => one.elsewhere),
            [package_, package_],
        );
        setLoadedPackage(undefined);
        const shown = await told();
        assert.match(shown.blocked ?? '', /^No package is loaded/);
        assert.strictEqual(shown.quotes[0].elsewhere, undefined);
        service.dispose();
        quotes.refresh();
        // Where the editor these run in has a service of its own, the command is there all the same.
        if (!(await vscode.commands.getCommands(true)).includes(AGAIN)) {
            assert.match((await told()).blocked ?? '', /^PartCAD is not connected/);
        }
    });

    test('goes on with one, and asks for it anew', async () => {
        const later = () => new Promise((resolve) => setTimeout(resolve, 100));
        answer = async () => {
            await later();
            return { replaced: false };
        };
        quotes.show('default');
        await told();
        send({ type: 'resume', id: B, shop: 'default' });
        send({ type: 'resume', id: B, shop: 'default' });
        await told((one) => one.asking.length === 1);
        await told((one) => one.asking.length === 0);
        send({ type: 'again', id: B, shop: 'default' });
        await told((one) => one.asking.length === 1);
        await told((one) => one.asking.length === 0);
        assert.deepStrictEqual(
            asked.map((one) => [one.quote.id, one.quote.state, one.shop, one.refresh]),
            [
                [B, { cookie: 'secret' }, 'default', false],
                [B, { cookie: 'secret' }, 'default', true],
            ],
        );

        // What went wrong stays with the quote until it is asked for again.
        answer = async () => {
            throw new Error('it is no longer sold');
        };
        send({ type: 'resume', id: B, shop: 'default' });
        const shown = await told((one) => one.problems[B] !== undefined);
        assert.deepStrictEqual([shown.problems[B], shown.asking], ['it is no longer sold', []]);
        answer = async () => ({ replaced: false });
        send({ type: 'resume', id: B, shop: 'default' });
        assert.deepStrictEqual((await told()).problems, {});
    });

    test('stops one that is being asked for, which is then as it was', async () => {
        quotes.show('default');
        await told();
        answer = () =>
            new Promise((_resolve, reject) =>
                asked[0].cancellation.onCancellationRequested(() => reject(new RequestCancelledError())),
            );
        send({ type: 'resume', id: B, shop: 'default' });
        await told((one) => one.asking.length === 1);
        send({ type: 'stop', id: B, shop: 'default' });
        const shown = await told((one) => one.asking.length === 0);
        assert.deepStrictEqual([shown.problems, shown.quotes.length], [{}, 2]);
    });

    test('asks before a quote that still holds is lost, and only then', async () => {
        const questions: string[] = [];
        let agreed: string | undefined;
        window.showWarningMessage = async (question: string, { detail }: { detail: string }) => {
            questions.push(`${question} ${detail}`);
            return agreed;
        };
        quotes.show('default');
        await told();
        const settled = () => new Promise((resolve) => setTimeout(resolve, 50));
        send({ type: 'again', id: A, shop: 'default' });
        send({ type: 'remove', id: A, shop: 'default' });
        await settled();
        assert.strictEqual(asked.length, 0);
        assert.strictEqual(loadQuotes('default', home).length, 2);
        assert.match(questions[0], /^Request this quote again\? The quote there is \(\$5\.00 until .+\) is replaced/);
        assert.match(questions[1], /^Remove this quote\? It still holds \(\$5\.00 until /);
        agreed = 'Remove';
        send({ type: 'remove', id: A, shop: 'default' });
        await told((one) => one.quotes.length === 1);
        send({ type: 'remove', id: B, shop: 'default' });
        await told((one) => one.quotes.length === 0);
        assert.strictEqual(questions.length, 3);
    });

    test('asks for none of a package that is loaded no more, though it is still on screen', async () => {
        quotes.show('default');
        await told();
        // Pressed before the view has heard that another one was loaded.
        setLoadedPackage(path.join(home, 'elsewhere', 'partcad.yaml'));
        send({ type: 'resume', id: B, shop: 'default' });
        send({ type: 'again', id: B, shop: 'default' });
        await new Promise((resolve) => setTimeout(resolve, 50));
        assert.deepStrictEqual(asked, []);
        assert.strictEqual((await told((one) => one.quotes[0]?.elsewhere !== undefined)).asking.length, 0);
    });

    test('does nothing to the shop it turned to for what is on screen of the one before', async () => {
        addShop('lab', {}, home);
        // One request has one id, whichever shop it is made in.
        keep([{ ...record, id: B, status: 'pending' }], 'lab', { workspace: package_ }, home);
        quotes.show('default');
        await told();
        quotes.show('lab');
        await told();
        // Pressed before the page had drawn what it was sent.
        send({ type: 'remove', id: B, shop: 'default' });
        send({ type: 'resume', id: B, shop: 'default' });
        await new Promise((resolve) => setTimeout(resolve, 50));
        assert.deepStrictEqual([asked, loadQuotes('lab', home).length], [[], 1]);
        send({ type: 'remove', id: B, shop: 'lab' });
        await told((one) => one.quotes.length === 0);
        assert.strictEqual(loadQuotes('default', home).length, 2);
    });

    test('is brought back on the shop it was about', async () => {
        addShop('lab', { name: 'The lab' }, home);
        quotes.restore(panel as unknown as vscode.WebviewPanel, { shop: 'lab' });
        assert.strictEqual((await told()).shop.alias, 'lab');
        send({ type: 'ready' });
        await told();
        quotes.restore(fakePanel() as unknown as vscode.WebviewPanel, undefined);
        assert.strictEqual((await told()).shop.alias, 'default');
    });

    test('the command that orders one can be run as it is', () => {
        const [first] = loadQuotes('default', home);
        assert.strictEqual(orderCommand(shownQuote(first, undefined)), 'pc supply order --provider //x3d:x3d x1');
        const odd = { provider: '//x3d:x3d', cartId: "a b'c; rm" };
        assert.strictEqual(orderCommand(odd, false), `pc supply order --provider //x3d:x3d 'a b'\\''c; rm'`);
        assert.strictEqual(orderCommand(odd, true), `pc supply order --provider //x3d:x3d 'a b''c; rm'`);
        // To PowerShell a comma makes a list, and '@' stands for one.
        assert.match(orderCommand({ provider: '//x3d:x3d', cartId: '@a,b' }, true), / '@a,b'$/);
        assert.ok(first.expires > now());
    });
});
