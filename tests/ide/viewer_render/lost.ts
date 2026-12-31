//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The page 'test_viewer_render.py' takes WebGL away in: each of the panel's three
// 3D panes, drawn with WebGL, loses it while it is open. A page of its own, and an
// ES module, because the 3D view ('scene.ts') awaits what it draws with as it
// loads. 'takeWebGLAway' is called on a page just opened: a window that lost WebGL
// does not try it again.
//

import * as THREE from 'three';
import { GLTFExporter } from 'three/examples/jsm/exporters/GLTFExporter.js';

import { setMessageSink } from '../../../ide/vscode/src/webview/banners';
import { CaeResult } from '../../../ide/vscode/src/webview/cae';
import { FIT_MILLISECONDS } from '../../../ide/vscode/src/webview/cameraView';
import { RESTORE_MS } from '../../../ide/vscode/src/webview/contextLoss';
import { Bounds } from '../../../ide/vscode/src/webview/section';
import { playRun3d } from '../../../ide/vscode/src/webview/simulation3d';
import { Viewpoint } from '../../../ide/vscode/src/webview/viewpoint';

type Pane = 'scene' | 'analysis' | 'simulation';
/**
 * 'gone': the context is lost and not given back. 'restored': it is given back.
 * 'shader': it stays, and no shader links in it from the start.
 */
type How = 'gone' | 'restored' | 'shader';

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** A golden box 100 mm across, coloured as a run or an analysis colours it: by its own material. */
async function boxGlb(animated: boolean): Promise<Uint8Array> {
    const box = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, 0.1), new THREE.MeshStandardMaterial({ color: 0xdaa520 }));
    box.name = 'block';
    const scene = new THREE.Scene();
    scene.add(box);
    const animations = animated
        ? [new THREE.AnimationClip('run', 2, [new THREE.VectorKeyframeTrack('block.position', [0, 2], [0, 0, 0, 0, 0, 0])])]
        : [];
    const glb = await new Promise<ArrayBuffer>((resolve, reject) =>
        new GLTFExporter().parse(scene, (result) => resolve(result as ArrayBuffer), reject, { binary: true, animations }),
    );
    return new Uint8Array(glb);
}

/** A pane with the box in it: where its canvas is, and how to have it draw and to end it. */
interface Shown {
    stage: HTMLElement;
    redraw(): void;
    end(): void;
    /** Clip the box to one half of it, as a section slider being moved does; whether the pane could. */
    clip?(): boolean;
    /** Where it is looked at from, for a pane that says. */
    viewpoint?(): unknown;
    /** Whether Fit brings the box back from afar, for a pane that has a Fit. */
    fits?(): Promise<boolean>;
    /** What only this pane can be asked. */
    extra(): Record<string, unknown>;
}

/** One half of the box, in PartCAD's frame. Past its other faces: cut at a face, that face is drawn in specks. */
const HALF = { min: [-60, -60, -60], max: [0, 60, 60] } as Bounds;

const PANE = 'position:relative;width:400px;height:300px';

async function showScene(): Promise<Shown> {
    const stage = document.getElementById('viewer') as HTMLElement;
    stage.style.cssText = PANE;
    const scene = await import('../../../ide/vscode/src/webview/scene');
    const bytes = await boxGlb(false);
    scene.setAutoRotate(false);
    let told = 0;
    scene.onDrawnInSoftware(() => (told += 1));
    await scene.showGeometry({
        type: 'show',
        name: 'box',
        kind: 'part',
        package: '//',
        keepCamera: false,
        object: {
            name: 'box',
            gltfRef: 'box',
            geometry: { box: { gltf: btoa(String.fromCharCode(...bytes)), size: bytes.length } },
        },
    });
    return {
        stage,
        redraw: () => scene.resizeCanvas(),
        end: () => undefined,
        clip: () => scene.previewSection(HALF),
        viewpoint: () => scene.viewpoint(),
        fits: async () => {
            const near = scene.viewpoint() as Viewpoint;
            const away = (from: Viewpoint) => Math.hypot(...from.origin);
            scene.setViewpoint({ ...near, origin: near.origin.map((along) => along * 2) as Viewpoint['origin'] });
            scene.fit();
            await wait(FIT_MILLISECONDS + 500);
            return away(scene.viewpoint() as Viewpoint) < away(near) * 1.2;
        },
        extra: () => ({ told, onCpu: scene.onCpu }),
    };
}

async function showAnalysis(): Promise<Shown> {
    const host = document.createElement('div');
    document.body.appendChild(host);
    const result = new CaeResult(host);
    (host.querySelector('.cae-model') as HTMLElement).style.cssText = PANE;
    const stage = host.querySelector('.cae-stage') as HTMLElement;
    stage.style.cssText = PANE;
    result.render({
        object: '//:box',
        analysis: 'fea',
        scenario: 'load',
        extension: 'glb',
        content: await boxGlb(false),
        findings: [],
        boundary: [],
    });
    return {
        stage,
        redraw: () => result.resize(),
        // What takes the model away.
        end: () => result.showError('over'),
        clip: () => result.clip(HALF),
        viewpoint: () => result.viewpoint(),
        extra: () => ({}),
    };
}

