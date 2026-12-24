//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The page 'test_viewer_render.py' renders finishes in: the 3D view's own
// finished materials ('finish.ts' for WebGL, 'finishNode.ts' for WebGPU), on a
// sphere under the 3D view's own light rig ('scene.ts'), read back in linear
// light before tone mapping, so that the test can compare each pixel with what
// 'raster_scene.finished_light' says it is.
//
// Bundled by the test (esbuild), with 'three' from the extension's own
// node_modules; nothing here is shipped.
//

import * as THREE from 'three';
import * as WEBGPU from 'three/webgpu';

import { DEFAULT_IOR, DEFAULT_SPECULAR, Finish, applyFinish, setFinishShown } from '../../../ide/vscode/src/webview/finish';
import { finishedNodeMaterial } from '../../../ide/vscode/src/webview/finishNode';
import { opaqueRgb, pageRgb } from '../../../ide/vscode/src/webview/background';
import { SceneLight, linearOf } from '../../../ide/vscode/src/webview/look';
import { CanvasPainter } from '../../../ide/vscode/src/webview/painter';
import { Surface, createSurface } from '../../../ide/vscode/src/webview/surface';
import {
    blendMorphColours,
    paintStillFirst,
    stillBox,
    paintable,
    playRun3d,
    stageBodies3d,
} from '../../../ide/vscode/src/webview/simulation3d';
import { posedTime } from '../../../ide/vscode/src/webview/simulation';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { CaeResult } from '../../../ide/vscode/src/webview/cae';
import { CaeDrawAsk } from '../../../ide/vscode/src/webview/caeControls';
import { TypeReads } from '../../../ide/vscode/src/webview/reads';
import { GLTFExporter } from 'three/examples/jsm/exporters/GLTFExporter.js';

// 'ROOM_LIGHT' and 'STAGE_INTENSITY' of 'scene.ts', and the rig 'frame()' places
// for an object of radius 1.
const ROOM_LIGHT = [3.78, 1.73, 1.59, 0.26, 0.19, 1.03, 1.19, -0.34, -0.63].flatMap((band) => [band, band, band]);
const STAGE = 0.5;
const SIZE = 64;
const STEP = 6;

interface Case {
    color: number;
    /** Roughness and metallic, and any of the rest of a finish: the default for each it leaves out. */
    finish?: Partial<Finish> & { roughness: number; metallic: number };
    plain?: boolean;
    textured?: boolean;
    /** The green and blue, 0 to 255, of a one-pixel metallic-roughness image: what the roughness and metalness are scaled by. */
    metalRoughness?: [number, number];
    /** How it is lit beyond the rig: a look as 'look.ts' resolves one, its lights in the stage's frame (Y up). */
    look?: CaseLook;
}

/** A case's lighting: the studio's scale, the ambient colour, and lights of its own, as 'applyLook' takes them. */
interface CaseLook {
    studio?: number;
    ambient?: string;
    lights?: SceneLight[];
}

/** A case's finish, the rest as a finish that says no more is read ('parseFinish'). */
function finishOf(c: Case): Finish | undefined {
    return (
        c.finish && {
            specular: DEFAULT_SPECULAR,
            ior: DEFAULT_IOR,
            transmission: 0,
            ...c.finish,
        }
    );
}

function stage() {
    const scene = new THREE.Scene();
    const probe = new THREE.LightProbe(new THREE.SphericalHarmonics3().fromArray(ROOM_LIGHT), STAGE);
    const ambient = new THREE.AmbientLight(0xffffff, STAGE / 3);
    const hemisphere = new THREE.HemisphereLight(0xffffff, 0x000000, 0.7);
    const spot = new THREE.SpotLight(0xffffff, 2 * STAGE, 0, Math.PI / 4, 1, 0);
    spot.position.set(2, 4, 2);
    const point = new THREE.PointLight(0xffffff, STAGE, 0, 0);
    point.position.set(-2, 1, -2);
    const middle = new THREE.PointLight(0xffffff, 1, 0, 0);
    scene.add(probe, ambient, spot, spot.target, point, hemisphere, middle);
    scene.updateMatrixWorld(true);
    const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 100);
    camera.position.set(1.5, 1.2, 3.5);
    camera.lookAt(0, 0, 0);
    camera.updateMatrixWorld();
    // Each light of the studio and its strength at a 'studio' of 1, as 'STUDIO_RIG' in 'scene.ts'.
    const studio: [THREE.Light, number][] = [probe, spot, point, hemisphere, middle].map((light) => [
        light,
        light.intensity,
    ]);
    return { scene, camera, rig: { probe, ambient, hemisphere }, studio };
}

/**
 * Light 'scene' as a case's look says, as 'applyLook' and 'sceneLight' in
 * 'scene.ts' light the 3D view: the studio scaled, the ambient light the
 * studio's white and the look's colour (times pi) added up, and the look's own
 * lights in their colours at pi times their intensity, with no decay. Undone
 * by what it answers.
 */
function lightAs(lit: ReturnType<typeof stage>, look: CaseLook | undefined): () => void {
    const studio = look?.studio ?? 1;
    for (const [light, strength] of lit.studio) {
        light.intensity = strength * studio;
    }
    const ambient = linearOf(opaqueRgb(look?.ambient ?? '#000000') ?? [0, 0, 0]).map(
        (channel) => (STAGE / 3) * studio + Math.PI * channel,
    );
    const strongest = Math.max(...ambient);
    const unit = strongest > 0 ? ambient.map((channel) => channel / strongest) : [1, 1, 1];
    lit.rig.ambient.color.setRGB(unit[0], unit[1], unit[2], THREE.LinearSRGBColorSpace);
    lit.rig.ambient.intensity = strongest;
    const added: THREE.Object3D[] = [];
    for (const light of look?.lights ?? []) {
        const color = new THREE.Color(light.color);
        const intensity = Math.PI * light.intensity;
        const reach = light.range ?? 0;
        let made: THREE.DirectionalLight | THREE.SpotLight | THREE.PointLight;
        if (light.type === 'directional') {
            made = new THREE.DirectionalLight(color, intensity);
            made.position.set(...light.direction!).negate();
        } else if (light.type === 'spot') {
            const angle = THREE.MathUtils.degToRad(light.angle ?? 45);
            made = new THREE.SpotLight(color, intensity, reach, angle, light.penumbra ?? 0, 0);
            made.position.set(...light.position!);
        } else {
            made = new THREE.PointLight(color, intensity, reach, 0);
            made.position.set(...light.position!);
        }
        added.push(made);
        if (made instanceof THREE.DirectionalLight || made instanceof THREE.SpotLight) {
            made.target.position.copy(made.position).add(new THREE.Vector3(...(light.direction ?? [0, -1, 0])));
            added.push(made.target);
        }
    }
    if (added.length) {
        lit.scene.add(...added);
    }
    lit.scene.updateMatrixWorld(true);
    return () => {
        lit.scene.remove(...added);
        lightAs(lit, undefined);
    };
}

/** An image of one pixel, in 'color': drawn with it, a face is that colour, as the render takes it. */
function pixelOf(color: number): THREE.Texture {
    const texture = new THREE.DataTexture(
        new Uint8Array([(color >> 16) & 255, (color >> 8) & 255, color & 255, 255]),
        1,
        1,
        THREE.RGBAFormat,
    );
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.needsUpdate = true;
    return texture;
}

/** A one-pixel metallic-roughness image: numbers, not a colour, so in no colour space. */
function packedOf([green, blue]: [number, number]): THREE.Texture {
    const texture = new THREE.DataTexture(new Uint8Array([0, green, blue, 255]), 1, 1, THREE.RGBAFormat);
    texture.needsUpdate = true;
    return texture;
}

/** The Phong parameters a case's face is drawn with: its colour, or white under an image of it, and its maps. */
function parametersOf(c: Case): THREE.MeshPhongMaterialParameters {
    return {
        ...(c.textured ? { color: 0xffffff, map: pixelOf(c.color) } : { color: c.color }),
        ...(c.metalRoughness ? { specularMap: packedOf(c.metalRoughness) } : {}),
    };
}

/** Where on the unit sphere each sampled pixel is, and what it was drawn as. */
function samples(camera: THREE.Camera, pixels: Float32Array, rowsDown: boolean) {
    const found: { p: number[]; rgb: number[] }[] = [];
    for (let y = STEP / 2; y < SIZE; y += STEP) {
        for (let x = STEP / 2; x < SIZE; x += STEP) {
            const far = new THREE.Vector3(((x + 0.5) / SIZE) * 2 - 1, ((y + 0.5) / SIZE) * 2 - 1, 0.5).unproject(
                camera,
            );
            const ray = far.sub(camera.position).normalize();
            const along = camera.position.dot(ray);
            const disc = along * along - (camera.position.lengthSq() - 1);
            // Not off the sphere, nor at its rim, where a pixel is half of it.
            if (disc < 0.05) {
                continue;
            }
            const point = camera.position.clone().addScaledVector(ray, -along - Math.sqrt(disc));
            const row = rowsDown ? SIZE - 1 - y : y;
            const i = (row * SIZE + x) * 4;
            found.push({
                p: point.toArray(),
                rgb: [pixels[i], pixels[i + 1], pixels[i + 2]],
            });
        }
    }
    return found;
}

