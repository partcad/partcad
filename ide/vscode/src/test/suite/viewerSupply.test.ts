//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The "Buy" tab: an item that comes from two suppliers is one offer, with what
// each of them supplies in it.
//

import * as assert from 'assert';
import { SupplyData, SupplyOption } from '../../webview/messages';
import { formatPrice } from '../../webview/format';
import { PricesToCome, SupplyView } from '../../webview/supply';

/** Just enough of an element for 'dom.ts' and the tab drawn with it. */
class FakeElement {
    public children: FakeElement[] = [];
    public className = '';
    public title = '';
    public href = '';
    public tabIndex = -1;
    public readonly classList = {
        add: (...names: string[]) => {
            this.className = [this.className, ...names].join(' ').trim();
        },
    };
    private own = '';

    constructor(public readonly tagName: string) {}

    public get textContent(): string {
        return this.own + this.children.map((child) => child.textContent).join('');
    }

    public set textContent(text: string) {
        this.own = text;
        this.children = [];
    }

    public get childElementCount(): number {
        return this.children.length;
    }

    public get firstChild(): FakeElement | null {
        return this.children[0] ?? null;
    }

    public appendChild(child: FakeElement): FakeElement {
        this.children.push(child);
        return child;
    }

    public append(...children: FakeElement[]): void {
        this.children.push(...children);
    }

    public removeChild(child: FakeElement): FakeElement {
        this.children = this.children.filter((one) => one !== child);
        return child;
    }

    public replaceChildren(...children: FakeElement[]): void {
        this.children = children;
    }

    public role = '';

    public setAttribute(name: string, value: string): void {
        if (name === 'role') {
            this.role = value;
        }
    }

    /** The ones the tab asks for: what the keyboard comes to, and the name in a row. */
    public querySelectorAll(): FakeElement[] {
        return this.all((one) => one.tagName === 'button' || one.role === 'button');
    }

    public querySelector(selector: string): FakeElement | null {
        return this.all((one) => `.${one.className}` === selector)[0] ?? null;
    }

    public focus(): void {
        (globalThis as unknown as { document: { activeElement: unknown } }).document.activeElement = this;
    }

    public addEventListener(): void {
        // Nobody clicks.
    }

    /** Every element below this one that 'wanted' takes, in the order they are shown. */
    public all(wanted: (element: FakeElement) => boolean): FakeElement[] {
        return this.children.flatMap((child) => [...(wanted(child) ? [child] : []), ...child.all(wanted)]);
    }
}

const isCard = (element: FakeElement) => element.className === 'option';

const SHOP: SupplyOption = { name: '//:shop', price: 3, currency: 'USD', cartId: 'cart-of-10' };
const SPLIT: SupplyOption = {
    name: '//:shelf + //:shop',
    price: 2,
    currency: 'USD',
    count: 10,
    split: [
        { name: '//:shelf', price: 0, currency: 'USD', count: 4, cartId: 'cart-of-4' },
        { name: '//:shop', price: 2, currency: 'USD', count: 6, cartId: 'cart-of-6' },
    ],
};

function data(...suppliers: SupplyOption[]): SupplyData {
    return {
        object: '//:frame',
        items: [{ name: '//:screw', kind: 'part', count: 10, suppliers }],
        totals: [{ currency: 'USD', price: 2 }],
    };
}

