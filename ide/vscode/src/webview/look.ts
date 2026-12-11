//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// How the 3D view sees what it shows: what it stands against, and what lights it.
//
// Four layers, and the first that says a thing says it:
//
//   * the scene's own - its 'background:' and 'lighting:' (see
//     'partcad.scene_look'), which a show of a scene carries ('look'). Nothing
//     else says anything here: a part, a sketch, an assembly is seen as the
//     layers below see things;
//   * the user's settings, 'partcad.viewer.background', '.studioLighting' and
//     '.ambientLight' - each empty unless set;
//   * PartCAD's configuration, its 'look' section - what a shaded picture
//     'pc render' draws is seen as too - which every show carries
//     ('configuredLook'): written as a scene's look, without lights;
//   * PartCAD's defaults, 'DEFAULT_LOOK': the 3D view as it has always looked
//     in the PartCAD IDE, against the editor's background of its own theme and
//     lit by the studio alone. The twin of 'partcad.scene_look.defaults()',
//     which a test holds this to.
//
// What comes out is drawn by every backend ('surface.ts' for the background,
// 'scene.ts' for the lights): opaque, always. A view the browser laid over the
// editor's background was transparent where nothing was drawn, and WebGPU loses
// what a see-through face adds to a pixel with nothing under it - three's output
// pass divides it by the pixel's alpha first - so clear glass against nothing
// lost its highlights there. Against a colour drawn into the frame it keeps
// them, on every backend.
//
// Nothing here imports three or the page, so the extension host's tests can
// import it (see 'viewerLook.test.ts').
//

import { Rgb, opaqueRgb } from './background';

/** One of a scene's own lights, as PartCAD resolved it: every field it takes, filled in. */
export interface SceneLight {
    type: 'directional' | 'point' | 'spot';
    /** '#RRGGBB'. */
    color: string;
    /** 1 draws a face turned squarely to it in that face's own colour. */
    intensity: number;
    /** Millimetres, in the scene's frame (Z up): a point's and a spot's. */
    position?: [number, number, number];
    /** A unit vector, the way it shines: a directional's and a spot's. */
    direction?: [number, number, number];
    /** How far it reaches, in millimetres; unlimited when absent. */
    range?: number;
    /** A spot's cone, in degrees from its axis to its edge. */
    angle?: number;
    /** How much of a spot's cone, from its edge in, its light fades over (0 to 1). */
    penumbra?: number;
}

/** What a scene says lights it, each key only where it says so. */
export interface SceneLighting {
    studio?: number;
    ambient?: string;
    lights?: SceneLight[];
}

/** How a scene says it is seen, as a show carries it: each key only where it says so. */
export interface SceneLook {
    background?: string;
    lighting?: SceneLighting;
}

/**
 * What the user set the view's look to. Empty, null or absent leaves it to
 * PartCAD. 'background' may also be 'editor': the editor's own background, from
 * whatever colour theme is on - what the view was drawn against before it drew
 * a background of its own.
 */
export interface LookSettings {
    background?: string;
    studioLighting?: number | null;
    ambientLight?: string;
}

/** How the view is drawn now: every layer laid over the next. Colours are sRGB bytes. */
export interface Look {
    background: Rgb;
    /** How strongly the studio lights light it: 1 as they always have, 0 off. */
    studio: number;
    ambient: Rgb;
    lights: SceneLight[];
}

/** The event the window is sent when a 'partcad.viewer.*' setting of the look changed: every pane looks again. */
export const LOOK_CHANGED = 'partcad-look-changed';

/** The setting that draws the view against the editor's own background. */
export const EDITOR_BACKGROUND = 'editor';

// PartCAD's defaults: the twins of 'DEFAULT_BACKGROUND', 'DEFAULT_STUDIO' and
// 'DEFAULT_AMBIENT' in 'partcad/scene_look.py'.
export const DEFAULT_BACKGROUND = '#1F1F1F';
export const DEFAULT_STUDIO = 1;
export const DEFAULT_AMBIENT = '#000000';

/** PartCAD's look, as a scene would say it. */
export const DEFAULT_LOOK: Required<SceneLook> & { lighting: Required<SceneLighting> } = {
    background: DEFAULT_BACKGROUND,
    lighting: { studio: DEFAULT_STUDIO, ambient: DEFAULT_AMBIENT, lights: [] },
};

function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isVector(value: unknown): value is [number, number, number] {
    return Array.isArray(value) && value.length === 3 && value.every((each) => Number.isFinite(each));
}

