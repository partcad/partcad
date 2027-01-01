//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The "Buy" tab: where to buy what is on screen, and for how much.
//
// The line items and their quotes are the daemon's ('supply', which fills a
// 'ProviderCart' exactly as 'pc supply quote' does and asks every supplier of
// each item on its own). Two views over that one answer:
//
//   * an assembly - or a scene, which is a placed arrangement of the same
//     things - is a list of things to order, so it opens on the list, and
//     clicking a line item zooms in on where that one can be bought;
//   * a part is a single thing to order, so there is no list to choose from and
//     it opens on the options themselves.
//

import { el, empty, link, placeholder } from './dom';
import { orderAs } from './bom';
import { formatPrice, formatTime } from './format';
import { SupplyData, SupplyItem, SupplyOption } from './messages';

/** What is waited for nothing new, in seconds: the first time, and at most. As 'partcad_utils.ask_again' has them. */
const NOTHING_NEW = 30;
const LONGEST_FOR_NOTHING = 900;
/** And what is waited beyond what was asked for: the moment itself may not have come where the supplier is. */
const A_LITTLE_MORE = 2;

/**
 * Asks for the prices that are to come, once they are: a supplier that gives so many an
 * hour says when it gives more.
 *
 * Asked again and told nothing new - one that is down can say "too many" as well - it
 * waits twice as long the next time.
 */
export class PricesToCome {
    private timer: unknown;
    private atLeast = 0;
    private progress: string | undefined;

    constructor(
        private readonly ask: () => void,
        private readonly later: (call: () => void, milliseconds: number) => unknown = (call, milliseconds) =>
            setTimeout(call, milliseconds),
        private readonly never: (timer: unknown) => void = (timer) => clearTimeout(timer as number),
    ) {}

    /** An answer came: when it is asked again, or undefined for one there is nothing more to come of. */
    public answered(data: Pick<SupplyData, 'retryAfter' | 'progress'>): Date | undefined {
        this.stop();
        if (typeof data.retryAfter !== 'number' || !Number.isFinite(data.retryAfter)) {
            this.forget();
            return undefined;
        }
        const nothingNew = data.progress !== undefined && data.progress === this.progress;
        this.atLeast = nothingNew ? Math.min(Math.max(NOTHING_NEW, 2 * this.atLeast), LONGEST_FOR_NOTHING) : 0;
        this.progress = data.progress;
        const wait = (Math.max(data.retryAfter, this.atLeast, 0) + A_LITTLE_MORE) * 1000;
        this.timer = this.later(() => {
            this.timer = undefined;
            this.ask();
        }, wait);
        return new Date(Date.now() + wait);
    }

    /** Whether there is something to ask for again. */
    public get waiting(): boolean {
        return this.timer !== undefined;
    }

    /** Asked for something else, or not looked at any more: nothing is to come. */
    public forget(): void {
        this.stop();
        this.atLeast = 0;
        this.progress = undefined;
    }

    private stop(): void {
        if (this.timer !== undefined) {
            this.never(this.timer);
            this.timer = undefined;
        }
    }
}

/** What can be done from the tab about the quotes in it. */
export interface SupplyActions {
    /** Ask every supplier anew, whatever the shop keeps. */
    askAnew(): void;
    /** Open the Quotes view, on the shop the quotes are kept in. */
    showQuotes(): void;
}

export class SupplyView {
    private data: SupplyData | undefined;
    private listed = false;
    /** The item looked at, where that is not the list: what the prices to come are shown on as well. */
    private open: string | undefined;
    private again: Date | undefined;

    constructor(
        private readonly root: HTMLElement,
        private readonly actions?: SupplyActions,
    ) {}

    /**
     * Show the supply information of the object now on screen.
     *
     * 'kind' is what the viewer was told it is showing: an assembly - or a
     * scene, which is an assembly of placed things - is a list of things to
     * order, anything else is one thing. 'again' is when the prices that are
     * to come are asked for, and 'more' says that these are those: whoever
     * looks at one item is left there.
     */
    public render(data: SupplyData, kind: string | null, again?: Date, more = false): void {
        this.root.classList.add('sheet');
        this.data = data;
        this.again = again;
        this.listed = kind === 'assembly' || kind === 'scene';
        const looking = more ? data.items.find((item) => item.name === this.open) : undefined;
        // These come by themselves: whoever is at a control of the tab stays at it.
        const at = more ? this.controls().indexOf(document.activeElement as HTMLElement) : -1;
        const named = at < 0 ? undefined : nameOf(this.controls()[at]);
        if (this.listed && looking !== undefined) {
            this.showItem(looking);
        } else if (this.listed) {
            this.showList();
        } else {
            this.showItem(data.items[0]);
        }
        if (named !== undefined) {
            this.controls()
                .find((one) => nameOf(one) === named)
                ?.focus();
        }
    }

