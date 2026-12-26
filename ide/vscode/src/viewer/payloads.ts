//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The files in the answers the Digital Thread's tabs are filled from, as the
// bytes the panel is handed.
//
// A daemon sends each one as raw bytes after the message carrying it (see
// 'common/framing.ts'), and a daemon from before that as base64 under the same
// key. The panel is posted bytes either way -- a Uint8Array, which a webview is
// handed as it is rather than as text -- so that it has one way to show each, a
// Blob URL, and no base64 to decode with 'atob' a character at a time.
//
// Kept apart from 'PartcadViewer.ts', which needs 'vscode', so that the suite
// can drive it without an editor.
//

import { bytesOf } from '../common/framing';

type Fields = Record<string, unknown>;

function isRecord(value: unknown): value is Fields {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function records(value: unknown): Fields[] {
    return Array.isArray(value) ? value.filter(isRecord) : [];
}

/** Make `record[key]` the bytes it carries, or null; leave a key that is not there alone. */
function inBytes(record: Fields, key: string): void {
    if (key in record) {
        record[key] = bytesOf(record[key]) ?? null;
    }
}

/** A generated document's pictures, where they are carried as bytes rather than as a data URI. */
export function documentBytes(data: unknown): void {
    const document = isRecord(data) ? data.document : undefined;
    if (!isRecord(document)) {
        return;
    }
    for (const page of records(document.pages)) {
        for (const block of records(page.blocks)) {
            for (const image of records(block.images)) {
                inBytes(image, 'content');
            }
        }
    }
}

/** The thumbnails of a 'manufacturing.details' answer. */
export function detailsBytes(items: unknown): void {
    for (const item of records(items)) {
        inBytes(item, 'thumbnail');
    }
}

/**
 * Every file in what fills one tab, made bytes in place. Returns `data`.
 *
 * The render tabs carry the file, an analysis carries the model of each
 * scenario (and of the only one, where a client from before scenarios reads
 * it), a run of a simulation its pictures and its video, and the Assembly and
 * Build tabs the pictures of their pages, and a package's Contents tab the
 * pictures of its document. The Assembly tab's file is not here:
 * it stays in the extension host, where Save copies it from, and is written
 * down with `bytesOf` there.
 */
export function filesAsBytes(tab: string, data: unknown): unknown {
    if (!isRecord(data)) {
        return data;
    }
    switch (tab) {
        case '2d':
        case 'draft':
            inBytes(data, 'content');
            break;
        case 'fea':
        case 'dynamic':
        case 'thermal':
        case 'cfd':
        case 'warpage':
            inBytes(data, 'content');
            for (const entry of records(data.analyses)) {
                inBytes(entry, 'content');
            }
            // A run drawn again by the tab's controls ('cae.render').
            for (const drawn of records(data.exports)) {
                for (const file of records(drawn.files)) {
                    inBytes(file, 'content');
                }
            }
            break;
        case 'analysis-multibody':
        case 'qualification-multibody':
            for (const run of records(data.simulations)) {
                for (const image of Object.values(isRecord(run.images) ? run.images : {})) {
                    if (isRecord(image)) {
                        inBytes(image, 'content');
                    }
                }
                if (isRecord(run.recording)) {
                    inBytes(run.recording, 'content');
                }
            }
            // A picture of a run drawn from another viewpoint ('qual.sim.render').
            for (const drawn of records(data.exports)) {
                for (const file of records(drawn.files)) {
                    inBytes(file, 'content');
                }
            }
            break;
        case 'assembly':
        case 'build':
            documentBytes(data);
            break;
        case 'contents':
            for (const image of records(data.images)) {
                inBytes(image, 'content');
            }
            break;
    }
    return data;
}

/** The kinds of a run's feed events ('partcad_utils.feed'), which travel as 'log' events do. */
const FEED_KINDS = new Set(['feed_start', 'feed_frame', 'feed_video', 'feed_end']);

/** Whether a daemon's 'log' event is one of a run's feed events rather than a log record or a marker. */
export function isFeedEvent(event: unknown): boolean {
    return isRecord(event) && typeof event.kind === 'string' && FEED_KINDS.has(event.kind);
}

/**
 * A run's feed event as the Digital Thread is handed it ('FeedMessage'), or
 * undefined for one it has no use for. A frame's poses are left out - nothing
 * in the panel draws them, and a run hands over thousands - and so is the
 * manifest but for the run's length; a piece of the video is made bytes, from
 * the base64 it travels as.
 */
export function feedForPanel(event: unknown): Fields | undefined {
    if (!isFeedEvent(event) || !isRecord(event) || typeof event.simulation !== 'string') {
        return undefined;
    }
    const simulation = event.simulation;
    switch (event.kind) {
        case 'feed_start': {
            // How long the run is to last, as its producer said it ('duration',
            // seconds): read as 'length', which no producer writes, the watch
            // never said the run's length (review D5).
            const duration = isRecord(event.manifest) ? event.manifest.duration : undefined;
            return {
                kind: 'feed_start',
                simulation,
                manifest: typeof duration === 'number' && Number.isFinite(duration) ? { duration } : {},
            };
        }
        case 'feed_frame':
            return { kind: 'feed_frame', simulation, index: event.index, time: event.time };
        case 'feed_video': {
            const data = bytesOf(event.data);
            if (data === undefined || typeof event.offset !== 'number') {
                return undefined;
            }
            return { kind: 'feed_video', simulation, name: event.name, offset: event.offset, data };
        }
        default:
            return {
                kind: 'feed_end',
                simulation,
                frames: event.frames,
                error: event.error ?? null,
                name: event.name,
                // eslint-disable-next-line @typescript-eslint/naming-convention
                video_size: event.video_size,
                // A preview: the frames a watch passed over to keep up with the run (review G3).
                ...(typeof event.skipped === 'number' && Number.isInteger(event.skipped) && event.skipped > 0
                    ? { skipped: event.skipped }
                    : {}),
            };
    }
}
