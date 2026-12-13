//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// How the 3D view is seen ('look.ts'): the scene's background and lighting, laid
// over the user's 'partcad.viewer.*' settings, laid over PartCAD's defaults -
// and the clear colour that comes out of WebGPU's tone mapping as the background
// it was asked for.
//

import * as assert from 'assert';

import {
    DEFAULT_LOOK,
    SceneLight,
    linearOf,
    neutralToneMap,
    resolveLook,
    sceneLookOf,
    untoneMapped,
} from '../../webview/look';

const SPOT: SceneLight = {
    type: 'spot',
    color: '#FFF4E0',
    intensity: 2,
    position: [0, 0, 2000],
    direction: [0, 0, -1],
    angle: 30,
    penumbra: 0.2,
};

/** What WebGPU puts on the screen for a linear colour: tone mapped, then sRGB bytes. */
function onScreen(linear: readonly number[], exposure = 1): number[] {
    return neutralToneMap(linear, exposure).map((channel) => {
        const srgb = channel <= 0.0031308 ? channel * 12.92 : 1.055 * channel ** (1 / 2.4) - 0.055;
        return Math.round(Math.min(1, Math.max(0, srgb)) * 255);
    });
}

suite('How the 3D view is seen', () => {
    test("with nothing said anywhere, it is PartCAD's: the editor's dark grey, under the studio alone", () => {
        assert.deepStrictEqual(resolveLook(undefined, undefined), {
            background: [31, 31, 31],
            studio: 1,
            ambient: [0, 0, 0],
            lights: [],
        });
        assert.strictEqual(DEFAULT_LOOK.background, '#1F1F1F');
    });

    test('a setting stands over the default, and a scene over the setting', () => {
        const settings = { background: 'slategray', studioLighting: 0.5, ambientLight: '#202020' };
        const parse = (css: string) =>
            css === 'slategray' ? ([112, 128, 144] as [number, number, number]) : undefined;
        assert.deepStrictEqual(resolveLook(undefined, settings, undefined, parse), {
            background: [112, 128, 144],
            studio: 0.5,
            ambient: [32, 32, 32],
            lights: [],
        });
        const scene = { background: '#20232A', lighting: { studio: 0, lights: [SPOT] } };
        assert.deepStrictEqual(resolveLook(scene, settings, undefined, parse), {
            background: [32, 35, 42],
            studio: 0,
            // What the scene leaves unsaid is still the setting's.
            ambient: [32, 32, 32],
            lights: [SPOT],
        });
    });

    test("PartCAD's configuration stands over the default, a setting over it, and a scene over both", () => {
        const configured = { background: '#FFFFFF', lighting: { studio: 0.25, ambient: '#101010' } };
        const look = (scene: Parameters<typeof resolveLook>[0], settings: Parameters<typeof resolveLook>[1]) =>
            resolveLook(scene, settings, undefined, undefined, undefined, configured);
        assert.deepStrictEqual(look(undefined, undefined), {
            background: [255, 255, 255],
            studio: 0.25,
            ambient: [16, 16, 16],
            lights: [],
        });
        // A setting is the user's word for this window, over what the configuration says of everything.
        assert.deepStrictEqual(look(undefined, { background: '#202020', studioLighting: null, ambientLight: '' }), {
            background: [32, 32, 32],
            studio: 0.25,
            ambient: [16, 16, 16],
            lights: [],
        });
        assert.deepStrictEqual(look({ lighting: { studio: 0, lights: [SPOT] } }, { studioLighting: 0.5 }), {
            background: [255, 255, 255],
            studio: 0,
            ambient: [16, 16, 16],
            lights: [SPOT],
        });
        // 'editor' is a setting like any other.
        const editor = () => [30, 30, 30] as [number, number, number];
        assert.deepStrictEqual(
            resolveLook(undefined, { background: 'editor' }, editor, undefined, undefined, configured).background,
            [30, 30, 30],
        );
    });

    test("'editor' is the editor's own background, and PartCAD's where the page has none", () => {
        const editor = () => [30, 30, 30] as [number, number, number];
        assert.deepStrictEqual(resolveLook(undefined, { background: 'Editor' }, editor).background, [30, 30, 30]);
        assert.deepStrictEqual(resolveLook(undefined, { background: 'editor' }).background, [31, 31, 31]);
    });

    test("a setting that is no opaque colour is said, and PartCAD's is drawn", () => {
        const said: string[] = [];
        const look = resolveLook(
            undefined,
            { background: '#1e1e1e80', studioLighting: -1, ambientLight: 'glowing' },
            undefined,
            () => undefined,
            (message) => said.push(message),
        );
        assert.deepStrictEqual(look, { background: [31, 31, 31], studio: 1, ambient: [0, 0, 0], lights: [] });
        assert.strictEqual(said.length, 2);
        assert.ok(said[0].includes('partcad.viewer.background'), said[0]);
        assert.ok(said[1].includes('partcad.viewer.ambientLight'), said[1]);
    });

    test('empty settings are no settings', () => {
        const said: string[] = [];
        const settings = { background: '  ', studioLighting: null, ambientLight: '' };
        const look = resolveLook(undefined, settings, undefined, undefined, (message) => said.push(message));
        assert.deepStrictEqual(look, resolveLook(undefined, undefined));
        assert.deepStrictEqual(said, []);
    });

    test('a setting that is no string is no setting, rather than the end of the show', () => {
        // What 'settings.json' may say: the host reads only strings, and the page draws whatever reaches it.
        const settings = { background: 42, studioLighting: 'bright', ambientLight: true } as unknown as Parameters<
            typeof resolveLook
        >[1];
        assert.deepStrictEqual(resolveLook(undefined, settings), resolveLook(undefined, undefined));
    });

    test("a show's look keeps what has the shape it says and drops the rest", () => {
        assert.strictEqual(sceneLookOf(undefined), undefined);
        assert.strictEqual(sceneLookOf('#20232A'), undefined);
        assert.deepStrictEqual(sceneLookOf({}), {});
        assert.deepStrictEqual(
            sceneLookOf({
                background: '#20232A80',
                lighting: {
                    studio: -2,
                    ambient: '#202020',
                    lights: [
                        SPOT,
                        { type: 'area', color: '#FFFFFF', intensity: 1 },
                        { type: 'point', color: '#FFFFFF', intensity: 1 },
                        { type: 'directional', color: '#FFFFFF', intensity: 1, direction: [0, 0, -1] },
                    ],
                },
                sky: 'blue',
            }),
            {
                lighting: {
                    ambient: '#202020',
                    lights: [SPOT, { type: 'directional', color: '#FFFFFF', intensity: 1, direction: [0, 0, -1] }],
                },
            },
        );
    });

    test('a background cleared to its inverse comes out of the tone mapping as itself', () => {
        // Every grey exactly, and colours within a level: what WebGPU clears to
        // so that the screen shows the colour asked for.
        for (let grey = 0; grey <= 255; grey += 5) {
            const rgb: [number, number, number] = [grey, grey, grey];
            assert.deepStrictEqual(onScreen(untoneMapped(linearOf(rgb))), rgb, `grey ${grey}`);
        }
        for (const rgb of [
            [31, 31, 31],
            [32, 35, 42],
            [112, 128, 144],
            [255, 255, 255],
            [240, 240, 230],
            [200, 120, 40],
        ] as [number, number, number][]) {
            const shown = onScreen(untoneMapped(linearOf(rgb)));
            shown.forEach((channel, i) => assert.ok(Math.abs(channel - rgb[i]) <= 1, `${rgb} came out ${shown}`));
            // And at another exposure, which the clear is worked out for too.
            const exposed = onScreen(untoneMapped(linearOf(rgb), 0.6), 0.6);
            exposed.forEach((channel, i) => assert.ok(Math.abs(channel - rgb[i]) <= 1, `${rgb} came out ${exposed}`));
        }
    });

    test('a colour the tone mapping cannot reach keeps its hue', () => {
        // Neutral tone mapping desaturates the brightest colours, so pure blue
        // is out of its reach; the nearest it can show is still blue.
        const [red, green, blue] = onScreen(untoneMapped(linearOf([0, 0, 255])));
        assert.ok(blue > 200 && red < 60 && green < 60 && Math.abs(red - green) <= 1, `${[red, green, blue]}`);
    });
});
