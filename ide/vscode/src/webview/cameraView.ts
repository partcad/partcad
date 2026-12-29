//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// A viewpoint ('viewpoint.ts') read off an orbit camera, and put back onto one.
//
// The view panel speaks PartCAD's frame - millimetres, Z up, the frame of the
// object's root - and a 3D pane draws in its own: the 3D view in glTF's (metres,
// Y up) with the model moved to the middle of the stage, an analysis's result in
// whatever its file states. 'SceneFrame' is the difference between the two, and
// these are the only functions that cross it, so the 3D view and the result view
// cannot come to disagree about which way X is.
//
// The camera's own up stays the stage's up, always: the orbit controls turn
// about it and keep it, which is what makes the navigation a turntable. A view
// straight down the pole is put a hair's breadth off it, on the side its up
// vector says (see 'viewpoint.ts'), which is the one place the controls let a
// camera be and still say which way round it is.
//

import * as THREE from 'three';

import {
    Pole,
    Vec3,
    Viewpoint,
    Y_POLE,
    Z_POLE,
    add,
    fromTurntable,
    normalize,
    scale,
    sub,
    toTurntable,
} from './viewpoint';
import { Bounds } from './section';

/**
 * How a stage's coordinates relate to PartCAD's: 'stage = rotate(point) * size
 * + offset', where the rotation is glTF's (x, z, -y) for a stage that is Y up
 * and none for one that is not.
 */
export interface SceneFrame {
    /** Stage units per millimetre: 0.001 for glTF's metres. */
    size: number;
    /** Whether the stage is Y up and PartCAD's Z is its Y, as glTF is. */
    yUp: boolean;
    /** Where PartCAD's origin is on the stage. */
    offset: Vec3;
}

/** The pole a stage's camera turns about, in PartCAD's terms: its Y, which is PartCAD's Z when the stage is glTF's. */
export function poleOf(frame: SceneFrame): Pole {
    return frame.yUp ? Z_POLE : Y_POLE;
}

function turn(vector: Vec3, frame: SceneFrame): Vec3 {
    return frame.yUp ? [vector[0], vector[2], -vector[1]] : vector;
}

function unturn(vector: Vec3, frame: SceneFrame): Vec3 {
    return frame.yUp ? [vector[0], -vector[2], vector[1]] : vector;
}

/** A point of PartCAD's frame, on the stage. */
export function toStage(point: Vec3, frame: SceneFrame): Vec3 {
    return add(scale(turn(point, frame), frame.size), frame.offset);
}

/** A point of the stage, in PartCAD's frame. */
export function fromStage(point: Vec3, frame: SceneFrame): Vec3 {
    return unturn(scale(sub(point, frame.offset), 1 / frame.size), frame);
}

/**
 * The planes that keep what lies inside 'box' - PartCAD's frame, millimetres -
 * on a stage in 'frame': two per axis, one at each end that is finite. Three
 * keeps what lies on the side a plane's normal points to.
 */
export function clippingPlanes(box: Bounds, frame: SceneFrame): THREE.Plane[] {
    const origin = new THREE.Vector3(...toStage([0, 0, 0], frame));
    const planes: THREE.Plane[] = [];
    for (let axis = 0; axis < 3; axis++) {
        const along: Vec3 = [0, 0, 0];
        along[axis] = 1;
        // A unit along the axis on the stage: the turn and the scale of the frame, and not its offset.
        const normal = new THREE.Vector3(...toStage(along, frame)).sub(origin).normalize();
        if (Number.isFinite(box.min[axis])) {
            const low: Vec3 = [0, 0, 0];
            low[axis] = box.min[axis];
            planes.push(
                new THREE.Plane().setFromNormalAndCoplanarPoint(normal, new THREE.Vector3(...toStage(low, frame))),
            );
        }
        if (Number.isFinite(box.max[axis])) {
            const high: Vec3 = [0, 0, 0];
            high[axis] = box.max[axis];
            planes.push(
                new THREE.Plane().setFromNormalAndCoplanarPoint(
                    normal.clone().negate(),
                    new THREE.Vector3(...toStage(high, frame)),
                ),
            );
        }
    }
    return planes;
}

/** A box of the stage, as the box in PartCAD's frame that holds it; undefined for an empty one. */
export function boundsFromStage(box: THREE.Box3, frame: SceneFrame): Bounds | undefined {
    if (box.isEmpty()) {
        return undefined;
    }
    // A turn swaps and negates axes, so each corner is read back and the box
    // made again of what they say.
    const a = fromStage([box.min.x, box.min.y, box.min.z], frame);
    const b = fromStage([box.max.x, box.max.y, box.max.z], frame);
    return {
        min: [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.min(a[2], b[2])],
        max: [Math.max(a[0], b[0]), Math.max(a[1], b[1]), Math.max(a[2], b[2])],
    };
}

/** A direction or a displacement of the stage, in PartCAD's frame: turned and scaled, never moved. */
export function vectorFromStage(vector: Vec3, frame: SceneFrame): Vec3 {
    return unturn(scale(vector, 1 / frame.size), frame);
}

/** How far off the pole a view straight down it is put, in radians: well clear of the controls' own limit. */
const OFF_POLE = 1e-4;

/** How long "Fit" takes to get the camera there, in milliseconds: long enough to see where it went. */
export const FIT_MILLISECONDS = 1000;

/**
 * The radius of the sphere about the middle of 'box' that holds all of it: half
 * its diagonal, which is what a fit has to keep in view while the model turns.
 * The box's largest side would do for the one angle the camera happens to be
 * at, and a model that turns shows every angle - a long part seen end-on is
 * short, and comes round to its full length a quarter turn later.
 */