async function run(backend: 'webgl' | 'webgpu', cases: Case[]) {
    const lit = stage();
    const { scene, camera, rig } = lit;
    const geometry = new THREE.SphereGeometry(1, 256, 128);
    const drawn: { eye: number[]; samples: { p: number[]; rgb: number[] }[] }[] = [];
    if (backend === 'webgl') {
        const renderer = new THREE.WebGLRenderer({
            canvas: document.createElement('canvas'),
        });
        renderer.toneMapping = THREE.NoToneMapping;
        const target = new THREE.WebGLRenderTarget(SIZE, SIZE, {
            type: THREE.FloatType,
        });
        for (const c of cases) {
            const material = new THREE.MeshPhongMaterial(parametersOf(c));
            const finish = finishOf(c);
            if (finish) {
                applyFinish(material, c.textured ? 0xffffff : c.color, finish, c.color);
            }
            const mesh = new THREE.Mesh(geometry, material);
            scene.add(mesh);
            const unlight = lightAs(lit, c.look);
            renderer.setRenderTarget(target);
            renderer.render(scene, camera);
            // Switched after its program is built: the switch is values, not a program.
            if (c.plain) {
                setFinishShown(material, false);
                renderer.render(scene, camera);
            }
            const pixels = new Float32Array(SIZE * SIZE * 4);
            renderer.readRenderTargetPixels(target, 0, 0, SIZE, SIZE, pixels);
            scene.remove(mesh);
            unlight();
            drawn.push({
                eye: camera.position.toArray(),
                samples: samples(camera, pixels, false),
            });
        }
        return { backend, drawn };
    }
    const renderer = new WEBGPU.WebGPURenderer({
        canvas: document.createElement('canvas'),
    } as never);
    try {
        await renderer.init();
    } catch (error) {
        return { backend, unavailable: String(error) };
    }
    if (!(renderer.backend as unknown as { isWebGPUBackend?: boolean }).isWebGPUBackend) {
        return {
            backend,
            unavailable: 'three fell back to WebGL 2: this browser has no WebGPU adapter',
        };
    }
    renderer.toneMapping = THREE.NoToneMapping;
    const target = new WEBGPU.RenderTarget(SIZE, SIZE, { type: THREE.FloatType });
    for (const c of cases) {
        const parameters = parametersOf(c);
        const finish = finishOf(c);
        const material = finish
            ? finishedNodeMaterial(parameters, c.textured ? 0xffffff : c.color, finish, c.color, rig)
            : new THREE.MeshPhongMaterial(parameters);
        const mesh = new THREE.Mesh(geometry, material);
        scene.add(mesh);
        const unlight = lightAs(lit, c.look);
        renderer.setRenderTarget(target);
        renderer.render(scene, camera);
        if (c.plain) {
            setFinishShown(material, false);
            renderer.render(scene, camera);
        }
        const pixels = (await renderer.readRenderTargetPixelsAsync(target, 0, 0, SIZE, SIZE)) as Float32Array;
        scene.remove(mesh);
        unlight();
        // A WebGPU texture's rows run top to bottom.
        drawn.push({
            eye: camera.position.toArray(),
            samples: samples(camera, pixels, true),
        });
    }
    return { backend, drawn };
}

/** A pane as a window with no WebGL gets one: WebGPU, on or off the screen, else the painter ('surface()'). */
async function withoutWebGL(): Promise<Surface> {
    const real = HTMLCanvasElement.prototype.getContext;
    const blocked = (kind: string) => kind === 'webgl' || kind === 'webgl2' || kind === 'experimental-webgl';
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, ...rest: unknown[]) {
        return blocked(kind) ? null : (real as (...args: unknown[]) => unknown).call(this, kind, ...rest);
    } as typeof real;
    try {
        return await createSurface('the test', {
            toneMapping: THREE.NeutralToneMapping,
        });
    } finally {
        HTMLCanvasElement.prototype.getContext = real;
    }
}

/**
 * A pane with no WebGL whose size is set again to the size it has - what every
 * resize that changes nothing does, the Analysis tab's among them - and the
 * middle of the red box it had drawn, read in the same frame: the picture is
 * still there. Setting a canvas's size clears it, to the size it had too, and
 * off the screen a frame is a readback away (review D6).
 */
async function resizedToItsSize() {
    const drawn = await withoutWebGL();
    document.body.appendChild(drawn.domElement);
    drawn.setSize(301, 203);
    const scene = new THREE.Scene();
    scene.add(new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshPhongMaterial({ color: 0xff0000 })));
    scene.add(new THREE.AmbientLight(0xffffff, 2));
    const camera = new THREE.PerspectiveCamera(50, 301 / 203, 0.1, 10);
    camera.position.set(1.5, 1.5, 3);
    camera.lookAt(0, 0, 0);
    const probe = document.createElement('canvas');
    probe.width = 301;
    probe.height = 203;
    const context = probe.getContext('2d') as CanvasRenderingContext2D;
    const centre = () => {
        context.clearRect(0, 0, 301, 203);
        context.drawImage(drawn.domElement as HTMLCanvasElement, 0, 0, 301, 203);
        return Array.from(context.getImageData(150, 101, 1, 1).data);
    };
    let before = [0, 0, 0, 0];
    for (let attempt = 0; attempt < 50 && before[3] === 0; attempt++) {
        drawn.render(scene, camera);
        await new Promise((resolve) => setTimeout(resolve, 200));
        before = centre();
    }
    drawn.setSize(301, 203);
    const after = centre();
    drawn.dispose();
    return { backend: drawn.backend, readsBack: drawn.readsBack === true, before, after };
}

/**
 * What a pane gets to draw with in a window with no WebGL, and the middle of a
 * red box it drew at an odd width: WebGPU where the window gives an adapter -
 * off the screen and copied onto a 2D canvas where it cannot present, which
 * SwiftShader cannot - else the painter.
 */
async function surface() {
    const drawn = await withoutWebGL();
    document.body.appendChild(drawn.domElement);
    // Odd, so that a row of the frame is no multiple of 256 bytes.
    drawn.setSize(301, 203);
    const scene = new THREE.Scene();
    scene.add(new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshPhongMaterial({ color: 0xff0000 })));
    scene.add(new THREE.AmbientLight(0xffffff, 2));
    const camera = new THREE.PerspectiveCamera(50, 301 / 203, 0.1, 10);
    camera.position.set(1.5, 1.5, 3);
    camera.lookAt(0, 0, 0);
    const probe = document.createElement('canvas');
    probe.width = 301;
    probe.height = 203;
    const context = probe.getContext('2d') as CanvasRenderingContext2D;
    let centre = [0, 0, 0, 0];
    for (let attempt = 0; attempt < 50 && centre[3] === 0; attempt++) {
        drawn.render(scene, camera);
        await new Promise((resolve) => setTimeout(resolve, 200));
        context.clearRect(0, 0, 301, 203);
        context.drawImage(drawn.domElement as HTMLCanvasElement, 0, 0, 301, 203);
        centre = Array.from(context.getImageData(150, 101, 1, 1).data);
    }
    drawn.dispose();
    return {
        backend: drawn.backend,
        readsBack: drawn.readsBack === true,
        onCpu: drawn.onCpu === true,
        centre,
    };
}

/** The middle of 'canvas', drawn into a transparent probe of its size: '[r, g, b, a]', 0-255. */
function middleOf(canvas: HTMLCanvasElement, width: number, height: number): number[] {
    const probe = document.createElement('canvas');
    probe.width = width;
    probe.height = height;
    const context = probe.getContext('2d') as CanvasRenderingContext2D;
    context.clearRect(0, 0, width, height);
    context.drawImage(canvas, 0, 0, width, height);
    return Array.from(context.getImageData(Math.floor(width / 2), Math.floor(height / 2), 1, 1).data);
}

/**
 * The middle of a box of clear white glass - no specular, no diffuse colour -
 * with nothing behind it, painted by the painter on a page whose background is a
 * dark grey: what the painter lets through is the page's background
 * ('background.ts').
 */
function glass() {
    const { scene } = stage();
    const camera = new THREE.PerspectiveCamera(50, 301 / 203, 0.1, 10);
    camera.position.set(1.5, 1.5, 3);
    camera.lookAt(0, 0, 0);
    const material = new THREE.MeshPhongMaterial({ color: 0xffffff });
    applyFinish(material, 0xffffff, {
        roughness: 1,
        metallic: 0,
        specular: 0,
        ior: 1.5,
        transmission: 1,
    });
    scene.add(new THREE.Mesh(new THREE.BoxGeometry(), material));
    document.body.style.background = 'rgb(30, 30, 30)';
    try {
        const painter = new CanvasPainter();
        painter.setPixelRatio(1);
        painter.setSize(301, 203);
        painter.render(scene, camera);
        return { centre: middleOf(painter.domElement, 301, 203) };
    } finally {
        document.body.style.background = '';
    }
}

