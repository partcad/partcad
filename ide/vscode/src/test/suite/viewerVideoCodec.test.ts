//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What the Simulation tab's player says when the editor cannot play its video
// ('videoCodec.ts', review D12): the file's codec, read from its header, and the
// codecs the editor's player takes - in words, rather than controls reading
// "0:00 / 0:00" for ever.
//

import * as assert from 'assert';

import { SHORT_VIDEO_SECONDS, shortTimeText, unplayableText, webmCodec } from '../../webview/videoCodec';

/** A WebM header naming 'codec' as its video track's CodecID, among bytes that are no text. */
function header(codec: string): Uint8Array {
    const id = new TextEncoder().encode(codec);
    const bytes = new Uint8Array(200);
    bytes.set([0x1a, 0x45, 0xdf, 0xa3], 0);
    bytes.set([0x86, 0x80 | id.length], 60);
    bytes.set(id, 62);
    return bytes;
}

suite('The Simulation tab: a video the editor cannot play (review D12)', () => {
    test("the codec a WebM's video track is in is read from its header", () => {
        assert.strictEqual(webmCodec(header('V_VP9')), 'VP9');
        assert.strictEqual(webmCodec(header('V_VP8')), 'VP8');
        assert.strictEqual(webmCodec(header('V_AV1')), 'AV1');
        assert.strictEqual(webmCodec(header('V_MPEG4/ISO/AVC')), 'H.264');
        assert.strictEqual(webmCodec(new Uint8Array(100)), undefined);
        // Past its header, a CodecID is no track's: a cluster's bytes can spell anything.
        const late = new Uint8Array(70 * 1024);
        late.set(new TextEncoder().encode('V_VP9'), 66 * 1024);
        assert.strictEqual(webmCodec(late), undefined);
    });

    test('it says the codec, what the editor plays, and what is shown instead', () => {
        assert.strictEqual(
            unplayableText('VP9', ['VP8']),
            "This editor cannot play this video (VP9 WebM): its player plays VP8 WebM. The pictures are the run's " +
                'still, and Save writes the video to play elsewhere.',
        );
        assert.match(unplayableText(undefined, []), /cannot play this video: its player plays no WebM\./);
        assert.match(unplayableText('AV1', ['VP9', 'VP8']), /plays VP9 and VP8 WebM/);
    });
});

suite('The Simulation tab: how long a short video is (review E1)', () => {
    test('a video shorter than ten seconds says its time in tenths of one, not "0:00 / 0:00"', () => {
        assert.strictEqual(SHORT_VIDEO_SECONDS, 10);
        assert.strictEqual(shortTimeText(0, 0.6), '0.0 / 0.6 s');
        assert.strictEqual(shortTimeText(0.34, 0.6), '0.3 / 0.6 s');
        // Past its end - a last frame's time - it is at its end; nothing it does not know is a number.
        assert.strictEqual(shortTimeText(0.7, 0.6), '0.6 / 0.6 s');
        assert.strictEqual(shortTimeText(Number.NaN, 1.04), '0.0 / 1.0 s');
    });
});
