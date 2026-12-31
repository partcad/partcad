//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What a 3D pane of the panel draws with: the GPU through WebGL, the GPU through
// WebGPU, or the CPU into a canvas - the first of the three this window can give.
//
// Every pane that draws in 3D asks here rather than building a renderer of its
// own: the 3D view ('scene.ts') and the model an analysis produced ('cae.ts').
// A pane that built a 'THREE.WebGLRenderer' itself was a pane that drew nothing
// in a window with no WebGL, however well the one beside it coped.
//
// WebGL is the ordinary case and the one everything here was written for. Its
// constructor throws when there is no context - in a virtual machine, over a
// remote desktop, on a Linux box whose GPU process failed - and a pane used to
// end there. Now it goes on to the next:
//
//   * WebGPU, through three's 'WebGPURenderer', where the window has an adapter
//     to give it - a GPU that WebGL could not use but WebGPU can, or Chromium's
//     software fallback adapter. The same scene, lit the same way. Its build of
//     three shares this one's core ('three.core.js'), so the meshes and
//     materials a pane makes are the ones it draws. Loaded only when it is
//     needed, and given up on - for the canvas - if it does not start. On a
//     window that cannot present a WebGPU canvas - the software adapter cannot
//     - it draws off the screen and copies each frame onto a 2D canvas
//     ('offscreenSurface').
//   * The canvas painter ('painter.ts'): the scene projected on the CPU and its
//     triangles filled far to near, flat-shaded. No GPU at all, and slower for
//     it - so a big model is drawn as boxes while the camera is being moved
//     ('boxesOf').
//
// Whichever it is, a pane draws only when something changed, not every frame:
// a frame is the whole model again on the GPU as much as on the CPU.
//
// A backend that failed once is not asked again by the next pane: the answer
// does not change while the window is open, and asking again would put the same
// failure in the log once per analysis.
//
// WebGL may also stop working while a pane is open - the GPU process crashes, and
// Chromium stops using the graphics card - and what a browser shows of such a
// canvas is the icon of a broken page. So a WebGL surface says when its context is
// gone for good ('contextLoss.ts') and hands the pane the canvas painter to go on
// with ('Surface.onReplaced'), and an error says so once. The painter and not
// WebGPU: it needs nothing of what has just crashed, and it is there at once.
//
// And whichever it is, a pane draws its background into the frame, opaque
// ('setBackground'): the colour 'look.ts' resolves, rather than a transparent
// canvas the browser lays over the editor. Each backend has to be told it its own
// way, because each writes the colour it is given through a different part of
// the pipeline - see 'setBackground'.
//

