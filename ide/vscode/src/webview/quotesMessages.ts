//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What the Quotes view and the extension host say to each other.
//

import type { QuoteItem, QuoteStatus } from '../common/quotes';

/**
 * A quote as the view is told of it: what is kept (see 'Quote' in 'common/quotes.ts'), but for
 * what is the supplier's script's alone. Times are in seconds since 1970.
 */
export interface ShownQuote {
    id: string;
    provider: string;
    status: QuoteStatus;
    items: QuoteItem[];
    objects: string[];
    price?: number;
    currency?: string;
    /** What 'pc supply order' orders it by. */
    cartId?: string;
    qos?: string;
    destination: string;
    message: string;
    error: string;
    asked?: number;
    updated?: number;
    askAt?: number;
    expires: number;
    /** The directory it was asked for in, where that is another package than this window's. */
    elsewhere?: string;
}

/** Host to view: everything there is to show. Sent whenever any of it changes. */
export interface QuotesMessage {
    type: 'quotes';
    shop: { alias: string; name: string; inUse: boolean };
    /** What time it is where the quotes are kept, which can be another machine than the one this is drawn on. */
    now: number;
    quotes: ShownQuote[];
    /** The ids of those whose suppliers are being asked at this moment. */
    asking: string[];
    /** What went wrong with asking, by the id it was about. */
    problems: Record<string, string>;
    /** Why nobody can be asked for anything now, where nobody can. */
    blocked?: string;
}

/** View to host, of one quote. */
export interface QuoteAction {
    type: 'resume' | 'again' | 'stop' | 'remove' | 'copyOrder' | 'copyId' | 'openFolder';
    id: string;
    /** The one it was shown in: another shop can have made the same request, under the same id. */
    shop: string;
}

export type FromQuotesView = { type: 'ready' } | { type: 'error'; message: string } | QuoteAction;