/** A box of clear white glass - no specular, no diffuse colour - giving off 'glow' (0xRRGGBB, or none). */
function glassBox(backend: Surface['backend'], glow: number | undefined) {
    const { scene, rig } = stage();
    const camera = new THREE.PerspectiveCamera(50, 301 / 203, 0.1, 10);
    camera.position.set(1.5, 1.5, 3);
    camera.lookAt(0, 0, 0);
    const finish: Finish = {
        roughness: 1,
        metallic: 0,
        specular: 0,
        ior: 1.5,
        transmission: 1,
        ...(glow === undefined ? {} : { emission: { color: glow, strength: 1 } }),
    };
    let material: THREE.Material;
    if (backend === 'webgpu') {
        material = finishedNodeMaterial({ color: 0xffffff }, 0xffffff, finish, 0xffffff, rig);
    } else {
        const phong = new THREE.MeshPhongMaterial({ color: 0xffffff });
        applyFinish(phong, 0xffffff, finish);
        material = phong;
    }
    scene.add(new THREE.Mesh(new THREE.BoxGeometry(), material));
    return { scene, camera };
}

/**
 * The middle of a box of clear glass, with nothing behind it but the pane's
 * background, as a window with no WebGL draws it: plain, and giving off a grey
 * glow. 'unset' is the glowing box drawn as the pane drew before it had a
 * background - WebGPU, cleared to nothing - for the log: three's output pass
 * divides a pixel's colour by its alpha before it tone maps, so what a clear
 * face adds where nothing is behind it, alpha 0, did not reach the screen.
 */
async function glassOnTheSurface(background: [number, number, number], glow: number) {
    const centres: number[][] = [];
    let backend: Surface['backend'] | undefined;
    // A surface of its own for each box: the offscreen surface shows a frame
    // once it has read it back, and until then the one before it - opaque now
    // that it has a background - would pass for the frame waited on.
    for (const giving of [undefined, glow]) {
        const drawn = await withoutWebGL();
        document.body.appendChild(drawn.domElement);
        drawn.setSize(301, 203);
        drawn.setBackground(background);
        backend = drawn.backend;
        const box = glassBox(drawn.backend, giving);
        let centre = [0, 0, 0, 0];
        // Twice past the first frame that shows, which on a new surface is this box's.
        for (let attempt = 0, shown = 0; attempt < 50 && shown < 2; attempt++) {
            drawn.render(box.scene, box.camera);
            await new Promise((resolve) => setTimeout(resolve, 200));
            centre = middleOf(drawn.domElement as HTMLCanvasElement, 301, 203);
            shown += centre[3] === 0 ? 0 : 1;
        }
        centres.push(centre);
        drawn.dispose();
        drawn.domElement.remove();
    }
    let unset: number[] | undefined;
    if (backend === 'webgpu') {
        const renderer = new WEBGPU.WebGPURenderer({
            canvas: document.createElement('canvas'),
        } as never);
        await renderer.init();
        renderer.toneMapping = THREE.NeutralToneMapping;
        const target = new WEBGPU.RenderTarget(301, 203, {
            type: THREE.UnsignedByteType,
            depthBuffer: true,
        });
        renderer.setOutputRenderTarget(target);
        renderer.setClearColor(0x000000, 0);
        const box = glassBox('webgpu', glow);
        renderer.render(box.scene, box.camera);
        unset = Array.from((await renderer.readRenderTargetPixelsAsync(target, 150, 101, 1, 1)) as Uint8Array);
        renderer.dispose();
    }
    return {
        backend,
        plain: centres[0],
        glowing: centres[1],
        unset,
    };
}

/**
 * The Multibody tab's run played in 3D ('simulation3d.ts'): a box that slides
 * two units along X in two seconds, exported by three as the animated glTF a run
 * is drawn as, played by the tab's own player on a stage 200 by 150 pixels.
 * What it said of the run after a while of playing, and after its slider was
 * moved to one second: its length, the time it showed, and that it drew.
 */
async function playRun(): Promise<Record<string, unknown>> {
    const box = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.2, 0.2), new THREE.MeshStandardMaterial({ color: 0xdaa520 }));
    box.name = 'block';
    const scene = new THREE.Scene();
    scene.add(box);
    const track = new THREE.VectorKeyframeTrack('block.position', [0, 2], [-1, 0, 0, 1, 0, 0]);
    const clip = new THREE.AnimationClip('run', 2, [track]);
    const glb = await new Promise<ArrayBuffer>((resolve, reject) =>
        new GLTFExporter().parse(scene, (result) => resolve(result as ArrayBuffer), reject, {
            binary: true,
            animations: [clip],
        }),
    );
    const player = playRun3d(new Uint8Array(glb));
    player.element.style.width = '200px';
    player.element.style.height = '200px';
    player.element.style.display = 'flex';
    player.element.style.flexDirection = 'column';
    const stage = player.element.querySelector('.simulation-3d-stage') as HTMLElement;
    stage.style.flex = '1 1 auto';
    stage.style.height = '150px';
    document.body.appendChild(player.element);
    const slider = player.element.querySelector('.simulation-3d-time') as HTMLInputElement;
    const said = player.element.querySelector('.simulation-time-value') as HTMLElement;
    const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
    for (let tries = 0; tries < 100 && slider.max === ''; tries++) {
        await wait(50);
    }
    const first = said.textContent;
    await wait(700);
    const played = said.textContent;
    slider.value = '1';
    slider.dispatchEvent(new Event('input'));
    const sought = said.textContent;
    slider.dispatchEvent(new Event('change'));
    // The slider at its end: the end, said and posed - not the start again (review G10).
    slider.value = slider.max;
    slider.dispatchEvent(new Event('input'));
    const ended = said.textContent;
    const model = (player as unknown as { model?: THREE.Object3D }).model;
    const endX = model?.getObjectByName('block')?.position.x ?? null;
    slider.dispatchEvent(new Event('change'));
    const canvas = stage.querySelector('canvas');
    const error = player.element.querySelector('.error')?.textContent ?? null;
    // A run drawn from its poses is in its own colours: no scale beside it.
    const side = player.element.querySelector('.simulation-3d-side') as HTMLElement | null;
    const legend = side !== null && !side.hidden && side.querySelector('.cae-legend') !== null;
    player.dispose();
    player.element.remove();
    return {
        max: slider.max,
        first,
        played,
        sought,
        ended,
        endX,
        drew: canvas !== null && canvas.width > 0 && canvas.height > 0,
        error,
        legend,
    };
}

/**
 * Qualification's Multibody tab, in 3D ('stageBodies3d'): three boxes on a ground,
 * as a run's still glTF has them - one body a criterion that does not hold read,
 * one that holds, one neither - and a body whose name three's own names cannot
 * hold. How much of the picture is red and how much green, as it is first
 * coloured and coloured again by another criterion, without another model.
 */
async function stageJudged(): Promise<Record<string, unknown>> {
    const scene = new THREE.Scene();
    const box = (name: string, x: number, size: [number, number, number] = [0.02, 0.02, 0.02], metalness = 0) => {
        const mesh = new THREE.Mesh(
            new THREE.BoxGeometry(...size),
            new THREE.MeshStandardMaterial({ color: 0x4060ff, metalness, roughness: 0.2 }),
        );
        mesh.name = name;
        mesh.position.set(x, size[1] / 2, 0);
        scene.add(mesh);
    };
    box('top', -0.03);
    // Of metal, which is said in the same green.
    box('base/leg.1', 0, undefined, 1);
    box('rest', 0.03);
    box('ground', 0, [2, 0.0002, 2]);
    const glb = await new Promise<ArrayBuffer>((resolve, reject) =>
        new GLTFExporter().parse(scene, (result) => resolve(result as ArrayBuffer), reject, { binary: true }),
    );
    const first = new Map<string, 'holds' | 'fails' | undefined>([
        ['top', 'fails'],
        ['base/leg.1', 'holds'],
        ['rest', undefined],
    ]);
    const stage = stageBodies3d(new Uint8Array(glb), first);
    stage.element.style.cssText = 'position:absolute;left:0;top:0;width:400px;height:300px;display:flex';
    (stage.element.querySelector('.simulation-3d-view') as HTMLElement).style.cssText = 'flex:1 1 auto;display:flex';
    (stage.element.querySelector('.simulation-3d-stage') as HTMLElement).style.cssText =
        'flex:1 1 auto;height:300px;position:relative';
    document.body.appendChild(stage.element);
    const inner = stage as unknown as { dirty: boolean; model?: THREE.Object3D };
    const count = async () => {
        let best = { red: 0, green: 0, picture: '' };
        for (let tries = 0; tries < 40 && best.red + best.green === 0; tries++) {
            // Read in the frame it is drawn in: a still stage draws only what changed.
            inner.dirty = true;
            const now = await new Promise<typeof best>((resolve) =>
                requestAnimationFrame(() =>
                    queueMicrotask(() => {
                        const canvas = stage.element.querySelector('canvas');
                        if (canvas === null || canvas.width === 0) {
                            resolve({ red: 0, green: 0, picture: '' });
                            return;
                        }
                        const copy = document.createElement('canvas');
                        [copy.width, copy.height] = [canvas.width, canvas.height];
                        const context = copy.getContext('2d')!;
                        context.drawImage(canvas, 0, 0);
                        const { data } = context.getImageData(0, 0, copy.width, copy.height);
                        let [red, green] = [0, 0];
                        for (let k = 0; k < data.length; k += 4) {
                            const [r, g, b] = [data[k], data[k + 1], data[k + 2]];
                            red += r > 80 && r > 1.6 * g && r > 1.6 * b ? 1 : 0;
                            green += g > 60 && g > 1.6 * r && g > 1.4 * b ? 1 : 0;
                        }
                        resolve({ red, green, picture: copy.toDataURL('image/png') });
                    }),
                ),
            );
            best = now;
            if (best.red + best.green === 0) {
                await new Promise((resolve) => setTimeout(resolve, 50));
            }
        }
        return best;
    };
    const judged = await count();
    const model = inner.model;
    stage.tint(
        new Map([...first.keys()].map((name) => [name, name === 'base/leg.1' ? ('holds' as const) : undefined])),
    );
    // The frame it is coloured again in, drawn: what is read is that one or a later one.
    await new Promise((resolve) => setTimeout(resolve, 250));
    const singled = await count();
    const bar = stage.element.querySelector('.simulation-3d-bar') as HTMLElement;
    const answer = {
        judged,
        singled,
        sameModel: model !== undefined && inner.model === model,
        bar: !bar.hidden,
        error: stage.element.querySelector('.error')?.textContent ?? null,
    };
    stage.dispose();
    stage.element.remove();
    return answer;
}