import * as THREE from 'three';
import type { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

import { DEFAULT_COLOR } from './appearance';
import { Rgb, pageRgb, panelBackground } from './background';
import { reportMessage } from './banners';
import { ContextWatch } from './contextLoss';
import { el } from './dom';
import { noWebGL, reportError } from './host';
import { Look, LookSettings, SceneLook, linearOf, resolveLook, untoneMapped } from './look';
import { CanvasPainter } from './painter';
import { copyPixels } from './readback';

export type Backend = 'webgl' | 'webgpu' | 'software';

export interface Surface {
    readonly backend: Backend;
    /**
     * Drawn by the CPU rather than a graphics card: the canvas painter, and WebGPU
     * on Chromium's software adapter. A pane says so, and leaves the model still
     * until it is turned (see 'softwareNotice').
     */
    readonly onCpu?: boolean;
    /** Drawn off the screen and copied onto it, a frame at a time (see 'offscreenSurface'). */
    readonly readsBack?: boolean;
    readonly domElement: HTMLElement;
    setSize(width: number, height: number): void;
    render(scene: THREE.Scene, camera: THREE.Camera): void;
    /** Call back every frame, through the backend's own loop; the callback decides whether to draw. */
    setAnimationLoop?(callback: (() => void) | null): void;
    /** What the performance readout reports, where the backend counts it. */
    readonly info?: { render: { calls: number; triangles: number }; memory: { geometries: number; textures: number } };
    /** Give the context back. A browser keeps a handful of GPU contexts and drops the oldest past that. */
    dispose(): void;
    /**
     * Clip everything drawn to the side each plane's normal points to, or stop
     * (none): the renderer's own planes, which only WebGL has - all but the
     * scene's children marked UNCLIPPED. WebGPU clips by a group in the scene
     * instead, and the painter does not clip at all.
     */
    setClippingPlanes?(planes: THREE.Plane[]): void;
    /**
     * Draw every frame against 'rgb' (sRGB bytes), opaque, as it is on the
     * screen: what is behind the model is then part of the frame, not of the
     * page, and a see-through face adds its light to it on every backend.
     */
    setBackground(rgb: Rgb): void;
    /**
     * Have 'handler' told, once, of what to draw with instead when this surface
     * can draw no more: a WebGL context that is gone for good. The pane puts it
     * in this one's place ('replaceSurface') and draws again.
     */
    onReplaced?(handler: (next: Surface) => void): void;
}

/** What the user set the panes' look to, as the extension host last said ('partcad.viewer.*'). */
export function lookSettings(): LookSettings | undefined {
    return (window as unknown as { partcadConfig?: { viewer?: { look?: LookSettings } } }).partcadConfig?.viewer?.look;
}

/** What PartCAD's configuration says of the look, as the latest show carried it ('configuredLook'). */
let configuredLook: SceneLook | undefined;

/**
 * Take what PartCAD's configuration says of the look, as a show carried it
 * (undefined for nothing): it is about every pane, not about the object, so it
 * is kept for all of them until a show says otherwise. Whether it changed, so
 * that the caller can have every pane look again.
 */
export function setConfiguredLook(look: SceneLook | undefined): boolean {
    const changed = JSON.stringify(look ?? null) !== JSON.stringify(configuredLook ?? null);
    configuredLook = look;
    return changed;
}

/**
 * How a pane sees what it shows: 'scene' (what a scene says, or undefined for
 * anything else) over the user's settings over PartCAD's configuration over
 * PartCAD's defaults ('look.ts'), read with the page's own colours and its own
 * reading of CSS. A setting it cannot read is said on the console, once per
 * reading.
 */
export function lookOf(scene: SceneLook | undefined): Look {
    return resolveLook(
        scene,
        lookSettings(),
        panelBackground,
        pageRgb,
        (message) => console.warn(`[Digital Thread] ${message}`),
        configuredLook,
    );
}

/** Why there is no WebGL, in three's words, for the notice that says so. */
let noWebGLReason: string | undefined;

/** The backends that failed in this window, which the next pane does not try again. */
const failed = new Set<Backend>();

/** What a pane wants of its surface beyond a picture. */
export interface SurfaceOptions {
    /**
     * How a GPU maps light to the screen. The 3D view's studio wants a filmic
     * curve; an analysis result, whose colours are the answer, wants none. The
     * painter has no such curve whichever is asked for.
     */
    toneMapping?: THREE.ToneMapping;
}

/**
 * Why this window has no WebGL 2, or undefined when it has.
 *
 * Asked of a throwaway canvas before three is, because three says so on the
 * console - three 'console.error' lines for a window that merely has no GPU -
 * and then throws, which is the case this file exists to handle quietly. A
 * console error is what a broken pane looks like (and what the IDE's end to end
 * test fails on), so a missing GPU must not produce one. The browser's own
 * reason, when it gives one, is what the notice's tooltip quotes.
 */
function webglUnavailable(): string | undefined {
    const canvas = document.createElement('canvas');
    let reason: string | undefined;
    canvas.addEventListener(
        'webglcontextcreationerror',
        (event) => {
            reason = (event as WebGLContextEvent).statusMessage || reason;
        },
        { once: true },
    );
    let context: WebGL2RenderingContext | null = null;
    try {
        context = canvas.getContext('webgl2');
    } catch (error: unknown) {
        return error instanceof Error ? error.message : String(error);
    }
    if (context === null) {
        return reason || 'WebGL 2 is not available in this window';
    }
    // Given back at once: a window has a small budget of live contexts.
    context.getExtension('WEBGL_lose_context')?.loseContext();
    return undefined;
}

/** Whether the user was told that WebGL stopped working, which every pane open then finds out for itself. */
let lossSaid = false;

/**
 * Give up on the GPU in this window, for 'reason': say so, and what to draw 'what'
 * with from here on.
 *
 * No pane opened later tries WebGL again - it would be drawn with what has just
 * crashed - nor WebGPU, which is drawn by the same process.
 */
function withoutGpu(what: string, reason: string): Surface {
    noWebGLReason = reason;
    failed.add('webgl');
    failed.add('webgpu');
    reportError(`${what} lost WebGL, and draws without the GPU: ${reason}`);
    if (!lossSaid) {
        lossSaid = true;
        reportMessage({
            level: 'error',
            title: 'VS Code stopped drawing with the graphics card',
            text:
                'The 3D models are now drawn without it, which is slower and less detailed. ' +
                'To use the graphics card again, close every VS Code window and start VS Code again.',
            details: [reason],
        });
    }
    return softwareSurface();
}

function webglSurface(what: string, options: SurfaceOptions): Surface | undefined {
    const unavailable = webglUnavailable();
    if (unavailable !== undefined) {
        noWebGLReason = unavailable;
        return undefined;
    }
    let renderer: THREE.WebGLRenderer;
    try {
        renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch (error: unknown) {
        noWebGLReason = error instanceof Error ? error.message : String(error);
        return undefined;
    }
    renderer.setPixelRatio(window.devicePixelRatio);
    // Transparent until the pane says what to draw against ('setBackground').
    renderer.setClearColor(0x000000, 0);
    renderer.toneMapping = options.toneMapping ?? THREE.NoToneMapping;
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    let clipping: THREE.Plane[] = [];
    let replaced: ((next: Surface) => void) | undefined;
    const watch = new ContextWatch((reason) => replaced?.(withoutGpu(what, reason)));
    // Three asks for the context back itself ('preventDefault'), and sets itself
    // up again when it is given.
    const onLost = (event: Event) =>
        watch.lost((event as WebGLContextEvent).statusMessage || 'the WebGL context was lost');
    const onRestored = () => watch.restored();
    renderer.domElement.addEventListener('webglcontextlost', onLost);
    renderer.domElement.addEventListener('webglcontextrestored', onRestored);
    renderer.debug.onShaderError = (gl, program, vertex, fragment) => {
        const log = [
            gl.getProgramInfoLog(program),
            gl.getShaderInfoLog(vertex as WebGLShader),
            gl.getShaderInfoLog(fragment as WebGLShader),
        ]
            .map((text) => text?.trim())
            .filter(Boolean)
            .join('; ');
        watch.lost(`a WebGL shader could not be used: ${log || 'the graphics driver did not say why'}`);
    };
    return {
        backend: 'webgl',
        domElement: renderer.domElement,
        setSize: (width, height) => renderer.setSize(width, height, false),
        render: (scene, camera) => renderClipped(renderer, scene, camera, clipping),
        setAnimationLoop: (callback) => renderer.setAnimationLoop(callback),
        info: renderer.info,
        dispose: () => {
            watch.dispose();
            renderer.domElement.removeEventListener('webglcontextlost', onLost);
            renderer.domElement.removeEventListener('webglcontextrestored', onRestored);
            renderer.setAnimationLoop(null);
            renderer.dispose();
        },
        onReplaced: (handler) => {
            replaced = handler;
        },
        setClippingPlanes: (planes) => {
            clipping = planes;
        },
        // WebGL writes a clear colour as it is, in the canvas's colour space and
        // untouched by tone mapping, which it applies in each material's shader.
        setBackground: (rgb) => renderer.setClearColor(new THREE.Color(`rgb(${rgb.join(', ')})`), 1),
    };
}

/**
 * Whether 'object', a child of a scene, is drawn whole while the rest is clipped:
 * the grid and the axes, which a section cuts the model but not them.
 */
export const UNCLIPPED = 'unclipped';

/**
 * Draw 'scene' with WebGL clipped by 'planes': the renderer's planes clip all it
 * draws, so the scene's children marked UNCLIPPED are drawn after the rest, in a
 * second pass with no planes over the same depth - hidden by the model where it
 * is in front of them, but not cut by the section.
 */
function renderClipped(
    renderer: THREE.WebGLRenderer,
    scene: THREE.Scene,
    camera: THREE.Camera,
    planes: THREE.Plane[],
): void {
    const whole =
        planes.length === 0
            ? []
            : scene.children.filter((child) => child.visible && child.userData[UNCLIPPED] === true);
    renderer.clippingPlanes = planes;
    if (whole.length === 0) {
        renderer.render(scene, camera);
        return;
    }
    // Lights stay on in both passes, so that the lit materials keep their programs.
    const rest = scene.children.filter(
        (child) => child.visible && !whole.includes(child) && !(child as THREE.Light).isLight,
    );
    const autoClear = renderer.autoClear;
    try {
        whole.forEach((child) => (child.visible = false));
        renderer.render(scene, camera);
        whole.forEach((child) => (child.visible = true));
        rest.forEach((child) => (child.visible = false));
        renderer.clippingPlanes = [];
        renderer.autoClear = false;
        renderer.render(scene, camera);
    } finally {
        whole.forEach((child) => (child.visible = true));
        rest.forEach((child) => (child.visible = true));
        renderer.autoClear = autoClear;
    }
}

/**
 * Clear a WebGPU renderer's frames with 'rgb', so that it comes out as 'rgb'.
 *
 * three's WebGPU renderer draws into a frame of linear light and only then
 * tone maps it and writes it in sRGB, in one pass over the whole frame - the
 * colour it was cleared with included, which WebGL leaves alone. So it is
 * cleared with what that pass turns into 'rgb' ('untoneMapped'), not with 'rgb'.
 */
function clearWebGPU(renderer: WebGPURenderer, rgb: Rgb): void {
    const linear = linearOf(rgb);
    const cleared =
        renderer.toneMapping === THREE.NeutralToneMapping ? untoneMapped(linear, renderer.toneMappingExposure) : linear;
    renderer.setClearColor(new THREE.Color().setRGB(...cleared, THREE.LinearSRGBColorSpace), 1);
}

/**
 * A group three's WebGPU renderer clips what it holds by: what a view puts its
 * model in, so that a section slider being moved can clip it on every GPU.
 *
 * Three's 'ClippingGroup' is in its WebGPU build only, which this file cannot
 * import (see 'finishNode.ts'), and the renderer knows one by what it says it is
 * - 'isClippingGroup', and the four fields below - so a group saying so is one.
 * WebGL ignores all of it and clips by the renderer's own planes instead
 * ('Surface.setClippingPlanes'); the painter clips nothing.
 */
export class ClippingGroup extends THREE.Group {
    public readonly isClippingGroup = true;
    public enabled = false;
    public clippingPlanes: THREE.Plane[] = [];
    public clipIntersection = false;
    public clipShadows = false;
}

/** Whether a WebGPU renderer has drawn the probe in this window, which then need not be drawn again. */
let webgpuProven = false;

/** What three's WebGPU build is, as far as this file needs it. */
type WebGPUModule = typeof import('three/webgpu');
type WebGPURenderer = InstanceType<WebGPUModule['WebGPURenderer']>;

/** The part of a 'GPUDevice' used here; the WebGPU types are not in this compilation's lib. */
interface Device {
    pushErrorScope(filter: 'validation'): void;
    popErrorScope(): Promise<{ message: string } | null>;
    readonly lost: Promise<{ message: string }>;
}

/**
 * Keep a lost device from being reported as a crash, and say whether it was lost.
 *
 * three pushes an error scope around every pipeline it builds and pops it with a
 * '.then()' and no '.catch()'. A device that is lost - which is how a window
 * whose GPU process cannot present a WebGPU canvas answers the first frame -
 * rejects every scope still open, and each rejection reached the window's trap
 * ('host.ts') as "The Digital Thread hit an error", written over a view that had
 * already gone on to draw without the GPU. So on a device this file made, a
 * scope that cannot be popped because the device is gone has nothing to report
 * but that, which the returned function then says.
 */
function watchDevice(device: Device): () => string | undefined {
    let lost: string | undefined;
    void device.lost.then((info) => {
        lost ??= info.message || 'the WebGPU device was lost';
    });
    const pop = device.popErrorScope.bind(device);
    device.popErrorScope = () =>
        pop().catch((error: unknown) => {
            lost ??= String(error);
            return null;
        });
    return () => lost;
}

/**
 * Draw, once and out of sight, what the panes draw: every kind of material they
 * make - a see-through one among them, which is how a part stating "#RRGGBBAA" is
 * drawn - lines, and every kind of light, the room's light probe included.
 *
 * An adapter and a renderer that initialised do not make a renderer that draws.
 * three's WebGPU build is written against the specification as it is now, and a
 * Chromium older than a change to it rejects what three sends - three (since r185) names a
 * texture view's swizzle as a string, which a Chromium that still took it as a
 * dictionary refuses with a 'TypeError' from every 'createView'. That fails on
 * the first frame and every frame after, and a 3D view that accepted WebGPU on
 * the strength of 'init()' drew nothing and filled the log. So a renderer is
 * accepted only once it has drawn this - with whatever the GPU validates
 * asynchronously caught as well - and the next of the three is used otherwise.
 */
async function probe(renderer: WebGPURenderer, device: Device, lost: () => string | undefined): Promise<void> {
    device.pushErrorScope('validation');
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(50, 1, 0.1, 10);
    camera.position.set(0, 0, 3);
    const box = new THREE.BoxGeometry();
    box.setAttribute('color', new THREE.BufferAttribute(new Float32Array(box.getAttribute('position').count * 3), 3));
    const materials: THREE.Material[] = [
        new THREE.MeshPhongMaterial({ side: THREE.DoubleSide }),
        new THREE.MeshPhongMaterial({ transparent: true, opacity: 0.5 }),
        new THREE.MeshLambertMaterial({ vertexColors: true }),
        new THREE.MeshStandardMaterial(),
        new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.5 }),
    ];
    const lines = new THREE.LineBasicMaterial({ vertexColors: true });
    const axes = new THREE.AxesHelper();
    axes.material = lines;
    scene.add(...materials.map((material) => new THREE.Mesh(box, material)), axes);
    scene.add(
        new THREE.AmbientLight(),
        new THREE.DirectionalLight(),
        new THREE.HemisphereLight(),
        new THREE.PointLight(),
        new THREE.SpotLight(),
        new THREE.LightProbe(),
    );
    try {
        renderer.render(scene, camera);
    } finally {
        box.dispose();
        axes.geometry.dispose();
        lines.dispose();
        materials.forEach((material) => material.dispose());
    }
    const error = await device.popErrorScope();
    if (error) {
        throw new Error(error.message);
    }
    const reason = lost();
    if (reason !== undefined) {
        throw new Error(reason);
    }
}

