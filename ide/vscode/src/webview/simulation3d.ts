//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Simulation tab's run played in 3D: the animated glTF PartCAD draws of a
// run from the poses its plugin handed over ('pc qual sim render -t glb',
// docs/design/export-and-render.md, 4.5 and 10.2), played on a stage of its own
// that is turned, panned and zoomed while it plays - which neither a video nor
// a picture of the run can be.
//
// The glTF holds the geometry once, a node per body, and a translation and a
// rotation channel per body; three plays it as it is ('AnimationMixer'). It is
// drawn on the same surface the analysis view draws a result on ('surface.ts':
// WebGL, else WebGPU, else the canvas painter), framed on the whole scene, lit
// as a scene is, and looped. Under it: play and pause, and a slider over the
// run's length that moves it to a time, as the time slider under the pictures
// does - here without a round trip, since every time is in the file.
//
// Kept out of 'simulation.ts', which only asks for a player through
// 'SimulationCallbacks.player3d': three and its loaders are ES modules the
// extension's tests, which run the panes under CommonJS with no DOM, do not
// load. 'viewer.ts' hands this in.
//

import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

import { el } from './dom';
import { LOOK_CHANGED } from './look';
import type { SimulationPlayer } from './simulation';
import { Surface, createSurface, lookOf, softwareNotice } from './surface';

/** How the scene is lit: a sky, a ground, and a light from above and to one side, so that faces read apart. */
const AMBIENT_INTENSITY = 0.6;
const HEMISPHERE_INTENSITY = 0.8;
const KEY_INTENSITY = 1.6;

/** How many steps the time slider has over the run's length. */
const TIME_STEPS = 1000;

/** Play an animated glTF of a run ('pc qual sim render -t glb') on a stage of its own. */
export function playRun3d(glb: Uint8Array): SimulationPlayer {
    return new RunPlayer3d(glb);
}

class RunPlayer3d implements SimulationPlayer {
    public readonly element = el('div', 'simulation-3d');
    private readonly host = el('div', 'simulation-3d-stage');
    private readonly play = el('button', 'simulation-3d-play', 'Pause');
    private readonly slider = el('input', 'simulation-time-slider simulation-3d-time');
    private readonly said = el('span', 'simulation-time-value', '');
    private readonly scene = new THREE.Scene();
    private readonly camera = new THREE.PerspectiveCamera(45, 1, 0.001, 1000);
    private readonly clock = new THREE.Clock();
    private surface: Surface | undefined;
    private controls: OrbitControls | undefined;
    private observer: ResizeObserver | undefined;
    private mixer: THREE.AnimationMixer | undefined;
    private model: THREE.Object3D | undefined;
    private length = 0;
    private playing = true;
    /** Held by the slider while it is dragged: the animation does not move it then. */
    private scrubbing = false;
    private dirty = true;
    private frameRequest: number | undefined;
    private disposed = false;

    constructor(glb: Uint8Array) {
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
        this.element.append(this.host, bar);
        void this.start(glb);
    }

    private async start(glb: Uint8Array): Promise<void> {
        let gltf: { scene: THREE.Group; animations: THREE.AnimationClip[] };
        try {
            gltf = await parse(glb);
        } catch (error: unknown) {
            this.say(`The run could not be read: ${error instanceof Error ? error.message : String(error)}`);
            return;
        }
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
        if (surface.onCpu === true) {
            this.host.appendChild(softwareNotice());
        }
        if (surface.backend === 'software') {
            // The painter draws one side of a face, and no physically based light.
            paintable(gltf.scene);
        }
        // The painter has no pi in its Lambert term (see 'painter.ts').
        const scale = surface.backend === 'software' ? 1 / Math.PI : 1;
        this.scene.add(new THREE.AmbientLight(0xffffff, AMBIENT_INTENSITY * scale));
        this.scene.add(new THREE.HemisphereLight(0xffffff, 0x444444, HEMISPHERE_INTENSITY * scale));
        const key = new THREE.DirectionalLight(0xffffff, KEY_INTENSITY * scale);
        key.position.set(1, 2, 1.5);
        this.scene.add(key);
        this.model = gltf.scene;
        this.scene.add(gltf.scene);

        this.mixer = new THREE.AnimationMixer(gltf.scene);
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
        this.frame(gltf.scene);
        this.lookAgain();
        window.addEventListener(LOOK_CHANGED, this.lookAgain);
        this.observer = new ResizeObserver(() => this.resize());
        this.observer.observe(this.host);
        this.resize();
        this.clock.start();
        this.loop();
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
        this.mixer.setTime(Math.min(this.length, Math.max(0, time)));
        this.showTime(this.mixer.time);
        this.dirty = true;
    }

    private showTime(time: number): void {
        const at = this.length > 0 ? time % this.length : 0;
        if (!this.scrubbing) {
            this.slider.value = String(at);
        }
        this.said.textContent = `${Number(at.toFixed(2))} s of ${Number(this.length.toFixed(2))} s`;
    }

    /** Put the whole scene in view, from above and to one side. */
    private frame(object: THREE.Object3D): void {
        const box = new THREE.Box3().setFromObject(object);
        if (box.isEmpty() || this.controls === undefined) {
            return;
        }
        const size = box.getSize(new THREE.Vector3());
        const center = box.getCenter(new THREE.Vector3());
        const extent = Math.max(size.x, size.y, size.z) || 1;
        const distance = extent * 1.8;
        this.camera.near = extent / 1000;
        this.camera.far = extent * 100;
        this.camera.position.set(center.x + distance, center.y + distance * 0.7, center.z + distance);
        this.camera.updateProjectionMatrix();
        this.controls.target.copy(center);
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
        this.camera.aspect = width / height;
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

/** A '.glb' as three reads it: its scene and its animations. */
async function parse(glb: Uint8Array): Promise<{ scene: THREE.Group; animations: THREE.AnimationClip[] }> {
    const buffer = glb.buffer.slice(glb.byteOffset, glb.byteOffset + glb.byteLength) as ArrayBuffer;
    return await new Promise((resolve, reject) => {
        // No resource path: a '.glb' holds all it draws, and a reference out of
        // it is one a webview must not follow.
        new GLTFLoader().parse(buffer, '', (gltf) => resolve(gltf), reject);
    });
}

/** Ready a scene for the painter: one side of each face, and a light it draws. */
function paintable(object: THREE.Object3D): void {
    object.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (!mesh.isMesh) {
            return;
        }
        const lambert = (material: THREE.Material): THREE.Material => {
            const color = (material as THREE.MeshStandardMaterial).color ?? new THREE.Color(0xcccccc);
            material.dispose();
            return new THREE.MeshLambertMaterial({ color, side: THREE.FrontSide });
        };
        mesh.material = Array.isArray(mesh.material) ? mesh.material.map(lambert) : lambert(mesh.material);
    });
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