/**
 * A show's 'look', kept to what this view can draw; undefined for none.
 *
 * What PartCAD sends is already checked and filled in ('scene_look.facts'), so
 * this only drops what does not have the shape it says - a newer PartCAD's key
 * this does not know, a light of a kind it cannot draw - rather than failing a
 * show over it.
 */
export function sceneLookOf(value: unknown): SceneLook | undefined {
    if (!isRecord(value)) {
        return undefined;
    }
    const look: SceneLook = {};
    if (typeof value.background === 'string' && opaqueRgb(value.background) !== undefined) {
        look.background = value.background;
    }
    if (isRecord(value.lighting)) {
        const lighting: SceneLighting = {};
        const { studio, ambient, lights } = value.lighting;
        if (typeof studio === 'number' && Number.isFinite(studio) && studio >= 0) {
            lighting.studio = studio;
        }
        if (typeof ambient === 'string' && opaqueRgb(ambient) !== undefined) {
            lighting.ambient = ambient;
        }
        if (Array.isArray(lights)) {
            lighting.lights = lights.filter(isLight);
        }
        look.lighting = lighting;
    }
    return look;
}

function isLight(value: unknown): value is SceneLight {
    if (!isRecord(value) || !['directional', 'point', 'spot'].includes(value.type as string)) {
        return false;
    }
    if (typeof value.color !== 'string' || opaqueRgb(value.color) === undefined) {
        return false;
    }
    if (typeof value.intensity !== 'number' || !Number.isFinite(value.intensity) || value.intensity < 0) {
        return false;
    }
    if (value.type !== 'directional' && !isVector(value.position)) {
        return false;
    }
    return value.type === 'point' || isVector(value.direction);
}

/**
 * The view's look: the scene's, over the user's settings, over PartCAD's
 * configuration ('configured', what the latest show said of it), over PartCAD's
 * defaults.
 *
 * 'editor' is the editor's own background as the page has it now - asked only
 * when a setting says 'editor', and undefined where the page gives none, which
 * leaves it to PartCAD's. 'parse' reads a colour a setting is written in, for
 * the notations 'opaqueRgb' does not read (a CSS name, 'hsl()', ...): the page's
 * own reading of CSS, where there is a page.
 *
 * A setting this cannot read is left to PartCAD, and said to 'warn'.
 */
export function resolveLook(
    scene: SceneLook | undefined,
    settings: LookSettings | undefined,
    editor: () => Rgb | undefined = () => undefined,
    parse: (css: string) => Rgb | undefined = opaqueRgb,
    warn: (message: string) => void = () => undefined,
    configured: SceneLook | undefined = undefined,
): Look {
    // A setting that is no string is unset: the host sends only strings, and
    // the page is drawn whatever reaches it.
    const text = (value: unknown): string => (typeof value === 'string' ? value.trim() : '');
    const setting = (name: string, value: unknown): Rgb | undefined => {
        const written = text(value);
        if (written === '') {
            return undefined;
        }
        const rgb = opaqueRgb(written) ?? parse(written);
        if (rgb === undefined) {
            warn(`partcad.viewer.${name} is '${written}', which is no opaque colour; PartCAD's is used instead`);
        }
        return rgb;
    };
    const backgroundSetting = text(settings?.background);
    const background =
        (scene?.background !== undefined ? opaqueRgb(scene.background) : undefined) ??
        (backgroundSetting.toLowerCase() === EDITOR_BACKGROUND ? editor() : setting('background', backgroundSetting)) ??
        (configured?.background !== undefined ? opaqueRgb(configured.background) : undefined) ??
        (opaqueRgb(DEFAULT_BACKGROUND) as Rgb);
    const studioSetting = settings?.studioLighting;
    const studio =
        scene?.lighting?.studio ??
        (typeof studioSetting === 'number' && Number.isFinite(studioSetting) && studioSetting >= 0
            ? studioSetting
            : undefined) ??
        configured?.lighting?.studio ??
        DEFAULT_STUDIO;
    const ambient =
        (scene?.lighting?.ambient !== undefined ? opaqueRgb(scene.lighting.ambient) : undefined) ??
        setting('ambientLight', settings?.ambientLight) ??
        (configured?.lighting?.ambient !== undefined ? opaqueRgb(configured.lighting.ambient) : undefined) ??
        (opaqueRgb(DEFAULT_AMBIENT) as Rgb);
    return { background, studio, ambient, lights: scene?.lighting?.lights ?? [] };
}