/** A WebGPU renderer, started and set up as every pane draws; with the device under it, watched. */
interface Started {
    renderer: WebGPURenderer;
    device: Device;
    lost: () => string | undefined;
}

async function startWebGPU(webgpu: WebGPUModule, options: SurfaceOptions): Promise<Started> {
    const renderer = new webgpu.WebGPURenderer({ antialias: true, alpha: true });
    try {
        await renderer.init();
    } catch (error: unknown) {
        renderer.dispose();
        throw error;
    }
    const device = (renderer.backend as unknown as { device: Device }).device;
    const lost = watchDevice(device);
    renderer.setPixelRatio(window.devicePixelRatio);
    renderer.setClearColor(0x000000, 0);
    renderer.toneMapping = options.toneMapping ?? THREE.NoToneMapping;
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    return { renderer, device, lost };
}

/** Whether 'adapter' is the CPU's - SwiftShader - rather than a graphics card's. */
function onTheCpu(adapter: unknown): boolean {
    const info = (adapter as { info?: Record<string, unknown>; isFallbackAdapter?: boolean }).info ?? {};
    if (info.isFallbackAdapter === true || (adapter as { isFallbackAdapter?: boolean }).isFallbackAdapter === true) {
        return true;
    }
    return /swiftshader/i.test(`${info.architecture ?? ''} ${info.description ?? ''} ${info.device ?? ''}`);
}