/**
 * The 3D stage of a run on a screen of two pixels to one, under the panel's own
 * stylesheet: how large the canvas is shown, beside the stage it is in.
 */
async function stageOnADenseScreen(css: string): Promise<Record<string, unknown>> {
    const sheet = document.createElement('style');
    sheet.textContent = css;
    document.head.appendChild(sheet);
    const ratio = Object.getOwnPropertyDescriptor(window, 'devicePixelRatio');
    Object.defineProperty(window, 'devicePixelRatio', { configurable: true, value: 2 });
    const scene = new THREE.Scene();
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.02, 0.02), new THREE.MeshStandardMaterial());
    mesh.name = 'body';
    scene.add(mesh);
    const glb = await new Promise<ArrayBuffer>((resolve, reject) =>
        new GLTFExporter().parse(scene, (result) => resolve(result as ArrayBuffer), reject, { binary: true }),
    );
    const stage = stageBodies3d(new Uint8Array(glb), new Map([['body', 'holds']]));
    const frame = document.createElement('div');
    frame.style.cssText = 'position:absolute;left:0;top:0;width:400px;height:300px;display:flex';
    frame.appendChild(stage.element);
    document.body.appendChild(frame);
    try {
        const host = stage.element.querySelector('.simulation-3d-stage') as HTMLElement;
        let canvas = host.querySelector('canvas');
        for (let tries = 0; tries < 100 && (canvas === null || canvas.width !== 2 * host.clientWidth); tries++) {
            await new Promise((resolve) => setTimeout(resolve, 50));
            canvas = host.querySelector('canvas');
        }
        return {
            pixels: canvas === null ? null : [canvas.width, canvas.height],
            shown: canvas === null ? null : [canvas.clientWidth, canvas.clientHeight],
            stage: [host.clientWidth, host.clientHeight],
        };
    } finally {
        stage.dispose();
        frame.remove();
        sheet.remove();
        if (ratio === undefined) {
            delete (window as unknown as { devicePixelRatio?: number }).devicePixelRatio;
        } else {
            Object.defineProperty(window, 'devicePixelRatio', ratio);
        }
    }
}

/**
 * Review D11: the 3D stage frames what moves over the whole run, not the ground
 * plane an engine adds. Two 20 mm blocks - one sliding 30 mm, one resting - on a
 * ground two metres across, as a run's glb has them (a body a node with a
 * channel, the ground a node with none), played on a stage 560 by 300 pixels:
 * how many columns and rows the blocks' gold takes, and the picture.
 */
async function playRunFramed(): Promise<Record<string, unknown>> {
    const scene = new THREE.Scene();
    const ground = new THREE.Mesh(new THREE.BoxGeometry(2, 0.002, 2), new THREE.MeshBasicMaterial({ color: 0x707070 }));
    ground.name = 'ground';
    ground.position.set(0, -0.001, 0);
    scene.add(ground);
    const gold = new THREE.MeshBasicMaterial({ color: 0xdaa520 });
    const sliding = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.02, 0.02), gold);
    sliding.name = 'sliding';
    sliding.position.set(-0.4, 0.01, 0.3);
    const resting = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.02, 0.02), gold);
    resting.name = 'resting';
    resting.position.set(-0.36, 0.01, 0.3);
    scene.add(sliding, resting);
    const clip = new THREE.AnimationClip('run', 2, [
        new THREE.VectorKeyframeTrack('sliding.position', [0, 2], [-0.4, 0.01, 0.3, -0.43, 0.01, 0.3]),
        new THREE.VectorKeyframeTrack('resting.position', [0, 2], [-0.36, 0.01, 0.3, -0.36, 0.01, 0.3]),
    ]);
    const glb = await new Promise<ArrayBuffer>((resolve, reject) =>
        new GLTFExporter().parse(scene, (result) => resolve(result as ArrayBuffer), reject, {
            binary: true,
            animations: [clip],
        }),
    );
    const player = playRun3d(new Uint8Array(glb));
    player.element.style.cssText =
        'position:absolute;left:0;top:0;width:560px;height:340px;display:flex;flex-direction:column';
    const stage = player.element.querySelector('.simulation-3d-stage') as HTMLElement;
    stage.style.cssText = 'flex:1 1 auto;height:300px;min-height:0;position:relative';
    document.body.appendChild(player.element);
    const slider = player.element.querySelector('.simulation-3d-time') as HTMLInputElement;
    const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
    for (let tries = 0; tries < 100 && slider.max === ''; tries++) {
        await wait(50);
    }
    // Playing from the start, as a run on the tab does: drawn every frame, so a
    // frame is drawn in each one the picture is read in. A click here paused it
    // (review G1 of the D re-check): a paused stage draws nothing once its
    // controls settle, a WebGL canvas reads back blank outside the frame it was
    // drawn in, and on a loaded machine the reads came after it had settled.
    const playing = (player.element.querySelector('.simulation-3d-play') as HTMLButtonElement).textContent;
    const copy = document.createElement('canvas');
    let pixels = new Uint8ClampedArray();
    const GOLD = [0xda, 0xa5, 0x20];
    const isGold = (k: number) =>
        Math.abs(pixels[k] - GOLD[0]) + Math.abs(pixels[k + 1] - GOLD[1]) + Math.abs(pixels[k + 2] - GOLD[2]) < 60;
    const extent = () => {
        let [left, right, top, bottom] = [Infinity, -Infinity, Infinity, -Infinity];
        for (let k = 0; k < pixels.length; k += 4) {
            if (isGold(k)) {
                const x = (k / 4) % copy.width;
                const y = Math.floor(k / 4 / copy.width);
                [left, right, top, bottom] = [
                    Math.min(left, x),
                    Math.max(right, x),
                    Math.min(top, y),
                    Math.max(bottom, y),
                ];
            }
        }
        return right >= left ? { columns: right - left + 1, rows: bottom - top + 1 } : { columns: 0, rows: 0 };
    };
    let found = { columns: 0, rows: 0 };
    for (let tries = 0; tries < 40 && found.columns === 0; tries++) {
        // The last canvas, as the analysis cases read: where WebGPU draws off the
        // screen, its picture is copied onto a 2D canvas after its own.
        const canvases = [...stage.querySelectorAll('canvas')];
        const drawn = canvases[canvases.length - 1] ?? null;
        if (drawn === null || drawn.width === 0) {
            await wait(50);
            continue;
        }
        copy.width = drawn.width;
        copy.height = drawn.height;
        pixels = await readDrawn(drawn, copy, (read) => {
            pixels = read;
            return extent().columns > 0;
        });
        found = extent();
        if (found.columns === 0) {
            await wait(50);
        }
    }
    const answer = {
        error: player.element.querySelector('.error')?.textContent ?? null,
        playing,
        backend: stage.dataset.backend ?? null,
        width: copy.width,
        height: copy.height,
        ...found,
        picture: copy.toDataURL('image/png'),
    };
    player.dispose();
    player.element.remove();
    return answer;
}

/**
 * Review G1 of the D re-check: the run of 'playRunFramed' as the painter draws
 * it - a window with neither WebGL nor WebGPU, which the whole file under load
 * came to. Framed as the stage frames it (from above and to one side, fitted to
 * what moves) and painted twice: as it was, the ground two metres across sorted
 * over the blocks it is under; and with what stands still and is flat painted
 * first ('paintStillFirst'), as the stage now has the painter do. How many
 * columns and rows the blocks' gold takes each time, and the pictures.
 */