/** An sRGB channel, 0 to 1, in linear light. */
export function srgbToLinear(channel: number): number {
    return channel <= 0.04045 ? channel / 12.92 : Math.pow((channel + 0.055) / 1.055, 2.4);
}

/** A colour of bytes in linear light, each channel 0 to 1. */
export function linearOf(rgb: Rgb): [number, number, number] {
    return rgb.map((channel) => srgbToLinear(channel / 255)) as [number, number, number];
}

// three's 'NeutralToneMapping' (Khronos PBR Neutral): where it starts to
// compress, and how much it desaturates what it compresses.
const START_COMPRESSION = 0.8 - 0.04;
const DESATURATION = 0.15;

/** three's Neutral tone mapping of a colour in linear light, at 'exposure': what a GPU writes for it. */
export function neutralToneMap(color: readonly number[], exposure = 1): [number, number, number] {
    let [r, g, b] = color.map((channel) => channel * exposure);
    const x = Math.min(r, g, b);
    const offset = x < 0.08 ? x - 6.25 * x * x : 0.04;
    r -= offset;
    g -= offset;
    b -= offset;
    const peak = Math.max(r, g, b);
    if (peak < START_COMPRESSION) {
        return [r, g, b];
    }
    const d = 1 - START_COMPRESSION;
    const newPeak = 1 - (d * d) / (peak + d - START_COMPRESSION);
    const scale = newPeak / peak;
    const mix = 1 - 1 / (DESATURATION * (peak - newPeak) + 1);
    return [r, g, b].map((channel) => channel * scale * (1 - mix) + newPeak * mix) as [number, number, number];
}

/**
 * The colour in linear light that three's Neutral tone mapping turns into
 * 'target': what to clear a frame with where the frame is tone mapped after it
 * is drawn, so that the background comes out the colour asked for.
 *
 * Worked backwards through the curve, which can be: below where it compresses -
 * every channel under about 0.76 in linear light, 225 of 255 in sRGB - it only
 * takes the same small offset off every channel; above it, the brightest
 * channel comes out as the compressed peak, which says what the peak was, and
 * that says how far everything was scaled and mixed towards grey. The curve
 * never quite reaches 1, so a target is held a hair below it, which is 255 once
 * it is a byte.
 *
 * A bright colour that is also strongly saturated is out of its reach: what
 * brightens a channel that far mixes the others up towards it, so pure red at
 * full brightness comes out pink. Such a colour is darkened, keeping its hue,
 * until the curve can draw it - the brightest that colour can be.
 */
export function untoneMapped(target: readonly number[], exposure = 1): [number, number, number] {
    const goal = target.map((channel) => Math.min(Math.max(channel, 0), MAX_OUTPUT));
    let color = compressedInput(goal);
    if (color === undefined) {
        // Out of reach: the largest share of it that is not, found by halving.
        let reachable = 0;
        let unreachable = 1;
        for (let pass = 0; pass < 40; pass++) {
            const share = (reachable + unreachable) / 2;
            if (compressedInput(goal.map((channel) => channel * share)) !== undefined) {
                reachable = share;
            } else {
                unreachable = share;
            }
        }
        color = compressedInput(goal.map((channel) => channel * reachable)) as number[];
    }
    // The offset taken off every channel before the compression, put back.
    const low = Math.min(...color);
    const x = low < 0.04 ? Math.sqrt(low / 6.25) : low + 0.04;
    return color.map((channel) => (channel + (x - low)) / exposure) as [number, number, number];
}

/** The brightest the curve writes, short of the 1 it never reaches: 255 as a byte. */
const MAX_OUTPUT = 0.9999;

/**
 * What 'goal' was before the curve compressed it, offset aside, or undefined
 * where no colour comes out as it.
 */
function compressedInput(goal: readonly number[]): number[] | undefined {
    const top = Math.max(...goal);
    if (top < START_COMPRESSION) {
        return [...goal];
    }
    const d = 1 - START_COMPRESSION;
    const peak = (d * d) / (1 - top) - d + START_COMPRESSION;
    const mix = 1 - 1 / (DESATURATION * (peak - top) + 1);
    const scale = top / peak;
    const color = goal.map((channel) => (channel - top * mix) / (scale * (1 - mix)));
    return color.every((channel) => channel >= -1e-9) ? color.map((channel) => Math.max(channel, 0)) : undefined;
}