async function webgpuSurface(what: string, options: SurfaceOptions): Promise<Surface | undefined> {
    const gpu = (navigator as Navigator & { gpu?: { requestAdapter(options?: object): Promise<unknown> } }).gpu;
    if (gpu === undefined) {
        return undefined;
    }
    let started: Started | undefined;
    let adapter: unknown;
    try {
        // Asked before three is: 'WebGPURenderer' falls back to WebGL 2 by itself
        // when there is no adapter, and there is no WebGL here - so a renderer it
        // made would fail later rather than now.
        adapter = (await gpu.requestAdapter()) ?? (await gpu.requestAdapter({ forceFallbackAdapter: true }));
        if (!adapter) {
            return undefined;
        }
        const WEBGPU = await import(/* webpackMode: "eager" */ 'three/webgpu');
        started = await startWebGPU(WEBGPU, options);
        try {
            if (!webgpuProven) {
                await probe(started.renderer, started.device, started.lost);
                webgpuProven = true;
            }
        } catch (error: unknown) {
            // A device lost on its first frame to the screen is a window that
            // cannot present a WebGPU canvas - Chromium's software adapter does
            // that, in a virtual machine or over a remote desktop - and not one
            // that cannot draw: it is asked again, to draw off the screen.
            if (started.lost() === undefined || offscreenRefused) {
                throw error;
            }
            started.renderer.dispose();
            started = undefined;
            const offscreen = await offscreenSurface(WEBGPU, what, options, onTheCpu(adapter));
            if (offscreen !== undefined) {
                return offscreen;
            }
            throw error;
        }
        const gpuRenderer = started.renderer;
        // Proven is not promised: a frame that throws after all is said once,
        // not sixty times a second for as long as the panel is open.
        let broken = false;
        return {
            backend: 'webgpu',
            domElement: gpuRenderer.domElement,
            setSize: (width, height) => gpuRenderer.setSize(width, height, false),
            render: (scene, camera) => {
                if (broken) {
                    return;
                }
                try {
                    gpuRenderer.render(scene, camera);
                } catch (error: unknown) {
                    broken = true;
                    reportError(`${what} stopped drawing with WebGPU: ${error}`);
                }
            },
            setAnimationLoop: (callback) => void gpuRenderer.setAnimationLoop(callback),
            info: gpuRenderer.info as unknown as Surface['info'],
            dispose: () => {
                void gpuRenderer.setAnimationLoop(null);
                gpuRenderer.dispose();
            },
            setBackground: (rgb) => clearWebGPU(gpuRenderer, rgb),
        };
    } catch (error: unknown) {
        // Reported, and not fatal: the canvas is still there to draw with.
        started?.renderer.dispose();
        reportError(`${what} could not use WebGPU, and draws without the GPU: ${error}`);
        return undefined;
    }
}

