//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// How a face whose CMF set says how it is lit beyond its colour gets drawn in the
// 3D view (docs/design/cmf.md, section 9): how rough and how metallic its finish
// is and how strong its specular reflection, the refractive index of its
// material, and the light its colour or its material lets through and its
// colour gives off.
//
// PartCAD writes such a face's primitive with all of it in its material's
// 'extras', as 'partcadFinish: {roughness, metallic, specular?, ior?,
// transmission?, emission?}' - roughness and metallic with the defaults filled in,
// the rest where the set says them ('wrapper_gltf._finish_extras'), each read here
// with the shaded render's default where absent ('parseFinish'). Every other face
// says nothing, and is drawn with the viewer's Phong material exactly as before.
//
// A finished face is drawn as a shaded 'pc render' draws it -
// 'finished_light' in 'src/partcad/builtin/render/raster_scene.py', under the
// same lights ('ROOM_LIGHT' in 'scene.ts', and the rig beside it) - and so as
// three's Phong material, which is what that function was written against:
//
//   * its highlights as sharp as it is smooth: Blinn-Phong with shininess
//     '2 / r^4 - 2' ('shininessOf'), which is three's own 30 at a roughness of
//     0.5, so that a finish of the default roughness lights like any other face;
//   * tinted by its colour as far as it is metal: the specular colour is what a
//     dielectric reflects at normal incidence - '((n - 1) / (n + 1))^2' of its
//     index, times its specular strength: 0.04 at the defaults - blended into the
//     colour by the metalness, and towards the specular strength at a glance
//     (what is no metal of it) or all of it (what is) - what the Phong material
//     calls 'specular' and 'specularStrength', where every other face has three's
//     #111111 and 1 ('finishedPhong');
//   * its diffuse light what is no metal of it and does not let light through:
//     the colour times '1 - metallic' and '1 - transmission';
//   * the light it gives off added, as the Phong material's 'emissive';
//   * what is behind it seen through it as far as it lets light through, tinted
//     by its colour - blended with a constant colour rather than the usual
//     'over', since that is the one blend that lets the highlights stay while
//     the body goes clear ('transmissionBlend'), and so the same on every
//     renderer that blends: 'alpha * face + behind * ((1 - alpha) + alpha * t *
//     colour)', 't' what is let through and is no metal;
//   * on an image, tinted by the image's colour where it is metal, as a shaded
//     'pc render' tints it ('raster_scene._textured'): the specular colour
//     there is the dielectric's blended into the image's colour at that point,
//     rather than into the white the image is laid on;
//   * and the room reflected ('roomFresnel'): the light that falls from the way
//     the camera is mirrored, by Schlick's Fresnel, damped by the roughness -
//     every light the face is lit by, evaluated along the mirrored direction
//     rather than the normal, as 'finished_light' evaluates 'diffuse'.
//
// All but the room are the Phong material's own parameters, or its blending.
// The room is not something three's Phong material has, so each renderer is
// given it its own way, from the one formula:
//
//   * WebGL: a patch to the Phong shader ('ROOM_REFLECTION', 'onBeforeCompile'),
//     reading the lights the shader already has;
//   * WebGPU: a lighting model of its own, 'finishNode.ts', which three's node
//     materials take in place of a shader patch;
//   * the canvas painter ('painter.ts'): the same arithmetic on the CPU, per
//     triangle, with the lights the painter draws with ('paintFinished').
//
// **A finish is shown only when the model is drawn solid.** The Opacity slider
// below 100% draws every finished face as the plain material any other face of its
// colour is drawn with ('setFinishShown'): a see-through model is for seeing what
// is inside it, and a half-transparent metal - black where it is no diffuse colour
// and bright where it reflects the room - says the opposite of what is behind it.
// What it lets through and gives off goes with the rest: the slider says how
// see-through everything is, and a glow would hide what it is there to show.
// A colour that is see-through of itself ('#RRGGBBAA': glass) keeps its finish,
// since that is how the thing looks. So does everything a CMF set is chosen
// against: the faces left out are drawn plain and faint ('scene.ts').
//
// MeshStandardMaterial was the other way to do it, and was not taken: it is
// lit by a different model (GGX highlights, energy-conserving diffuse) from the
// Phong faces beside it, and its reflection reads 'scene.environment', which
// this view does not have (see the light probe in 'scene.ts'). A finished face
// would then look different from an unfinished one of the same colour even at
// the default roughness and no metal, which is the one case where the two must
// look the same.
//
// Only three's core is imported here, so the extension host's tests can import
// it (see 'viewerFinish.test.ts').
//

