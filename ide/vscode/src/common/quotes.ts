//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The quotes a shop has asked for, kept on this machine.
//
// A quote takes a while: a supplier slices a model before it prices it, and one
// that gives so many prices an hour has the rest the next hour. So what a request
// for one came to is kept - how far it is, what the supplier's script needs to go
// on, and the quote once there is one - and goes along with the next request, so
// that a supplier that has quoted is not asked again. One file for each, in the
// shop it was asked for:
//
//     <internal state dir>/shops/<alias>/quotes/<request id>.json
//
// It is kept until it runs out: when the supplier says it does, and otherwise a
// week after the supplier last said anything of it.
//
// This is the twin of `partcad_utils.quotes`, which `pc supply quote` and the MCP
// server keep the same files with, and says what each field is.
// 'tests/partcad_utils/data/shop_quotes.json' is what both are held to.
//
// On the client, and never on the daemon, like the rest of a shop (see
// `shops.ts`). What a script needs to go on ('state') can be as good as a key to a
// session: it goes to the daemon and to the file, which its owner alone can read,
// and never to a webview or a log.
//

import * as fs from 'fs';
import * as path from 'path';

import { readJson, shopDirectory, ShopError, writeJson } from './shops';

/** How long a quote is kept where its supplier does not say how long it holds, in seconds. */
export const KEPT_FOR = 7 * 24 * 3600;

const STATUSES = ['completed', 'pending', 'connecting', 'failed'] as const;

/** How far a quote is: there, being worked on, its supplier not reached yet, or refused. */
export type QuoteStatus = (typeof STATUSES)[number];

/** The ones worth going on with. */
export const UNFINISHED: ReadonlySet<string> = new Set<QuoteStatus>(['pending', 'connecting']);

/** One line of what a quote is of; 'price' is what the supplier says it comes to, for all of 'count'. */
export interface QuoteItem {
    name: string;
    count: number;
    /** The name it is sold by there, where that is another one. */
    via?: string;
    price?: number | null;
}

/** What a supplier quoted: what its script answered. */
export interface QuoteAnswer {
    price?: number | null;
    currency?: string | null;
    cartId?: string | null;
    [key: string]: unknown;
}

/** A quote as it is kept. Times are in seconds since 1970. */
export interface Quote {
    id: string;
    provider: string;
    status: QuoteStatus;
    items: QuoteItem[];
    /** Until when it is kept, which for a completed one is until when it holds. */
    expires: number;
    qos?: string | null;
    destination?: string;
    message?: string;
    error?: string;
    state?: unknown;
    answer?: QuoteAnswer | null;
    /** The directory of the root package it was asked for in, which its names are read against. */
    workspace?: string;
    /** What was named, when it was asked for. */
    objects?: string[];
    /** Since when it is waited for, and when the supplier last said something of it. */
    asked?: number;
    updated?: number;
    /** Of an unfinished one, from when there is any use in asking again. */
    askAt?: number | null;
}

/** What a daemon answers of a quote ('records'). In seconds from now, and not as times: its clock is its own. */
export interface QuoteRecord {
    id: string;
    provider: string;
    status: QuoteStatus;
    items: QuoteItem[];
    qos?: string | null;
    destination?: string;
    message?: string;
    error?: string;
    state?: unknown;
    answer?: QuoteAnswer | null;
    retryAfter?: number | null;
    expiresIn?: number | null;
    /** It is what it was sent: nobody was asked, and there is nothing to write down. */
    kept?: boolean;
}

/** What a daemon is sent of a quote. */
export interface SentQuote {
    status: QuoteStatus;
    state?: unknown;
    answer?: QuoteAnswer;
    message?: string;
    retryAfter?: number;
    expiresIn: number;
    /** Of a failed one: not to be tried again, since whoever asks has just been told, and why it failed. */
    stands?: boolean;
    error?: string;
}

const ID = /^[0-9a-f]{8,64}$/;

/** The time, as this module counts it. */
export function now(): number {
    return Date.now() / 1000;
}

function numeric(value: unknown): number | undefined {
    return typeof value === 'number' && Number.isFinite(value) ? value : undefined;
}

