//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Analysis tabs - the studies of FEA and CFD, and Warpage: the
// model one scenario of an analysis produced, and what it found. One drawing for
// all five, because what differs between them is which solver runs and what it
// writes, and both of those are the implementation's.
//
// The pane is the part's scenarios down the left and, on the right, the field
// naming which solver runs the selected one over two bands: that much is
// 'analysis.ts', which lists and runs the scenarios and hands each answer here.
// This file is the three bands, top to bottom:
//
//   * what the run worked out, as 'Key: value unit' - the peak stress, the
//     natural frequencies, the temperature from coldest to hottest
//     ('caeResults.ts') - for as long as its model is on screen, and only when
//     it measured something;
//   * the model. Which of the two viewers draws it is decided by the file
//     extension, because *which format* is the implementation's choice and not
//     PartCAD's: a 3D field is turned and zoomed with an orbit camera, a 2D plot
//     is a still image that pans and zooms.
//   * the findings, in the bottom fifth of the pane - and only when there are
//     any. An analysis that found nothing is a pass, and a pass should give the
//     model the whole pane rather than a strip of white space with "none" in it.
//
// The 3D viewer here is deliberately *not* 'scene.ts'. That one is a studio: an
// environment map, a light rig, contact shadows, auto-rotation - everything that
// makes a machined part look like a machined part. An analysis result is the
// opposite kind of picture. Its colours are the answer, so relighting them is
// falsifying them, and it is read rather than admired, so it must hold still.
// Two renderers with opposite jobs are clearer than one with a mode switch, and
// this one is built only once something 3D actually arrives.
//
// What the two do share is the colour of a shape that has none: a model whose
// file gives it no colour of its own - an STL, or a glTF primitive with no
// material - is drawn in the goldenrod the 3D view draws an uncoloured part in
// (see 'appearance.ts'), so the part reads as the same part on both tabs. A model
// that does carry colours keeps them, because they are the finding.
//
// A result can be cut, as the 3D view's object can, by the section sliders of
// the view panel beside it - and for the same reason as there, the cut is
// PartCAD's ('partcad/wrappers/cae_section.py'): the colour of a cut face is the
// field inside the part, which the surface drawn here does not hold. While a
// slider is moved the whole result is clipped to it on the GPU, its far side
// drawn in a flat grey where the cut face will be rather than in the colours of
// the surface behind it, which would read as values they are not; let go, the
// cut PartCAD draws is put in its place, in the same view. A result that keeps
// its outside alone is cut hollow, and is clipped as it will be cut: its inside
// drawn as the inside of its own walls, in their colours, and nothing grey.
//
// The Warpage tab's model is the design with a node per face and edge, named as
// its list names them. One selected there is shown by fading the rest to a
// ghost of the part ('highlight'), and never by a colour of its own: its colour
// is how far out it is. That model is the run's own: drawn again by the controls
// it is one surface, so selecting a face or an edge puts the run's own back.
//

