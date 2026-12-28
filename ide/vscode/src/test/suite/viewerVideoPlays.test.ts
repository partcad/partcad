//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// A run watched on Analysis -> Multibody, in the editor these tests run in: that
// its video loads and says how long it is - not only that it was asked for
// (review E1 of the N re-check).
//
// The other suites of the tab give it stand-ins for a page; this one opens the
// Digital Thread itself, with the tab's own code, in this editor's webview - the
// player that refused VP9 and every 'blob:' URL (review D12) - and asks it what
// its videos say, as `pc ide state` does. What the daemon would answer is a
// recording of a real watch, as the tab asks one, in the codec the tab asked
// ('src/test/fixtures/daemon/README.md', `watch-vp8.json` and `watch-vp9.json`):
// each answer as it gave it, and the events it told of the run as it went, told
// again here as the backend tells them, one by one. A tab that asked VP9 is
// handed VP9 bytes, and its player is held to them (review H7 of the G
// re-check: one VP8 recording was handed whatever was asked, so only the
// request caught a tab asking VP9).
//

// The daemon's keys are its own spelling ('video_size'), not this file's.
/* eslint-disable @typescript-eslint/naming-convention */

import * as assert from 'assert';
import * as fs from 'fs';
import * as path from 'path';
import * as vscode from 'vscode';

import { simulateDrawRequest } from '../../common/backend';
import { PartcadViewer } from '../../viewer/PartcadViewer';
import { MSG_SHOW, ViewerMessage } from '../../viewer/protocol';
import { standIn } from './standIn';

/** The extension's own directory: where the Digital Thread's page and its code are built ('dist'). */
const EXTENSION_ROOT = path.join(__dirname, '..', '..', '..');

interface Recorded {
    'qual.simulations': unknown;
    'output.formats': unknown;
    'qual.sim.render': { request: Record<string, unknown>; events: Record<string, unknown>[]; answer: unknown };
    'qual.simulate': unknown;
}

/** The watch recorded in 'codec' - what the daemon answers a tab that asks it in that codec. */
function recorded(codec: string): Recorded {
    const file = path.join(EXTENSION_ROOT, 'src', 'test', 'fixtures', 'daemon', `watch-${codec}.json`);
    assert.ok(fs.existsSync(file), `no watch is recorded in ${codec}: what the tab asked is no codec the daemon has`);
    return JSON.parse(fs.readFileSync(file, 'utf8')) as Recorded;
}