async function paintedRunGround(): Promise<Record<string, unknown>> {
    const material = (color: number) => new THREE.MeshLambertMaterial({ color, side: THREE.FrontSide });
    const ground = new THREE.Mesh(new THREE.BoxGeometry(2, 0.002, 2), material(0x707070));
    ground.name = 'ground';
    ground.position.set(0, -0.001, 0);
    const sliding = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.02, 0.02), material(0xdaa520));
    sliding.name = 'sliding';
    sliding.position.set(-0.4, 0.01, 0.3);
    const resting = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.02, 0.02), material(0xdaa520));
    resting.name = 'resting';
    resting.position.set(-0.36, 0.01, 0.3);
    const clip = new THREE.AnimationClip('run', 2, [
        new THREE.VectorKeyframeTrack('sliding.position', [0, 2], [-0.4, 0.01, 0.3, -0.43, 0.01, 0.3]),
        new THREE.VectorKeyframeTrack('resting.position', [0, 2], [-0.36, 0.01, 0.3, -0.36, 0.01, 0.3]),
    ]);
    const scene = new THREE.Scene();
    scene.add(new THREE.AmbientLight(0xffffff, 0.6 / Math.PI));
    const key = new THREE.DirectionalLight(0xffffff, 1.6 / Math.PI);
    key.position.set(1, 2, 1.5);
    scene.add(key, ground, sliding, resting);
    // Framed as 'RunPlayer3d.frame' frames what moves: the blocks over the run.
    const [width, height] = [560, 300];
    const camera = new THREE.PerspectiveCamera(45, width / height, 0.001, 1000);
    const box = new THREE.Box3().setFromObject(resting).union(new THREE.Box3().setFromObject(sliding));
    box.union(box.clone().translate(new THREE.Vector3(-0.03, 0, 0)));
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const vertical = THREE.MathUtils.degToRad(camera.fov);
    const horizontal = 2 * Math.atan(Math.tan(vertical / 2) * Math.min(1, camera.aspect));
    const distance = (sphere.radius * 1.15) / Math.sin(Math.min(vertical, horizontal) / 2);
    camera.near = Math.max(sphere.radius / 1000, 1e-6);
    camera.far = Math.max(distance + 3, sphere.radius * 100);
    camera.position.copy(sphere.center).addScaledVector(new THREE.Vector3(1, 0.7, 1).normalize(), distance);
    camera.lookAt(sphere.center);
    camera.updateProjectionMatrix();
    scene.updateMatrixWorld(true);

    const paint = () => {
        const painter = new CanvasPainter();
        painter.setPixelRatio(1);
        painter.setSize(width, height);
        painter.background = [32, 32, 32];
        painter.render(scene, camera);
        const context = painter.domElement.getContext('2d');
        const pixels = context?.getImageData(0, 0, width, height).data ?? new Uint8ClampedArray();
        let [left, right, top, bottom] = [Infinity, -Infinity, Infinity, -Infinity];
        for (let k = 0; k < pixels.length; k += 4) {
            // Gold, lit or in shade: red well over blue, green between.
            if (pixels[k] > 80 && pixels[k] > pixels[k + 2] + 60 && pixels[k + 1] > pixels[k + 2] + 20) {
                const x = (k / 4) % width;
                const y = Math.floor(k / 4 / width);
                [left, right] = [Math.min(left, x), Math.max(right, x)];
                [top, bottom] = [Math.min(top, y), Math.max(bottom, y)];
            }
        }
        return {
            columns: right >= left ? right - left + 1 : 0,
            rows: bottom >= top ? bottom - top + 1 : 0,
            picture: painter.domElement.toDataURL('image/png'),
        };
    };
    const before = paint();
    const first = paintStillFirst(scene, [clip]);
    const after = paint();
    return { width, height, first, groundOrder: ground.renderOrder, before, after };
}

/** What a still scene is framed on: a block on a ground a hundred times as wide, and a ground alone. */
function stillFraming(): Record<string, unknown> {
    const scene = new THREE.Scene();
    const ground = new THREE.Mesh(new THREE.BoxGeometry(2, 0, 2), new THREE.MeshBasicMaterial());
    scene.add(ground);
    const alone = stillBox(scene).getSize(new THREE.Vector3()).toArray();
    const block = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.02, 0.02), new THREE.MeshBasicMaterial());
    block.position.set(0.3, 0.01, 0);
    scene.add(block);
    const box = stillBox(scene);
    return { alone, size: box.getSize(new THREE.Vector3()).toArray(), at: box.getCenter(new THREE.Vector3()).toArray() };
}

/** The bytes a base64 string says. */
function fromBase64(text: string): Uint8Array {
    const raw = atob(text);
    const bytes = new Uint8Array(raw.length);
    for (let k = 0; k < raw.length; k++) {
        bytes[k] = raw.charCodeAt(k);
    }
    return bytes;
}

/**
 * How much of a picture is each end of PartCAD's ramp - its low blue
 * (59, 76, 191) and its high red (230, 89, 38) - and the columns and rows what is
 * not the background takes: 'pixels' as RGBA, 'width' a row, the background the
 * colour of its top left corner, where nothing a stage frames reaches.
 */
function rampInk(pixels: Uint8ClampedArray, width: number): Record<string, number> {
    const background = [pixels[0], pixels[1], pixels[2]];
    let [blue, red, left, right, top, bottom] = [0, 0, Infinity, -Infinity, Infinity, -Infinity];
    for (let k = 0; k < pixels.length; k += 4) {
        const [r, g, b] = [pixels[k], pixels[k + 1], pixels[k + 2]];
        if (Math.abs(r - background[0]) + Math.abs(g - background[1]) + Math.abs(b - background[2]) < 30) {
            continue;
        }
        const x = (k / 4) % width;
        const y = Math.floor(k / 4 / width);
        [left, right, top, bottom] = [Math.min(left, x), Math.max(right, x), Math.min(top, y), Math.max(bottom, y)];
        if (b > r + 60 && b > g + 40) {
            blue += 1;
        } else if (r > 150 && r > b + 100 && r > g + 60) {
            red += 1;
        }
    }
    return {
        blue,
        red,
        columns: right >= left ? right - left + 1 : 0,
        rows: bottom >= top ? bottom - top + 1 : 0,
    };
}

/**
 * Stage 9: a run whose plugin hands over a mesh, played by the Multibody tab's
 * 3D player as it plays a poses run - the glTF 'render_run.py' writes of the
 * bending plate (a morph target a frame, its points and its colours on
 * PartCAD's ramp, unlit), handed in as base64. Paused, moved to near its start
 * and to its end, and read each time on a stage 480 by 300 pixels: how much is
 * blue and how much red, what it takes, and the pictures.
 */
async function playMeshRun(glb: string): Promise<Record<string, unknown>> {
    const player = playRun3d(fromBase64(glb));
    player.element.style.cssText =
        'position:absolute;left:0;top:0;width:480px;height:340px;display:flex;flex-direction:column';
    const stage = player.element.querySelector('.simulation-3d-stage') as HTMLElement;
    stage.style.cssText = 'flex:1 1 auto;height:300px;min-height:0;position:relative';
    document.body.appendChild(player.element);
    const slider = player.element.querySelector('.simulation-3d-time') as HTMLInputElement;
    const said = player.element.querySelector('.simulation-time-value') as HTMLElement;
    const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
    for (let tries = 0; tries < 100 && slider.max === ''; tries++) {
        await wait(50);
    }
    const copy = document.createElement('canvas');
    // Read while it draws: moved by the slider - as a reader scrubbing does -
    // and read in the frames after, the slider held there.
    const at = async (time: number) => {
        let found: Record<string, number> = { blue: 0, red: 0, columns: 0, rows: 0 };
        for (let tries = 0; tries < 40 && found.columns === 0; tries++) {
            slider.value = String(time);
            slider.dispatchEvent(new Event('input'));
            // A few frames drawn at that time first: where WebGPU draws off the
            // screen, the picture on the page is a copy made after it.
            await wait(250);
            const canvases = [...stage.querySelectorAll('canvas')];
            const drawn = canvases[canvases.length - 1] ?? null;
            if (drawn === null || drawn.width === 0) {
                await wait(50);
                continue;
            }
            copy.width = drawn.width;
            copy.height = drawn.height;
            const pixels = await readDrawn(
                drawn,
                copy,
                (read) => rampInk(read, copy.width).columns > 0,
                () => slider.dispatchEvent(new Event('input')),
            );
            found = rampInk(pixels, copy.width);
            if (found.columns === 0) {
                await wait(50);
            }
        }
        return { ...found, time: said.textContent, picture: copy.toDataURL('image/png') };
    };
    const length = Number(slider.max);
    const early = await at(length * 0.04);
    const late = await at(length);
    slider.dispatchEvent(new Event('change'));
    // The scale its colours are on, beside the stage (review V8 of stage 9):
    // what it says, and the ramp its bar is drawn in.
    const side = player.element.querySelector('.simulation-3d-side') as HTMLElement | null;
    const texts = (selector: string) =>
        [...(side?.querySelectorAll(selector) ?? [])].map((node) => node.textContent ?? '');
    const strip = side?.querySelector('.cae-legend-bar') as HTMLElement | null | undefined;
    const answer = {
        error: player.element.querySelector('.error')?.textContent ?? null,
        backend: stage.dataset.backend ?? null,
        max: slider.max,
        width: copy.width,
        height: copy.height,
        early,
        late,
        legend: {
            shown: side !== null && !side.hidden,
            rows: texts('.cae-legend-row'),
            ends: [...texts('.cae-legend-low'), ...texts('.cae-legend-high')],
            ramp: strip?.style.background ?? null,
        },
    };
    player.dispose();
    player.element.remove();
    return answer;
}