import * as THREE from 'three';
import { GLTF, GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { CSS2DRenderer } from 'three/examples/jsm/renderers/CSS2DRenderer.js';

import { CaeResultView } from './analysis';
import { CaeControls, CaeDrawAsk, MODEL_TYPE } from './caeControls';
import { drawLegend } from './caeLegend';
import { drawPoints, drawResults, rowsOf } from './caeResults';
import { fadeAllBut } from './caeHighlight';
import { DEFAULT_COLOR } from './appearance';
import {
    SceneFrame,
    boundsFromStage,
    clippingPlanes,
    matchOrthographic,
    placeCamera,
    poleOf,
    readViewpoint,
    toStage,
} from './cameraView';
import { MARK_COLORS, Mark, Point, conditionMarks, cssColor, findingMarks, pinColor } from './caeMarks';
import { el, empty, placeholder, Waiting, waitingLine, working } from './dom';
import { Z_UP_TO_Y_UP } from './frames';
import { GridPlanes, GridSize, NO_GRID, gridSize } from './grid';
import { clearGrid, fillGrid } from './gridScene';
import { IMAGE_TYPES, ImageView } from './image';
import { LOOK_CHANGED } from './look';
import { CaeData, CaeDrawData, CaeFinding, analysisName, isAnalysis } from './messages';
import { TypeReads } from './reads';
import { Bounds } from './section';
import { Navigable, onScreen, spaceMouse } from './spacemouse';
import {
    ClippingGroup,
    SOFTWARE_TRIANGLE_BUDGET,
    Surface,
    UNCLIPPED,
    boxesOf,
    createSurface,
    replaceSurface,
    disposeBoxes,
    lookOf,
    softwareNotice,
    trianglesOf,
} from './surface';
import { Pole, Viewpoint } from './viewpoint';

/** How much of the pane the findings take when there are any. */
const FINDINGS_SHARE = '20%';

/**
 * The colour the inside of a result is drawn in while it is clipped and not yet
 * cut: a grey that is none of the ramp's, so that nobody reads it as a value.
 */
const PREVIEW_CAP = 0x8c8c8c;

/** The mesh formats the 3D viewer can load, by file extension. */
const MESH_TYPES = new Set(['glb', 'gltf', 'stl']);

/**
 * The light a result is drawn in: flat and even, and nothing else.
 *
 * A result plot's colours are the answer; a rig that shades them is a rig that
 * changes the answer. The hemisphere is there so that a model of one colour still
 * reads as a shape. Given as three's GPU renderers take it; the painter, which
 * has no pi in its Lambert term, takes each over pi and so draws the same light.
 */
const AMBIENT_INTENSITY = 2.2;
const HEMISPHERE_INTENSITY = 1.0;

/**
 * A mesh, turned and zoomed with an orbit camera.
 *
 * Built the first time a 3D result arrives and kept afterwards: a GPU context
 * is not free, and the 3D view in this panel already holds one.
 *
 * What it draws with is chosen as the 3D view's is ('surface.ts'): WebGL, else
 * WebGPU, else the canvas painter - so a window with no GPU it can use shows an
 * analysis's result flat-shaded rather than not at all. It draws only when the
 * camera moved or the pane changed size, on every backend, as the 3D view does
 * (see 'invalidate' there). Drawn by the painter, a closed result is drawn
 * front-side only (as the 3D view draws a solid, for the same reason), and a big
 * one is drawn as boxes while it is being turned.
 */
class MeshView {
    private surface: Surface | undefined;
    /** Settles once there is something to draw with; 'show' waits on it. */
    private readonly ready: Promise<Surface | undefined>;
    private readonly scene = new THREE.Scene();
    private readonly camera = new THREE.PerspectiveCamera(50, 1, 0.01, 100000);
    /**
     * What draws the mesh without perspective, as a copy of 'camera' - which is
     * the one the controls and the view panel move either way, as in the 3D
     * view (see 'flatCamera' there).
     */
    private readonly flatCamera = new THREE.OrthographicCamera();
    /** Whether the mesh is drawn in perspective, as the view panel says. */
    private perspective = true;
    /** The sphere about the model, as it was framed: how far the flat camera has to stand back. */
    private readonly sphere = new THREE.Sphere();
    private controls: OrbitControls | undefined;
    /** This view as the SpaceMouse moves it, for as long as the view exists. */
    private navigable: Navigable | undefined;
    private observer: ResizeObserver | undefined;
    private notice: HTMLElement | undefined;
    /** Its light, which the painter is given less of ('light'). */
    private readonly ambient = new THREE.AmbientLight(0xffffff);
    private readonly hemisphere = new THREE.HemisphereLight(0xffffff, 0x444444);
    /** The whole result: what the view is framed on, and what is clipped while a section slider is moved. */
    private model: THREE.Object3D | undefined;
    /** The result cut to a section by PartCAD, drawn instead of the whole while nothing is being clipped. */
    private cut: THREE.Object3D | undefined;
    /** Counted up for every whole result asked to be shown, for the same reason as 'cutShown'. */
    private showing = 0;
    /** Counted up for every cut asked to be drawn, so that a slow parse does not put back an older one. */
    private cutShown = 0;
    /** The last of those drawn, or that could not be: a cut is being parsed while the two differ. */
    private cutSettled = 0;
    /**
     * The clipping was asked to stop while a cut was being parsed: it stops as
     * the cut is drawn, so that the whole result is not drawn unclipped between.
     */
    private unclipWithCut = false;
    /** A clip asked for before there was a result to clip: applied to it as it is shown. */
    private clipWanted: { box: Bounds; solid: boolean } | undefined;
    /** The boxes a big cut is drawn as by the painter while it is turned, as the whole result's are. */
    private cutBoxes: THREE.Group | undefined;
    /** What the model and the cut are put on the stage in: what a GPU clips. */
    private readonly stage = new ClippingGroup();
    /**
     * The whole result clipped while a slider is moved: whether it is cut solid,
     * the flat faces behind the cut when it is, and the materials turned - each
     * with the side it is turned back to.
     */
    private preview:
        | { solid: boolean; caps: THREE.Mesh[]; cap: THREE.Material; turned: Map<THREE.Material, THREE.Side> }
        | undefined;
    /** The boxes a big model is drawn as by the painter while it is turned. */
    private boxes: THREE.Group | undefined;
    /** The one feature shown in full, the rest being faded; null for all of them. */
    private highlighted: string | null = null;
    private frameRequest: number | undefined;
    /** Whether there is something new to draw; nothing is drawn otherwise, on any backend. */
    private dirty = true;
    private readonly invalidate = () => {
        this.dirty = true;
    };
    private disposed = false;
    /**
     * How the stage relates to PartCAD's frame, which is the file's to say: a
     * glTF is metres and Y up by its specification, so it is PartCAD's frame
     * converted as the 3D view's is; an STL states no frame at all, and is taken
     * as the coordinates it holds - Y up on the stage, as three draws it.
     */
    private frameOf: SceneFrame = { size: 0.001, yUp: true, offset: [0, 0, 0] };
    /**
     * The grid and the axes, in PartCAD's frame put on the stage as 'frameOf'
     * says. On the scene and not the stage, so that a section clips the result
     * and leaves them whole, as the 3D view's are.
     */
    private readonly grid = new THREE.Group();
    /** Which planes the Grid boxes ask the grid on, and whether the Axes box asks for the axes. */
    private gridPlanes: GridPlanes = NO_GRID;
    private axesShown = false;
    /** How the grid is sized for the whole result; undefined before it is shown. */
    private gridSizeOf: GridSize | undefined;
    /** What lays the axes' numbers and names over the canvas. */
    private labels: CSS2DRenderer | undefined;
    /** Told whenever the camera moves: the view panel. */
    public onViewChange: (() => void) | undefined;
    /** What is drawn on the result besides its colours ('caeMarks.ts'), as it was last asked for. */
    private marksWanted: Mark[] = [];
    /** Those marks, in the scene - not on the stage: a condition is not clipped away with the part it is on. */
    private marks: THREE.Group | undefined;
    /** Whether they are drawn, as the box beside the model says. */
    private marksOn = true;
    /** The pin drawn larger, while its finding is pointed at in the list. */
    private pointedAt: number | undefined;
    /** Whether the camera was framed on a result yet: one coloured again is looked at from where it was. */
    private wasFramed = false;

    constructor(private readonly host: HTMLElement) {
        host.classList.add('cae-canvas');
        this.scene.add(this.stage);
        this.grid.matrixAutoUpdate = false;
        this.grid.userData[UNCLIPPED] = true;
        this.scene.add(this.grid);
        this.scene.add(this.ambient, this.hemisphere);
        this.ready = createSurface('the analysis view').then((surface) => {
            if (this.disposed) {
                // Replaced while the surface was being made: nobody will draw
                // with it, and a GPU context left behind is one fewer for the
                // panel.
                surface.dispose();
                return undefined;
            }
            this.attach(surface);
            return surface;
        });
    }

    private get software(): boolean {
        return this.surface?.backend === 'software';
    }

    private attach(surface: Surface): void {
        this.surface = surface;
        this.host.appendChild(surface.domElement);
        // Over the canvas, as the 3D view's callouts are, for the axes' labels.
        this.labels = new CSS2DRenderer();
        this.labels.domElement.className = 'callouts';
        this.host.appendChild(this.labels.domElement);

        const controls = new OrbitControls(this.camera, surface.domElement);
        controls.enableDamping = true;
        controls.addEventListener('change', () => {
            this.dirty = true;
            this.onViewChange?.();
        });
        this.controls = controls;
        // A context given back is an empty canvas, and a page shown again may
        // have lost its last frame (see the 3D view's 'invalidate').
        surface.domElement.addEventListener('webglcontextrestored', this.invalidate);
        document.addEventListener('visibilitychange', this.invalidate);
        // Against the background the 3D view draws anything but a scene against
        // - the user's setting, else PartCAD's - and again when that changes. Its
        // light is its own (see 'AMBIENT_INTENSITY'): a result's colours are the
        // answer, and only what they are seen against is a matter of taste.
        this.lookAgain();
        window.addEventListener(LOOK_CHANGED, this.lookAgain);

        // A result is turned with the SpaceMouse as the 3D tab's model is, while
        // its tab is on screen, and "Fit" frames it the way it was first shown.
        this.navigable = {
            camera: this.camera,
            target: controls.target,
            shown: () => onScreen(this.host),
            fit: () => {
                if (this.model !== undefined) {
                    this.frame(this.model);
                }
            },
            moving: (moving) => controls.dispatchEvent({ type: moving ? 'start' : 'end' }),
        };
        spaceMouse.attach(this.navigable);

        this.light();
        this.sayOnCpu();
        // What is drawn - the whole result, or the cut in its place - is turned
        // as its boxes, when the painter draws it and it is big enough to have any.
        const turn = (object: THREE.Object3D | undefined, boxes: THREE.Group | undefined): void => {
            if (boxes !== undefined && object?.visible === true) {
                object.visible = false;
                boxes.visible = true;
            }
        };
        controls.addEventListener('start', () => {
            turn(this.model, this.boxes);
            turn(this.cut, this.cutBoxes);
        });
        controls.addEventListener('end', () => {
            let turned = false;
            for (const boxes of [this.boxes, this.cutBoxes]) {
                if (boxes?.visible === true) {
                    boxes.visible = false;
                    turned = true;
                }
            }
            if (turned) {
                this.present();
                this.dirty = true;
            }
        });

        this.observer = new ResizeObserver(() => this.resize());
        this.observer.observe(this.host);
        surface.onReplaced?.((next) => this.drawInSoftware(next));
    }

    private light(): void {
        // The painter has no pi in its Lambert term (see 'painter.ts').
        const scale = this.software ? 1 / Math.PI : 1;
        this.ambient.intensity = AMBIENT_INTENSITY * scale;
        this.hemisphere.intensity = HEMISPHERE_INTENSITY * scale;
    }

    private sayOnCpu(): void {
        if (this.surface?.onCpu === true) {
            this.notice = softwareNotice();
            this.host.appendChild(this.notice);
        }
    }

    /**
     * Go on with the painter, 'next', where WebGL stopped working (see
     * 'Surface.onReplaced'), with the result and its cut as they are looked at.
     */
    private drawInSoftware(next: Surface): void {
        const before = this.surface;
        if (this.disposed || before === undefined) {
            return;
        }
        // The painter clips nothing: a slider being moved draws what there is.
        this.endPreview();
        this.present();
        this.surface = next;
        replaceSurface(before, next, this.controls);
        this.light();
        this.sayOnCpu();
        if (this.model !== undefined) {
            paintable(this.model);
            this.boxes = this.boxesFor(this.model);
        }
        if (this.cut !== undefined) {
            paintable(this.cut);
            this.cutBoxes = this.boxesFor(this.cut);
        }
        this.lookAgain();
        this.resize();
    }

    /** What 'object' is drawn as while it is turned, on the scene: its boxes, for a big one the painter draws. */
    private boxesFor(object: THREE.Object3D): THREE.Group | undefined {
        if (!this.software || trianglesOf(object) <= SOFTWARE_TRIANGLE_BUDGET) {
            return undefined;
        }
        const boxes = boxesOf(object, DEFAULT_COLOR);
        this.scene.add(boxes);
        return boxes;
    }

    /**
     * Draw 'bytes' as the result. 'framed', false, keeps where it is looked at
     * from: the same result coloured again ('cae.render'), not another one.
     */
    public async show(bytes: Uint8Array, extension: string, framed = true): Promise<void> {
        // A cut asked for from here on is a cut of this result, and is drawn
        // over it whichever of the two is parsed first; one asked before is of
        // the result this one replaces.
        const cutsBefore = this.cutShown;
        const turn = ++this.showing;
        const object = extension === 'stl' ? loadStl(bytes) : await loadGltf(bytes, extension);
        await this.ready;
        if (this.disposed || this.surface === undefined || turn !== this.showing) {
            // Parsing a mesh outlives the tab it was parsed for easily. Whoever
            // disposed of this view has a newer one on screen, so drop what was
            // just built rather than adding it to a scene nobody draws. So with
            // a result shown since: the last one asked for stays, whichever of
            // the two is parsed first.
            dispose(object);
            return;
        }
        // Only now: until here the result on screen, and the grid drawn with
        // it, are still the one this replaces.
        this.frameOf =
            extension === 'stl'
                ? { size: 1, yUp: false, offset: [0, 0, 0] }
                : { size: 0.001, yUp: true, offset: [0, 0, 0] };
        if (this.software) {
            paintable(object);
        }
        this.drop(this.cutShown !== cutsBefore);
        this.model = object;
        fadeAllBut(object, this.highlighted);
        this.stage.add(object);
        this.boxes = this.boxesFor(object);
        // Sized by the whole result, and kept for its cuts: a section changes
        // what is drawn, not where PartCAD's origin is or how big the part is.
        // Before 'frame', which tells the view panel, whose readout says it.
        this.gridSizeOf = gridSize(this.bounds());
        this.drawGrid();
        if (framed || !this.wasFramed) {
            this.frame(object);
            this.wasFramed = true;
        } else {
            // Not framed, so told here: the panel's readout of the cells.
            this.onViewChange?.();
        }
        this.drawMarks();
        this.resize();
        const wanted = this.clipWanted;
        const unclip = this.unclipWithCut;
        this.clipWanted = undefined;
        if (wanted === undefined || !this.clip(wanted.box, wanted.solid)) {
            this.present();
        }
        // Applying it is no drag of its own: a stop asked for meanwhile still
        // waits for the cut being parsed.
        this.unclipWithCut = unclip && wanted !== undefined && this.cutShown !== this.cutSettled;
        this.start();
    }

    /**
     * Draw the result cut to a section in place of the whole one - or, null,
     * the whole one again - from where the view is looking now: a cut is the
     * same result, looked at as it was.
     */
    public async showCut(bytes: Uint8Array | null, extension: string): Promise<void> {
        const asked = ++this.cutShown;
        let object: THREE.Object3D | undefined;
        try {
            object =
                bytes === null ? undefined : extension === 'stl' ? loadStl(bytes) : await loadGltf(bytes, extension);
            await this.ready;
        } catch (error: unknown) {
            if (this.disposed || asked !== this.cutShown) {
                // A newer cut, or none, was asked for meanwhile: it is the one
                // waited for, and this one's failure is nobody's.
                return;
            }
            // The whole result in its place - not a cut of another section -
            // and the caller says why.
            this.settleCut(asked, undefined);
            throw error;
        }
        if (this.disposed || this.surface === undefined || asked !== this.cutShown) {
            // A newer cut, or none, was asked for while this one was parsed -
            // or there is no surface to draw it on.
            if (object !== undefined) {
                dispose(object);
            }
            if (asked === this.cutShown) {
                this.cutDone(asked);
            }
            return;
        }
        if (object !== undefined && this.software) {
            paintable(object);
        } else if (object !== undefined) {
            // A hollow cut is looked into: its walls are drawn from inside too.
            // A solid one is closed, and loses nothing by it.
            object.traverse((node) => {
                const mesh = node as THREE.Mesh;
                for (const material of !mesh.isMesh
                    ? []
                    : Array.isArray(mesh.material)
                      ? mesh.material
                      : [mesh.material]) {
                    material.side = THREE.DoubleSide;
                }
            });
        }
        this.settleCut(asked, object);
    }

    /** Draw 'object' - or nothing - as the cut 'asked' for, in place of the one drawn. */
    private settleCut(asked: number, object: THREE.Object3D | undefined): void {
        this.dropCut();
        this.cut = object;
        if (object !== undefined) {
            this.stage.add(object);
            this.cutBoxes = this.boxesFor(object);
        }
        this.cutDone(asked);
        this.present();
    }

    /** The cut 'asked' is drawn, or will not be: a clip asked to stop as it was, stops - or is not applied at all. */
    private cutDone(asked: number): void {
        this.cutSettled = asked;
        if (this.unclipWithCut) {
            this.unclipWithCut = false;
            this.clipWanted = undefined;
            this.endPreview();
        }
    }

    /** Take the cut, and its boxes, off the stage. */
    private dropCut(): void {
        if (this.cutBoxes !== undefined) {
            disposeBoxes(this.cutBoxes);
            this.cutBoxes = undefined;
        }
        if (this.cut !== undefined) {
            this.stage.remove(this.cut);
            dispose(this.cut);
            this.cut = undefined;
        }
    }

    /**
     * Draw these marks on the result - its conditions, its pinned findings -
     * in place of those drawn, once there is a result to size them by.
     */
    public setMarks(marks: Mark[]): void {
        this.marksWanted = marks;
        this.drawMarks();
    }

    /** Draw the marks, or leave them off: the box beside the model. */
    public showMarks(on: boolean): void {
        this.marksOn = on;
        if (this.marks !== undefined) {
            this.marks.visible = on;
            this.dirty = true;
        }
    }

    /** Draw the pin of finding 'number' larger - or, undefined, none - while it is pointed at in the list. */
    public pointAt(number: number | undefined): void {
        this.pointedAt = number;
        this.marks?.traverse((node) => {
            if (typeof node.userData.pin === 'number') {
                node.scale.setScalar(node.userData.pin === number ? 1.8 : 1);
            }
        });
        this.dirty = true;
    }

    private drawMarks(): void {
        this.dropMarks();
        if (this.model === undefined || this.surface === undefined || this.marksWanted.length === 0) {
            return;
        }
        // Sized by the result they are on, whatever units it came in: what
        // 'frame' measured it as.
        this.marks = markObjects(this.marksWanted, this.frameOf, this.sphere.radius || 1);
        this.marks.visible = this.marksOn;
        this.scene.add(this.marks);
        if (this.pointedAt !== undefined) {
            this.pointAt(this.pointedAt);
        }
        this.dirty = true;
    }

    private dropMarks(): void {
        if (this.marks !== undefined) {
            this.scene.remove(this.marks);
            dispose(this.marks);
            this.marks = undefined;
        }
    }

    /**
     * Clip the whole result to 'box' - PartCAD's frame, millimetres - while a
     * section slider is moved or PartCAD is cutting, or stop (null), when the
     * cut, if there is one, is what is drawn. Answers whether it could: the
     * painter cannot clip, and goes on drawing what it has.
     */
    public clip(box: Bounds | null, solid = true): boolean {
        if (this.disposed || this.software) {
            return box === null;
        }
        if (box !== null) {
            // A drag of its own: whatever stop was asked before it is over.
            this.unclipWithCut = false;
        }
        if (this.surface === undefined || this.model === undefined) {
            // Nothing to clip yet: clipped as it is shown. Asked to stop while
            // the cut that takes its place is parsed, the clip is kept for the
            // result all the same, and stops as that cut is drawn.
            if (box !== null) {
                this.clipWanted = { box, solid };
            } else if (this.clipWanted !== undefined && this.cutShown !== this.cutSettled) {
                this.unclipWithCut = true;
            } else {
                this.clipWanted = undefined;
            }
            return true;
        }
        if (box === null) {
            if (this.cutShown !== this.cutSettled) {
                this.unclipWithCut = true;
            } else {
                this.endPreview();
            }
            this.present();
            return true;
        }
        const planes = clippingPlanes(box, this.frameOf);
        if (this.preview !== undefined && this.preview.solid !== solid) {
            this.endPreview();
        }
        if (this.preview === undefined) {
            // Solid: a flat grey where the cut face will be - the far side of the
            // inside, drawn unlit - with the result's own faces drawn from the
            // front only so that the two do not fight over a pixel. Hollow: the
            // inside as it is, its faces drawn from both sides.
            const cap = new THREE.MeshBasicMaterial({ color: PREVIEW_CAP, side: THREE.BackSide });
            const made = { solid, caps: [] as THREE.Mesh[], cap, turned: new Map<THREE.Material, THREE.Side>() };
            this.model.traverse((node) => {
                const mesh = node as THREE.Mesh;
                if (!mesh.isMesh || node.userData.preview === true) {
                    return;
                }
                const side = solid ? THREE.FrontSide : THREE.DoubleSide;
                for (const material of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) {
                    if (material.side !== side && !made.turned.has(material)) {
                        made.turned.set(material, material.side);
                        material.side = side;
                        material.needsUpdate = true;
                    }
                }
                if (solid) {
                    const face = new THREE.Mesh(mesh.geometry, cap);
                    face.userData.preview = true;
                    mesh.add(face);
                    made.caps.push(face);
                }
            });
            this.preview = made;
        }
        this.surface.setClippingPlanes?.(planes);
        this.stage.clippingPlanes = planes;
        this.stage.enabled = true;
        this.present();
        return true;
    }

    /** Stop clipping, and take the flat faces of the preview away. */
    private endPreview(): void {
        const preview = this.preview;
        if (preview === undefined) {
            return;
        }
        for (const face of preview.caps) {
            face.removeFromParent();
        }
        preview.cap.dispose();
        preview.turned.forEach((side, material) => {
            material.side = side;
            material.needsUpdate = true;
        });
        this.preview = undefined;
        this.surface?.setClippingPlanes?.([]);
        this.stage.clippingPlanes = [];
        this.stage.enabled = false;
    }

    /**
     * Which of the two is drawn: the whole result while it is clipped or when
     * there is no cut, the cut otherwise - over the result it was cut from, and
     * so not before that is shown.
     */
    private present(): void {
        const clipping = this.preview !== undefined;
        const cut = this.cut !== undefined && this.model !== undefined;
        if (this.model !== undefined) {
            this.model.visible = clipping || !cut;
        }
        if (this.cut !== undefined) {
            this.cut.visible = cut && !clipping;
        }
        this.dirty = true;
    }

    /** Draw the coordinate grid on the planes the view panel's Grid boxes say. */
    public setGrid(planes: GridPlanes): void {
        this.gridPlanes = { ...planes };
        this.drawGrid();
    }

    /** Draw the three axes through the origin, with their ticks and numbers, as the view panel's Axes box says. */
    public setAxes(on: boolean): void {
        this.axesShown = on;
        this.drawGrid();
    }

    /** The sides of the grid's major and minor cells, in millimetres; undefined before the result is shown. */
    public gridSpacing(): { major: number; minor: number } | undefined {
        const size = this.gridSizeOf;
        return size === undefined ? undefined : { major: size.spacing, minor: size.minor };
    }

    /**
     * Put the grid and the axes on the scene again, as the boxes say, with
     * PartCAD's frame put where the result's file says it is ('frameOf'): turned
     * Z up to Y up and scaled to metres for a glTF, as it is for an STL.
     */
    private drawGrid(): void {
        fillGrid(this.grid, this.gridPlanes, this.axesShown, this.model === undefined ? undefined : this.gridSizeOf);
        const { size, yUp, offset } = this.frameOf;
        this.grid.matrix
            .makeRotationX(yUp ? Z_UP_TO_Y_UP : 0)
            .multiply(new THREE.Matrix4().makeScale(size, size, size))
            .setPosition(offset[0], offset[1], offset[2]);
        this.grid.matrixWorldNeedsUpdate = true;
        this.dirty = true;
    }

    /** How big the whole result is, in PartCAD's frame: what the section sliders span; undefined before it is shown. */
    public bounds(): Bounds | undefined {
        if (this.model === undefined) {
            return undefined;
        }
        return boundsFromStage(new THREE.Box3().setFromObject(this.model), this.frameOf);
    }

    /** Where the camera is looking from, in PartCAD's frame; undefined before a model is shown. */
    public viewpoint(): Viewpoint | undefined {
        if (this.model === undefined || this.controls === undefined) {
            return undefined;
        }
        return readViewpoint(this.camera, this.controls.target, this.frameOf);
    }

    /** What the camera turns about, in PartCAD's terms (see 'frameOf'). */
    public get pole(): Pole {
        return poleOf(this.frameOf);
    }

    /** Look from where the view panel says. */
    public setViewpoint(viewpoint: Viewpoint): void {
        if (this.model === undefined || this.controls === undefined) {
            return;
        }
        placeCamera(this.camera, this.controls.target, viewpoint, this.frameOf);
        this.controls.update();
        this.dirty = true;
    }

    /** The view the model was first shown in: the view panel's "Reset". */
    public fit(): void {
        if (this.model !== undefined) {
            this.frame(this.model);
        }
    }

    /** Fade everything but the feature of this name - as its node is named in the file - or, null, nothing. */
    public highlight(feature: string | null): void {
        this.highlighted = feature;
        if (this.model !== undefined) {
            fadeAllBut(this.model, feature);
        }
        this.dirty = true;
    }

    /** Draw in perspective, or without it: the view panel's projection. */
    public setPerspective(perspective: boolean): void {
        this.perspective = perspective;
        this.dirty = true;
    }

    /** The camera the mesh is drawn with now: 'camera', or 'flatCamera' following it. */
    private drawingCamera(): THREE.Camera {
        if (this.perspective || this.model === undefined || this.controls === undefined) {
            return this.camera;
        }
        const target = this.controls.target;
        const reach = target.distanceTo(this.sphere.center) + this.sphere.radius;
        matchOrthographic(this.flatCamera, this.camera, target, reach);
        return this.flatCamera;
    }

    /** Put the whole model in view, whatever units and origin it came in. */
    private frame(object: THREE.Object3D): void {
        const box = new THREE.Box3().setFromObject(object);
        if (box.isEmpty() || this.controls === undefined) {
            return;
        }
        const size = box.getSize(new THREE.Vector3());
        const center = box.getCenter(new THREE.Vector3());
        const extent = Math.max(size.x, size.y, size.z) || 1;
        const distance = extent * 2.2;
        box.getBoundingSphere(this.sphere);

        this.camera.near = extent / 1000;
        this.camera.far = extent * 100;
        this.camera.position.set(center.x + distance, center.y + distance * 0.6, center.z + distance);
        this.camera.updateProjectionMatrix();
        this.controls.target.copy(center);
        this.controls.update();
        this.dirty = true;
        this.onViewChange?.();
    }

    private readonly lookAgain = (): void => {
        this.surface?.setBackground(lookOf(undefined).background);
        this.dirty = true;
    };

    private start(): void {
        if (this.frameRequest !== undefined || this.disposed) {
            return;
        }
        const tick = () => {
            this.frameRequest = requestAnimationFrame(tick);
            if (this.navigable !== undefined && spaceMouse.drive(this.navigable, performance.now())) {
                this.dirty = true;
            }
            this.controls?.update();
            if (this.surface === undefined || !this.dirty) {
                // The picture on screen is still the picture: a frame is every
                // triangle of the result again, on the GPU or the CPU, so it is
                // not redrawn for nothing.
                return;
            }
            this.dirty = false;
            const camera = this.drawingCamera();
            this.surface.render(this.scene, camera);
            this.labels?.render(this.scene, camera);
        };
        this.frameRequest = requestAnimationFrame(tick);
    }

    /**
     * Take the model, its cut and their boxes off the stage - but for a cut
     * asked for since the model that replaces this one was ('keepCut'), which
     * is of that one.
     */
    private drop(keepCut = false): void {
        this.endPreview();
        if (!keepCut) {
            // The cut a stop was waiting for goes too.
            this.unclipWithCut = false;
        }
        if (this.boxes !== undefined) {
            disposeBoxes(this.boxes);
            this.boxes = undefined;
        }
        if (!keepCut) {
            this.dropCut();
            this.cutShown += 1;
            this.cutSettled = this.cutShown;
        }
        if (this.model !== undefined) {
            this.stage.remove(this.model);
            dispose(this.model);
            this.model = undefined;
            // Sized for the result that went: the next one sizes it again.
            this.gridSizeOf = undefined;
            clearGrid(this.grid);
        }
        this.dropMarks();
    }

    /**
     * Give the GPU back.
     *
     * A GPU context is a scarce thing - a browser keeps a handful and drops the
     * oldest when asked for one too many - and a render loop that nothing
     * disposes of keeps drawing a canvas nobody can see. So every analysis that
     * replaces this view has to end it, not merely stop referring to it.
     */
    public dispose(): void {
        this.disposed = true;
        if (this.frameRequest !== undefined) {
            cancelAnimationFrame(this.frameRequest);
            this.frameRequest = undefined;
        }
        this.observer?.disconnect();
        document.removeEventListener('visibilitychange', this.invalidate);
        window.removeEventListener(LOOK_CHANGED, this.lookAgain);
        if (this.navigable !== undefined) {
            spaceMouse.detach(this.navigable);
            this.navigable = undefined;
        }
        this.controls?.dispose();
        this.drop();
        this.labels?.domElement.remove();
        this.labels = undefined;
        this.notice?.remove();
        if (this.surface !== undefined) {
            this.surface.dispose();
            this.surface.domElement.remove();
            this.surface = undefined;
        }
        this.host.classList.remove('cae-canvas');
    }

    /** Match the canvas to the pane, which has no size at all while hidden. */
    public resize(): void {
        const width = this.host.clientWidth;
        const height = this.host.clientHeight;
        if (this.disposed || this.surface === undefined || width === 0 || height === 0) {
            return;
        }
        this.camera.aspect = width / height;
        this.camera.updateProjectionMatrix();
        this.surface.setSize(width, height);
        this.labels?.setSize(width, height);
        this.dirty = true;
    }
}

/**
 * The marks as three draws them, on the stage's frame and sized by 'radius',
 * the sphere about the result in the stage's units.
 *
 * Flat colours, as the result is drawn - nothing here is lit - and of meshes
 * alone, which every backend draws, the painter's included: a fixture a cube,
 * a load an arrow whose tip is where it lands, pointing the way it pulls, a
 * temperature, a heat, a cooling and an outlet a ball where it is, and a pin a
 * ball on a stalk leaning up from where its finding is. Drawn over the model,
 * so that a condition on its far side is still found, and never clipped.
 */
function markObjects(marks: Mark[], frame: SceneFrame, radius: number): THREE.Group {
    const group = new THREE.Group();
    group.name = 'marks';
    const size = radius * 0.1;
    const origin = new THREE.Vector3(...toStage([0, 0, 0], frame));
    const along = (direction: Point): THREE.Vector3 =>
        new THREE.Vector3(...toStage(direction, frame)).sub(origin).normalize();
    // A pin leans off the vertical, so that it does not stand in a load's arrow,
    // which comes down from above to where it lands.
    const up = along([0.45, 0.45, 1]);
    const material = (color: number) => new THREE.MeshBasicMaterial({ color });
    const yAxis = new THREE.Vector3(0, 1, 0);
    // A shaft and a head pointing along 'direction', its tip at the origin of 'parent'.
    const arrow = (parent: THREE.Object3D, direction: THREE.Vector3, length: number, color: number): void => {
        const head = length * 0.3;
        const shaft = new THREE.Mesh(
            new THREE.CylinderGeometry(size * 0.25, size * 0.25, length - head, 12),
            material(color),
        );
        shaft.position.y = -(head + (length - head) / 2);
        // A cone points along +Y, its tip half its height above its middle.
        const cone = new THREE.Mesh(new THREE.ConeGeometry(size * 0.7, head, 16), material(color));
        cone.position.y = -head / 2;
        const turned = new THREE.Group();
        turned.add(shaft, cone);
        turned.quaternion.setFromUnitVectors(yAxis, direction);
        parent.add(turned);
    };
    for (const mark of marks) {
        const at = new THREE.Vector3(...toStage(mark.at, frame));
        const node = new THREE.Group();
        node.position.copy(at);
        node.name = mark.label;
        switch (mark.kind) {
            case 'fix':
                node.add(
                    new THREE.Mesh(
                        new THREE.BoxGeometry(size * 1.2, size * 1.2, size * 1.2),
                        material(MARK_COLORS.fix),
                    ),
                );
                break;
            case 'load':
                if (mark.direction === undefined) {
                    // Which way it pushes is not known: where it is, and no arrow.
                    node.add(new THREE.Mesh(new THREE.SphereGeometry(size * 0.6, 16, 12), material(MARK_COLORS.load)));
                } else {
                    arrow(node, along(mark.direction), radius * 0.5, MARK_COLORS.load);
                }
                break;
            case 'finding':
            case 'peak': {
                const color = mark.kind === 'peak' ? MARK_COLORS.peak : pinColor(mark.severity);
                const height = radius * 0.3;
                const stalk = new THREE.Mesh(
                    new THREE.CylinderGeometry(size * 0.12, size * 0.12, height, 8),
                    material(color),
                );
                stalk.position.copy(up.clone().multiplyScalar(height / 2));
                stalk.quaternion.setFromUnitVectors(yAxis, up);
                const ball = new THREE.Mesh(new THREE.SphereGeometry(size * 0.55, 16, 12), material(color));
                ball.position.copy(up.clone().multiplyScalar(height));
                node.add(stalk, ball);
                if (mark.number !== undefined) {
                    node.userData.pin = mark.number;
                }
                break;
            }
            default:
                node.add(
                    new THREE.Mesh(new THREE.SphereGeometry(size * 0.6, 16, 12), material(MARK_COLORS[mark.kind])),
                );
        }
        group.add(node);
    }
    // Drawn after the result, and over it: a mark the result hides is still a
    // mark the reader is looking for.
    group.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (mesh.isMesh) {
            mesh.renderOrder = 1;
            const drawn = mesh.material as THREE.MeshBasicMaterial;
            drawn.depthTest = false;
            drawn.transparent = true;
            drawn.opacity = 0.9;
        }
    });
    return group;
}