import * as THREE from 'three';

/** The light a face gives off: its colour, 0xRRGGBB in sRGB, and how strong, from 0. */
export interface Emission {
    readonly color: number;
    readonly strength: number;
}

/**
 * How a face is lit beyond its colour: how rough and how metallic it looks, how
 * strong its specular reflection is and what lets it through, each from 0 to 1,
 * the refractive index of what it is made of, from 1, and the light it gives off.
 */
export interface Finish {
    readonly roughness: number;
    readonly metallic: number;
    readonly specular: number;
    readonly ior: number;
    readonly transmission: number;
    readonly emission?: Emission;
}

/**
 * The share of the light a surface that is no metal reflects at normal
 * incidence, at the default index and full specular strength:
 * 'raster_scene.DIELECTRIC_F0'.
 */
export const DIELECTRIC_F0 = 0.04;

/** The specular strength and index of a finish that leaves them unsaid: 'raster_scene.DEFAULT_*'. */
export const DEFAULT_SPECULAR = 1;
export const DEFAULT_IOR = 1.5;

/**
 * The share of the light a surface that is no metal reflects at normal
 * incidence: '((n - 1) / (n + 1))^2' of its index, times its specular strength
 * ('raster_scene.dielectric_f0'). 'DIELECTRIC_F0' at the defaults.
 */
export function dielectricF0(ior: number, specular: number): number {
    const n = Math.max(1, ior);
    return ((n - 1) / (n + 1)) ** 2 * clamp(specular);
}

/** The sharpest highlight a smooth finish is drawn with: 'raster_scene.MAX_SHININESS'. */
export const MAX_SHININESS = 2048;

/** What three's Phong material draws every face without a finish with: its defaults. */
export const PLAIN_SPECULAR = 0x111111;
export const PLAIN_SHININESS = 30;

/**
 * The extras key a glTF material says its finish under
 * ('wrapper_gltf._with_looks').
 */
export const FINISH_EXTRAS = 'partcadFinish';

/**
 * The finish a glTF material's extras say, or undefined where they say none.
 *
 * Roughness and metallic or nothing: PartCAD writes both, with the defaults for
 * what the finish leaves unsaid, and anything else is not a finish this view can
 * draw. The rest is written only where it is said, and read with the default
 * where it is not - or is not a number, or an emission is not a colour.
 */
export function parseFinish(value: unknown): Finish | undefined {
    if (typeof value !== 'object' || value === null) {
        return undefined;
    }
    const said = value as Record<string, unknown>;
    const { roughness, metallic } = said;
    if (typeof roughness !== 'number' || typeof metallic !== 'number') {
        return undefined;
    }
    if (!Number.isFinite(roughness) || !Number.isFinite(metallic)) {
        return undefined;
    }
    const finish: Finish = {
        roughness: clamp(roughness),
        metallic: clamp(metallic),
        specular: clamp(numberOr(said.specular, DEFAULT_SPECULAR)),
        ior: Math.max(1, numberOr(said.ior, DEFAULT_IOR)),
        transmission: clamp(numberOr(said.transmission, 0)),
    };
    const emission = parseEmission(said.emission);
    return emission === undefined ? finish : { ...finish, emission };
}

function numberOr(value: unknown, otherwise: number): number {
    return typeof value === 'number' && Number.isFinite(value) ? value : otherwise;
}

/** '{color: "#RRGGBB", strength}' as an 'Emission', or undefined where it is none or not one. */
function parseEmission(value: unknown): Emission | undefined {
    if (typeof value !== 'object' || value === null) {
        return undefined;
    }
    const { color, strength } = value as { color?: unknown; strength?: unknown };
    const match = typeof color === 'string' ? /^#([0-9a-fA-F]{6})$/.exec(color) : null;
    if (match === null || typeof strength !== 'number' || !Number.isFinite(strength) || strength <= 0) {
        return undefined;
    }
    return { color: parseInt(match[1], 16), strength };
}