/**
 * The same glTF as the painter draws it - a window with neither WebGL nor
 * WebGPU - readied as the stage readies a scene for it ('paintable') and with
 * its colours blended as the stage blends them before each picture
 * ('blendMorphColours'), at its first frame and at its last; and, to show what
 * that is for, its last frame without the blending. Framed from above and to
 * one side on what it takes over the run. How much is blue and red each time,
 * and the pictures.
 */
async function paintedMeshRun(glb: string): Promise<Record<string, unknown>> {
    const bytes = fromBase64(glb);
    const gltf = await new Promise<{ scene: THREE.Group; animations: THREE.AnimationClip[] }>((resolve, reject) =>
        new GLTFLoader().parse(
            bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer,
            '',
            resolve,
            reject,
        ),
    );
    paintable(gltf.scene);
    const scene = new THREE.Scene();
    scene.add(new THREE.AmbientLight(0xffffff, 0.6 / Math.PI));
    const key = new THREE.DirectionalLight(0xffffff, 1.6 / Math.PI);
    key.position.set(1, 2, 1.5);
    scene.add(key, gltf.scene);
    const mixer = new THREE.AnimationMixer(gltf.scene);
    let length = 0;
    for (const clip of gltf.animations) {
        mixer.clipAction(clip).play();
        length = Math.max(length, clip.duration);
    }
    const [width, height] = [480, 300];
    const camera = new THREE.PerspectiveCamera(45, width / height, 0.0001, 100);
    // A looped clip's end is its start again: posed just before it, as the stage poses it ('posedTime').
    mixer.setTime(posedTime(length, length));
    const box = new THREE.Box3().setFromObject(gltf.scene);
    mixer.setTime(0);
    box.union(new THREE.Box3().setFromObject(gltf.scene));
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const distance = (sphere.radius * 1.15) / Math.sin(THREE.MathUtils.degToRad(camera.fov) / 2);
    camera.position.copy(sphere.center).addScaledVector(new THREE.Vector3(1, 0.7, 1).normalize(), distance);
    camera.lookAt(sphere.center);
    camera.updateProjectionMatrix();
    const paint = (time: number, blended: boolean) => {
        mixer.setTime(posedTime(time, length));
        if (blended) {
            blendMorphColours(gltf.scene);
        }
        scene.updateMatrixWorld(true);
        const painter = new CanvasPainter();
        painter.setPixelRatio(1);
        painter.setSize(width, height);
        painter.background = [32, 32, 32];
        painter.render(scene, camera);
        const pixels = painter.domElement.getContext('2d')?.getImageData(0, 0, width, height).data;
        return {
            ...rampInk(pixels ?? new Uint8ClampedArray(), width),
            picture: painter.domElement.toDataURL('image/png'),
        };
    };
    const early = paint(0, true);
    const late = paint(length, true);
    // The rest's colours back, as a painter that is not told about the targets has them.
    gltf.scene.traverse((node) => {
        const mesh = node as THREE.Mesh;
        const rest = mesh.userData?.restColours as Float32Array | undefined;
        const colours = mesh.isMesh ? (mesh.geometry.getAttribute('color') as THREE.BufferAttribute) : undefined;
        if (rest !== undefined && colours !== undefined) {
            (colours.array as Float32Array).set(rest);
        }
    });
    const unblended = paint(length, false);
    return { width, height, length, early, late, unblended };
}

/**
 * The Analysis tab's result ('cae.ts') with what it draws on it ('caeMarks.ts'):
 * a beam a hundred millimetres along X, held at one end and pulled down by
 * 100 N at the other as feature_cae's cantilever is, with a warning pinned
 * above its tip - or the same result with no conditions and no pins. Drawn on
 * a pane 700 by 300 pixels, the column beside the model included, and read
 * back as it is drawn: how many pixels are the colour of each kind of mark,
 * and the picture.
 */
/**
 * What a view's canvas shows, copied onto 'copy': read in the frame the view
 * draws in, after it - the view's loop asked for that frame first - and, where
 * that does not show what 'shows' looks for, a frame later.
 *
 * Both, because the two ways the view draws are read back at different times.
 * A WebGL canvas is blank to 'drawImage' once the frame it drew has been shown,
 * so it is read in that frame; a WebGPU surface copies its picture onto a 2D
 * canvas as it lands, after the frame, and the 2D canvas is cleared whenever it
 * is sized, so it is read a frame later. Which one a case gets depends on
 * whether an earlier case took WebGL away: read only one way, a case passed in
 * the module's order and drew nothing run on its own.
 *
 * 'poke', where it is given, tells the view something changed just before each
 * frame is asked for, for a view that draws only then ('simulation3d.ts'): its
 * frame callback was asked for before this one, so it draws in the frame this
 * reads (review W2 of stage 9: a mesh run, paused at a time, was read a frame
 * after the one it was drawn in - blank on WebGL, the backend the Multibody tab
 * gets - and passed only after a case that had left the page on WebGPU).
 */
async function readDrawn(
    drawn: HTMLCanvasElement,
    copy: HTMLCanvasElement,
    shows: (pixels: Uint8ClampedArray) => boolean,
    poke?: () => void,
): Promise<Uint8ClampedArray> {
    let pixels = new Uint8ClampedArray();
    for (let frame = 0; frame < 2; frame++) {
        await new Promise<void>((resolve) => {
            poke?.();
            requestAnimationFrame(() => {
                copy.getContext('2d')?.drawImage(drawn, 0, 0);
                resolve();
            });
        });
        pixels = copy.getContext('2d')?.getImageData(0, 0, copy.width, copy.height).data ?? new Uint8ClampedArray();
        if (shows(pixels)) {
            break;
        }
    }
    return pixels;
}

async function analysisMarks(marked: boolean): Promise<Record<string, unknown>> {
    const beam = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.01, 0.01), new THREE.MeshBasicMaterial({ color: 0x9a9a9a }));
    const scene = new THREE.Scene();
    scene.add(beam);
    const glb = await new Promise<ArrayBuffer>((resolve, reject) =>
        new GLTFExporter().parse(scene, (result) => resolve(result as ArrayBuffer), reject, { binary: true }),
    );
    const host = document.createElement('div');
    host.style.cssText = 'position:absolute;left:0;top:0;width:700px;height:300px;display:flex;flex-direction:column';
    document.body.appendChild(host);
    const result = new CaeResult(host);
    const model = host.querySelector('.cae-model') as HTMLElement;
    model.style.cssText = 'display:flex;flex:1 1 auto;min-height:0;height:300px';
    const stage = host.querySelector('.cae-stage') as HTMLElement;
    stage.style.cssText = 'position:relative;flex:1 1 auto;min-width:0;height:300px';
    const location = (x: number) => [[x, 0, 0], [0, 0, 1], 0];
    result.render({
        object: '//:cantilever',
        analysis: 'fea',
        scenario: 'tip-load',
        extension: 'glb',
        content: new Uint8Array(glb),
        findings: marked ? [{ message: 'The tip moves too far', severity: 'warning', at: [50, 0, 5] }] : [],
        boundary: marked
            ? [
                  { interface_label: 'beam-root', location: location(-50), fix: true, load: 0 },
                  { interface_label: 'beam-tip', location: location(50), fix: false, load: 100 },
              ]
            : [],
    });
    const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
    for (let tries = 0; tries < 100 && stage.querySelector('canvas') === null; tries++) {
        await wait(50);
    }
    await wait(500);
    // Whatever the pane draws with - WebGL, or WebGPU once an earlier case
    // has taken WebGL away (its picture copied onto a 2D canvas as it is
    // drawn) - read in the frame it is drawn in, after the view's own loop has
    // drawn it, until the beam is on it.
    const copy = document.createElement('canvas');
    let pixels = new Uint8ClampedArray();
    const near = (rgb: number[]) => {
        let count = 0;
        for (let k = 0; k < pixels.length; k += 4) {
            if (Math.abs(pixels[k] - rgb[0]) + Math.abs(pixels[k + 1] - rgb[1]) + Math.abs(pixels[k + 2] - rgb[2]) < 60) {
                count += 1;
            }
        }
        return count;
    };
    let drawn: HTMLCanvasElement | null = null;
    for (let tries = 0; tries < 40 && near([0x9a, 0x9a, 0x9a]) === 0; tries++) {
        const canvases = [...stage.querySelectorAll('canvas')];
        drawn = canvases[canvases.length - 1] ?? null;
        if (drawn === null) {
            await wait(50);
            continue;
        }
        result.resize();
        copy.width = drawn.width;
        copy.height = drawn.height;
        pixels = await readDrawn(drawn, copy, (read) => {
            pixels = read;
            return near([0x9a, 0x9a, 0x9a]) > 0;
        });
        await wait(50);
    }
    if (drawn === null) {
        return { error: 'nothing was drawn', side: host.querySelector('.cae-side')?.textContent ?? null };
    }
    const answer = {
        error: null,
        fix: near([0x2f, 0x6f, 0xd6]),
        load: near([0xd6, 0x34, 0x2f]),
        pin: near([0xe0, 0xb0, 0x1e]),
        side: host.querySelector('.cae-side')?.textContent ?? null,
        sideHidden: (host.querySelector('.cae-side') as HTMLElement | null)?.hidden ?? null,
        pinBadge: host.querySelector('.cae-pin')?.textContent ?? null,
        beam: near([0x9a, 0x9a, 0x9a]),
        picture: copy.toDataURL('image/png'),
    };
    host.remove();
    return answer;
}