    /** What the keyboard comes to in the tab. */
    private controls(): HTMLElement[] {
        return Array.from(this.root.querySelectorAll<HTMLElement>('button, a[href], [role="button"], summary'));
    }

    private showList(): void {
        const data = this.data;
        this.open = undefined;
        if (data === undefined) {
            return;
        }
        empty(this.root);

        // No title: the tab and the panel already say what this is and what it
        // is of.

        if (data.items.length === 0) {
            this.root.appendChild(placeholder('There is nothing here to order.'));
            return;
        }

        const table = el('table', 'grid selectable');
        const head = el('tr');
        for (const [column, className] of [
            ['Item', ''],
            ['Count', 'numeric'],
            ['Order as', ''],
            ['Buy from', ''],
            ['Price', 'numeric'],
        ] as [string, string][]) {
            head.appendChild(el('th', className, column));
        }
        table.appendChild(el('thead')).appendChild(head);

        const body = el('tbody');
        for (const item of data.items) {
            body.appendChild(this.renderRow(item));
        }
        table.appendChild(body);
        this.root.appendChild(table);

        this.renderTotals(data);
        this.sayWhatIsToCome();
    }

    /** Who is waited for, and until when: the prices there are are not all there will be. */
    private sayWhatIsToCome(): void {
        if (this.again !== undefined) {
            const why = this.data?.message ? `${this.data.message.replace(/\.$/, '')}. ` : '';
            this.root.appendChild(
                el('p', 'placeholder', `${why}More prices are asked for at ${this.again.toLocaleTimeString()}.`),
            );
        }
        const { actions } = this;
        if (actions === undefined) {
            return;
        }
        // These can be from last week: the shop keeps a quote until it runs out.
        const about = el('p', 'quotes-kept');
        about.appendChild(el('span', undefined, 'Your shop keeps each quote until it runs out.'));
        for (const [text, title, act] of [
            ['Request New Quotes', 'Ask every supplier again, instead of using the quotes there are', actions.askAnew],
            ['Show All Quotes', 'Open the Quotes view, with every quote of the shop in use', actions.showQuotes],
        ] as const) {
            const button = el('button', 'quotes-kept-action', text);
            button.title = title;
            button.addEventListener('click', () => act());
            about.appendChild(button);
        }
        this.root.appendChild(about);
    }

    private renderRow(item: SupplyItem): HTMLElement {
        const best: SupplyOption | undefined = item.suppliers[0];
        const row = el('tr');
        // A row is a way in to the options for that item, so it behaves like the
        // button it is - for a pointer and for the keyboard alike.
        row.tabIndex = 0;
        row.setAttribute('role', 'button');
        row.title = 'Show where this can be bought';
        row.addEventListener('click', () => this.showItem(item));
        row.addEventListener('keydown', (event: KeyboardEvent) => {
            if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault();
                this.showItem(item);
            }
        });

        const name = el('td');
        name.appendChild(el('span', 'name', item.name));
        if (item.kind) {
            name.appendChild(el('span', 'badge', item.kind));
        }
        row.appendChild(name);

        row.appendChild(el('td', 'numeric', String(item.count)));
        row.appendChild(el('td', undefined, orderAs(item)));
        row.appendChild(el('td', undefined, best ? best.name : 'No supplier found'));
        row.appendChild(el('td', 'numeric', best ? priceOf(best) : ''));
        return row;
    }

    private renderTotals(data: SupplyData): void {
        if (data.totals.length === 0) {
            this.root.appendChild(el('p', 'placeholder', 'No supplier quoted a price for any of these.'));
            return;
        }
        // One line per currency: two suppliers quoting in different ones cannot
        // be added up, and PartCAD has no exchange rate to do it with.
        const totals = data.totals
            .map((total) => `${total.estimated ? 'about ' : ''}${formatPrice(total.price, total.currency)}`)
            .join(' + ');
        this.root.appendChild(el('p', 'total', `Cheapest of each: ${totals}`));
        for (const supplier of new Set(data.totals.flatMap((total) => total.estimated ?? []))) {
            this.root.appendChild(
                el(
                    'p',
                    'placeholder',
                    `This is an estimate: ${supplier} gave one price for several items, and some of them are cheaper ` +
                        `elsewhere. For the exact price, ask it for only the items to buy from it, ` +
                        `with 'pc supply quote --provider ${supplier}'.`,
                ),
            );
        }
    }

    private showItem(item: SupplyItem | undefined): void {
        empty(this.root);
        if (item === undefined) {
            this.root.appendChild(placeholder('There is nothing here to order.'));
            return;
        }
        this.open = item.name;

        if (this.listed) {
            const back = el('button', 'back', '‹ All items');
            back.addEventListener('click', () => this.showList());
            this.root.appendChild(back);
        }

        // Named when it was picked out of the list, which is the one time the
        // item is not the object on screen and nothing else says which it is.
        if (this.listed) {
            this.root.appendChild(el('h1', undefined, item.name));
        }
        if (item.desc) {
            this.root.appendChild(el('p', 'subtitle', item.desc));
        }

        const properties = el('dl', 'properties');
        addProperty(properties, 'Needed', String(item.count));
        if (item.kind) {
            addProperty(properties, 'Kind', item.kind);
        }
        if (item.vendor && item.sku) {
            addProperty(properties, 'Order as', orderAs(item));
        }
        if (item.count_per_sku && item.count_per_sku > 1) {
            addProperty(properties, 'Per package', String(item.count_per_sku));
        }
        this.root.appendChild(properties);

        this.root.appendChild(el('h2', undefined, 'Where to buy'));
        if (item.suppliers.length === 0) {
            this.root.appendChild(
                placeholder(
                    'No supplier of this package has it. Declare one under "suppliers:" in ' +
                        'partcad.yaml to see prices here.',
                ),
            );
            return;
        }
        for (const option of item.suppliers) {
            this.root.appendChild(renderOption(option, item));
        }
        this.sayWhatIsToCome();
    }
}