/**
 * Ready a result for the painter.
 *
 * Two things a GPU takes in its stride and the painter does not. Its 'Projector'
 * reads a colour attribute as three floats a vertex, which is what an STL's
 * colours are and not what glTF has to be - 'COLOR_0' may be RGBA, and may be
 * bytes or shorts scaled to 0..1 - so every colour attribute is rewritten as
 * that. And it orders whole triangles by depth rather than each pixel, so a far
 * face can stripe the near one: a result is the surface of a part, which is
 * closed, so it is drawn front-side only and its far side is not drawn at all.
 * (A texture is beyond the painter either way: a face is one colour.)
 */
function paintable(object: THREE.Object3D): void {
    object.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (!mesh.isMesh) {
            return;
        }
        const geometry = mesh.geometry as THREE.BufferGeometry;
        const color = geometry.getAttribute('color');
        if (
            color !== undefined &&
            (color.itemSize !== 3 || color.normalized || !(color.array instanceof Float32Array))
        ) {
            const rgb = new Float32Array(color.count * 3);
            for (let i = 0; i < color.count; i++) {
                // 'getX' and the rest undo the normalisation; the alpha is dropped.
                rgb[i * 3] = color.getX(i);
                rgb[i * 3 + 1] = color.getY(i);
                rgb[i * 3 + 2] = color.getZ(i);
            }
            geometry.setAttribute('color', new THREE.BufferAttribute(rgb, 3));
        }
        const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
        for (const material of materials) {
            material.side = THREE.FrontSide;
        }
    });
}