function isRecord(value: unknown): value is Record<string, unknown> {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function isStatus(value: unknown): value is QuoteStatus {
    return (STATUSES as readonly unknown[]).includes(value);
}

export function quotesDirectory(shop: string, stateDir?: string): string {
    return path.join(shopDirectory(stateDir, shop), 'quotes');
}

function quotePath(id: unknown, shop: string, stateDir?: string): string {
    if (typeof id !== 'string' || !ID.test(id)) {
        // It becomes the name of a file.
        throw new ShopError(`'${id}' is not the id of a request for a quote`);
    }
    return path.join(quotesDirectory(shop, stateDir), `${id}.json`);
}

/** A kept quote, or undefined for a file that does not hold one. */
function read(file: string): Quote | undefined {
    const quote = readJson(file);
    return isRecord(quote) &&
        quote.id === path.basename(file, '.json') &&
        isStatus(quote.status) &&
        typeof quote.provider === 'string' &&
        Array.isArray(quote.items) &&
        numeric(quote.expires) !== undefined
        ? (quote as unknown as Quote)
        : undefined;
}

/** The files of a shop that hold a quote, by their paths. */
function quoteFiles(shop: string, stateDir?: string): string[] {
    const directory = quotesDirectory(shop, stateDir);
    try {
        return fs
            .readdirSync(directory)
            .filter((entry) => path.extname(entry) === '.json' && ID.test(path.basename(entry, '.json')))
            .map((entry) => path.join(directory, entry));
    } catch {
        return [];
    }
}

/** The quotes of a shop that have not run out, the one that was heard of last first. Those that have are removed. */
export function loadQuotes(shop: string, stateDir?: string, at: number = now()): Quote[] {
    const found: Quote[] = [];
    for (const file of quoteFiles(shop, stateDir)) {
        const quote = read(file);
        if (quote === undefined) {
            continue;
        }
        if (quote.expires > at) {
            found.push(quote);
            continue;
        }
        try {
            fs.unlinkSync(file);
        } catch {
            // Another window has just removed it, or it is not ours to remove: it has run out all the same.
        }
    }
    const heard = (quote: Quote) => numeric(quote.updated) ?? 0;
    return found.sort((a, b) => heard(b) - heard(a) || (a.id < b.id ? -1 : 1));
}

function asSent(quote: Quote, at: number): SentQuote {
    const askAt = numeric(quote.askAt);
    return {
        status: quote.status,
        ...(quote.state !== undefined && quote.state !== null ? { state: quote.state } : {}),
        ...(quote.answer ? { answer: quote.answer } : {}),
        ...(typeof quote.message === 'string' ? { message: quote.message } : {}),
        ...(askAt === undefined ? {} : { retryAfter: Math.max(askAt - at, 0) }),
        expiresIn: Math.max(quote.expires - at, 0),
    };
}

/**
 * What a request that asks for quotes is sent of those there are, by their ids.
 *
 * All of them, as the Build vs Buy choices are: which ones the request comes to is
 * worked out on the daemon. One that failed is tried again, unless 'stands' says that
 * whoever asks has just been told.
 */
export function toSend(quotes: readonly Quote[], at: number = now(), stands = false): Record<string, SentQuote> {
    return Object.fromEntries(
        quotes.map((quote) => [
            quote.id,
            {
                ...asSent(quote, at),
                ...(stands && quote.status === 'failed' ? { stands: true, error: quote.error ?? '' } : {}),
            },
        ]),
    );
}

/** What 'supply.quote.request' is sent of the one quote it is about. */
export function toAskAgain(quote: Quote, at: number = now()): Record<string, unknown> {
    return {
        ...asSent(quote, at),
        id: quote.id,
        provider: quote.provider,
        items: quote.items,
        ...(quote.qos ? { qos: quote.qos } : {}),
    };
}

/**
 * Keep what a request said became of its quotes, and answer with all of them as kept.
 *
 * 'workspace' is the directory of the package they were asked for in, and 'objects' what
 * was named: both are for asking again, and for whoever looks at them.
 */
export function keep(
    records: unknown,
    shop: string,
    about: { workspace?: string; objects?: string[] } = {},
    stateDir?: string,
    at: number = now(),
): Quote[] {
    const kept: Quote[] = [];
    for (const record of (Array.isArray(records) ? records : []) as QuoteRecord[]) {
        if (!isRecord(record) || !isStatus(record.status)) {
            continue;
        }
        const file = quotePath(record.id, shop, stateDir);
        const before = read(file);
        if (record.kept && before !== undefined) {
            // There is nothing new to write down.
            kept.push(before);
            continue;
        }
        const wait = numeric(record.retryAfter);
        const left = numeric(record.expiresIn);
        const goingOn = before !== undefined && UNFINISHED.has(before.status);
        const quote: Quote = {
            id: record.id,
            provider: record.provider,
            qos: record.qos ?? null,
            items: record.items,
            destination: record.destination ?? '',
            status: record.status,
            message: record.message ?? '',
            error: record.error ?? '',
            state: record.state ?? null,
            answer: record.answer ?? null,
            workspace: about.workspace || before?.workspace || '',
            objects: about.objects?.length ? about.objects : (before?.objects ?? []),
            asked: (goingOn && before?.asked) || Math.trunc(at),
            updated: Math.trunc(at),
            askAt: wait === undefined ? null : Math.trunc(at + Math.max(wait, 0)),
            expires: Math.trunc(at + (left ?? KEPT_FOR)),
        };
        writeJson(file, quote, true);
        kept.push(quote);
    }
    return kept;
}

/** Remove a quote, if it is there. */
export function forget(id: string, shop: string, stateDir?: string): void {
    fs.rmSync(quotePath(id, shop, stateDir), { force: true });
}

/**
 * Whether asking 'asked' again was asking for something else, as its part was changed since:
 * 'kept' is what came of it. An unfinished or a failed one is then of no use, and is removed.
 * A quote stands: it is of what it says.
 */
export function replaced(asked: Quote, kept: readonly Quote[], shop: string, stateDir?: string): boolean {
    if (kept.length === 0 || kept.some((quote) => quote.id === asked.id)) {
        return false;
    }
    if (asked.status !== 'completed') {
        forget(asked.id, shop, stateDir);
    }
    return true;
}

/** Where the quotes of a request are kept, and the root package it is about ('loadedPackage.ts'). */
export interface Place {
    shop: string;
    stateDir: string;
    workspace?: string;
}

/**
 * How a request goes about the quotes there are. Unsaid, it goes on from them, and tries the
 * failed ones again. 'more' is one that is made again by itself, for those that were to come:
 * what failed was said a moment ago. 'anew' has every supplier asked as if it never had been.
 */
export type Asking = 'more' | 'anew';

/**
 * The answer to a request that asks suppliers for quotes, made with those the shop keeps.
 *
 * What it says to keep is kept, and left out: whoever shows the answer has no use for it, and
 * no business with what a supplier's script is to go on with.
 */
export async function askForQuotes(
    ask: (params: Record<string, unknown>) => Promise<any>,
    params: Record<string, unknown>,
    place: Place,
    objects: string[],
    how?: Asking,
): Promise<any> {
    const quotes = toSend(loadQuotes(place.shop, place.stateDir), now(), how === 'more');
    const answer = await ask({ ...params, quotes, ...(how === 'anew' ? { refresh: true } : {}) });
    if (!isRecord(answer) || !('records' in answer)) {
        // From before there was anything to keep.
        return answer;
    }
    const { records, ...rest } = answer;
    keep(records, place.shop, { workspace: place.workspace, objects }, place.stateDir);
    return rest;
}

/**
 * Ask for one quote again: to go on with it or to retry it, or with 'refresh' to have it anew.
 *
 * Answers what there is now, and whether that is of something else, as what it was of has changed since.
 */
export async function askForOneAgain(
    ask: (params: Record<string, unknown>) => Promise<any>,
    quote: Quote,
    place: Place,
    refresh: boolean,
): Promise<{ quotes: Quote[]; replaced: boolean }> {
    const answer = await ask({ quote: toAskAgain(quote), refresh });
    const about = { workspace: quote.workspace, objects: quote.objects };
    const quotes = keep(isRecord(answer) ? answer.records : undefined, place.shop, about, place.stateDir);
    return { quotes, replaced: replaced(quote, quotes, place.shop, place.stateDir) };
}