/** Whether drawing off the screen failed in this window, which the next pane then does not try. */
let offscreenRefused = false;

/**
 * WebGPU that draws, on a window that cannot show what it draws: each frame drawn
 * into a texture and copied into a 2D canvas.
 *
 * Chromium's software adapter - SwiftShader, which is what a window with no GPU
 * WebGL can use has for WebGPU - draws into a texture as well as any GPU does,
 * and loses its device the moment a canvas asks it for a frame to present,
 * attached to the page or not. Rather than give such a window the canvas
 * painter, which is flat-shaded and draws no image and no reflection, it is
 * drawn by the same renderer as on a GPU: into a render target that three
 * treats as the screen ('setOutputRenderTarget', so that tone mapping and the
 * colour space are applied as they are to a canvas), read back, and put into a
 * 2D canvas. One frame is read back at a time; a frame asked for meanwhile is
 * drawn when that one is in, with whatever is on the stage by then.
 *
 * The readback is what a frame costs over a GPU's, which is why 'onCpu' - the
 * adapter is the CPU's - marks the surface as drawn on the CPU, as the painter
 * is: the pane says so, and does not turn the model on its own.
 */
async function offscreenSurface(
    webgpu: WebGPUModule,
    what: string,
    options: SurfaceOptions,
    onCpu: boolean,
): Promise<Surface | undefined> {
    let started: Started | undefined;
    try {
        started = await startWebGPU(webgpu, options);
        const renderer = started.renderer;
        // One target for the life of the surface, resized with the canvas: three
        // keeps what it set up for the first output target it draws into, and
        // a second one set in its place is never drawn into.
        const target = new webgpu.RenderTarget(1, 1, { type: THREE.UnsignedByteType, depthBuffer: true });
        renderer.setOutputRenderTarget(target);
        await probe(renderer, started.device, started.lost);
        const canvas = document.createElement('canvas');
        const context = canvas.getContext('2d') as CanvasRenderingContext2D;
        let image: ImageData | undefined;
        let broken = false;
        let drawing = false;
        let next: [THREE.Scene, THREE.Camera] | undefined;

        const draw = async (scene: THREE.Scene, camera: THREE.Camera): Promise<void> => {
            const width = canvas.width;
            const height = canvas.height;
            if (target.width !== width || target.height !== height) {
                target.setSize(width, height);
            }
            renderer.render(scene, camera);
            const pixels = (await renderer.readRenderTargetPixelsAsync(target, 0, 0, width, height)) as Uint8Array;
            if (canvas.width !== width || canvas.height !== height) {
                // Resized while it was read: the next frame is the one to show.
                return;
            }
            if (image === undefined || image.width !== width || image.height !== height) {
                image = context.createImageData(width, height);
            }
            copyPixels(pixels, width, height, image.data);
            context.putImageData(image, 0, 0);
        };

        const render = (scene: THREE.Scene, camera: THREE.Camera): void => {
            if (broken) {
                return;
            }
            if (drawing) {
                next = [scene, camera];
                return;
            }
            drawing = true;
            draw(scene, camera)
                .catch((error: unknown) => {
                    broken = true;
                    reportError(`${what} stopped drawing with WebGPU: ${started?.lost() ?? error}`);
                })
                .finally(() => {
                    drawing = false;
                    const waiting = next;
                    next = undefined;
                    if (waiting !== undefined) {
                        render(...waiting);
                    }
                });
        };

        return {
            backend: 'webgpu',
            onCpu,
            readsBack: true,
            domElement: canvas,
            setSize: (width, height) => {
                const ratio = window.devicePixelRatio;
                const wide = Math.max(1, Math.round(width * ratio));
                const high = Math.max(1, Math.round(height * ratio));
                // Only where it changed: setting a canvas's size clears it even
                // to the size it had, and a frame here is a readback away - the
                // picture went blank on every resize that changed nothing, until
                // the next frame was read back, and for good where nothing asked
                // for one (review D6).
                if (canvas.width !== wide || canvas.height !== high) {
                    canvas.width = wide;
                    canvas.height = high;
                }
                renderer.setSize(width, height, false);
            },
            render,
            info: renderer.info as unknown as Surface['info'],
            dispose: () => {
                broken = true;
                target.dispose();
                renderer.dispose();
            },
            setBackground: (rgb) => clearWebGPU(renderer, rgb),
        };
    } catch (error: unknown) {
        offscreenRefused = true;
        started?.renderer.dispose();
        reportError(`${what} could not draw with WebGPU off the screen either: ${started?.lost() ?? error}`);
        return undefined;
    }
}

