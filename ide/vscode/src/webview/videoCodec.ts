//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What a video's player says when the editor it runs in cannot play the video
// (review D12), and how long a short one is. A Visual Studio Code webview plays
// a WebM only through Media Source Extensions - no 'blob:' URL of a file at all
// ('videoFeed.feed') - and
// what those take depends on the editor's build: one run under Xvfb took VP8 and
// no VP9, so a VP9 recording sat under a player reading "0:00 / 0:00", dead,
// with nothing to say why. This says which codec the file is in and which ones
// the editor plays, so the player can say it in words.
//
// No DOM and no imports: the extension's tests load it under CommonJS.
//

/** The codecs a WebM or Matroska file's video track can be in, by its CodecID, and what each is called. */
const CODECS: [string, string][] = [
    ['V_VP9', 'VP9'],
    ['V_VP8', 'VP8'],
    ['V_AV1', 'AV1'],
    ['V_MPEG4/ISO/AVC', 'H.264'],
    ['V_MPEGH/ISO/HEVC', 'H.265'],
    ['V_THEORA', 'Theora'],
];

/** How far into a file its tracks are looked for: they are in its header, before the first cluster. */
const HEADER_BYTES = 64 * 1024;

/**
 * The codec the video track of a WebM or Matroska file is in, by the CodecID its
 * header states ('VP9'), or undefined where none of CODECS is in its header.
 */
export function webmCodec(content: Uint8Array): string | undefined {
    const head = content.subarray(0, Math.min(content.length, HEADER_BYTES));
    let text = '';
    for (const byte of head) {
        // Every CodecID is ASCII; anything else is a byte no CodecID has.
        text += byte >= 0x20 && byte < 0x7f ? String.fromCharCode(byte) : '\u0000';
    }
    for (const [id, name] of CODECS) {
        if (text.includes(id)) {
            return name;
        }
    }
    return undefined;
}

/** The WebM codecs a player is asked about, as Media Source Extensions name them, and what each is called. */
export const WEBM_PLAYABLE: [string, string][] = [
    ['video/webm; codecs="vp9"', 'VP9'],
    ['video/webm; codecs="vp8"', 'VP8'],
    ['video/webm; codecs="av01.0.08M.08"', 'AV1'],
];

/**
 * What the player says in place of its controls when the editor cannot play the
 * video: the file's codec, the ones this editor plays ('plays', by name; empty
 * for none), and what is shown instead and where the video can be had.
 */
export function unplayableText(codec: string | undefined, plays: string[]): string {
    const what = codec !== undefined ? `this video (${codec} WebM)` : 'this video';
    const can = plays.length > 0 ? `its player plays ${plays.join(' and ')} WebM` : 'its player plays no WebM';
    return `This editor cannot play ${what}: ${can}. The pictures are the run's still, and Save writes the video to play elsewhere.`;
}

/**
 * How long a video has to be, in seconds, for its player to say its time in
 * minutes and seconds, as Video.js does. A shorter one is said in tenths of a
 * second ('shortTimeText'): a run of 0.6 s read "0:00 / 0:00", which is what a
 * player that never loaded reads too (review E1 of the N re-check).
 */
export const SHORT_VIDEO_SECONDS = 10;

/** Where a video shorter than SHORT_VIDEO_SECONDS is, of how long it is, in tenths of a second: '0.3 / 0.6 s'. */
export function shortTimeText(current: number, duration: number): string {
    const tenths = (seconds: number) => (Number.isFinite(seconds) && seconds > 0 ? seconds : 0).toFixed(1);
    return `${tenths(Math.min(current, duration))} / ${tenths(duration)} s`;
}
