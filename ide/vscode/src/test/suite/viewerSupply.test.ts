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
import { formatPrice, SupplyView } from '../../webview/supply';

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

    public setAttribute(): void {
        // Nothing here looks at one.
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
});