function clamp(value: number): number {
    return Math.min(1, Math.max(0, value));
}

/** What a face lets through: what it says, none of what is metal of it. */
export function transmitted(finish: Finish): number {
    return finish.transmission * (1 - finish.metallic);
}

/**
 * The Blinn-Phong shininess that draws a highlight as rough as 'roughness':
 * 'raster_scene.shininess_of'.
 *
 * '2 / alpha^2 - 2' with alpha the square of the roughness, as a GGX highlight
 * is approximated by a Phong one: 30 at 0.5, three's Phong default.
 */
export function shininessOf(roughness: number): number {
    const alpha = Math.max(roughness, 0.05) ** 2;
    return Math.min(MAX_SHININESS, Math.max(1, 2 / (alpha * alpha) - 2));
}

/** What a Phong material is given to draw a face: each colour in three's linear working space. */
export interface PhongLook {
    /** The diffuse colour. */
    readonly color: THREE.Color;
    /**
     * The Phong material's 'specular': what it reflects at normal incidence,
     * 'f0', over 'specularStrength' - three's Blinn-Phong goes from its specular
     * colour to white at a glance, and times the strength, from 'f0' to it.
     */
    readonly specular: THREE.Color;
    /** What it reflects at a glance: its specular strength where it is no metal, all of it where it is. */
    readonly specularStrength: number;
    readonly shininess: number;
    /** The light it gives off, its strength in it. */
    readonly emissive: THREE.Color;
}

/** 'look''s reflectance at normal incidence, into 'into': its specular colour times its strength. */
export function f0Of(look: PhongLook, into: THREE.Color): THREE.Color {
    return into.copy(look.specular).multiplyScalar(look.specularStrength);
}

/**
 * The Phong parameters that draw 'finish' on a surface of 'albedo', 0xRRGGBB in
 * sRGB: white for one drawn with an image, as 'raster_scene.Scene' takes it.
 *
 * The diffuse colour is the albedo times what is no metal of it and does not
 * let light through; the reflectance at normal incidence, 'f0', the
 * dielectric's ('dielectricF0') blended into the albedo by the metalness, and
 * at a glance its specular strength blended into 1 - written as the Phong
 * material takes them (see 'PhongLook').
 */
export function finishedPhong(albedo: number, finish: Finish): PhongLook {
    const linear = new THREE.Color().setHex(albedo, THREE.SRGBColorSpace);
    const metallic = finish.metallic;
    const dielectric = dielectricF0(finish.ior, finish.specular) * (1 - metallic);
    const edge = (1 - metallic) * finish.specular + metallic;
    const over = edge > 0 ? 1 / edge : 0;
    const emission = finish.emission;
    return {
        color: linear.clone().multiplyScalar((1 - metallic) * (1 - finish.transmission)),
        specular: new THREE.Color(
            (dielectric + linear.r * metallic) * over,
            (dielectric + linear.g * metallic) * over,
            (dielectric + linear.b * metallic) * over,
        ),
        specularStrength: edge,
        shininess: shininessOf(finish.roughness),
        emissive:
            emission === undefined
                ? new THREE.Color(0, 0, 0)
                : new THREE.Color().setHex(emission.color, THREE.SRGBColorSpace).multiplyScalar(emission.strength),
    };
}

/** The Phong parameters of a face of 'albedo' drawn without its finish: three's defaults. */
export function plainPhong(albedo: number): PhongLook {
    return {
        color: new THREE.Color().setHex(albedo, THREE.SRGBColorSpace),
        specular: new THREE.Color().setHex(PLAIN_SPECULAR, THREE.SRGBColorSpace),
        specularStrength: 1,
        shininess: PLAIN_SHININESS,
        emissive: new THREE.Color(0, 0, 0),
    };
}

/**
 * How what is behind a face shows through it, per channel, into 'into': the
 * constant colour its blend multiplies what is behind by.
 *
 * '(1 - alpha) + alpha * t * colour', 'alpha' its colour's own opacity, 't' what
 * it lets through ('transmitted') and 'colour' what it is drawn as where an image
 * cannot be, 0xRRGGBB in sRGB - taken as it is, since a blend multiplies what is
 * already in the picture, in sRGB. 'raster_scene.Painter.draw' composites with
 * the same. Undefined for a face that lets nothing through, which is blended as
 * every other face is.
 */
