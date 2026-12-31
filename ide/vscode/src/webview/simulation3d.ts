//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Multibody tab's run played in 3D: the animated glTF PartCAD draws of a
// run from the poses its plugin handed over ('pc qual sim render -t glb',
// docs/design/export-and-render.md, 4.5 and 10.2), played on a stage of its own
// that is turned, panned and zoomed while it plays - which neither a video nor
// a picture of the run can be.
//
// The glTF holds the geometry once, a node per body, and a translation and a
// rotation channel per body; three plays it as it is ('AnimationMixer'). A run
// whose plugin hands over a mesh ('feed: mesh') is a glTF of morph targets
// instead - a target a frame, its points and its colours, and a weights channel
// moving from each to the next between their frames (docs/design/export-and-render.md,
// 4.4) - and
// three plays that as it is too; only the painter needs telling about the
// colours ('blendMorphColours'). It is
// drawn on the same surface the analysis view draws a result on ('surface.ts':
// WebGL, else WebGPU, else the canvas painter), framed on what moves over the
// whole run - not on a ground plane the engine added, which would leave two
// 20 mm blocks a dozen pixels across (review D11) - lit as a scene is, and
// looped. Under it: play and pause, and a slider over the
// run's length that moves it to a time, as the time slider under the pictures
// does - here without a round trip, since every time is in the file. Beside it,
// for a mesh run coloured by its values, the scale they are on: the colour bar
// the Analysis tab draws beside a result ('caeLegend.drawLegend'), from what
// the glTF says of it ('extras.bar', in the words a picture of the run says it
// in, 'scale_said.said' - review V8 of stage 9).
//
// And the scene as a run left it, for Qualification's Multibody tab ('stageBodies3d'):
// the still glTF of its last state ('--at after'), a node per body named as the
// state names it, each in the colour of what the criteria that read it came to and
// the rest faded (docs/design/analysis-framework.md, 10.2). It is coloured here, so
// that another criterion colours it again with no other model.
//
// Kept out of 'simulation.ts', which only asks for one through
// 'SimulationCallbacks.player3d' and 'stage': three and its loaders are ES modules the
// extension's tests, which run the panes under CommonJS with no DOM, do not
// load. 'viewer.ts' hands this in.
//

import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

import { drawLegend, LegendBar } from './caeLegend';
import { el } from './dom';
import { LOOK_CHANGED } from './look';
import type { CaeData } from './messages';
import { posedTime, runTime } from './simulation';
import type { SimulationPlayer, SimulationStage } from './simulation';
import type { Judged } from './stateView';
import { Surface, createSurface, lookOf, replaceSurface, softwareNotice } from './surface';

/** How the scene is lit: a sky, a ground, and a light from above and to one side, so that faces read apart. */
const AMBIENT_INTENSITY = 0.6;
const HEMISPHERE_INTENSITY = 0.8;
const KEY_INTENSITY = 1.6;

/** How many steps the time slider has over the run's length. */
const TIME_STEPS = 1000;

/** How many times of the run are looked at, at most, for where what moves goes. */
const FRAMING_SAMPLES = 240;

/** How much room is left around what moves, as a share of its size. */
const FRAMING_MARGIN = 1.15;

/** What a body whose criteria all hold is drawn in, and one a criterion that does not hold read. */
const HOLDS_COLOR = 0x2ea043;
const FAILS_COLOR = 0xe5534b;

/** How much of what no criterion is about shows, beside what one is. */
const FADED_OPACITY = 0.25;

/** Play an animated glTF of a run ('pc qual sim render -t glb') on a stage of its own. */
export function playRun3d(glb: Uint8Array): SimulationPlayer {
    return new RunPlayer3d(glb);
}

/** The scene a run left ('pc qual sim render -t glb --at after') on a stage of its own, its bodies coloured. */
export function stageBodies3d(glb: Uint8Array, bodies: ReadonlyMap<string, Judged>): SimulationStage {
    return new RunPlayer3d(glb, bodies);
}