function loadStl(bytes: Uint8Array): THREE.Object3D {
    const geometry = new STLLoader().parse(toArrayBuffer(bytes));
    geometry.computeVertexNormals();
    return new THREE.Mesh(geometry, resultMaterial(geometry));
}

/**
 * What a mesh with no material of its own is drawn with: an STL, or a glTF
 * primitive that names none.
 *
 * Flat light's material, Lambert, in the default colour - unless the mesh carries
 * colours per vertex. A result mesh that does is a result mesh whose colours are
 * the finding, and they are drawn as they are: over white, which multiplies them
 * by nothing, rather than over a colour that would tint every one of them.
 */
function resultMaterial(geometry: THREE.BufferGeometry): THREE.Material {
    const colored = geometry.hasAttribute('color');
    return new THREE.MeshLambertMaterial({
        color: colored ? 0xffffff : DEFAULT_COLOR,
        vertexColors: colored,
        side: THREE.DoubleSide,
    });
}

/**
 * Give every primitive of a glTF that names no material the one an STL gets.
 *
 * glTF lets a primitive leave its material out, and the loader then draws it with
 * a default of its own: white, fully metallic and fully rough, which under this
 * view's light - no environment for a metal to reflect - is a dark grey whatever
 * the part is. Which material is that default is told by the parser rather than
 * by a name: every material the file defines is associated with its index in the
 * file, and the default, which the file never defined, is associated with none.
 * A material the file does define is kept as it is.
 */