export function transmissionBlend(
    finish: Finish,
    alpha: number,
    colour: number,
    into: THREE.Color,
): THREE.Color | undefined {
    const through = transmitted(finish);
    if (!(through > 0)) {
        return undefined;
    }
    const red = ((colour >> 16) & 0xff) / 255;
    const green = ((colour >> 8) & 0xff) / 255;
    const blue = (colour & 0xff) / 255;
    const share = alpha * through;
    // Raw values, as the blend takes them: no colour management.
    into.r = 1 - alpha + share * red;
    into.g = 1 - alpha + share * green;
    into.b = 1 - alpha + share * blue;
    return into;
}

/**
 * How much of the room's light, falling from the mirrored view direction, a
 * finished surface sends back towards the camera: per colour channel, into
 * 'into'.
 *
 * The second half of 'finished_light': Schlick's Fresnel with 'f0' the
 * reflectance at normal incidence, towards 'max((1 - roughness) * edge, f0)' at
 * a glance - 'edge' what it reflects there, its 'specularStrength' - damped as
 * the surface is rough; times the irradiance from that direction over pi in
 * three's arithmetic, or times it alone in the painter's, whose Lambert term has
 * no pi either. The shaders spell the same formula in GLSL ('ROOM_REFLECTION')
 * and TSL ('finishNode.ts'); a test holds the three to agree.
 */
export function roomFresnel(
    f0: THREE.Color,
    dotNV: number,
    roughness: number,
    into: THREE.Color,
    edge: number = 1,
): THREE.Color {
    const strongest = Math.max(f0.r, f0.g, f0.b);
    const glance = Math.max((1 - roughness) * edge, strongest);
    const towards = Math.pow(1 - clamp(dotNV), 5);
    const damping = 1 - 0.5 * roughness;
    return into.setRGB(
        (f0.r + (glance - f0.r) * towards) * damping,
        (f0.g + (glance - f0.g) * towards) * damping,
        (f0.b + (glance - f0.b) * towards) * damping,
    );
}

/**
 * three's 'BRDF_BlinnPhong' for one light: Schlick's Fresnel of 'f0' at the half
 * vector, towards 'edge' rather than white - which is three's times the Phong
 * material's 'specularStrength', with 'f0' over it as its specular colour - the
 * implicit 0.25, and the normalised Blinn-Phong lobe - into 'into'. What the
 * painter adds per light for a finished face ('painter.ts').
 */
export function blinnPhong(
    f0: THREE.Color,
    shininess: number,
    dotNH: number,
    dotVH: number,
    into: THREE.Color,
    edge: number = 1,
): THREE.Color {
    const fresnel = Math.pow(2, (-5.55473 * dotVH - 6.98316) * dotVH);
    const lobe = 0.25 * ((shininess * 0.5 + 1) / Math.PI) * Math.pow(Math.max(0, dotNH), shininess);
    return into.setRGB(
        (f0.r * (1 - fresnel) + edge * fresnel) * lobe,
        (f0.g * (1 - fresnel) + edge * fresnel) * lobe,
        (f0.b * (1 - fresnel) + edge * fresnel) * lobe,
    );
}

/**
 * What a finished material holds beyond a Phong material's own parameters: the
 * finish, the two looks it switches between, and the uniforms its room
 * reflection reads - shared by reference with the renderer's shader, so that
 * switching the finish off is a change of values and not of program.
 */