class RunPlayer3d implements SimulationStage {
    public readonly element = el('div', 'simulation-3d');
    private readonly view = el('div', 'simulation-3d-view');
    private readonly host = el('div', 'simulation-3d-stage');
    /** Beside the stage: the scale a mesh run's colours are on, where the glTF says one. */
    private readonly side = el('div', 'cae-side simulation-3d-side');
    private readonly play = el('button', 'simulation-3d-play', 'Pause');
    private readonly slider = el('input', 'simulation-time-slider simulation-3d-time');
    private readonly said = el('span', 'simulation-time-value', '');
    private readonly scene = new THREE.Scene();
    private readonly camera = new THREE.PerspectiveCamera(45, 1, 0.001, 1000);
    private readonly clock = new THREE.Clock();
    private readonly ambient = new THREE.AmbientLight(0xffffff);
    private readonly hemisphere = new THREE.HemisphereLight(0xffffff, 0x444444);
    private readonly key = new THREE.DirectionalLight(0xffffff);
    private surface: Surface | undefined;
    private controls: OrbitControls | undefined;
    private observer: ResizeObserver | undefined;
    private mixer: THREE.AnimationMixer | undefined;
    private model: THREE.Object3D | undefined;
    private length = 0;
    private clips: THREE.AnimationClip[] = [];
    /** The stage's shape when it was last framed for it; undefined until it has one. */
    private framedAt: number | undefined;
    private playing = true;
    /** Held by the slider while it is dragged: the animation does not move it then. */
    private scrubbing = false;
    private dirty = true;
    private frameRequest: number | undefined;
    private disposed = false;

    /** 'bodies' for a still scene: what each is coloured by. */
    constructor(
        glb: Uint8Array,
        private bodies?: ReadonlyMap<string, Judged>,
    ) {
        this.play.type = 'button';
        this.play.title = 'Play or pause the run';
        this.play.addEventListener('click', () => this.setPlaying(!this.playing));
        this.slider.type = 'range';
        this.slider.min = '0';
        this.slider.value = '0';
        this.slider.title = 'The run at a time';
        this.slider.addEventListener('input', () => {
            this.scrubbing = true;
            this.seek(Number(this.slider.value));
        });
        this.slider.addEventListener('change', () => {
            this.scrubbing = false;
        });
        const bar = el('div', 'simulation-time simulation-3d-bar');
        bar.append(this.play, this.slider, this.said);
        // Nothing of a still scene is played.
        bar.hidden = bodies !== undefined;
        this.side.hidden = true;
        this.view.append(this.host, this.side);
        this.element.append(this.view, bar);
        void this.start(glb);
    }

    private async start(glb: Uint8Array): Promise<void> {
        let gltf: Parsed;
        try {
            gltf = await parse(glb);
        } catch (error: unknown) {
            this.say(`The run could not be read: ${error instanceof Error ? error.message : String(error)}`);
            return;
        }
        // The scale its colours are on, beside it, before anything is drawn:
        // the words are the file's, which the stage cannot fail to say.
        this.side.hidden = !drawLegend(this.side, { bar: scaleOf(gltf.extras) } as CaeData);
        let surface: Surface;
        try {
            surface = await createSurface('the simulation view');
        } catch (error: unknown) {
            this.say(`The run could not be drawn: ${error instanceof Error ? error.message : String(error)}`);
            return;
        }
        if (this.disposed) {
            surface.dispose();
            dispose(gltf.scene);
            return;
        }
        this.surface = surface;
        this.host.appendChild(surface.domElement);
        this.key.position.set(1, 2, 1.5);
        this.scene.add(this.ambient, this.hemisphere, this.key);
        this.drawWith(surface, gltf.scene, gltf.animations);
        this.model = gltf.scene;
        this.scene.add(gltf.scene);
        if (this.bodies !== undefined) {
            this.tint(this.bodies);
        }

        this.mixer = new THREE.AnimationMixer(gltf.scene);
        this.clips = gltf.animations;
        for (const clip of gltf.animations) {
            this.mixer.clipAction(clip).play();
            this.length = Math.max(this.length, clip.duration);
        }
        this.slider.max = String(this.length);
        this.slider.step = String(this.length > 0 ? this.length / TIME_STEPS : 1);
        this.slider.disabled = this.length <= 0;
        this.play.disabled = this.length <= 0;
        this.showTime(0);

        const controls = new OrbitControls(this.camera, surface.domElement);
        controls.enableDamping = true;
        controls.addEventListener('change', () => {
            this.dirty = true;
        });
        this.controls = controls;
        this.frame(this.framed(), gltf.scene);
        this.lookAgain();
        window.addEventListener(LOOK_CHANGED, this.lookAgain);
        this.observer = new ResizeObserver(() => this.resize());
        this.observer.observe(this.host);
        this.resize();
        this.clock.start();
        this.loop();
        surface.onReplaced?.((next) => this.drawInSoftware(next));
    }