function softwareSurface(): Surface {
    const painter = new CanvasPainter();
    painter.setPixelRatio(window.devicePixelRatio);
    return {
        backend: 'software',
        onCpu: true,
        domElement: painter.domElement,
        setSize: (width, height) => painter.setSize(width, height),
        render: (scene, camera) => painter.render(scene, camera),
        dispose: () => undefined,
        setBackground: (rgb) => {
            painter.background = rgb;
        },
    };
}

/**
 * The first of WebGL, WebGPU and the canvas painter this window can give.
 *
 * 'what' names the pane, for the log lines that say WebGPU would not start, or
 * that WebGL stopped working.
 */
export async function createSurface(what: string, options: SurfaceOptions = {}): Promise<Surface> {
    if (!failed.has('webgl')) {
        const surface = webglSurface(what, options);
        if (surface !== undefined) {
            return surface;
        }
        failed.add('webgl');
    }
    if (!failed.has('webgpu')) {
        const surface = await webgpuSurface(what, options);
        if (surface !== undefined) {
            return surface;
        }
        failed.add('webgpu');
    }
    return softwareSurface();
}

/**
 * Put 'next' in the place of 'surface' on the page, under the same 'controls', and
 * end 'surface' (see 'Surface.onReplaced').
 *
 * A canvas that had a WebGL context cannot be given a 2D one, so it is another
 * element: what the pane itself listens for on it, it listens for again.
 */