export interface FinishState {
    readonly finish: Finish;
    readonly finished: PhongLook;
    readonly plain: PhongLook;
    /**
     * The finish on the colour a face drawn with an image is drawn as where an
     * image cannot be: what the canvas painter, which draws no image, lights it
     * with. 'finished' itself for a face with no image.
     */
    readonly flat: PhongLook;
    /** The colour's own opacity: what the Opacity slider at 100% leaves it, and what blends it ('transmissionBlend'). */
    readonly alpha: number;
    /** What the face lets light through in, 0xRRGGBB in sRGB: its colour, where it is drawn with an image too. */
    readonly tint: number;
    /** The roughness the room's reflection is damped by. */
    readonly roughness: { value: number };
    /** 1 while the finish is shown, 0 while the face is drawn plain. */
    readonly strength: { value: number };
    /**
     * How far an image's colour tints the specular colour, where the face is
     * drawn with one: the metalness over the specular strength while the
     * finish is shown (the specular colour is over it), 0 while not.
     */
    readonly mapMetal: { value: number };
    /**
     * What an image is multiplied by, where the face is drawn with one: the
     * albedo, linear - white, or the tint of the file that laid it - so that
     * where it is metal, its specular colour is the image times that too.
     */
    readonly mapTint: THREE.Color;
    /**
     * The finish's own numbers, which a metallic-roughness image scales point by
     * point ('METAL_ROUGHNESS'): its metalness, what it lets through, what it
     * reflects head on were it no metal ('dielectricF0'), and its specular
     * strength. Each the finish's, whether it is shown or not.
     */
    readonly metallic: { value: number };
    readonly transmission: { value: number };
    readonly dielectric: { value: number };
    readonly specular: { value: number };
    /**
     * What the face reflects at a glance ('PhongLook.specularStrength'), which
     * three's Phong shader reads from a specular map and is given here: the
     * finish's while it is shown, 1 while the face is drawn plain.
     */
    readonly specularStrength: { value: number };
}

/** The values a finished material's shader reads that are not a Phong material's own. */
export type FinishUniform =
    | 'roughness'
    | 'strength'
    | 'mapMetal'
    | 'specularStrength'
    | 'metallic'
    | 'transmission'
    | 'dielectric'
    | 'specular';

const states = new WeakMap<THREE.Material, FinishState>();

/** The finish 'material' was made to draw, shown or not; undefined for every other material. */
export function finishStateOf(material: THREE.Material): FinishState | undefined {
    return states.get(material);
}

/** The finish 'material' draws now: undefined where it has none, or it is drawn plain. */
export function shownFinish(material: THREE.Material): FinishState | undefined {
    const state = states.get(material);
    return state !== undefined && state.strength.value > 0 ? state : undefined;
}

/**
 * Make 'material' a finished one, shown: its diffuse colour, specular colour and
 * shininess from the finish, and the state its renderer's room reflection reads.
 * 'albedo' is 0xRRGGBB in sRGB, white for a face drawn with an image, and
 * 'flat' what such a face is drawn as where an image cannot be (the albedo for
 * any other). 'userData.finish' says it is finished, in plain data.
 */
export function prepareFinish(
    material: THREE.MeshPhongMaterial,
    albedo: number,
    finish: Finish,
    flat: number = albedo,
    uniform: (name: FinishUniform, value: number) => { value: number } = (_name, value) => ({ value }),
): FinishState {
    const finished = finishedPhong(albedo, finish);
    const state: FinishState = {
        finish,
        finished,
        plain: plainPhong(albedo),
        flat: flat === albedo ? finished : finishedPhong(flat, finish),
        alpha: material.opacity,
        tint: flat,
        roughness: uniform('roughness', finish.roughness),
        strength: uniform('strength', 1),
        mapMetal: uniform('mapMetal', mapMetalOf(finished, finish)),
        mapTint: new THREE.Color().setHex(albedo, THREE.SRGBColorSpace),
        specularStrength: uniform('specularStrength', finished.specularStrength),
        metallic: uniform('metallic', finish.metallic),
        transmission: uniform('transmission', finish.transmission),
        dielectric: uniform('dielectric', dielectricF0(finish.ior, finish.specular)),
        specular: uniform('specular', clamp(finish.specular)),
    };
    states.set(material, state);
    material.userData.finish = finish;
    setFinishShown(material, true);
    return state;
}

function mapMetalOf(look: PhongLook, finish: Finish): number {
    return look.specularStrength > 0 ? finish.metallic / look.specularStrength : 0;
}

/**
 * Draw 'material' with its finish, or as the plain material of its colour.
 *
 * The same program either way - the room's reflection is scaled by a uniform -
 * so the Opacity slider can switch every finish in a show on every frame it
 * moves without three building a shader. A material without a finish is left
 * alone.
 */