function ownMaterials(gltf: GLTF): void {
    gltf.scene.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (!mesh.isMesh) {
            return;
        }
        // The default is shared by every primitive the loader gave it to, and held
        // by nothing once each has its own; freeing it more than once is harmless.
        const own = (material: THREE.Material) => {
            if (gltf.parser.associations.get(material)?.materials !== undefined) {
                return material;
            }
            material.dispose();
            return resultMaterial(mesh.geometry);
        };
        mesh.material = Array.isArray(mesh.material) ? mesh.material.map(own) : own(mesh.material);
    });
}

async function loadGltf(bytes: Uint8Array, extension: string): Promise<THREE.Object3D> {
    const loader = new GLTFLoader();
    const buffer = toArrayBuffer(bytes);
    return await new Promise<THREE.Object3D>((resolve, reject) => {
        try {
            // A '.gltf' may be JSON pointing at files beside it, which a webview
            // has no way to fetch - and must not try to: the CSP forbids it, a
            // 'data:' URI included. So the daemon sends any glTF it can read as
            // a '.glb' holding all it draws ('cae_section.as_glb'), which this
            // tells apart by its first bytes, whatever the extension says. The
            // empty resource path makes any reference left fail as the error it
            // is, rather than as a silent half-loaded model.
            loader.parse(
                buffer,
                '',
                (gltf) => {
                    ownMaterials(gltf);
                    resolve(gltf.scene);
                },
                reject,
            );
        } catch (error: unknown) {
            reject(error instanceof Error ? error : new Error(`${extension}: ${error}`));
        }
    });
}