export function replaceSurface(surface: Surface, next: Surface, controls: OrbitControls | undefined): void {
    next.domElement.className = surface.domElement.className;
    // Let go of first, so that a drag under way does not go on with a canvas that is
    // gone. The controls then hear nothing of the pointer let go of, so its 'end' is
    // sent here: what a pane holds back while it is dragged is not held back for good.
    controls?.disconnect();
    controls?.dispatchEvent({ type: 'end' });
    surface.domElement.replaceWith(next.domElement);
    controls?.connect(next.domElement);
    surface.dispose();
}

/**
 * The note in the corner of a pane drawn without a GPU.
 *
 * Said, small and out of the way: the pane works, and the reader should know
 * why it is flat-shaded and slower than it could be - and how to have the GPU
 * back, which is the advice a pane used to give instead of a picture. Placed by
 * '.software-notice', so its parent has to be positioned.
 */
export function softwareNotice(): HTMLElement {
    const notice = el('div', 'software-notice', 'Drawn without a graphics card');
    notice.title = noWebGL(noWebGLReason ?? 'WebGL is not available');
    return notice;
}

/**
 * How many triangles the software renderer draws while the camera is moving.
 *
 * Above it, a frame is long enough that a drag stutters, so while one lasts the
 * model is drawn as the outline of each of its pieces' boxes - which says where
 * everything is and moves at once - and in full again when it is let go.
 */