export function setFinishShown(material: THREE.Material, shown: boolean): void {
    const state = states.get(material);
    if (state === undefined) {
        return;
    }
    const phong = material as THREE.MeshPhongMaterial;
    const look = shown ? state.finished : state.plain;
    phong.color.copy(look.color);
    phong.specular.copy(look.specular);
    phong.shininess = look.shininess;
    phong.emissive.copy(look.emissive);
    phong.emissiveIntensity = 1;
    state.strength.value = shown ? 1 : 0;
    state.mapMetal.value = shown ? mapMetalOf(look, state.finish) : 0;
    state.specularStrength.value = look.specularStrength;
    // What is behind it, through it ('transmissionBlend'): blended with the
    // colour it lets through while shown, and as every other face while not.
    const through = shown ? transmissionBlend(state.finish, state.alpha, state.tint, material.blendColor) : undefined;
    if (through !== undefined) {
        material.transparent = true;
        material.opacity = state.alpha;
        material.blending = THREE.CustomBlending;
        material.blendEquation = THREE.AddEquation;
        material.blendSrc = THREE.SrcAlphaFactor;
        material.blendDst = THREE.ConstantColorFactor;
        // The picture's own alpha stays as it was: the panel shows through
        // where nothing is drawn, not where something clear is.
        material.blendEquationAlpha = THREE.AddEquation;
        material.blendSrcAlpha = THREE.ZeroFactor;
        material.blendDstAlpha = THREE.OneFactor;
    } else if (material.blending === THREE.CustomBlending) {
        material.blending = THREE.NormalBlending;
        material.blendEquationAlpha = null;
        material.blendSrcAlpha = null;
        material.blendDstAlpha = null;
    }
}

/** Where 'ROOM_REFLECTION' is declared: after the Phong material's light functions. */
export const DECLARATION_ANCHOR = '#include <lights_phong_pars_fragment>';
/** Where the image's colour tints the specular: once the Phong material has set it, before any light reads it. */
export const TINT_ANCHOR = '#include <lights_phong_fragment>';
/** Where it is added to the light: once three has added every light of its own. */
export const ADDITION_ANCHOR = '#include <lights_fragment_end>';

/**
 * The room as a finished surface reflects it, in GLSL: 'roomFresnel' times the
 * irradiance from the mirrored view direction, over pi.
 *
 * Every light the shader has, evaluated along the mirrored view direction - the
 * irradiance a surface facing that way would receive, which is 'diffuse' of the
 * mirrored direction there - a scene's directional lights included, as the
 * WebGPU lighting model and the shaded render have them. 'surfacePosition', 'surfaceNormal' and 'viewDir' are
 * in view space, as three's own light loop has them.
 */
