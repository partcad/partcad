/*
 * PartCAD, 2026
 *
 * Licensed under Apache License, Version 2.0.
 */

/**
 * What `pc supply open --json` says, read: what became of opening a supplier's inventory on an item.
 *
 * `pc` opens it, on this machine and in the browser `pc login` signs in with,
 * and prints one JSON object: `ok` with what was opened, or `ok: false` with
 * the `error` and which kind of one it is. A `pc` from before the command says
 * that it has none. Pure, so that it is tested without a `pc`.
 */

import { OpenRun, answerIn, commandUnknown } from './externalOpen';

export type InventoryAnswer =
    /** Its page is open in `browser`. */
    | { outcome: 'opened'; browser: string; message: string }
    /** It has no page to open: where the item is, in the supplier's words. */
    | { outcome: 'said'; message: string }
    /** It needs the user to log in to `provider` first. */
    | { outcome: 'login'; provider: string; message: string }
    /** The supplier has no inventory to open, or this PartCAD does not know how to ask. */
    | { outcome: 'unsupported' }
    /** It did not open: why, and the page where it is known, which is then the user's to open. */
    | { outcome: 'failed'; error: string; url?: string };

function text(value: unknown): string {
    return typeof value === 'string' ? value.trim() : '';
}

/** The outcome of one run of `pc supply open --json`. */
export function readInventoryAnswer(run: Omit<OpenRun, 'steps'>): InventoryAnswer {
    if (commandUnknown(run)) {
        return { outcome: 'unsupported' };
    }
    const said = answerIn(run.stdout);
    if (said === undefined) {
        const how = run.status === null || run.status === undefined ? '' : ` (${run.status})`;
        return { outcome: 'failed', error: `pc supply open ended${how} and printed no result; the log says why.` };
    }
    if (said.ok === true) {
        return said.opened === true
            ? { outcome: 'opened', browser: text(said.browser), message: text(said.message) }
            : { outcome: 'said', message: text(said.message) || text(said.url) };
    }
    if (said.unsupported === true) {
        return { outcome: 'unsupported' };
    }
    if (said.login === true) {
        return { outcome: 'login', provider: text(said.provider), message: text(said.error) };
    }
    // What the supplier itself said is in the log of the run, and is the reason.
    const log = Array.isArray(said.log) ? said.log.map(text).filter((line: string) => line) : [];
    const error = [text(said.error) || 'PartCAD could not open it', ...log].join(': ');
    // Handed to the editor to open: a web page, and never anything else.
    const url = text(said.url);
    return /^https?:\/\/[^\s]+$/i.test(url) ? { outcome: 'failed', error, url } : { outcome: 'failed', error };
}