    /** Ready 'model' and the light on it for what draws them, and say what that is. */
    private drawWith(surface: Surface, model: THREE.Object3D, clips: readonly THREE.AnimationClip[]): void {
        // Which of the three draws it, said on the stage: what a test of it reads
        // to tell a picture of one from another's.
        this.host.dataset.backend = surface.backend;
        if (surface.onCpu === true) {
            this.host.appendChild(softwareNotice());
        }
        if (surface.backend === 'software') {
            // The painter draws one side of a face, and no physically based light.
            paintable(model);
            paintStillFirst(model, clips);
        }
        // The painter has no pi in its Lambert term (see 'painter.ts').
        const scale = surface.backend === 'software' ? 1 / Math.PI : 1;
        this.ambient.intensity = AMBIENT_INTENSITY * scale;
        this.hemisphere.intensity = HEMISPHERE_INTENSITY * scale;
        this.key.intensity = KEY_INTENSITY * scale;
    }

    /**
     * Go on with the painter, 'next', where WebGL stopped working (see
     * 'Surface.onReplaced'): the run plays on from the time it is at.
     */
    private drawInSoftware(next: Surface): void {
        const before = this.surface;
        const model = this.model;
        if (this.disposed || before === undefined || model === undefined) {
            return;
        }
        this.surface = next;
        replaceSurface(before, next, this.controls);
        // In its own materials, which are what is made ready, and then coloured again.
        untintBodies(model);
        this.drawWith(next, model, this.clips);
        if (this.bodies !== undefined) {
            this.tint(this.bodies);
        }
        this.lookAgain();
        this.resize();
    }

    /** Colour a still scene's bodies by what the criteria came to of each, and fade the rest. */
    public tint(bodies: ReadonlyMap<string, Judged>): void {
        this.bodies = bodies;
        if (this.model !== undefined) {
            tintBodies(this.model, bodies);
            this.dirty = true;
        }
    }

    /** What the stage is framed on: a still scene's bodies, or what the run moves wherever it takes it. */
    private framed(): THREE.Box3 {
        const model = this.model;
        if (model === undefined) {
            return new THREE.Box3();
        }
        if (this.bodies === undefined) {
            return sweptBox(model, this.clips, this.mixer, this.length);
        }
        const box = new THREE.Box3();
        model.updateMatrixWorld(true);
        model.traverse((node) => {
            if (this.bodies?.has(nameOf(node))) {
                box.union(new THREE.Box3().setFromObject(node));
            }
        });
        return box.isEmpty() ? new THREE.Box3().setFromObject(model) : box;
    }

    /** Say why there is nothing to play, where the stage would be. */
    private say(text: string): void {
        this.host.appendChild(el('p', 'error', text));
        this.play.disabled = true;
        this.slider.disabled = true;
    }

    private setPlaying(playing: boolean): void {
        this.playing = playing;
        this.play.textContent = playing ? 'Pause' : 'Play';
        // The time paused at is not a step to jump over when it plays again.
        this.clock.getDelta();
    }