export const ROOM_REFLECTION = /* glsl */ `
uniform float partcadRoughness;
uniform float partcadRoomStrength;
uniform float partcadMapMetal;
uniform vec3 partcadMapTint;
uniform float partcadSpecularStrength;
uniform float partcadMetallic;
uniform float partcadTransmission;
uniform float partcadDielectric;
uniform float partcadSpecular;

// The roughness at this point: the finish's, times a metallic-roughness
// image's green where there is one ('METAL_ROUGHNESS'), as the room reflects.
float partcadPointRoughness;

// 'shininessOf' in 'finish.ts'.
float partcadShininess( const in float roughness ) {
	float alpha = pow2( max( roughness, 0.05 ) );
	return clamp( 2.0 / ( alpha * alpha ) - 2.0, 1.0, ${MAX_SHININESS.toFixed(1)} );
}

vec3 partcadRoomReflection( const in vec3 surfacePosition, const in vec3 surfaceNormal, const in vec3 viewDir, const in vec3 f0, const in float edge ) {
	float dotNV = saturate( dot( surfaceNormal, viewDir ) );
	vec3 mirrored = 2.0 * dotNV * surfaceNormal - viewDir;
	vec3 roomIrradiance = getAmbientLightIrradiance( ambientLightColor );
	#if defined( USE_LIGHT_PROBES )
		roomIrradiance += getLightProbeIrradiance( lightProbe, mirrored );
	#endif
	#if ( NUM_HEMI_LIGHTS > 0 )
		#pragma unroll_loop_start
		for ( int i = 0; i < NUM_HEMI_LIGHTS; i ++ ) {
			roomIrradiance += getHemisphereLightIrradiance( hemisphereLights[ i ], mirrored );
		}
		#pragma unroll_loop_end
	#endif
	IncidentLight mirroredLight;
	#if ( NUM_DIR_LIGHTS > 0 )
		#pragma unroll_loop_start
		for ( int i = 0; i < NUM_DIR_LIGHTS; i ++ ) {
			getDirectionalLightInfo( directionalLights[ i ], mirroredLight );
			roomIrradiance += saturate( dot( mirrored, mirroredLight.direction ) ) * mirroredLight.color;
		}
		#pragma unroll_loop_end
	#endif
	#if ( NUM_POINT_LIGHTS > 0 )
		#pragma unroll_loop_start
		for ( int i = 0; i < NUM_POINT_LIGHTS; i ++ ) {
			getPointLightInfo( pointLights[ i ], surfacePosition, mirroredLight );
			roomIrradiance += saturate( dot( mirrored, mirroredLight.direction ) ) * mirroredLight.color;
		}
		#pragma unroll_loop_end
	#endif
	#if ( NUM_SPOT_LIGHTS > 0 )
		#pragma unroll_loop_start
		for ( int i = 0; i < NUM_SPOT_LIGHTS; i ++ ) {
			getSpotLightInfo( spotLights[ i ], surfacePosition, mirroredLight );
			roomIrradiance += saturate( dot( mirrored, mirroredLight.direction ) ) * mirroredLight.color;
		}
		#pragma unroll_loop_end
	#endif
	float strongest = max( max( f0.r, f0.g ), f0.b );
	vec3 glance = vec3( max( ( 1.0 - partcadPointRoughness ) * edge, strongest ) );
	vec3 fresnel = f0 + ( glance - f0 ) * pow( 1.0 - dotNV, 5.0 );
	return fresnel * roomIrradiance * RECIPROCAL_PI * ( 1.0 - 0.5 * partcadPointRoughness ) * partcadRoomStrength;
}
`;

/**
 * What a finished face reflects at a glance, which three's Phong shader takes
 * from a specular map and otherwise leaves at 1 ('PhongLook.specularStrength');
 * and what tints its specular colour by its image, where it is drawn with one:
 * 'map_fragment' has left the image's colour at this point in
 * 'sampledDiffuseColor', and the specular colour was blended into the albedo,
 * which is what the image is multiplied by ('FinishState.mapTint').
 */
export const IMAGE_TINT = /* glsl */ `
partcadPointRoughness = partcadRoughness;
#ifdef PARTCAD_METAL_ROUGHNESS
	material.specularStrength = partcadSpecularStrength;
#else
	material.specularStrength *= partcadSpecularStrength;
#endif
#ifdef USE_MAP
	material.specularColor += partcadMapMetal * partcadMapTint * ( sampledDiffuseColor.rgb - 1.0 );
#endif
`;

/**
 * A finish whose metalness and roughness a glTF metallic-roughness image scales,
 * point by point: its green times the roughness, its blue times the metalness,
 * and 'finishedPhong' worked out again from them here - the diffuse colour, the
 * specular colour and strength, the shininess - and the roughness the room is
 * reflected with. Only while the finish is shown ('partcadRoomStrength', 1 or
 * 0): drawn plain, the face is its colour's plain material, as every other is.
 *
 * The image is the Phong material's 'specularMap', which gives it a sampler and
 * its texture coordinates in three's shader; what three makes of it - its red,
 * as the specular strength - is undone in 'IMAGE_TINT'. Compiled in only where
 * there is one ('PARTCAD_METAL_ROUGHNESS', see 'applyFinish').
 */