/** A beam 'length' metres long in 'color', unlit, as a binary glTF. */
async function beamGlb(color: number, length = 0.1): Promise<Uint8Array> {
    const beam = new THREE.Mesh(new THREE.BoxGeometry(length, 0.01, 0.01), new THREE.MeshBasicMaterial({ color }));
    const scene = new THREE.Scene();
    scene.add(beam);
    const glb = await new Promise<ArrayBuffer>((resolve, reject) =>
        new GLTFExporter().parse(scene, (result) => resolve(result as ArrayBuffer), reject, { binary: true }),
    );
    return new Uint8Array(glb);
}

/**
 * The Analysis tab's result coloured again by its controls (B2, 10.2 item 4):
 * a grey beam drawn as the run drew it, then another field chosen beside it -
 * answered with the beam twice as long in red, as 'cae.render -t glb' would
 * colour it - and then "Play" and "Stop". What is read back is what was asked,
 * the pixels of each colour and how wide each beam is drawn: a model coloured
 * again is drawn in place of the first and from where it was looked at, not
 * framed afresh, so the longer beam is drawn longer.
 */
async function analysisRedrawn(): Promise<Record<string, unknown>> {
    const host = document.createElement('div');
    host.style.cssText = 'position:absolute;left:0;top:0;width:700px;height:300px;display:flex;flex-direction:column';
    document.body.appendChild(host);
    const result = new CaeResult(host);
    const model = host.querySelector('.cae-model') as HTMLElement;
    model.style.cssText = 'display:flex;flex:1 1 auto;min-height:0;height:300px';
    const stage = host.querySelector('.cae-stage') as HTMLElement;
    stage.style.cssText = 'position:relative;flex:1 1 auto;min-width:0;height:300px';
    const scalar = (field: string, quantity: string, unit: string) => ({
        field,
        quantity,
        unit,
        kind: 'scalar',
        steps: [],
        more: 0,
    });
    result.render({
        object: '//:cantilever',
        analysis: 'fea',
        scenario: 'tip-load',
        extension: 'glb',
        content: await beamGlb(0x9a9a9a),
        findings: [],
        choices: {
            fields: [scalar('von_mises', 'von Mises stress', 'MPa'), scalar('displacement', 'Displacement', 'mm')],
            deformable: false,
        },
        scale: { field: 'von_mises', range: 'auto', low: 0, high: 250 },
        legend: [{ text: 'Coloured by the run: von Mises stress', role: 'heading' }],
    });
    result.setReads(
        new TypeReads({
            formats: [
                { name: 'glb', type: 'glb', verb: 'render', reads: ['field', 'range', 'deformation', 'step'] },
                { name: 'webm', type: 'webm', verb: 'render', reads: ['field', 'range', 'deformation', 'step'] },
            ],
        }),
    );
    const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
    const copy = document.createElement('canvas');
    let pixels = new Uint8ClampedArray();
    const isNear = (k: number, rgb: number[]) =>
        Math.abs(pixels[k] - rgb[0]) + Math.abs(pixels[k + 1] - rgb[1]) + Math.abs(pixels[k + 2] - rgb[2]) < 60;
    const near = (rgb: number[]) => {
        let count = 0;
        for (let k = 0; k < pixels.length; k += 4) {
            count += isNear(k, rgb) ? 1 : 0;
        }
        return count;
    };
    /** How many columns of the picture hold a pixel of 'rgb'. */
    const width = (rgb: number[]) => {
        let low = Infinity;
        let high = -Infinity;
        for (let k = 0; k < pixels.length; k += 4) {
            if (isNear(k, rgb)) {
                const x = (k / 4) % copy.width;
                low = Math.min(low, x);
                high = Math.max(high, x);
            }
        }
        return high >= low ? high - low + 1 : 0;
    };
    /** Read the canvas in the frame it is drawn in, until 'rgb' is on it. */
    const readUntil = async (rgb: number[]) => {
        for (let tries = 0; tries < 60; tries++) {
            const canvases = [...stage.querySelectorAll('canvas')];
            const drawn = canvases[canvases.length - 1];
            if (drawn === undefined) {
                await wait(50);
                continue;
            }
            result.resize();
            copy.width = drawn.width;
            copy.height = drawn.height;
            pixels = await readDrawn(drawn, copy, (read) => {
                pixels = read;
                return near(rgb) > 0;
            });
            if (near(rgb) > 0) {
                return true;
            }
            await wait(50);
        }
        return false;
    };
    const GREY = [0x9a, 0x9a, 0x9a];
    const RED = [0xd0, 0x20, 0x20];
    if (!(await readUntil(GREY))) {
        host.remove();
        return { error: 'the run was not drawn' };
    }
    const greyWidth = width(GREY);

    const asks: unknown[] = [];
    const longer = await beamGlb(0xd02020, 0.2);
    result.onDraw = (ask) => {
        asks.push(ask);
        setTimeout(() =>
            result.showDrawn(ask, {
                exports: [
                    {
                        stem: 'cantilever.fea.tip-load',
                        files: [{ name: 'cantilever.fea.tip-load.glb', content: longer }],
                        legend: [{ text: 'Coloured again: displacement', role: 'heading' }],
                        bar: { ends: ['0 mm', '0.5 mm'], mark: null, rows: [] },
                    },
                ],
            }),
        );
    };
    const field = host.querySelector('.cae-control-field') as HTMLSelectElement | null;
    const fieldDisabled = field?.disabled ?? null;
    if (field !== null) {
        field.value = 'displacement';
        field.dispatchEvent(new Event('change'));
    }
    const redrawn = await readUntil(RED);
    const answer: Record<string, unknown> = {
        error: null,
        fieldDisabled,
        asks,
        redrawn,
        greyWidth,
        redWidth: width(RED),
        greyAfter: near(GREY),
        side: host.querySelector('.cae-side')?.textContent ?? null,
        picture: copy.toDataURL('image/png'),
    };

    // "Play": a video of it over the model, and "Stop" takes it away.
    result.onDraw = (ask) => {
        asks.push(ask);
        setTimeout(() =>
            result.showDrawn(ask, {
                exports: [{ stem: 'x', files: [{ name: 'x.webm', content: new Uint8Array([0x1a, 0x45, 0xdf, 0xa3]) }] }],
            }),
        );
    };
    const play = host.querySelector('.cae-control-play') as HTMLButtonElement | null;
    play?.click();
    for (let tries = 0; tries < 40 && stage.querySelector('.cae-video') === null; tries++) {
        await wait(25);
    }
    answer.video = stage.querySelector('.cae-video') !== null;
    answer.playSays = play?.textContent ?? null;
    play?.click();
    answer.stopped = stage.querySelector('.cae-video') === null;
    answer.playSaysAfter = play?.textContent ?? null;

    // Played again, then another field chosen: the video was of the choice
    // before, and goes when the model is coloured again.
    play?.click();
    for (let tries = 0; tries < 40 && stage.querySelector('.cae-video') === null; tries++) {
        await wait(25);
    }
    result.onDraw = (ask) =>
        setTimeout(() =>
            result.showDrawn(ask, {
                exports: [{ stem: 'x', files: [{ name: 'x.glb', content: longer }] }],
            }),
        );
    if (field !== null) {
        field.value = 'von_mises';
        field.dispatchEvent(new Event('change'));
    }
    for (let tries = 0; tries < 40 && stage.querySelector('.cae-video') !== null; tries++) {
        await wait(25);
    }
    answer.videoAfterChoice = stage.querySelector('.cae-video') !== null;
    answer.playSaysAfterChoice = play?.textContent ?? null;

    // Review D8: "Play" is "Stop" from the moment it is pressed; another
    // choice made while the video is drawn takes it back, and the video that
    // comes anyway is not played over the newer model; "Stop" pressed before it
    // came takes it back, and it is not played when it comes.
    const held: { ask: CaeDrawAsk }[] = [];
    let stopsAsked = 0;
    result.onDraw = (ask) => held.push({ ask });
    result.onStopDraw = () => {
        stopsAsked += 1;
    };
    const video = { exports: [{ stem: 'x', files: [{ name: 'x.webm', content: new Uint8Array([0x1a, 0x45, 0xdf, 0xa3]) }] }] };
    const glb = { exports: [{ stem: 'x', files: [{ name: 'x.glb', content: longer }] }] };
    play?.click();
    answer.playSaysWhileDrawn = play?.textContent ?? null;
    if (field !== null) {
        field.value = 'displacement';
        field.dispatchEvent(new Event('change'));
    }
    answer.playSaysAfterNewerChoice = play?.textContent ?? null;
    result.showDrawn(held[0].ask, video);
    await wait(100);
    answer.supersededVideoPlayed = stage.querySelector('.cae-video') !== null;
    result.showDrawn(held[1].ask, glb);
    play?.click();
    play?.click();
    answer.stopsAsked = stopsAsked;
    answer.playSaysAfterStop = play?.textContent ?? null;
    result.showDrawn(held[2].ask, video);
    await wait(100);
    answer.stoppedVideoPlayed = stage.querySelector('.cae-video') !== null;
    answer.heldFormats = held.map(({ ask }) => ask.format);
    host.remove();
    return answer;
}