suite('Viewer Buy tab', () => {
    const globals = globalThis as unknown as { document?: unknown };
    let previous: unknown;

    setup(() => {
        previous = globals.document;
        globals.document = { createElement: (name: string) => new FakeElement(name) };
    });

    teardown(() => {
        globals.document = previous;
    });

    function shown(supply: SupplyData, kind: string): FakeElement {
        const root = new FakeElement('div');
        new SupplyView(root as unknown as HTMLElement).render(supply, kind);
        return root;
    }

    test('an item that is split is listed under both suppliers, at what they ask together', () => {
        const cells = shown(data(SPLIT, SHOP), 'assembly').all((element) => element.tagName === 'td');
        assert.deepStrictEqual(
            cells.slice(3).map((cell) => cell.textContent),
            ['//:shelf + //:shop', '$2.00'],
        );
    });

    test('the offer has a card for each supplier, saying how many it supplies', () => {
        const cards = shown(data(SPLIT, SHOP), 'part')
            .all(isCard)
            .filter((card) => card.all(isCard).length === 0);
        assert.deepStrictEqual(
            cards.map((card) => card.all((element) => element.tagName === 'dd').map((said) => said.textContent)),
            [
                ['4 × //:screw', 'cart-of-4'],
                ['6 × //:screw', 'cart-of-6'],
                ['10 × //:screw', 'cart-of-10'],
            ],
        );
    });

    test('an offer whose shares cannot be added up still says what each supplier asks', () => {
        const error = 'they quote in EUR and USD, which cannot be added up';
        const split = [
            { name: '//:shelf', price: 1, currency: 'EUR', count: 4 },
            { name: '//:shop', price: 2, currency: 'USD', count: 6 },
        ];
        const root = shown(data({ name: '//:shelf + //:shop', count: 10, error, split }), 'part');
        assert.ok(root.textContent.includes(`No quote: ${error}`));
        const shares = root.all(isCard).filter((card) => card.all(isCard).length === 0);
        assert.deepStrictEqual(
            shares.map((card) => card.all((element) => element.className === 'price').map((one) => one.textContent)),
            // Dollars are written one way, and anything else the way of the machine this runs on.
            [[formatPrice(1, 'EUR')], ['$2.00']],
        );
    });

    test('a supplier that has some of it, where nobody has the rest, says how many', () => {
        const root = shown(data({ name: '//:shelf', count: 4, error: 'it has 4 of the 10' }), 'part');
        assert.ok(root.textContent.includes('No quote: it has 4 of the 10'));
    });

    test('prices that come by themselves leave the keyboard where it is', () => {
        const at = () => (globals.document as { activeElement?: FakeElement }).activeElement;
        const root = new FakeElement('div');
        const actions = { askAnew: () => undefined, showQuotes: () => undefined };
        const view = new SupplyView(root as unknown as HTMLElement, actions);
        const control = (text: string) => root.querySelectorAll().find((one) => one.textContent.includes(text));
        view.render(data({ ...SHOP, price: 4 }), 'assembly');
        for (const text of ['//:screw', 'Request New Quotes']) {
            const before = control(text);
            before?.focus();
            view.render(data(SHOP), 'assembly', undefined, true);
            assert.ok(at() !== before && at() === control(text), text);
        }
        // Another object is another page, and nobody is anywhere in it.
        const last = at();
        view.render(data(SHOP), 'assembly');
        assert.strictEqual(at(), last);
    });

    test('a total that some of a quote is taken for says that it is an estimate, and where to have it said', () => {
        const total = (...totals: SupplyData['totals']) => {
            const list = shown({ ...data(SHOP), totals }, 'assembly');
            return list.all((one) => one.className === 'total' || one.className === 'placeholder');
        };
        assert.deepStrictEqual(
            total({ currency: 'USD', price: 2 }).map((one) => one.textContent),
            ['Cheapest of each: $2.00'],
        );
        const [sum, ...why] = total(
            { currency: 'EUR', price: 3 },
            { currency: 'USD', price: 13, estimated: ['//:shop', '//:other'] },
        ).map((one) => one.textContent);
        assert.strictEqual(sum, 'Cheapest of each: €3.00 + about $13.00');
        assert.strictEqual(why.length, 2);
        assert.match(why[0] ?? '', /^This is an estimate: \/\/:shop gave .+ 'pc supply quote --provider \/\/:shop'\.$/);
        assert.match(
            why[1] ?? '',
            /^This is an estimate: \/\/:other gave .+ 'pc supply quote --provider \/\/:other'\.$/,
        );
    });

    test('an offer that is part of a quote for more says what all of it comes to', () => {
        const together = { price: 18, items: ['//:screw', '//:plate', '//:knob'] };
        const root = shown(data({ ...SHOP, together }), 'part');
        assert.ok(root.textContent.includes('Quoted with2 more in one cart, $18.00 for all'));
        const unpriced = shown(data({ ...SHOP, together: { price: null, items: ['//:screw', '//:plate'] } }), 'part');
        assert.ok(unpriced.textContent.includes('1 more in one cart') && !unpriced.textContent.includes('for all'));
    });

    const TO_COME: SupplyOption = { name: '//:shop', error: '2 of 3 are priced', retryAfter: 700 };

    test('a price that is to come is said to be, and when it is asked for', () => {
        const root = new FakeElement('div');
        const view = new SupplyView(root as unknown as HTMLElement);
        const waiting = { ...data(TO_COME), retryAfter: 700, message: '//:shop: 2 of 3 are priced' };
        const at = new Date(2026, 11, 30, 17, 0, 2);
        view.render(waiting, 'assembly', at);
        const cells = root.all((element) => element.tagName === 'td').map((cell) => cell.textContent);
        assert.deepStrictEqual(cells.slice(3), ['//:shop', 'To come']);
        const said = `//:shop: 2 of 3 are priced. More prices are asked for at ${at.toLocaleTimeString()}.`;
        assert.ok(root.textContent.includes(said));

        view.render(waiting, 'part', at);
        assert.ok(root.textContent.includes('No price yet: 2 of 3 are priced') && root.textContent.includes(said));
        view.render(data(SHOP), 'part');
        assert.ok(!root.textContent.includes('More prices'));
    });

    test('whoever looks at one item when its price comes is left there', () => {
        const root = new FakeElement('div');
        const view = new SupplyView(root as unknown as HTMLElement);
        const lists = () => root.all((element) => element.tagName === 'table').length === 1;
        view.render(data(TO_COME), 'assembly', new Date());
        assert.ok(lists());
        view['showItem'](data(TO_COME).items[0]);
        view.render(data(SHOP), 'assembly', undefined, true);
        assert.ok(!lists() && root.textContent.includes('$3.00'));
        // And another object starts at its list.
        view.render(data(SHOP), 'assembly');
        assert.ok(lists());
    });

    test('prices that are to come are asked for when they are said to be there, and less often for nothing new', () => {
        let asked = 0;
        const timers: { call: () => void; wait: number }[] = [];
        const stopped: unknown[] = [];
        const again = new PricesToCome(
            () => (asked += 1),
            (call, wait) => timers.push({ call, wait: wait / 1000 }),
            (timer) => stopped.push(timer),
        );
        const answer = (retryAfter: number | undefined, progress: string) => ({
            ...data(TO_COME),
            retryAfter,
            progress,
        });

        const at = again.answered(answer(700, 'a'));
        assert.ok(at !== undefined && Math.abs(at.getTime() - Date.now() - 702000) < 5000);
        assert.ok(again.waiting);
        timers[0].call();
        assert.ok(!again.waiting);
        assert.strictEqual(asked, 1);
        // Nothing more is known for having asked, three times; then something is.
        for (const progress of ['a', 'a', 'a', 'b']) {
            again.answered(answer(1, progress));
            timers[timers.length - 1].call();
        }
        assert.deepStrictEqual(
            timers.map((timer) => timer.wait),
            [702, 32, 62, 122, 3],
        );
        assert.deepStrictEqual(stopped, []);

        // All of them are there; and what was waited for is not when something else is asked.
        assert.strictEqual(again.answered(answer(undefined, 'c')), undefined);
        assert.strictEqual(timers.length, 5);
        again.answered(answer(5, 'd'));
        again.forget();
        assert.deepStrictEqual(stopped, [6]);
    });

    test('says that quotes are kept, and what can be done about it', () => {
        const clicks: (() => void)[] = [];
        const listened = FakeElement.prototype.addEventListener;
        FakeElement.prototype.addEventListener = function (this: FakeElement, _event?: unknown, call?: unknown) {
            if (this.className === 'quotes-kept-action') {
                clicks.push(call as () => void);
            }
        } as typeof listened;
        const done: string[] = [];
        try {
            const root = new FakeElement('div');
            new SupplyView(root as unknown as HTMLElement, {
                askAnew: () => done.push('anew'),
                showQuotes: () => done.push('quotes'),
            }).render(data(SHOP), 'part');
            assert.match(
                root.textContent,
                /Your shop keeps each quote until it runs out\.Request New QuotesShow All Quotes$/,
            );
            clicks.forEach((click) => click());
            assert.deepStrictEqual(done, ['anew', 'quotes']);
        } finally {
            FakeElement.prototype.addEventListener = listened;
        }
    });
});