    /** The run at 'time', in seconds: every body where the run put it then. */
    private seek(time: number): void {
        if (this.mixer === undefined) {
            return;
        }
        const asked = Math.min(this.length, Math.max(0, time));
        this.mixer.setTime(posedTime(asked, this.length));
        // The time asked, which at the end is the end ('runTime').
        this.showTime(asked);
        this.dirty = true;
    }

    private showTime(time: number): void {
        const at = runTime(time, this.length);
        if (!this.scrubbing) {
            this.slider.value = String(at);
        }
        this.said.textContent = `${Number(at.toFixed(2))} s of ${Number(this.length.toFixed(2))} s`;
    }

    /**
     * Put 'box' - what moves, wherever the run takes it - in view, from above
     * and to one side; the whole scene ('all') only sets how far the camera
     * sees, so that a ground plane is drawn to its edge.
     */
    private frame(box: THREE.Box3, all: THREE.Object3D): void {
        if (box.isEmpty() || this.controls === undefined) {
            return;
        }
        const sphere = box.getBoundingSphere(new THREE.Sphere());
        const radius = sphere.radius || 1;
        // Fitted to the narrower of the two angles the stage sees, whatever
        // its shape once it is sized.
        const vertical = THREE.MathUtils.degToRad(this.camera.fov);
        const horizontal = 2 * Math.atan(Math.tan(vertical / 2) * Math.min(1, this.camera.aspect));
        const distance = (radius * FRAMING_MARGIN) / Math.sin(Math.min(vertical, horizontal) / 2);
        const whole = new THREE.Box3().setFromObject(all).getBoundingSphere(new THREE.Sphere());
        this.camera.near = Math.max(radius / 1000, 1e-6);
        this.camera.far = Math.max(distance + whole.radius * 2, radius * 100);
        const direction = new THREE.Vector3(1, 0.7, 1).normalize();
        this.camera.position.copy(sphere.center).addScaledVector(direction, distance);
        this.camera.updateProjectionMatrix();
        this.controls.target.copy(sphere.center);
        this.controls.update();
        this.dirty = true;
    }

    private readonly lookAgain = (): void => {
        this.surface?.setBackground(lookOf(undefined).background);
        this.dirty = true;
    };

    private loop(): void {
        const tick = () => {
            this.frameRequest = requestAnimationFrame(tick);
            const delta = this.clock.getDelta();
            if (this.playing && !this.scrubbing && this.mixer !== undefined && this.length > 0) {
                this.mixer.update(delta);
                this.showTime(this.mixer.time);
                this.dirty = true;
            }
            this.controls?.update();
            if (this.surface === undefined || !this.dirty) {
                return;
            }
            this.dirty = false;
            if (this.surface.backend === 'software' && this.model !== undefined) {
                blendMorphColours(this.model);
            }
            this.surface.render(this.scene, this.camera);
        };
        this.frameRequest = requestAnimationFrame(tick);
    }

    private resize(): void {
        const width = this.host.clientWidth;
        const height = this.host.clientHeight;
        if (this.disposed || this.surface === undefined || width === 0 || height === 0) {
            return;
        }
        const first = this.framedAt === undefined;
        this.framedAt = width / height;
        this.camera.aspect = width / height;
        if (first && this.model !== undefined && this.mixer !== undefined) {
            // Framed again for the stage's own shape, the first time it has one.
            const time = this.mixer.time;
            this.frame(this.framed(), this.model);
            this.mixer.setTime(time);
        }
        this.camera.updateProjectionMatrix();
        this.surface.setSize(width, height);
        this.dirty = true;
    }

    /** Stop playing and give the GPU back: a page drawn again ends this player. */
    public dispose(): void {
        this.disposed = true;
        if (this.frameRequest !== undefined) {
            cancelAnimationFrame(this.frameRequest);
            this.frameRequest = undefined;
        }
        this.observer?.disconnect();
        window.removeEventListener(LOOK_CHANGED, this.lookAgain);
        this.controls?.dispose();
        this.mixer?.stopAllAction();
        if (this.model !== undefined) {
            dispose(this.model);
            this.model = undefined;
        }
        if (this.surface !== undefined) {
            this.surface.dispose();
            this.surface.domElement.remove();
            this.surface = undefined;
        }
    }
}