/**
 * Review D9: a section and the controls together. The grey beam is cut by the
 * tab - drawn as the run's own cut, in blue - and a field chosen while it is
 * cut asks 'cae.render' for it with the section and draws what comes back as
 * the cut (green), the controls never disabled; the analysis's own cut that
 * comes after it is not drawn over the choice; another section re-asks the
 * choice cut to that one; and clearing the section asks the choice whole
 * (red), drawn in place of the cut.
 */
async function analysisCut(): Promise<Record<string, unknown>> {
    const host = document.createElement('div');
    host.style.cssText = 'position:absolute;left:0;top:0;width:700px;height:300px;display:flex;flex-direction:column';
    document.body.appendChild(host);
    const result = new CaeResult(host);
    const model = host.querySelector('.cae-model') as HTMLElement;
    model.style.cssText = 'display:flex;flex:1 1 auto;min-height:0;height:300px';
    const stage = host.querySelector('.cae-stage') as HTMLElement;
    stage.style.cssText = 'position:relative;flex:1 1 auto;min-width:0;height:300px';
    const scalar = (field: string, quantity: string, unit: string) => ({
        field,
        quantity,
        unit,
        kind: 'scalar',
        steps: [],
        more: 0,
    });
    result.render({
        object: '//:cantilever',
        analysis: 'fea',
        scenario: 'tip-load',
        extension: 'glb',
        content: await beamGlb(0x9a9a9a),
        findings: [],
        choices: {
            fields: [scalar('von_mises', 'von Mises stress', 'MPa'), scalar('displacement', 'Displacement', 'mm')],
            deformable: true,
        },
        scale: { field: 'von_mises', range: 'auto', low: 0, high: 250 },
        legend: [{ text: 'Coloured by the run: von Mises stress', role: 'heading' }],
    });
    result.setReads(
        new TypeReads({
            formats: [
                {
                    name: 'glb',
                    type: 'glb',
                    verb: 'render',
                    reads: ['field', 'range', 'deformation', 'step'],
                },
                {
                    name: 'webm',
                    type: 'webm',
                    verb: 'render',
                    reads: ['field', 'range', 'deformation', 'step'],
                },
            ],
        }),
    );
    const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
    const copy = document.createElement('canvas');
    let pixels = new Uint8ClampedArray();
    const isNear = (k: number, rgb: number[]) =>
        Math.abs(pixels[k] - rgb[0]) + Math.abs(pixels[k + 1] - rgb[1]) + Math.abs(pixels[k + 2] - rgb[2]) < 60;
    const near = (rgb: number[]) => {
        let count = 0;
        for (let k = 0; k < pixels.length; k += 4) {
            count += isNear(k, rgb) ? 1 : 0;
        }
        return count;
    };
    /** Read the canvas until 'rgb' is on it and 'gone' is not. */
    const readUntil = async (rgb: number[], gone: number[][] = []) => {
        for (let tries = 0; tries < 60; tries++) {
            const canvases = [...stage.querySelectorAll('canvas')];
            const drawn = canvases[canvases.length - 1];
            if (drawn === undefined) {
                await wait(50);
                continue;
            }
            result.resize();
            copy.width = drawn.width;
            copy.height = drawn.height;
            const done = () => near(rgb) > 0 && gone.every((other) => near(other) === 0);
            pixels = await readDrawn(drawn, copy, (read) => {
                pixels = read;
                return done();
            });
            if (done()) {
                return true;
            }
            await wait(50);
        }
        return false;
    };
    const GREY = [0x9a, 0x9a, 0x9a];
    const BLUE = [0x20, 0x50, 0xd0];
    const GREEN = [0x20, 0xb0, 0x40];
    const RED = [0xd0, 0x20, 0x20];
    const answer: Record<string, unknown> = { error: null };
    if (!(await readUntil(GREY))) {
        host.remove();
        return { error: 'the run was not drawn' };
    }
    // The tab's section, and the run's own cut of it.
    const HALF = { x: [0, 5] as [number, number] };
    const blue = await beamGlb(0x2050d0, 0.05);
    result.setSectioned(HALF);
    result.renderCut({
        object: '',
        analysis: 'fea',
        findings: [],
        extension: 'glb',
        content: blue,
    });
    answer.ownCutDrawn = await readUntil(BLUE, [GREY]);
    const field = host.querySelector('.cae-control-field') as HTMLSelectElement | null;
    const deformation = host.querySelector('.cae-control-deformation') as HTMLInputElement | null;
    answer.fieldDisabled = field?.disabled ?? null;
    answer.deformationDisabled = deformation?.disabled ?? null;
    answer.playDisabled = (host.querySelector('.cae-control-play') as HTMLButtonElement | null)?.disabled ?? null;

    const held: CaeDrawAsk[] = [];
    result.onDraw = (ask) => held.push(ask);
    const answered = async (ask: CaeDrawAsk, color: number, length: number) =>
        result.showDrawn(ask, {
            exports: [
                {
                    stem: 'x',
                    files: [{ name: 'x.glb', content: await beamGlb(color, length) }],
                },
            ],
        });
    if (field !== null) {
        field.value = 'displacement';
        field.dispatchEvent(new Event('change'));
    }
    answer.cutAsk = held[0] ?? null;
    await answered(held[0], 0x20b040, 0.05);
    answer.choiceCutDrawn = await readUntil(GREEN, [BLUE, GREY]);
    // The analysis's own cut, after: not over the choice the controls say.
    result.renderCut({
        object: '',
        analysis: 'fea',
        findings: [],
        extension: 'glb',
        content: blue,
    });
    await wait(200);
    answer.ownCutKeptOff = await readUntil(GREEN, [BLUE]);

    // Another section: the choice asked again, cut to that one.
    result.setSectioned({ x: [0, 3] });
    answer.recutAsk = held[1] ?? null;
    // Cleared while that is drawn: the choice asked whole, and the cut that
    // comes for the section before is not drawn.
    result.setSectioned(null);
    result.renderCut(null);
    answer.wholeAsk = held[2] ?? null;
    await answered(held[1], 0x20b040, 0.03);
    await answered(held[2], 0xd02020, 0.1);
    answer.wholeDrawn = await readUntil(RED, [GREEN, BLUE]);
    answer.asks = held.length;
    answer.picture = copy.toDataURL('image/png');
    host.remove();
    return answer;
}

(window as unknown as { analysisMarks: typeof analysisMarks }).analysisMarks = analysisMarks;
(window as unknown as { analysisRedrawn: typeof analysisRedrawn }).analysisRedrawn = analysisRedrawn;
(window as unknown as { analysisCut: typeof analysisCut }).analysisCut = analysisCut;
(window as unknown as { playRun: typeof playRun }).playRun = playRun;
(window as unknown as { playRunFramed: typeof playRunFramed }).playRunFramed = playRunFramed;
(window as unknown as { stageJudged: typeof stageJudged }).stageJudged = stageJudged;
(window as unknown as { stageOnADenseScreen: typeof stageOnADenseScreen }).stageOnADenseScreen = stageOnADenseScreen;
(window as unknown as { paintedRunGround: typeof paintedRunGround }).paintedRunGround = paintedRunGround;
(window as unknown as { stillFraming: typeof stillFraming }).stillFraming = stillFraming;
(window as unknown as { playMeshRun: typeof playMeshRun }).playMeshRun = playMeshRun;
(window as unknown as { paintedMeshRun: typeof paintedMeshRun }).paintedMeshRun = paintedMeshRun;
(window as unknown as { run: typeof run; surface: typeof surface }).run = run;
(window as unknown as { surface: typeof surface }).surface = surface;
(window as unknown as { resizedToItsSize: typeof resizedToItsSize }).resizedToItsSize = resizedToItsSize;
(window as unknown as { glass: typeof glass }).glass = glass;
(window as unknown as { glassOnTheSurface: typeof glassOnTheSurface }).glassOnTheSurface = glassOnTheSurface;
(window as unknown as { pageRgb: typeof pageRgb }).pageRgb = pageRgb;