/** What tells a control from the others: a row of the list by its item, as its price can be another one. */
function nameOf(control: HTMLElement): string {
    return `${control.tagName} ${(control.querySelector('.name') ?? control).textContent}`;
}

/** What an offer comes to, in a table: its price, or that there is one to come. */
function priceOf(option: SupplyOption): string {
    return option.retryAfter !== undefined ? 'To come' : formatPrice(option.price, option.currency);
}

/**
 * One supplier's offer, as the card the "zoomed in" view lists.
 *
 * An item can come from two of them - four off the shelf, and six from a shop -
 * which is one offer, at what they ask together, with a card for each inside.
 */
function renderOption(option: SupplyOption, item: SupplyItem): HTMLElement {
    const card = el('div', 'option');

    const header = el('div', 'option-header');
    header.appendChild(link(option.name, option.url, 'name'));
    if (option.price !== null && option.price !== undefined) {
        header.appendChild(el('span', 'price', formatPrice(option.price, option.currency)));
    }
    card.appendChild(header);

    if (option.desc) {
        card.appendChild(el('p', 'subtitle', option.desc));
    }

    if (option.error !== undefined) {
        // A supplier that has the item but would not quote for it. Worth showing
        // rather than hiding: the others still have prices, and the reason is
        // usually the answer (out of stock, below a minimum order).
        const what = option.retryAfter !== undefined ? 'No price yet' : 'No quote';
        card.appendChild(el('p', 'placeholder', `${what}: ${option.error}`));
        if (option.split === undefined) {
            return card;
        }
    }

    if (option.split !== undefined) {
        for (const share of option.split) {
            card.appendChild(renderOption(share, item));
        }
        return card;
    }

    const properties = el('dl', 'properties');
    addProperty(properties, 'For', `${option.count ?? item.count} × ${item.name}`);
    const eta = formatEta(option.etaMin, option.etaMax);
    if (eta) {
        addProperty(properties, 'Delivery', eta);
    }
    if (option.qos) {
        addProperty(properties, 'Service', option.qos);
    }
    if (option.cartId) {
        // What 'pc supply order' is given: the quote is what makes the price
        // real, and the cart id is the only handle on it.
        addProperty(properties, 'Cart', option.cartId);
    }
    if (option.together !== undefined) {
        // Asked for with the others the supplier has, which the cart is of as well:
        // the price above is this one's, with its share of the postage.
        const { price, items } = option.together;
        const all = price === null || price === undefined ? '' : `, ${formatPrice(price, option.currency)} for all`;
        addProperty(properties, 'Quoted with', `${items.length - 1} more in one cart${all}`);
    }
    const expires = formatTime(option.expire);
    if (expires) {
        addProperty(properties, 'Quote expires', expires);
    }
    if (properties.childElementCount > 0) {
        card.appendChild(properties);
    }
    return card;
}

function addProperty(list: HTMLElement, label: string, value: string): void {
    list.append(el('dt', undefined, label), el('dd', undefined, value));
}

function formatEta(min: number | null | undefined, max: number | null | undefined): string {
    const from = formatTime(min);
    const to = formatTime(max);
    if (from && to) {
        return from === to ? from : `${from} – ${to}`;
    }
    return from || to;
}