/** What the glTF names a node: three keeps it as it was, beside the name it makes of it for its own tracks. */
function nameOf(node: THREE.Object3D): string {
    return typeof node.userData.name === 'string' ? node.userData.name : node.name;
}

/**
 * Draw each body of a scene in the colour of what the criteria came to of it, and
 * fade the rest - or, where no criterion is about any, all of it as it is. What
 * a mesh is made of itself is kept on it ('userData.own'), so that it is the
 * scene's own colours that are gone back to, however often it is coloured.
 */
export function tintBodies(scene: THREE.Object3D, bodies: ReadonlyMap<string, Judged>): void {
    const any = [...bodies.values()].some((judged) => judged !== undefined);
    const bodyOf = (node: THREE.Object3D | null): string | undefined =>
        node === null ? undefined : bodies.has(nameOf(node)) ? nameOf(node) : bodyOf(node.parent);
    scene.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (!mesh.isMesh) {
            return;
        }
        const own = (mesh.userData.own ??= mesh.material) as THREE.Material | THREE.Material[];
        if (mesh.material !== own) {
            [mesh.material].flat().forEach((material) => material.dispose());
        }
        const body = bodyOf(mesh);
        const judged = body === undefined ? undefined : bodies.get(body);
        if (!any) {
            mesh.material = own;
            return;
        }
        const drawn = (material: THREE.Material): THREE.Material => {
            const copy = material.clone() as THREE.MeshStandardMaterial;
            if (judged === undefined) {
                copy.transparent = true;
                copy.opacity = FADED_OPACITY;
                copy.depthWrite = false;
            } else {
                copy.color?.set(judged === 'holds' ? HOLDS_COLOR : FAILS_COLOR);
                // The colour is what is said, whatever the body is made of: a
                // metal reflects a room there is none of here, and was all but black.
                copy.metalness = 0;
                copy.roughness = 0.8;
                copy.map = null;
                copy.vertexColors = false;
                copy.transparent = false;
                copy.opacity = 1;
            }
            return copy;
        };
        mesh.material = Array.isArray(own) ? own.map(drawn) : drawn(own);
    });
}

/** Draw each body as the scene itself has it again, with nothing kept of its having been coloured. */
function untintBodies(scene: THREE.Object3D): void {
    tintBodies(scene, new Map());
    scene.traverse((node) => {
        delete node.userData.own;
    });
}

/** A '.glb' as three reads it: its scene, its animations, and what the file says of itself ('extras'). */
interface Parsed {
    scene: THREE.Group;
    animations: THREE.AnimationClip[];
    extras: unknown;
}

async function parse(glb: Uint8Array): Promise<Parsed> {
    const buffer = glb.buffer.slice(glb.byteOffset, glb.byteOffset + glb.byteLength) as ArrayBuffer;
    return await new Promise((resolve, reject) => {
        // No resource path: a '.glb' holds all it draws, and a reference out of
        // it is one a webview must not follow.
        new GLTFLoader().parse(
            buffer,
            '',
            (gltf) =>
                resolve({
                    scene: gltf.scene,
                    animations: gltf.animations,
                    extras: (gltf.parser?.json as { extras?: unknown } | undefined)?.extras,
                }),
            reject,
        );
    });
}

/**
 * The colour bar a mesh run's glTF says its colours are on ('run_mesh.write_glb':
 * 'extras.bar', '{ends, mark, rows}' as 'scale_said.said' says it), or null
 * where it says none - a run drawn from its poses, a mesh with no values, a
 * glTF from elsewhere. Only what is words is kept: a file is not trusted to be
 * what PartCAD wrote.
 */
export function scaleOf(extras: unknown): LegendBar | null {
    const bar = (extras as { bar?: unknown } | null | undefined)?.bar as LegendBar | null | undefined;
    if (typeof bar !== 'object' || bar === null) {
        return null;
    }
    const ends =
        Array.isArray(bar.ends) && bar.ends.length === 2 && bar.ends.every((end) => typeof end === 'string')
            ? bar.ends
            : null;
    const rows = Array.isArray(bar.rows) ? bar.rows : [];
    if (ends === null && rows.length === 0) {
        return null;
    }
    return { ends, mark: typeof bar.mark === 'number' ? bar.mark : null, rows };
}

