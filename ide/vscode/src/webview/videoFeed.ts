//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// How a video reaches a '<video>' in the Digital Thread. Through Media Source
// Extensions where the browser has them: a Visual Studio Code webview plays a
// WebM only that way - no 'blob:' URL of a file at all ("FFmpegDemuxer: open
// context failed", for a WebM any browser plays) - while a 'MediaSource' it is
// fed is played, sought in and timed like any other. A file is appended in one
// piece ('feed'); a run being watched in every piece as it arrives, each where
// the last one ended ('LiveVideo').
//
// Declared as the codec the file's header names: a source buffer is opened for
// one codec, and VP8 is what the tab asks the daemon for (review E1 of the N
// re-check) while an editor taking VP9 as well would otherwise have been told
// VP9 first. Where there are no Media Source Extensions, or they refuse the
// file, its own 'blob:' URL is played instead, which is what a browser does well.
//
// Each video says on itself what it is fed from ('data-source': 'mse' or
// 'blob') and in what ('data-codec'), which is what `pc ide state` reports of
// it beside what the video says of itself ('videoStates' in 'state.ts').
//
// No imports but the header's reader, and no DOM until a video is fed: the
// extension's tests load it under CommonJS.
//

import { webmCodec } from './videoCodec';

/** What a WebM's video is declared to Media Source Extensions as, by the codec its header names. */
const WEBM_SOURCE_TYPES: [string, string][] = [
    ['VP9', 'video/webm; codecs="vp9"'],
    ['VP8', 'video/webm; codecs="vp8"'],
    ['AV1', 'video/webm; codecs="av01.0.08M.08"'],
];

/**
 * What a video is declared to Media Source Extensions as - the codec its header
 * names, where they take it - or undefined where it is not handed to them: not
 * a WebM, none here, or a codec they do not take. A header that names no codec
 * PartCAD knows is declared as the first of WEBM_SOURCE_TYPES they take.
 */
export function sourceType(content: Uint8Array, extension: string): string | undefined {
    if (mimeType(extension) !== 'video/webm' || typeof MediaSource === 'undefined') {
        return undefined;
    }
    const codec = webmCodec(content);
    const types = WEBM_SOURCE_TYPES.filter(([name]) => codec === undefined || name === codec).map(([, type]) => type);
    return types.find((type) => MediaSource.isTypeSupported(type));
}

/**
 * Give 'video' the file's bytes to play, and return the URL it plays them from:
 * appended in one piece to a 'MediaSource' declared as the file's codec where
 * 'sourceType' says one, and otherwise - or once that refuses it - the file's
 * own 'blob:' URL.
 */
export function feed(video: HTMLVideoElement, content: Uint8Array, extension: string): string {
    const data = arrayBacked(content);
    const type = mimeType(extension);
    const supported = sourceType(content, extension);
    said(video, webmCodec(content), supported === undefined ? 'blob' : 'mse');
    if (supported === undefined) {
        const url = URL.createObjectURL(new Blob([data], { type }));
        video.src = url;
        return url;
    }
    const source = new MediaSource();
    const url = URL.createObjectURL(source);
    const fallBack = () => {
        URL.revokeObjectURL(video.src);
        said(video, webmCodec(content), 'blob');
        video.src = URL.createObjectURL(new Blob([data], { type }));
    };
    source.addEventListener(
        'sourceopen',
        () => {
            try {
                const buffer = source.addSourceBuffer(supported);
                buffer.addEventListener(
                    'updateend',
                    () => {
                        if (source.readyState === 'open') {
                            source.endOfStream();
                        }
                    },
                    { once: true },
                );
                buffer.addEventListener('error', fallBack, { once: true });
                buffer.appendBuffer(data);
            } catch {
                fallBack();
            }
        },
        { once: true },
    );
    video.src = url;
    return url;
}

/**
 * The video of a run being watched, played as it grows ('show').
 *
 * Through Media Source Extensions where 'sourceType' says one: every byte that
 * arrives is appended where the last one ended, so the video plays on as it
 * grows and nothing is fed twice. Once a piece goes back over what came - the
 * file written again, closed, as one that says how long it is (review D12) -
 * nothing more is appended, and the stream is ended when the run is: what was
 * appended is that file's frames, and the finished file is the player's to play.
 *
 * Elsewhere, what has arrived as one 'blob:' URL, made again as it grows - at
 * most once every 'refreshMs', unless asked to at once - kept where it was
 * playing.
 */
export class LiveVideo {
    private mode: 'mse' | 'blob' | undefined;
    private source: MediaSource | undefined;
    private buffer: SourceBuffer | undefined;
    private url: string | undefined;
    /** What the video has grown to, and how much of it has been appended or shown. */
    private content: Uint8Array = new Uint8Array(0);
    private size = 0;
    private fed = 0;
    /** No more is appended: a piece went back over what came, or it was let go of. */
    private settled = false;
    private ended = false;
    /** When, and of how many pieces, the 'blob:' URL was last made. */
    private shownAt = 0;
    private shownPieces = -1;
    private shownSize = -1;

