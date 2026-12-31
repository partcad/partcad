//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Quotes view: every quote one shop keeps, how far each is, and what can be done about it.
//
// A list with one entry for each request to a supplier, the one heard of last first. An entry
// says what the quote is of, who it is from, how far it is and what it comes to, and unfolds
// into the rest. What is most likely to be done next is a button on it: going on with one that
// is not finished, from the moment the supplier has something new to say, or ordering one that
// is. A status is a word beside its sign, and never a colour alone.
//
// The view is given everything at once, whenever anything changes ('QuotesMessage'), and is
// drawn again from that; the search box is not, so that typing in it goes on. Between two of
// those only the clock moves: 'tick' says the times anew, and draws again when one of them
// has come.
//

import { el, empty } from './dom';
import { duration, formatPrice, formatTime } from './format';
import type { FromQuotesView, QuoteAction, QuotesMessage, ShownQuote } from './quotesMessages';

/** What the view does through whoever holds it. */
export interface QuotesHost {
    send(message: FromQuotesView): void;
    /** Say something to whoever listens to the page rather than looks at it. */
    announce(text: string): void;
    /** Keep how the view was left, for when it is drawn again in a page of its own. */
    remember(state: Remembered): void;
}

/** How the view was left. */
export interface Remembered {
    shop?: string;
    filter?: Filter;
    search?: string;
    open?: string[];
}

/** How far a quote is, as of now: one whose supplier has nothing new yet, and one that can be gone on with. */
type Stage = 'completed' | 'expired' | 'waiting' | 'ready' | 'failed';

const FILTERS = {
    all: { label: 'All', of: () => true },
    completed: { label: 'Completed', of: (stage: Stage) => stage === 'completed' },
    progress: { label: 'In progress', of: (stage: Stage) => stage === 'waiting' || stage === 'ready' },
    failed: { label: 'Failed', of: (stage: Stage) => stage === 'failed' },
};
type Filter = keyof typeof FILTERS;

/** Each status as a sign and a word. */
const STATUS: Record<ShownQuote['status'] | 'expired', { sign: string; word: string }> = {
    completed: { sign: '✓', word: 'Completed' },
    pending: { sign: '…', word: 'Expecting a result' },
    connecting: { sign: '⇄', word: 'Connecting' },
    failed: { sign: '✕', word: 'Failed' },
    expired: { sign: '–', word: 'Expired' },
};

/** What an item is called in a list of them: its name without its package, which the details have. */
function shortName(name: string): string {
    return name.slice(name.lastIndexOf(':') + 1);
}

/** What a quote is of, in a few words. */
export function whatOf(quote: ShownQuote): string {
    const items = quote.items.map((item) => `${shortName(item.name)} × ${item.count}`);
    return items.length > 3 ? `${items.slice(0, 3).join(', ')} and ${items.length - 3} more` : items.join(', ');
}

function stageOf(quote: ShownQuote, now: number): Stage {
    if (quote.status === 'failed') {
        return 'failed';
    }
    if (quote.status === 'completed') {
        return quote.expires > now ? 'completed' : 'expired';
    }
    return quote.askAt !== undefined && quote.askAt > now ? 'waiting' : 'ready';
}

/** When what there is to say of a quote happens, or happened. */
function whenOf(quote: ShownQuote, stage: Stage, now: number): string {
    switch (stage) {
        case 'completed':
            return `Valid for ${duration(quote.expires - now)}`;
        case 'expired':
            return `Ran out on ${formatTime(quote.expires)}`;
        case 'waiting':
            return `Can be resumed in ${duration((quote.askAt ?? now) - now)}`;
        case 'ready':
            return 'Can be resumed now';
        case 'failed':
            return quote.updated === undefined ? '' : `${ago(now - quote.updated)} ago`;
    }
}

/** How long since something, of which only the minutes that have passed count. */
function ago(seconds: number): string {
    return duration(seconds < 90 ? seconds : Math.floor(seconds / 60) * 60);
}

/** Everything the search looks in. */
function searchedIn(quote: ShownQuote): string {
    return [
        quote.id,
        quote.provider,
        quote.message,
        quote.error,
        quote.destination,
        ...quote.objects,
        ...quote.items.flatMap((item) => [item.name, item.via ?? '']),
    ]
        .join('\n')
        .toLowerCase();
}