async function showSimulation(): Promise<Shown> {
    const player = playRun3d(await boxGlb(true));
    document.body.appendChild(player.element);
    const stage = player.element.querySelector('.simulation-3d-stage') as HTMLElement;
    stage.style.cssText = PANE;
    return {
        stage,
        redraw: () => undefined,
        end: () => player.dispose(),
        extra: () => ({ said: stage.dataset.backend }),
    };
}

/** How many pixels of the pane's canvas are golden, read in the frame it was drawn in. */
async function goldenIn(shown: Shown): Promise<number> {
    let count = 0;
    const copy = document.createElement('canvas');
    for (let tries = 0; tries < 40 && count === 0; tries++) {
        shown.redraw();
        await new Promise((resolve) => requestAnimationFrame(resolve));
        const canvas = shown.stage.querySelector('canvas');
        if (canvas !== null && canvas.width > 0) {
            copy.width = canvas.width;
            copy.height = canvas.height;
            const context = copy.getContext('2d') as CanvasRenderingContext2D;
            context.drawImage(canvas, 0, 0);
            const pixels = context.getImageData(0, 0, copy.width, copy.height).data;
            for (let k = 0; k < pixels.length; k += 4) {
                // Of goldenrod's hue, however brightly it is lit.
                if (pixels[k + 3] > 0 && pixels[k] > 60 && pixels[k] - pixels[k + 2] > 40) {
                    count += 1;
                }
            }
        }
        await wait(25);
    }
    return count;
}

/**
 * Wait until this browser gives a WebGL context that lasts. Started with the flags
 * the tests start it with, it takes the first one it gives away within the first
 * frames, as Vulkan turns out to have no surface to present to, and gives it back a
 * second later: a loss of the browser's own, which is not one of these tests'.
 */
async function settled(): Promise<void> {
    const canvas = document.createElement('canvas');
    let lost = false;
    canvas.addEventListener('webglcontextlost', (event) => {
        event.preventDefault();
        lost = true;
    });
    canvas.addEventListener('webglcontextrestored', () => (lost = false));
    canvas.getContext('webgl2');
    await wait(500);
    for (let tries = 0; tries < 100 && lost; tries++) {
        await wait(50);
    }
}

async function takeWebGLAway(pane: Pane, how: How): Promise<Record<string, unknown>> {
    await settled();
    const messages: unknown[] = [];
    setMessageSink((message) => messages.push(message));
    if (how === 'shader') {
        const real = WebGL2RenderingContext.prototype.getProgramParameter;
        WebGL2RenderingContext.prototype.getProgramParameter = function (program: WebGLProgram, name: number) {
            return name === this.LINK_STATUS ? false : real.call(this, program, name);
        };
    }
    const show = { scene: showScene, analysis: showAnalysis, simulation: showSimulation }[pane];
    const shown = await show();
    for (let tries = 0; tries < 100 && shown.stage.querySelector('canvas') === null; tries++) {
        await wait(50);
    }
    const canvas = shown.stage.querySelector('canvas') as HTMLCanvasElement;
    const context = canvas.getContext('webgl2');
    if (context === null) {
        return { webgl: false };
    }
    const before = await goldenIn(shown);
    // In the middle of a section slider's drag, which WebGL clips the model for.
    const clipped = how === 'gone' ? shown.clip?.() : undefined;
    const half = clipped === true ? await goldenIn(shown) : undefined;
    if (how === 'gone') {
        // And of a drag of the model. A pointer the browser does not know cannot be captured.
        canvas.setPointerCapture = () => undefined;
        canvas.dispatchEvent(new PointerEvent('pointerdown', { pointerId: 1, button: 0, bubbles: true }));
    }
    const extension = context.getExtension('WEBGL_lose_context');
    if (how !== 'shader') {
        extension?.loseContext();
    }
    if (how === 'restored') {
        await wait(RESTORE_MS / 4);
        extension?.restoreContext();
    }
    await wait(RESTORE_MS + 500);
    const after = await goldenIn(shown);
    const canvases = [...shown.stage.querySelectorAll('canvas')];
    const answer: Record<string, unknown> = {
        webgl: true,
        before,
        after,
        canvases: canvases.length,
        same: canvases[0] === canvas,
        painted: canvases[0]?.getContext('2d') !== null,
        notices: shown.stage.querySelectorAll('.software-notice').length,
        messages,
        clipped,
        half,
        // The painter does not clip, and says so.
        clips: shown.clip?.(),
        ...shown.extra(),
    };
    // Let go of only now. Before the wheel, which ends a drag of its own.
    document.dispatchEvent(new PointerEvent('pointerup', { pointerId: 1, button: 0, bubbles: true }));
    answer.fits = await shown.fits?.();
    // The wheel turned on the canvas there is now moves the camera.
    const lookedFrom = JSON.stringify(shown.viewpoint?.());
    canvases[0]?.dispatchEvent(new WheelEvent('wheel', { deltaY: -300, bubbles: true, cancelable: true }));
    await wait(200);
    answer.zoomed = JSON.stringify(shown.viewpoint?.()) !== lookedFrom;
    // Ending a pane whose WebGL is gone is no error either.
    shown.end();
    return answer;
}

(window as unknown as { takeWebGLAway: typeof takeWebGLAway }).takeWebGLAway = takeWebGLAway;