    constructor(
        private readonly video: HTMLVideoElement,
        private readonly refreshMs: number,
    ) {}

    /**
     * The video has grown to 'size' bytes of 'content', in 'pieces' pieces;
     * 'settling' once one went back over what came, 'ended' once the run's end
     * was told, and 'now' to show it at once rather than at the next refresh.
     */
    public show(
        content: Uint8Array,
        size: number,
        pieces: number,
        now: boolean,
        settling: boolean,
        ended: boolean,
    ): void {
        if (size <= 0) {
            return;
        }
        this.content = content;
        this.size = size;
        if (this.mode === undefined) {
            this.start(content.subarray(0, size));
        }
        if (this.mode === 'mse') {
            if (settling) {
                this.settled = true;
            }
            this.ended = this.ended || ended;
            this.pump();
            return;
        }
        // What is held while settling is part the old file and part the new,
        // and is not shown until the end is told.
        const due = now || (!settling && Date.now() - this.shownAt >= this.refreshMs);
        if (due && (pieces !== this.shownPieces || size !== this.shownSize)) {
            const playing = this.video.currentTime || 0;
            this.revoke();
            this.url = URL.createObjectURL(new Blob([arrayBacked(content.slice(0, size))], { type: 'video/webm' }));
            this.video.src = this.url;
            this.video.currentTime = playing;
            this.shownAt = Date.now();
            this.shownPieces = pieces;
            this.shownSize = size;
        }
    }

    /** Let go of the video's source: nothing more is appended or shown. */
    public dispose(): void {
        this.settled = true;
        this.ended = true;
        this.revoke();
        this.source = undefined;
        this.buffer = undefined;
    }

    private start(head: Uint8Array): void {
        const type = sourceType(head, 'webm');
        this.mode = type === undefined ? 'blob' : 'mse';
        said(this.video, webmCodec(head), this.mode);
        if (type === undefined) {
            return;
        }
        const source = new MediaSource();
        this.source = source;
        this.url = URL.createObjectURL(source);
        source.addEventListener(
            'sourceopen',
            () => {
                if (this.source !== source) {
                    return;
                }
                try {
                    const buffer = source.addSourceBuffer(type);
                    this.buffer = buffer;
                    buffer.addEventListener('updateend', () => this.pump());
                    buffer.addEventListener('error', () => this.toBlob('its source buffer failed'), { once: true });
                    this.pump();
                } catch (error: unknown) {
                    this.toBlob(`no source buffer: ${String(error)}`);
                }
            },
            { once: true },
        );
        this.video.src = this.url;
    }

    /** Append what has arrived since the last append, once the buffer is free; end the stream once the run is over. */
    private pump(): void {
        const source = this.source;
        const buffer = this.buffer;
        if (source === undefined || buffer === undefined || buffer.updating || source.readyState !== 'open') {
            return;
        }
        if (!this.settled && this.fed < this.size) {
            const piece = this.content.slice(this.fed, this.size);
            this.fed = this.size;
            try {
                buffer.appendBuffer(arrayBacked(piece));
            } catch (error: unknown) {
                this.toBlob(`a piece was refused: ${String(error)}`);
            }
            return;
        }
        if (this.ended) {
            try {
                source.endOfStream();
            } catch {
                // Ended already, or closed under it: nothing is lost.
            }
        }
    }

    /** Media Source Extensions refused it ('why'): played from what has arrived as a 'blob:' URL from now on. */
    private toBlob(why: string): void {
        if (this.mode === 'blob') {
            return;
        }
        if (this.video.dataset !== undefined) {
            this.video.dataset.refused = why;
        }
        this.revoke();
        this.source = undefined;
        this.buffer = undefined;
        this.mode = 'blob';
        said(this.video, webmCodec(this.content.subarray(0, this.size)), 'blob');
        this.show(this.content, this.size, this.shownPieces + 1, true, false, this.ended);
    }

    private revoke(): void {
        if (this.url !== undefined) {
            URL.revokeObjectURL(this.url);
            this.url = undefined;
        }
    }
}

/** Say on the video what it is fed from, and in what codec, for `pc ide state`. */
function said(video: HTMLVideoElement, codec: string | undefined, source: 'mse' | 'blob'): void {
    if (video.dataset !== undefined) {
        video.dataset.source = source;
        video.dataset.codec = codec ?? '';
    }
}

/** Bytes the host posted, typed as what a Blob and a SourceBuffer take: a structured clone is never shared memory. */
function arrayBacked(bytes: Uint8Array): Uint8Array<ArrayBuffer> {
    return bytes as Uint8Array<ArrayBuffer>;
}

/** The type of a file of 'extension', as a Blob of it is made. */
export function mimeType(extension: string): string {
    switch ((extension || '').toLowerCase()) {
        case 'webm':
            return 'video/webm';
        case 'mp4':
            return 'video/mp4';
        case 'jpg':
        case 'jpeg':
            return 'image/jpeg';
        case 'svg':
            return 'image/svg+xml';
        default:
            return 'image/png';
    }
}