export class QuotesView {
    private message: QuotesMessage | undefined;
    /** How far the clock here is behind the one where the quotes are kept, in seconds. */
    private behind = 0;
    private filter: Filter;
    private readonly open: Set<string>;
    /** What of the page says a time, and the stages it was drawn with. */
    private timed: ((now: number) => void)[] = [];
    private drawn = '';
    /** What can have the keyboard, by what it is called from one drawing to the next, and the quotes in the order drawn. */
    private readonly keyed = new Map<string, HTMLElement>();
    private listed: string[] = [];

    private readonly heading = el('header', 'quotes-heading');
    private readonly notice = el('p', 'notice');
    private readonly toolbar = el('div', 'toolbar');
    private readonly filters = el('div', 'filters');
    private readonly search = el('input', 'search');
    private readonly all = el('div', 'for-all');
    private readonly list = el('div', 'quotes-list');

    constructor(
        root: HTMLElement,
        private readonly host: QuotesHost,
        private readonly left: Remembered = {},
        private readonly clock: () => number = () => Date.now() / 1000,
    ) {
        this.filter = left.filter !== undefined && left.filter in FILTERS ? left.filter : 'all';
        this.open = new Set(left.open);
        this.notice.hidden = true;
        this.toolbar.hidden = true;
        this.filters.setAttribute('role', 'group');
        this.filters.setAttribute('aria-label', 'Show the quotes that are');
        this.search.type = 'search';
        this.search.placeholder = 'Search by item, supplier or id';
        this.search.setAttribute('aria-label', 'Search the quotes');
        this.search.value = left.search ?? '';
        this.search.addEventListener('input', () => {
            this.draw();
            this.remember();
        });
        this.toolbar.append(this.filters, this.search, this.all);
        root.append(this.heading, this.notice, this.toolbar, this.list);
    }

    /** Show what a shop keeps, in place of what was shown. */
    show(message: QuotesMessage): void {
        const before = this.message;
        if (before !== undefined ? before.shop.alias !== message.shop.alias : this.left.shop !== message.shop.alias) {
            // Another shop: what was looked for in the last one is not to hide what is in this one.
            this.filter = 'all';
            this.search.value = '';
            this.open.clear();
        }
        this.message = message;
        this.behind = message.now - this.clock();
        this.draw();
        this.remember();
        if (before?.shop.alias === message.shop.alias) {
            this.sayWhatIsNew(before, message);
        }
    }

    /** The clock moved. */
    tick(): void {
        if (this.message === undefined || this.message.quotes.length === 0) {
            return;
        }
        if (this.stages() !== this.drawn) {
            this.draw();
            return;
        }
        const now = this.now();
        this.timed.forEach((say) => say(now));
    }

    private now(): number {
        return this.clock() + this.behind;
    }

    private stages(): string {
        const now = this.now();
        return (this.message?.quotes ?? []).map((quote) => stageOf(quote, now)).join();
    }

    private remember(): void {
        this.host.remember({
            shop: this.message?.shop.alias,
            filter: this.filter,
            search: this.search.value,
            open: [...this.open],
        });
    }

    /** What came of the suppliers that were being asked. */
    private sayWhatIsNew(before: QuotesMessage, message: QuotesMessage): void {
        const said: string[] = [];
        for (const id of before.asking) {
            const quote = message.quotes.find((one) => one.id === id);
            if (quote === undefined || message.asking.includes(id)) {
                continue;
            }
            const price = formatPrice(quote.price, quote.currency);
            const outcome =
                message.problems[id] ??
                `${STATUS[quote.status].word}${quote.status === 'completed' && price ? `, ${price}` : ''}`;
            said.push(`${whatOf(quote)}: ${outcome}`);
        }
        if (said.length > 0) {
            this.host.announce(said.join('. '));
        }
    }

    // ---- Drawing -----------------------------------------------------------