export const SOFTWARE_TRIANGLE_BUDGET = 60000;

export function trianglesOf(object: THREE.Object3D): number {
    let count = 0;
    object.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (!mesh.isMesh || mesh.geometry === undefined) {
            return;
        }
        const geometry = mesh.geometry as THREE.BufferGeometry;
        const vertices = geometry.index?.count ?? geometry.getAttribute('position')?.count ?? 0;
        count += vertices / 3;
    });
    return count;
}

/**
 * A box per mesh of 'object', where each one is now, in a hidden group.
 *
 * What a big model is drawn as by the painter while the camera moves. The group
 * is meant to be added to the scene itself, not under 'object', and is placed in
 * world coordinates; 'disposeBoxes' frees it.
 *
 * Every box is drawn in 'color' when one is given, and otherwise in the colour of
 * the mesh it stands for - so that a red part moved about is a red box, and one
 * whose material has no colour to give is a box of the default one.
 */
export function boxesOf(object: THREE.Object3D, color?: THREE.ColorRepresentation): THREE.Group {
    object.updateMatrixWorld(true);
    const boxes = new THREE.Group();
    boxes.visible = false;
    object.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (!mesh.isMesh) {
            return;
        }
        const box = new THREE.Box3().setFromObject(mesh);
        if (!box.isEmpty()) {
            boxes.add(new THREE.Box3Helper(box, color ?? colorOf(mesh)));
        }
    });
    return boxes;
}

/** The colour a mesh's (first) material is drawn in, or the default when it has none. */
function colorOf(mesh: THREE.Mesh): THREE.ColorRepresentation {
    const material = (Array.isArray(mesh.material) ? mesh.material[0] : mesh.material) as
        THREE.MeshBasicMaterial | undefined;
    return material?.color instanceof THREE.Color ? material.color : DEFAULT_COLOR;
}

export function disposeBoxes(boxes: THREE.Group): void {
    boxes.removeFromParent();
    boxes.traverse((node) => {
        const helper = node as THREE.Box3Helper;
        helper.geometry?.dispose();
        (helper.material as THREE.Material | undefined)?.dispose();
    });
}