/**
 * Ready a scene for the painter: one side of each face, and a light it draws.
 *
 * Except a mesh run's ('feed: mesh'), whose colours are per point and are what
 * it shows: kept, unlit where they are the answer - a value's, on PartCAD's
 * ramp - and lit otherwise, and drawn from either side, being a surface rather
 * than a solid.
 */
export function paintable(object: THREE.Object3D): void {
    object.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (!mesh.isMesh) {
            return;
        }
        const lambert = (material: THREE.Material): THREE.Material => {
            const shown = material as THREE.MeshStandardMaterial;
            if (shown.vertexColors && (material as THREE.MeshBasicMaterial).isMeshBasicMaterial) {
                return material;
            }
            const color = shown.color ?? new THREE.Color(0xcccccc);
            const vertexColors = shown.vertexColors === true;
            material.dispose();
            return new THREE.MeshLambertMaterial({
                color,
                vertexColors,
                side: vertexColors ? THREE.DoubleSide : THREE.FrontSide,
            });
        };
        mesh.material = Array.isArray(mesh.material) ? mesh.material.map(lambert) : lambert(mesh.material);
    });
}

/**
 * A mesh run's colours as they are at the mixer's time, written into each
 * mesh's own colours, for the painter: three's 'Projector', which it projects
 * with, moves a morphed mesh's points by its targets' weights but takes its
 * colours as they are at rest, so a plate coloured by how far it has bent would
 * be painted the colours of its first frame all the way through. The GPU
 * renderers blend the targets' colours themselves and are not handed this. The
 * colours at rest are kept on the mesh ('userData.restColours') the first time.
 */
export function blendMorphColours(object: THREE.Object3D): void {
    object.traverse((node) => {
        const mesh = node as THREE.Mesh;
        const geometry = mesh.isMesh ? (mesh.geometry as THREE.BufferGeometry) : undefined;
        const targets = geometry?.morphAttributes.color;
        const colours = geometry?.getAttribute('color') as THREE.BufferAttribute | undefined;
        const weights = mesh.morphTargetInfluences;
        if (geometry === undefined || targets === undefined || colours === undefined || weights === undefined) {
            return;
        }
        const out = colours.array as Float32Array;
        let rest = mesh.userData.restColours as Float32Array | undefined;
        if (rest === undefined || rest.length !== out.length) {
            rest = Float32Array.from(out);
            mesh.userData.restColours = rest;
        }
        // A glTF's targets are differences from the colours at rest; three's own
        // can be the colours themselves, weighted against the rest.
        const relative = geometry.morphTargetsRelative;
        let left = 1;
        for (const weight of weights) {
            left -= weight;
        }
        for (let k = 0; k < out.length; k++) {
            out[k] = relative ? rest[k] : rest[k] * left;
        }
        targets.forEach((target, t) => {
            const weight = weights[t];
            if (!weight) {
                return;
            }
            const delta = target.array;
            const size = Math.min(out.length, delta.length);
            for (let k = 0; k < size; k++) {
                out[k] += weight * delta[k];
            }
        });
        colours.needsUpdate = true;
    });
}

/** How thin a thing that does not move is, against its size, to be a ground the painter paints first. */
const GROUND_THINNESS = 0.01;

/** Whether a mesh is as thin as a ground is ('GROUND_THINNESS'). */
function isFlat(mesh: THREE.Mesh): boolean {
    const size = new THREE.Box3().setFromObject(mesh).getSize(new THREE.Vector3());
    const sides = [size.x, size.y, size.z].sort((a, b) => a - b);
    return sides[2] > 0 && sides[0] <= sides[2] * GROUND_THINNESS;
}

/**
 * The box a scene in which nothing moves is looked at in: everything but the
 * ground under it, which is several times as wide - or all of it, where there
 * is nothing else.
 */