    private draw(): void {
        const { message } = this;
        if (message === undefined) {
            return;
        }
        // Everything below is made anew, and whoever is on a button of it stays on the one that takes its place.
        const focused = (document.activeElement as HTMLElement | null)?.dataset?.key;
        const before = this.listed;
        this.listed = [];
        this.keyed.clear();
        this.timed = [];
        this.drawn = this.stages();
        this.drawHeading(message);
        this.notice.hidden = message.blocked === undefined || message.quotes.length === 0;
        this.notice.textContent = message.blocked ?? '';
        this.toolbar.hidden = message.quotes.length === 0;
        this.drawToolbar(message);
        this.drawList(message);
        if (focused) {
            this.inPlaceOf(focused, before)?.focus();
        }
    }

    /**
     * What takes the keyboard from something that was drawn over: the same thing, or another
     * button of the same quote - "Stop" where "Resume" was - or, of one that is gone, the quote in its place.
     */
    private inPlaceOf(key: string, before: string[]): HTMLElement | undefined {
        const same = this.keyed.get(key);
        if (same !== undefined && !(same as HTMLButtonElement).disabled) {
            return same;
        }
        const id = key.slice(key.lastIndexOf(' ') + 1);
        for (const type of ['stop', 'resume', 'copyOrder', 'again', 'open']) {
            const other = this.keyed.get(`${type} ${id}`);
            if (other !== undefined && !(other as HTMLButtonElement).disabled) {
                return other;
            }
        }
        const next = this.listed[Math.min(Math.max(before.indexOf(id), 0), this.listed.length - 1)];
        return next === undefined ? this.keyed.get('filter all') : this.keyed.get(`open ${next}`);
    }

    private key<T extends HTMLElement>(node: T, key: string): T {
        node.dataset.key = key;
        this.keyed.set(key, node);
        return node;
    }

    /** Do something to a quote of the shop that is on screen, which the host may have turned from by now. */
    private act(type: QuoteAction['type'], quote: ShownQuote): void {
        this.host.send({ type, id: quote.id, shop: this.message?.shop.alias ?? '' });
    }

    private drawHeading(message: QuotesMessage): void {
        empty(this.heading);
        this.heading.appendChild(el('h1', undefined, 'Quotes'));
        const { name, alias, inUse } = message.shop;
        const about = [name, ...(alias === name ? [] : [alias]), ...(inUse ? ['in use'] : [])].join(' · ');
        this.heading.appendChild(el('p', 'shop', about));
    }

    private drawToolbar(message: QuotesMessage): void {
        const now = this.now();
        empty(this.filters);
        for (const [name, { label, of }] of Object.entries(FILTERS) as [Filter, (typeof FILTERS)[Filter]][]) {
            const count = message.quotes.filter((quote) => of(stageOf(quote, now))).length;
            const chip = this.key(el('button', 'filter'), `filter ${name}`);
            chip.append(el('span', undefined, label), el('span', 'filter-count', String(count)));
            chip.setAttribute('aria-pressed', String(this.filter === name));
            chip.addEventListener('click', () => {
                this.filter = name;
                this.draw();
                this.remember();
            });
            this.filters.appendChild(chip);
        }
        empty(this.all);
        const ready = message.quotes.filter(
            (quote) =>
                stageOf(quote, now) === 'ready' && quote.elsewhere === undefined && !message.asking.includes(quote.id),
        );
        if (ready.length > 1 && message.blocked === undefined) {
            const button = this.key(el('button', 'button primary', `Resume All (${ready.length})`), 'resume all');
            button.title = 'Ask every supplier that can have something new by now';
            button.addEventListener('click', () => {
                ready.forEach((quote) => this.act('resume', quote));
            });
            this.all.appendChild(button);
        }
    }

    private drawList(message: QuotesMessage): void {
        empty(this.list);
        if (message.quotes.length === 0) {
            this.list.appendChild(noQuotes(message.shop.name));
            return;
        }
        const now = this.now();
        const sought = this.search.value.trim().toLowerCase();
        const found = message.quotes.filter(
            (quote) => FILTERS[this.filter].of(stageOf(quote, now)) && searchedIn(quote).includes(sought),
        );
        if (found.length === 0) {
            const none = el('div', 'none');
            none.appendChild(el('p', undefined, 'None of the quotes in this shop match.'));
            const clear = this.key(el('button', 'button', 'Show All'), 'show all');
            clear.addEventListener('click', () => {
                this.filter = 'all';
                this.search.value = '';
                this.draw();
                this.remember();
            });
            none.appendChild(clear);
            this.list.appendChild(none);
            return;
        }
        const list = el('ul', 'quotes');
        // Said, since a list without its bullets is not one to every screen reader.
        list.setAttribute('role', 'list');
        for (const quote of found) {
            this.listed.push(quote.id);
            list.appendChild(this.drawQuote(quote, message, now));
        }
        this.list.appendChild(list);
    }