function toArrayBuffer(bytes: Uint8Array): ArrayBuffer {
    return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;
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
 * What one analysis tab shows of the scenario selected in it: the results band,
 * the model band and the findings band.
 *
 * Built into the host 'analysis.ts' gives it - under the implementation field,
 * beside the list of scenarios - and owned for the life of the panel, as that
 * pane is. Which scenario's answer it is drawing is not its business: it draws
 * what it is handed, and ends whatever it drew before.
 */
export class CaeResult implements CaeResultView {
    private readonly results = el('div', 'cae-results');
    /** The model band: the model, and beside it what it is drawn with ('side'). */
    private readonly model = el('div', 'cae-model');
    /** Where the model itself is drawn, or why it is not. */
    private readonly stage = el('div', 'cae-stage');
    /** The column beside the model: its legend and the conditions drawn on it, there only while there is either. */
    private readonly side = el('div', 'cae-side');
    /** In the column: the legend, drawn again whenever the model is coloured again. */
    private readonly legendHost = el('div', 'cae-legend-host');
    /** In the column: what of the result to draw ('caeControls.ts'). */
    private readonly controlsHost = el('div', 'cae-controls');
    private readonly controls = new CaeControls(
        this.controlsHost,
        (ask) => this.askDraw(ask),
        () => this.stop(),
    );
    /** What the result's types read ('output.formats'), once known: what the controls are enabled by. */
    private reads: TypeReads | undefined;
    /** The answer on screen, whose legend and controls are drawn again when a cut of it is. */
    private current: CaeData | undefined;
    /** Whether the model on screen is coloured otherwise than the run's own ('showDrawn'). */
    private recoloured = false;
    /** The section the result is drawn cut to, as it is asked for ('setSectioned'), or null. */
    private section: Record<string, [number, number]> | null = null;
    /** Whether the cut on screen is of a choice of the controls rather than the run's own colours. */
    private recolouredCut = false;
    /** The choice asked last and not answered yet ('askDraw'): what the controls say is being drawn. */
    private asked: CaeDrawAsk | undefined;
    /** "Play"'s video over the model, while it plays: the element and its Blob URL. */
    private video: { element: HTMLVideoElement; url: string } | undefined;
    /**
     * Ask for the result drawn as the controls say - 'cae.render' - on behalf of
     * whoever shows this: the analysis view, which knows which run it is.
     */
    public onDraw: ((ask: CaeDrawAsk) => void) | undefined;
    /** Take back what is being drawn ('onDraw'), as "Stop" asks before it came. */
    public onStopDraw: (() => void) | undefined;
    /** Told when a point of a sweep is picked in the table of its results: whose model is wanted. */
    public onPoint: ((point: string) => void) | undefined;
    private readonly findings = el('div', 'cae-findings');
    private imageView: ImageView | undefined;
    private meshView: MeshView | undefined;
    /** Whether a mesh is drawn in perspective, as the view panel beside it says. */
    private perspective = true;
    /** The grid's planes and the axes, as the view panel says: kept for the next mesh, as 'perspective' is. */
    private gridPlanes: GridPlanes = NO_GRID;
    private axesShown = false;
    /** Whether the conditions and findings are drawn on the model, as its box says: kept for the next mesh too. */
    private marksShown = true;
    /** Told when that box is ticked or cleared, so that it is kept for the next Digital Thread. */
    public onMarks: ((on: boolean) => void) | undefined;
    /** That box, while the side column has one. */
    private marksBox: HTMLInputElement | undefined;
    /**
     * Which contents the model band is showing, counted up on every change.
     *
     * A solver's answer is slow and a mesh takes a moment to parse, so anything
     * that arrives late has to be able to tell whether the band it was meant for
     * is still the one on screen.
     */
    private shown = 0;
    /**
     * Told whenever what the model band holds changes - a mesh, a picture,
     * nothing - and whenever the mesh's camera moves: the view panel beside it.
     */
    public onViewChange: (() => void) | undefined;

    constructor(host: HTMLElement) {
        host.appendChild(this.results);
        this.model.appendChild(this.stage);
        this.model.appendChild(this.side);
        host.appendChild(this.model);
        host.appendChild(this.findings);
        this.setBusy(working('Waiting for PartCAD…'));
    }

    /** The pane while the solver is running, which is not a quick thing. */
    public setBusy(text: Waiting): void {
        drawResults(this.results, []);
        this.showFindings([]);
        this.clearModel();
        this.stage.appendChild(waitingLine(text));
    }

    /** A refusal, which for these tabs is usually the answer itself. */
    public showError(message: string): void {
        drawResults(this.results, []);
        this.showFindings([]);
        this.clearModel();
        this.stage.appendChild(el('p', 'error', message));
    }

    public render(data: CaeData): void {
        this.current = data;
        this.recoloured = false;
        this.recolouredCut = false;
        // What it worked out, above the model it explains: the numbers as data,
        // whatever the implementation logged about them.
        const points = data.points ?? [];
        const criteria = data.validation?.criteria ?? [];
        if (points.length > 0) {
            const drawn = data.point ?? points[0].point;
            drawPoints(this.results, points, drawn, criteria, data.quality_rows ?? [], (point) =>
                this.onPoint?.(point),
            );
        } else {
            drawResults(this.results, rowsOf(data), criteria, data.quality_rows ?? []);
        }
        const findings = data.findings ?? [];
        const conditions = conditionMarks(data.boundary, data.analysis);
        const pins = findingMarks(findings, data.scale?.limits);
        this.showFindings(findings, pins);
        const shown = this.clearModel();

        const extension = (data.extension || '').toLowerCase();
        if (!data.content) {
            // The analysis ran and the model did not come back: the daemon says
            // so in the log, and the findings above are the half that matters.
            this.stage.appendChild(
                placeholder(
                    data.filepath ? `The model was written to ${data.filepath}.` : 'The analysis returned no model.',
                ),
            );
            return;
        }

        if (IMAGE_TYPES[extension] !== undefined) {
            // A fresh one each time: 'clearModel()' disposed of whatever the
            // previous run put here, listeners included.
            this.imageView = new ImageView(this.stage);
            // Called by its title rather than by the command's word.
            const label = isAnalysis(data.analysis) ? analysisName(data.analysis) : data.analysis;
            this.imageView.show(data.content, IMAGE_TYPES[extension], `${label} result for ${data.object}`);
            this.showSide(data, [], false);
            return;
        }

        if (MESH_TYPES.has(extension)) {
            const view = new MeshView(this.stage);
            view.setPerspective(this.perspective);
            view.setGrid(this.gridPlanes);
            view.setAxes(this.axesShown);
            view.showMarks(this.marksShown);
            view.onViewChange = () => this.onViewChange?.();
            this.meshView = view;
            // Where the conditions are and the findings are about, on the
            // model they are of - a picture is the implementation's, and has
            // none drawn on it here.
            view.setMarks([...conditions, ...pins]);
            this.showSide(data, conditions, conditions.length + pins.length > 0);
            void view.show(data.content, extension).catch((error: unknown) => {
                if (shown !== this.shown) {
                    // A later run already replaced this band. Reporting now
                    // would wipe its result and blame it for an older failure.
                    return;
                }
                this.clearModel();
                this.stage.appendChild(el('p', 'error', `Failed to display the model: ${error}`));
            });
            return;
        }

        // A format the panel cannot draw is not a failed analysis. The findings
        // are above it and the file is on disk; say where, and name what could
        // have been drawn so an implementation author knows what to write.
        this.stage.appendChild(
            placeholder(
                `PartCAD cannot draw a '.${extension || 'unknown'}' here. The model is at ${data.filepath || 'an unknown location'}.\n` +
                    `Drawable here: ${[...MESH_TYPES].join(', ')} in 3D, ${Object.keys(IMAGE_TYPES).join(', ')} as a picture.`,
            ),
        );
    }

    /** What the result's types read, once known (undefined while asked): what the controls are enabled by. */
    public setReads(reads: TypeReads | undefined): void {
        this.reads = reads;
        this.controls.setReads(reads);
    }

    private askDraw(ask: CaeDrawAsk): void {
        if (this.onDraw === undefined) {
            return;
        }
        if (ask.format === MODEL_TYPE) {
            // A newer choice about the run takes the video back, playing or
            // still being drawn - the host takes back what is in flight for it.
            this.stopPlaying();
            this.controls.stopped();
            if (this.section !== null) {
                // Drawn cut, as the result on screen is (review D9).
                ask = { ...ask, section: this.section };
            }
        }
        this.asked = ask;
        this.controls.say(ask.format === MODEL_TYPE ? 'Colouring it again…' : 'Drawing it as a video…');
        this.onDraw(ask);
    }

    /**
     * What a choice of the controls drew ('cae.render'): the model coloured
     * again, in place of the one on screen and looked at from where it was,
     * with its legend - or "Play"'s video over it - or why not.
     */
    public showDrawn(ask: CaeDrawAsk, answer: CaeDrawData | undefined, error?: string, stopped = false): void {
        if (this.asked !== ask) {
            // Of a choice a newer one took the place of, or that "Stop" took
            // back: never drawn over what was asked since (review D8).
            return;
        }
        this.asked = undefined;
        if (stopped) {
            // Taken back before it was drawn (review D2): no longer said to be
            // drawing, and "Play" is "Play" again.
            this.controls.say(undefined);
            if (ask.format !== MODEL_TYPE) {
                this.controls.stopped();
            }
            return;
        }
        const drawn = answer?.exports?.[0];
        const content = drawn?.files?.[0]?.content;
        if (error !== undefined || !(content instanceof Uint8Array) || this.meshView === undefined) {
            this.controls.say(
                error ??
                    (answer?.failed?.length ? 'PartCAD could not draw it: the log says why.' : 'Nothing was drawn.'),
            );
            if (ask.format !== MODEL_TYPE) {
                this.controls.stopped();
            }
            return;
        }
        this.controls.say(undefined);
        if (ask.format !== MODEL_TYPE) {
            this.startPlaying(content, ask.format);
            return;
        }
        const view = this.meshView;
        const shown = this.shown;
        this.recoloured = true;
        // A video playing is of the choice before this one.
        this.stopPlaying();
        // Cut, where it was asked cut: drawn as the cut over the result, which
        // keeps the whole one as it was until the section is cleared and the
        // choice is drawn whole again (review D9).
        this.recolouredCut = ask.section !== undefined;
        const drawing = ask.section !== undefined ? view.showCut(content, 'glb') : view.show(content, 'glb', false);
        void drawing.catch((failure: unknown) => {
            if (shown === this.shown) {
                this.controls.say(`Failed to display the model: ${failure}`);
            }
        });
        empty(this.legendHost);
        drawLegend(this.legendHost, {
            ...(this.current ?? { object: '', analysis: '', findings: [] }),
            legend: drawn?.legend,
            bar: drawn?.bar,
        });
    }

    /**
     * The section the result is drawn cut to, or null: the controls stay, and
     * each choice of theirs is drawn cut to it, where the model is made and
     * keeping the scale (review D9). A model coloured otherwise than the run's
     * own is drawn cut again when the section changes, and whole again when it
     * goes, so that what is on screen and what the controls say never disagree.
     */
    public setSectioned(section: Record<string, [number, number]> | null): void {
        const before = JSON.stringify(this.section);
        this.section = section;
        if (JSON.stringify(section) === before) {
            return;
        }
        // A choice still being drawn was asked of the section before this one.
        const drawing = this.asked?.format === MODEL_TYPE ? this.asked : undefined;
        if (section === null) {
            if ((this.recoloured && this.recolouredCut) || drawing?.section !== undefined) {
                // The cut was of the choice on screen: the whole result drawn
                // by the same choice in its place.
                this.askDraw({ ...this.controls.asked(), format: MODEL_TYPE });
            }
            return;
        }
        if (this.recoloured || drawing !== undefined) {
            // Not the run's own colours the analysis's cut comes in.
            this.askDraw({ ...this.controls.asked(), format: MODEL_TYPE });
        }
    }

    /**
     * What the model on screen is coloured by, as "Save to ..." sends it with a
     * render - the field, the step, the range and the deformation its controls
     * drew it with - or nothing where it is the run's own colouring.
     */
    public drawnAs(): Record<string, unknown> {
        if (!this.recoloured) {
            return {};
        }
        return Object.fromEntries(Object.entries(this.controls.asked()).filter(([, value]) => value !== undefined));
    }

    /** "Stop": the video goes, and a video still being drawn is taken back (review D8). */
    private stop(): void {
        const drawing = this.asked;
        this.stopPlaying();
        if (drawing !== undefined && drawing.format !== MODEL_TYPE) {
            this.asked = undefined;
            this.controls.say(undefined);
            this.onStopDraw?.();
        }
    }

    /** "Play": the result as a video over the model, looping, until "Stop". */
    private startPlaying(content: Uint8Array, format: string): void {
        this.stopPlaying();
        const url = URL.createObjectURL(new Blob([toArrayBuffer(content)], { type: `video/${format}` }));
        const element = el('video', 'cae-video');
        element.src = url;
        element.autoplay = true;
        element.loop = true;
        element.muted = true;
        element.controls = true;
        element.playsInline = true;
        this.stage.appendChild(element);
        this.video = { element, url };
        this.controls.started();
    }

    private stopPlaying(): void {
        if (this.video !== undefined) {
            this.video.element.pause();
            this.video.element.remove();
            URL.revokeObjectURL(this.video.url);
            this.video = undefined;
        }
        this.controls.stopped();
    }

    /**
     * Draw the scenario's result cut to a section in place of the whole one on
     * screen - or, null, the whole one again - without framing it afresh. A cut
     * is only ever drawn over the mesh it was cut from: with none on screen,
     * there is nothing to draw it in.
     */
    public renderCut(data: CaeData | null, failed?: (error: unknown) => void): void {
        const view = this.meshView;
        if (view === undefined) {
            return;
        }
        const extension = (data?.extension || '').toLowerCase();
        if (data !== null && (!data.content || !MESH_TYPES.has(extension))) {
            return;
        }
        if (data !== null && this.recoloured) {
            // The run's own colours: the cut on screen, or asked, is of the
            // choice the controls say (review D9).
            return;
        }
        const shown = this.shown;
        void view.showCut(data?.content ?? null, extension).catch((error: unknown) => {
            // The view draws the whole result in the cut's place, which is
            // still worth looking at; whoever asked for the cut says why.
            if (shown === this.shown) {
                failed?.(error);
            }
        });
    }

    /**
     * Clip the whole mesh to a box - PartCAD's frame, millimetres - or stop;
     * whether this view could. 'solid' says how it will be cut: solid, with a
     * grey where the cut face will be, or hollow, its inside as it is.
     */
    public clip(box: Bounds | null, solid = true): boolean {
        return this.meshView?.clip(box, solid) ?? box === null;
    }

    /** How big the whole mesh is, in PartCAD's frame; undefined when there is none. */
    public bounds(): Bounds | undefined {
        return this.meshView?.bounds();
    }

    /** The canvas had no size while the tab was hidden; a renderer does not notice. */
    public resize(): void {
        this.meshView?.resize();
    }

    /** What the model band is: a mesh that can be looked at from anywhere, a picture, or nothing yet. */
    public get drawing(): 'mesh' | 'picture' | 'nothing' {
        return this.meshView !== undefined ? 'mesh' : this.imageView !== undefined ? 'picture' : 'nothing';
    }

    /** Where the mesh is looked at from, once there is one. */
    public viewpoint(): Viewpoint | undefined {
        return this.meshView?.viewpoint();
    }

    /** What the mesh's camera turns about. */
    public get pole(): Pole | undefined {
        return this.meshView?.pole;
    }

    public setViewpoint(viewpoint: Viewpoint): void {
        this.meshView?.setViewpoint(viewpoint);
    }

    /**
     * Draw the mesh in perspective, or without it. Kept here as well as passed
     * on, because every result is drawn by a new mesh view, and the next one is
     * drawn the way the panel says too.
     */
    public setPerspective(perspective: boolean): void {
        this.perspective = perspective;
        this.meshView?.setPerspective(perspective);
    }

    /** Back to the view the mesh was first shown in. */
    public fit(): void {
        this.meshView?.fit();
    }

    /** Draw the coordinate grid on these planes: on this mesh, and on every one after it. */
    public setGrid(planes: GridPlanes): void {
        this.gridPlanes = { ...planes };
        this.meshView?.setGrid(planes);
    }

    /** Draw the three axes, or not: on this mesh, and on every one after it. */
    public setAxes(on: boolean): void {
        this.axesShown = on;
        this.meshView?.setAxes(on);
    }

    /** Whether the conditions and findings are drawn on the model, as they were left: on this mesh and every one after it. */
    public get marksOn(): boolean {
        return this.marksShown;
    }

    /** Draw the conditions and findings on the model, or not, as they were left; nothing is told. */
    public setMarks(on: boolean): void {
        this.marksShown = on;
        this.meshView?.showMarks(on);
        if (this.marksBox !== undefined) {
            this.marksBox.checked = on;
        }
    }

    /** How big the grid's cells are on the mesh, in millimetres; undefined with no mesh shown. */
    public gridSpacing(): { major: number; minor: number } | undefined {
        return this.meshView?.gridSpacing();
    }

    /**
     * Show where one named face or edge of the mesh is; null for all of it as it
     * was. Only the run's own model has them by name, so a choice of the
     * controls on screen, being drawn or playing gives way to it.
     */
    public highlight(feature: string | null): void {
        if (
            feature !== null &&
            (this.recoloured || this.asked !== undefined || this.video !== undefined) &&
            this.meshView !== undefined
        ) {
            this.showOwn(this.meshView);
        }
        this.meshView?.highlight(feature);
    }

    /** The run's own model again, in place of what the controls drew, looked at from where that was. */
    private showOwn(view: MeshView): void {
        const own = this.current;
        const drawing = this.asked;
        this.stop();
        if (drawing?.format === MODEL_TYPE) {
            // 'stop' takes back a video alone. This answer will not be read
            // either, so the daemon is not left drawing it.
            this.asked = undefined;
            this.onStopDraw?.();
        }
        this.controls.say(undefined);
        // As it is drawn, and not as it was asked for: a drawing taken back
        // before it came left what was typed beside a model that is not it.
        this.controls.show(own?.choices, own?.scale, this.reads);
        if (!this.recoloured || !own?.content) {
            return;
        }
        this.recoloured = false;
        this.recolouredCut = false;
        const shown = this.shown;
        void view.show(own.content, (own.extension || '').toLowerCase(), false).catch((failure: unknown) => {
            if (shown === this.shown) {
                this.controls.say(`Failed to display the model: ${failure}`);
            }
        });
        empty(this.legendHost);
        drawLegend(this.legendHost, own);
    }

    /**
     * Empty the model band, ending whatever was drawing into it.
     *
     * 'empty()' takes the nodes away and nothing else: a 'MeshView' left behind
     * goes on holding a GPU context and asking for animation frames for a
     * canvas that is no longer in the document, and an 'ImageView' goes on
     * listening on the band. Both are ended here, and the count this returns is
     * how anything slow that was working for the old contents finds out.
     */
    private clearModel(): number {
        this.imageView?.dispose();
        this.imageView = undefined;
        this.meshView?.dispose();
        this.meshView = undefined;
        this.stopPlaying();
        empty(this.stage);
        this.showSide(undefined, [], false);
        this.shown += 1;
        // After the band is emptied and before whatever replaces it is drawn,
        // which says so again.
        queueMicrotask(() => this.onViewChange?.());
        return this.shown;
    }

    /**
     * The findings band: the bottom fifth of the pane, and nothing at all when
     * there are none.
     */
    private showFindings(findings: CaeFinding[], pins: Mark[] = []): void {
        empty(this.findings);
        this.findings.hidden = findings.length === 0;
        if (findings.length === 0) {
            return;
        }
        // The model takes what the results above it and this leave (see '.cae-body').
        this.findings.style.flex = `0 0 ${FINDINGS_SHARE}`;

        const heading = el(
            'div',
            'cae-findings-heading',
            `${findings.length} finding${findings.length === 1 ? '' : 's'}`,
        );
        this.findings.appendChild(heading);

        const list = el('ul', 'cae-findings-list');
        findings.forEach((finding, index) => {
            const item = el('li', 'cae-finding');
            const pin = pins.find((mark) => mark.kind === 'finding' && mark.number === index + 1);
            if (pin !== undefined) {
                // Pinned on the model where it says it is: the pin is drawn
                // larger while the finding is pointed at here.
                const badge = el('span', 'cae-pin', String(pin.number));
                badge.style.background = cssColor(pinColor(pin.severity));
                badge.title = 'Pinned on the model where this finding is';
                item.appendChild(badge);
                item.addEventListener('mouseenter', () => this.meshView?.pointAt(pin.number));
                item.addEventListener('mouseleave', () => this.meshView?.pointAt(undefined));
            }
            const severity = String(finding.severity ?? 'warning').toLowerCase();
            item.appendChild(el('span', `cae-severity cae-severity-${severity.replace(/[^a-z]/g, '')}`, severity));
            item.appendChild(el('span', 'cae-finding-message', String(finding.message ?? '')));
            if (finding.point) {
                item.appendChild(el('span', 'cae-finding-where', `at ${finding.point}`));
            }
            const where = finding.where ?? null;
            if (where) {
                item.appendChild(el('span', 'cae-finding-where', String(where)));
            }
            list.appendChild(item);
        });
        this.findings.appendChild(list);
    }

    /**
     * The column beside the model: the legend of 5.1 ('caeLegend.ts'), where
     * the answer has one; then each condition drawn on the model, in the
     * colour it is drawn in, and a box to leave the marks off, where there
     * are marks ('any'). There only while it has either.
     */
    private showSide(data: CaeData | undefined, conditions: Mark[], any: boolean): void {
        empty(this.side);
        this.marksBox = undefined;
        empty(this.legendHost);
        const legend = data !== undefined && drawLegend(this.legendHost, data);
        this.side.appendChild(this.legendHost);
        // What else of it to draw, for a model PartCAD coloured: never for a
        // picture, which is the implementation's own.
        this.controls.show(this.meshView !== undefined ? data?.choices : undefined, data?.scale, this.reads);
        this.side.appendChild(this.controlsHost);
        const under = data?.asked_under ?? [];
        this.side.hidden = !legend && !any && under.length === 0 && this.controlsHost.hidden;
        if (any) {
            this.drawToggle();
        }
        if (conditions.length === 0 && under.length === 0) {
            return;
        }
        this.side.appendChild(el('div', 'cae-side-heading', 'Conditions'));
        const list = el('ul', 'cae-conditions');
        for (const condition of conditions) {
            const item = el('li', 'cae-condition');
            const swatch = el('span', `cae-swatch cae-swatch-${condition.kind}`);
            swatch.style.background = cssColor(MARK_COLORS[condition.kind]);
            item.appendChild(swatch);
            item.appendChild(el('span', 'cae-condition-label', condition.label));
            list.appendChild(item);
        }
        for (const each of under) {
            // Of the world around it, and so drawn nowhere on it.
            const item = el('li', 'cae-condition');
            item.appendChild(el('span', 'cae-condition-label', `${each.name}: ${each.text}`));
            list.appendChild(item);
        }
        this.side.appendChild(list);
    }

    /** The box that leaves the marks off the model. */
    private drawToggle(): void {
        const toggle = el('label', 'cae-marks-toggle');
        const box = el('input');
        box.type = 'checkbox';
        box.checked = this.marksShown;
        this.marksBox = box;
        box.addEventListener('change', () => {
            this.marksShown = box.checked;
            this.meshView?.showMarks(box.checked);
            this.onMarks?.(box.checked);
        });
        toggle.appendChild(box);
        toggle.appendChild(document.createTextNode(' Conditions and findings on the model'));
        this.side.appendChild(toggle);
    }
}