export const METAL_ROUGHNESS = /* glsl */ `
#ifdef PARTCAD_METAL_ROUGHNESS
	{
		vec4 partcadPacked = texture2D( specularMap, vSpecularMapUv );
		float partcadMetal = partcadMetallic * partcadPacked.b;
		float partcadRough = partcadRoughness * partcadPacked.g;
		vec3 partcadAlbedo = partcadMapTint;
		#ifdef USE_MAP
			partcadAlbedo *= sampledDiffuseColor.rgb;
		#endif
		float partcadEdge = ( 1.0 - partcadMetal ) * partcadSpecular + partcadMetal;
		vec3 partcadF0 = vec3( partcadDielectric * ( 1.0 - partcadMetal ) ) + partcadAlbedo * partcadMetal;
		vec3 partcadSpecularColor = partcadEdge > 0.0 ? partcadF0 / partcadEdge : vec3( 0.0 );
		vec3 partcadDiffuse = partcadAlbedo * ( 1.0 - partcadMetal ) * ( 1.0 - partcadTransmission );
		float partcadShown = partcadRoomStrength;
		material.diffuseColor = mix( material.diffuseColor, partcadDiffuse, partcadShown );
		material.specularColor = mix( material.specularColor, partcadSpecularColor, partcadShown );
		material.specularStrength = mix( material.specularStrength, partcadEdge, partcadShown );
		material.specularShininess = mix( material.specularShininess, partcadShininess( partcadRough ), partcadShown );
		partcadPointRoughness = mix( partcadRoughness, partcadRough, partcadShown );
	}
#endif
`;

/** What adds it, where three's light loop has left 'geometryPosition' and the rest in scope. */
export const ROOM_ADDITION = /* glsl */ `
reflectedLight.indirectSpecular += partcadRoomReflection( geometryPosition, geometryNormal, geometryViewDir, material.specularColor * material.specularStrength, material.specularStrength );
`;

/**
 * Three's Phong fragment shader with the room reflection in it, or undefined
 * where three's shader no longer has the places it goes (a test holds that).
 */
export function withRoomReflection(fragmentShader: string): string | undefined {
    for (const anchor of [DECLARATION_ANCHOR, TINT_ANCHOR, ADDITION_ANCHOR]) {
        if (!fragmentShader.includes(anchor)) {
            return undefined;
        }
    }
    return fragmentShader
        .replace(DECLARATION_ANCHOR, `${DECLARATION_ANCHOR}\n${ROOM_REFLECTION}`)
        .replace(TINT_ANCHOR, `${TINT_ANCHOR}\n${IMAGE_TINT}\n${METAL_ROUGHNESS}`)
        .replace(ADDITION_ANCHOR, `${ADDITION_ANCHOR}\n${ROOM_ADDITION}`);
}

/** What compiles 'METAL_ROUGHNESS' into a finished face's shader. */
export const METAL_ROUGHNESS_DEFINE = 'PARTCAD_METAL_ROUGHNESS';

/** The one shader program every finished face shares, whatever its finish: the roughness is a uniform. */
const PROGRAM_KEY = 'partcad-finish';

/**
 * Make a WebGL Phong 'material' draw 'finish' on a surface of 'albedo' (see
 * 'prepareFinish'), the room's reflection added to its shader.
 */
export function applyFinish(
    material: THREE.MeshPhongMaterial,
    albedo: number,
    finish: Finish,
    flat: number = albedo,
): FinishState {
    const state = prepareFinish(material, albedo, finish, flat);
    if (material.specularMap?.isTexture === true) {
        // A metallic-roughness image, in the specular map's place: 'METAL_ROUGHNESS'.
        material.defines = { ...material.defines, [METAL_ROUGHNESS_DEFINE]: '' };
    }
    material.onBeforeCompile = (shader) => {
        const patched = withRoomReflection(shader.fragmentShader);
        if (patched !== undefined) {
            shader.uniforms.partcadRoughness = state.roughness;
            shader.uniforms.partcadRoomStrength = state.strength;
            shader.uniforms.partcadMapMetal = state.mapMetal;
            shader.uniforms.partcadMapTint = { value: state.mapTint };
            shader.uniforms.partcadSpecularStrength = state.specularStrength;
            shader.uniforms.partcadMetallic = state.metallic;
            shader.uniforms.partcadTransmission = state.transmission;
            shader.uniforms.partcadDielectric = state.dielectric;
            shader.uniforms.partcadSpecular = state.specular;
            shader.fragmentShader = patched;
        }
    };
    material.customProgramCacheKey = () => PROGRAM_KEY;
    return state;
}