    private drawQuote(quote: ShownQuote, message: QuotesMessage, now: number): HTMLElement {
        const stage = stageOf(quote, now);
        const asking = message.asking.includes(quote.id);
        const what = whatOf(quote);
        const entry = el('li', `quote ${asking ? 'asking' : stage}`);

        // What it is of, which unfolds the rest, and what it comes to.
        const first = el('div', 'quote-first');
        const details = el('div', 'quote-details');
        details.id = `details-${quote.id}`;
        const toggle = this.key(el('button', 'quote-what'), `open ${quote.id}`);
        toggle.append(sign('twisty', '›'), el('span', undefined, what));
        toggle.setAttribute('aria-controls', details.id);
        const unfold = () => {
            const open = this.open.has(quote.id);
            toggle.setAttribute('aria-expanded', String(open));
            details.hidden = !open;
        };
        toggle.addEventListener('click', () => {
            if (!this.open.delete(quote.id)) {
                this.open.add(quote.id);
            }
            unfold();
            this.remember();
        });
        unfold();
        first.appendChild(toggle);
        if (quote.price !== undefined) {
            first.appendChild(el('span', 'quote-price', formatPrice(quote.price, quote.currency)));
        }
        entry.appendChild(first);

        // How far it is, who it is from and when.
        const second = el('div', 'quote-second');
        const { sign: mark, word } = STATUS[stage === 'expired' ? 'expired' : quote.status];
        const status = el('span', 'status');
        status.append(sign('status-sign', asking ? '' : mark), el('span', undefined, word));
        const when = el('span', 'quote-when', asking ? 'Asking the supplier…' : whenOf(quote, stage, now));
        if (!asking) {
            this.timed.push((later) => {
                const says = whenOf(quote, stage, later);
                if (when.textContent !== says) {
                    when.textContent = says;
                }
            });
        }
        if (stage === 'completed') {
            when.title = `Until ${formatTime(quote.expires)}`;
        }
        second.append(status, el('span', 'quote-provider', quote.provider), when);
        entry.appendChild(second);

        const said = stage === 'failed' ? quote.error : stage === 'completed' ? '' : quote.message;
        if (said) {
            entry.appendChild(el('p', stage === 'failed' ? 'quote-said wrong' : 'quote-said', said));
        }
        const problem = message.problems[quote.id];
        if (problem !== undefined && !asking) {
            entry.appendChild(el('p', 'quote-said wrong', problem));
        }
        if (quote.elsewhere !== undefined) {
            entry.appendChild(
                el('p', 'quote-said', `Requested in ${quote.elsewhere}, which is not the package open in this window.`),
            );
        }
        entry.appendChild(this.drawActions(quote, stage, asking, what, message.blocked));
        this.drawDetails(details, quote, stage);
        entry.appendChild(details);
        return entry;
    }