export function enclosingRadius(box: THREE.Box3): number {
    return box.isEmpty() ? 0 : box.getSize(new THREE.Vector3()).length() / 2;
}

/**
 * How far from what it looks at a perspective camera has to be for a sphere of
 * 'radius' to fit the narrower of its two fields of view - so the model fits
 * from whichever side it is seen, whatever the turn.
 *
 * No margin on top: the sphere is the margin. It holds the model at every
 * angle, so at any one angle the model's outline sits inside it, short of the
 * edges, and only a corner turned exactly to where the sphere touches the edge
 * of the field reaches it.
 *
 * 'fov' is three's: the vertical field, in degrees, and 'aspect' the canvas's
 * width over its height. A canvas taller than it is wide sees less across than
 * up, so the horizontal field is the one that decides there. The sphere fits
 * where the lines from the camera that touch it lie along the field's edges,
 * which is at 'radius / sin(half the field)'.
 */
export function fitDistance(radius: number, fov: number, aspect: number): number {
    const vertical = (fov * Math.PI) / 360;
    const horizontal = Math.atan(Math.tan(vertical) * aspect);
    return radius / Math.sin(Math.min(vertical, horizontal));
}

/**
 * How far through a fit 'elapsed' milliseconds into it are: 0 at the start, 1
 * once 'FIT_MILLISECONDS' have gone by, and starting and finishing gently in
 * between (a smoothstep) so that the camera does not lurch either way.
 */
export function fitProgress(elapsed: number): number {
    const t = Math.min(1, Math.max(0, elapsed / FIT_MILLISECONDS));
    return t * t * (3 - 2 * t);
}

/**
 * Make 'drawn' draw without perspective what 'camera' draws with it: the same
 * line of sight, and at 'target' the same width and height of the stage - so
 * that switching between the two keeps what is looked at the size it was there,
 * and whatever moves 'camera' (the orbit controls, a fit, the SpaceMouse) moves
 * this one too. Coming nearer is zooming in, as it is in perspective.
 *
 * 'reach' is how far from 'target' anything worth drawing is. Without
 * perspective, nearer is not larger, so nothing has to be behind the camera
 * either: 'drawn' stands back along the line of sight until all of that is in
 * front of it, and a camera zoomed in on a detail does not cut through the
 * model the way 'camera', at that distance, would.
 */
export function matchOrthographic(
    drawn: THREE.OrthographicCamera,
    camera: THREE.PerspectiveCamera,
    target: THREE.Vector3,
    reach: number,
): void {
    const back = camera.position.clone().sub(target);
    const distance = Math.max(back.length(), 1e-9);
    const halfHeight = (distance * Math.tan((camera.fov * Math.PI) / 360)) / camera.zoom;
    const halfWidth = halfHeight * camera.aspect;
    const standoff = Math.max(distance, reach);
    drawn.left = -halfWidth;
    drawn.right = halfWidth;
    drawn.top = halfHeight;
    drawn.bottom = -halfHeight;
    drawn.near = 0;
    // As far beyond the target as 'camera' sees, and never short of 'reach'.
    drawn.far = standoff + Math.max(reach, camera.far - distance);
    drawn.up.copy(camera.up);
    drawn.position.copy(target).addScaledVector(back.divideScalar(distance), standoff);
    drawn.quaternion.copy(camera.quaternion);
    drawn.updateProjectionMatrix();
    drawn.updateMatrixWorld();
}

/** Where 'camera' is looking from, at 'target', in PartCAD's frame. */
export function readViewpoint(camera: THREE.Camera, target: THREE.Vector3, frame: SceneFrame): Viewpoint {
    const offset = camera.position.clone().sub(target);
    // The picture's up as the camera holds it, which is the pole as seen from
    // there - not the camera's 'up', which is the pole itself.
    const up = new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion);
    const read: Viewpoint = {
        origin: vectorFromStage([offset.x, offset.y, offset.z], frame),
        up: normalize(vectorFromStage([up.x, up.y, up.z], frame)) ?? [0, 0, 1],
        target: fromStage([target.x, target.y, target.z], frame),
    };
    // A camera that 'placeCamera' put a hair's breadth off the pole is on it,
    // as far as anybody reading the view is concerned: the top view is
    // "0, 0, 100" and not "0, -0.008, 100".
    const pole = poleOf(frame);
    const turntable = toTurntable(read, pole);
    if (turntable.polar < 2 * OFF_POLE || turntable.polar > Math.PI - 2 * OFF_POLE) {
        turntable.polar = turntable.polar < Math.PI / 2 ? 0 : Math.PI;
        return fromTurntable(turntable, read.target, pole);
    }
    return read;
}

/**
 * Put 'camera' where 'viewpoint' says, looking at it from there, as the orbit
 * controls can hold it: on the turntable about the stage's up, a hair's breadth
 * off the pole when it is on it. A roll the turntable cannot hold is dropped.
 */
export function placeCamera(
    camera: THREE.Camera,
    target: THREE.Vector3,
    viewpoint: Viewpoint,
    frame: SceneFrame,
): void {
    const pole = poleOf(frame);
    const turntable = toTurntable(viewpoint, pole);
    turntable.polar = Math.max(OFF_POLE, Math.min(Math.PI - OFF_POLE, turntable.polar));
    const placed = fromTurntable(turntable, viewpoint.target, pole);
    const at = toStage(placed.target, frame);
    const from = toStage(add(placed.target, placed.origin), frame);
    target.set(at[0], at[1], at[2]);
    camera.position.set(from[0], from[1], from[2]);
    camera.lookAt(target);
}