/** What a video on the panel says of itself ('videoStates' in 'webview/state.ts'). */
interface VideoState {
    video: string;
    readyState: number;
    duration: number | null;
    live: boolean;
    seekable: number;
    buffered: number;
    source: string | null;
    codec: string | null;
    error: string | null;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Ask the panel what its videos say, as `pc ide state` does, until one of
 * 'which' says what 'done' wants - or say what they said instead, after
 * 'timeoutMs'. The screenshot every answer writes is removed.
 */
async function videoSaying(
    viewer: PartcadViewer,
    which: string,
    done: (video: VideoState) => boolean,
    timeoutMs = 30000,
): Promise<VideoState> {
    const deadline = Date.now() + timeoutMs;
    let last: unknown;
    for (;;) {
        const state = (await viewer.state()) as {
            screenshot?: string | null;
            subTabs?: Record<string, { selections?: { videos?: VideoState[] } }>;
        };
        if (typeof state.screenshot === 'string') {
            fs.rmSync(state.screenshot, { force: true });
        }
        const videos = state.subTabs?.['analysis-multibody']?.selections?.videos ?? [];
        last = videos;
        const found = videos.find((video) => video.video.split(' ').includes(which) && done(video));
        if (found !== undefined) {
            return found;
        }
        if (Date.now() > deadline) {
            assert.fail(
                `no '${which}' video said so in ${timeoutMs / 1000} s; the panel's videos: ${JSON.stringify(last)}`,
            );
        }
        await sleep(250);
    }
}

suite('Analysis -> Multibody, in this editor: a watched run plays (review E1)', () => {
    const registrations: vscode.Disposable[] = [];
    let viewer: PartcadViewer | undefined;

    teardown(() => {
        viewer?.dispose();
        viewer = undefined;
        registrations.splice(0).forEach((registration) => registration.dispose());
    });

    test('the video grows as the run is watched, and once it is over it says how long it is and can be sought in', async function () {
        this.timeout(120000);
        const record = recorded('vp8');
        const asked: Record<string, unknown>[] = [];
        // Let go of by the test once it has seen the video grow: the run's end,
        // and the pieces of the closed file sent again over what came, wait for it.
        let seenGrowing: () => void = () => undefined;
        const grown = new Promise<void>((resolve) => (seenGrowing = resolve));
        const shown = new PartcadViewer(vscode.Uri.file(EXTENSION_ROOT));
        viewer = shown;
        const answer = (command: string, reply: (args: Record<string, unknown>) => unknown) =>
            registrations.push(standIn(command, reply));
        answer('partcad.simulateList', () => record['qual.simulations']);
        // What enables the tab: the analyses PartCAD has, and what the object declares for each.
        answer('partcad.caeList', () => ({
            object: '//sim:block',
            kind: 'part',
            asked: ['fea', 'dynamic', 'thermal', 'cfd', 'multibody'],
            analyses: {
                fea: [],
                dynamic: [],
                thermal: [],
                cfd: [],
                multibody: [{ name: 'falls', implementation: null }],
            },
            errors: {},
        }));
        answer('partcad.outputFormats', (args) =>
            args.subject === 'simulation' ? record['output.formats'] : { types: [] },
        );
        answer('partcad.simulateRun', () => record['qual.simulate']);
        answer('partcad.simulateDraw', async (args) => {
            const request = simulateDrawRequest(args);
            if (request.format === 'glb') {
                // Not drawn in 3D, which is what the tab shows of such a run: its video is then what is played.
                throw new Error('No glTF of this run');
            }
            asked.push(request);
            // The watch in the codec asked - the type's own, VP9, where none is.
            const draw = recorded(typeof request.codec === 'string' ? request.codec : 'vp9')['qual.sim.render'];
            if ((args.draw as { live?: boolean } | undefined)?.live === true) {
                // As the backend tells them: the frames and the pieces as they
                // landed, the closed file's pieces after the run was seen to grow.
                let back = false;
                let reach = 0;
                for (const event of draw.events) {
                    if (event.kind === 'feed_video' && typeof event.offset === 'number') {
                        if (!back && event.offset < reach) {
                            back = true;
                            await Promise.race([grown, sleep(60000)]);
                        }
                        reach = Math.max(reach, event.offset + Buffer.from(String(event.data), 'base64').length);
                    }
                    shown.feedEvent(event);
                    await sleep(40);
                }
            }
            return draw.answer;
        });

        shown.handle({
            type: MSG_SHOW,
            name: 'block',
            kind: 'part',
            package: '//sim',
            tab: 'analysis-multibody',
            object: null,
        } as unknown as ViewerMessage);

        // As it is watched: the pieces fed as they land, through Media Source
        // Extensions - the one way this editor's player plays a WebM - in VP8.
        const growing = await videoSaying(shown, 'simulation-watch-video', (video) => video.buffered > 0);
        seenGrowing();
        assert.strictEqual(growing.source, 'mse', JSON.stringify(growing));
        assert.strictEqual(growing.codec, 'VP8', JSON.stringify(growing));
        assert.strictEqual(growing.error, null, JSON.stringify(growing));

        // Once it is over: the player plays the closed file, which says its length - 1.07 s, the 26 frames of
        // the run at the 14 a second asked of a pane 640 wide, 15 of them - and can be sought in to its end.
        const played = await videoSaying(
            shown,
            'simulation-video-media',
            (video) => video.readyState >= 1 && video.duration !== null && video.duration > 0,
        );
        assert.ok(Math.abs((played.duration ?? 0) - 1.07) < 0.1, JSON.stringify(played));
        assert.ok(played.seekable >= 1.0, JSON.stringify(played));
        assert.strictEqual(played.source, 'mse', JSON.stringify(played));
        assert.strictEqual(played.codec, 'VP8', JSON.stringify(played));
        assert.strictEqual(played.error, null, JSON.stringify(played));

        // And what the tab asked for was the run's video in the codec this editor plays, watched at its pane's
        // size and at no more frames a second than are drawn there (review H5).
        assert.ok(asked.length >= 1, JSON.stringify(asked));
        assert.strictEqual(asked[0].codec, 'vp8');
        assert.strictEqual(asked[0].live, true);
        assert.match(String(asked[0].size), /^\d+x\d+$/, JSON.stringify(asked[0]));
        assert.ok(
            typeof asked[0].fps === 'number' && asked[0].fps >= 4 && asked[0].fps <= 25,
            JSON.stringify(asked[0]),
        );
    });
});