    /** The buttons of one quote: first what is most likely to be done next. */
    private drawActions(
        quote: ShownQuote,
        stage: Stage,
        asking: boolean,
        what: string,
        blocked: string | undefined,
    ): HTMLElement {
        const actions = el('div', 'quote-actions');
        const button = (type: QuoteAction['type'], text: string, title: string, off = false, primary = false) => {
            const node = this.key(el('button', primary ? 'button primary' : 'button', text), `${type} ${quote.id}`);
            node.title = title;
            node.disabled = off;
            node.setAttribute('aria-label', `${text}: ${what}, ${quote.provider}`);
            node.addEventListener('click', () => this.act(type, quote));
            actions.appendChild(node);
        };
        if (asking) {
            button('stop', 'Stop', 'Do not wait for the answer. The quote stays as it was');
            return actions;
        }
        if (quote.elsewhere !== undefined) {
            button('openFolder', 'Open That Folder', `Open ${quote.elsewhere} in a new window, to go on with it there`);
        } else {
            if (stage === 'completed' && quote.cartId !== undefined) {
                button(
                    'copyOrder',
                    'Copy Order Command',
                    'Copy the command that orders it. Run it in a terminal: it says what it comes to, and asks, first',
                    false,
                    true,
                );
            }
            if (stage === 'waiting' || stage === 'ready') {
                button(
                    'resume',
                    'Resume',
                    blocked ??
                        (stage === 'waiting'
                            ? 'The supplier said it has nothing new before then'
                            : 'Ask the supplier for the rest, and go on from where it was'),
                    stage === 'waiting' || blocked !== undefined,
                    true,
                );
            }
            button(
                'again',
                'Request Again',
                blocked ??
                    (stage === 'waiting' || stage === 'ready'
                        ? 'Give up on this one, and ask the supplier from the start'
                        : 'Ask the supplier for a new quote for the same items'),
                blocked !== undefined,
                stage === 'failed' || stage === 'expired',
            );
        }
        button('remove', 'Remove', 'Remove the quote from this shop');
        return actions;
    }

    private drawDetails(details: HTMLElement, quote: ShownQuote, stage: Stage): void {
        const table = el('table', 'items');
        const priced = quote.items.some((item) => typeof item.price === 'number');
        const head = el('tr');
        head.append(el('th', undefined, 'Item'), el('th', 'numeric', 'Count'));
        if (priced) {
            head.appendChild(el('th', 'numeric', 'Price'));
        }
        table.appendChild(el('thead')).appendChild(head);
        const body = el('tbody');
        for (const item of quote.items) {
            const row = el('tr');
            const name = el('td', undefined, item.name);
            if (item.via) {
                name.appendChild(el('span', 'via', ` sold as ${item.via}`));
            }
            row.append(name, el('td', 'numeric', String(item.count)));
            if (priced) {
                row.appendChild(el('td', 'numeric', formatPrice(item.price, quote.currency)));
            }
            body.appendChild(row);
        }
        table.appendChild(body);
        details.appendChild(table);

        const facts = el('dl', 'facts');
        const fact = (label: string, value: string | undefined) => {
            if (value) {
                facts.append(el('dt', undefined, label), el('dd', undefined, value));
            }
        };
        if (stage === 'completed' || stage === 'expired') {
            fact('The supplier says', quote.message);
        }
        fact('Delivered to', quote.destination);
        fact('Service', quote.qos);
        fact('Requested for', quote.objects.join(', '));
        fact('Requested', formatTime(quote.asked));
        fact('Last heard of', formatTime(quote.updated));
        fact(stage === 'completed' || stage === 'expired' ? 'Valid until' : 'Kept until', formatTime(quote.expires));
        details.appendChild(facts);

        const known = el('p', 'request-id');
        known.append(el('span', undefined, 'Request id '), el('code', undefined, quote.id));
        const copy = this.key(el('button', 'link', 'Copy'), `copyId ${quote.id}`);
        copy.title = "What 'pc supply quote --request-id' goes on with it by, in a terminal";
        copy.setAttribute('aria-label', `Copy the request id ${quote.id}`);
        copy.addEventListener('click', () => this.act('copyId', quote));
        known.appendChild(copy);
        details.appendChild(known);
    }
}

/** A sign that is there to be looked at, and that the words beside it say as well. */
function sign(className: string, text: string): HTMLElement {
    const node = el('span', className, text);
    node.setAttribute('aria-hidden', 'true');
    return node;
}

/** What a shop with no quotes shows: how one comes to be here. */
function noQuotes(shop: string): HTMLElement {
    const none = el('div', 'none');
    none.appendChild(el('h2', undefined, `No quotes in ${shop}`));
    none.appendChild(
        el(
            'p',
            undefined,
            'Open a part or an assembly in the Digital Thread and select its Buy tab, or run this in a terminal:',
        ),
    );
    none.appendChild(el('p')).appendChild(el('code', undefined, 'pc supply quote <object>'));
    none.appendChild(
        el(
            'p',
            undefined,
            'Each quote is kept here until it runs out, or for a week if its supplier does not say when.',
        ),
    );
    return none;
}