export function stillBox(scene: THREE.Object3D): THREE.Box3 {
    scene.updateMatrixWorld(true);
    const box = new THREE.Box3();
    scene.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (mesh.isMesh && !isFlat(mesh)) {
            box.union(new THREE.Box3().setFromObject(mesh));
        }
    });
    return box.isEmpty() ? new THREE.Box3().setFromObject(scene) : box;
}

/**
 * Have the painter paint a ground first: every mesh no channel of the run moves
 * - neither it nor what holds it - that is flat (no thicker than GROUND_THINNESS
 * of its size), by giving it an earlier 'renderOrder', which the painter sorts
 * by before depth. A painter sorts triangles by their middles, and a ground two
 * metres across seen from a few centimetres over a 20 mm block has triangles
 * whose middles - once cut at the near plane - are nearer than the block's: it
 * was painted over everything standing on it, leaving slivers of the block
 * (review G1 of the D re-check). The GPU renderers have a depth buffer and need
 * none of this. How many were put first.
 */
export function paintStillFirst(scene: THREE.Object3D, clips: readonly THREE.AnimationClip[]): number {
    const moved = new Set<THREE.Object3D>();
    for (const clip of clips) {
        for (const track of clip.tracks) {
            const name = THREE.PropertyBinding.parseTrackName(track.name).nodeName;
            const node = name === undefined ? undefined : THREE.PropertyBinding.findNode(scene, name);
            if (node) {
                moved.add(node as THREE.Object3D);
            }
        }
    }
    const movedBy = (node: THREE.Object3D | null): boolean =>
        node !== null && (moved.has(node) || movedBy(node.parent));
    scene.updateMatrixWorld(true);
    let first = 0;
    scene.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (!mesh.isMesh || movedBy(mesh)) {
            return;
        }
        if (isFlat(mesh)) {
            mesh.renderOrder = -1;
            first += 1;
        }
    });
    return first;
}

function dispose(object: THREE.Object3D): void {
    object.traverse((node: THREE.Object3D) => {
        const mesh = node as THREE.Mesh;
        mesh.geometry?.dispose();
        const material = mesh.material;
        if (Array.isArray(material)) {
            material.forEach((one) => one.dispose());
        } else {
            material?.dispose();
        }
    });
}

/**
 * The box what the run moves is in, over the whole run: every node an animation
 * names, looked at at its key times (at most FRAMING_SAMPLES of them, evenly
 * spread), the mixer put back at the start afterwards. A run that moves nothing
 * is a still scene ('stillBox').
 */
function sweptBox(
    scene: THREE.Object3D,
    clips: THREE.AnimationClip[],
    mixer: THREE.AnimationMixer | undefined,
    length: number,
): THREE.Box3 {
    const moved = new Set<THREE.Object3D>();
    const times = new Set<number>([0, length]);
    for (const clip of clips) {
        for (const track of clip.tracks) {
            const name = THREE.PropertyBinding.parseTrackName(track.name).nodeName;
            const node = name === undefined ? undefined : THREE.PropertyBinding.findNode(scene, name);
            if (node) {
                moved.add(node as THREE.Object3D);
            }
            for (const time of track.times) {
                times.add(time);
            }
        }
    }
    if (moved.size === 0 || mixer === undefined) {
        return stillBox(scene);
    }
    let looked = [...times].sort((a, b) => a - b);
    if (looked.length > FRAMING_SAMPLES) {
        looked = Array.from({ length: FRAMING_SAMPLES + 1 }, (_, k) => (length * k) / FRAMING_SAMPLES);
    }
    const box = new THREE.Box3();
    for (const time of looked) {
        mixer.setTime(time);
        scene.updateMatrixWorld(true);
        for (const node of moved) {
            box.union(new THREE.Box3().setFromObject(node));
        }
    }
    mixer.setTime(0);
    scene.updateMatrixWorld(true);
    return box.isEmpty() ? new THREE.Box3().setFromObject(scene) : box;
}
