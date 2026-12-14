//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The coordinate grid of the 3D view: a square grid on each of PartCAD's three
// planes through its origin - XY, XZ and YZ - as the view panel's Grid boxes
// ask, with the two lines along the axes drawn in those axes' colours.
//
// Its cells are a round length - 1, 2 or 5 times a power of ten millimetres -
// chosen so the object spans about ten of them, and it reaches past the object
// on every side, whether or not the object sits on the origin.
//
// Built in PartCAD's frame, millimetres and Z up, for the scene to put on its
// stage as it puts anything else of that frame ('TO_GLTF'). In a file of its own
// because it is arithmetic worth testing, and 'scene.ts' cannot be imported
// outside a browser.
//

import * as THREE from 'three';

import { Bounds } from './section';

export type GridPlane = 'xy' | 'xz' | 'yz';

export const GRID_PLANES: readonly GridPlane[] = ['xy', 'xz', 'yz'];

/** Which of the three planes the grid is drawn on. */
export type GridPlanes = Readonly<Record<GridPlane, boolean>>;

export const NO_GRID: GridPlanes = { xy: false, xz: false, yz: false };

/** About how many cells the object spans along its largest dimension. */
const CELLS_ACROSS = 10;

/** The lines along the axes, in AxesHelper's colours, and every other line. */
const AXIS_COLORS = [new THREE.Color(0xff0000), new THREE.Color(0x00ff00), new THREE.Color(0x0000ff)];
const LINE_COLOR = new THREE.Color(0x888888);

/** How opaque the grid is drawn: under the model, not over it. */
const GRID_OPACITY = 0.5;

export interface GridSize {
    /** The side of a cell, in millimetres. */
    spacing: number;
    /** How far the grid reaches from the origin along each axis, in millimetres: a whole number of cells. */
    extent: number;
}

/** The round length nearest above 'length': 1, 2 or 5 times a power of ten. */
export function roundSpacing(length: number): number {
    if (!(length > 0) || !Number.isFinite(length)) {
        return 1;
    }
    const power = Math.pow(10, Math.floor(Math.log10(length)));
    const scaled = length / power;
    // A little slack, so that 10.000001 is 10 and not 20.
    const step = scaled <= 1 + 1e-9 ? 1 : scaled <= 2 + 1e-9 ? 2 : scaled <= 5 + 1e-9 ? 5 : 10;
    return step * power;
}

/**
 * The cells, and how far the grid reaches, for an object in 'bounds' (PartCAD's
 * frame): about ten cells across it, and a cell past the furthest of it from the
 * origin, so that the grid is under all of it wherever it is.
 */
export function gridSize(bounds: Bounds | undefined): GridSize {
    if (bounds === undefined) {
        return { spacing: 10, extent: 100 };
    }
    const largest = Math.max(...[0, 1, 2].map((axis) => bounds.max[axis] - bounds.min[axis]));
    const spacing = roundSpacing(largest / CELLS_ACROSS);
    const furthest = Math.max(...[...bounds.min, ...bounds.max].map(Math.abs));
    const cells = Math.max(1, Math.ceil(furthest / spacing - 1e-9) + 1);
    return { spacing, extent: cells * spacing };
}

/** The two axes of PartCAD's frame a plane spans, as 0, 1, 2 for X, Y, Z. */
export function planeAxes(plane: GridPlane): [number, number] {
    return plane === 'xy' ? [0, 1] : plane === 'xz' ? [0, 2] : [1, 2];
}

/**
 * The line segments of one plane's grid, in PartCAD's frame: every line at a
 * whole number of cells from the origin, across the whole of the grid, as pairs
 * of points; and each line's colour, an axis's along that axis.
 */
export function gridLines(plane: GridPlane, size: GridSize): { positions: number[]; colors: number[] } {
    const [u, v] = planeAxes(plane);
    const cells = Math.round(size.extent / size.spacing);
    const positions: number[] = [];
    const colors: number[] = [];
    const point = (along: number, across: number, a: number, b: number): number[] => {
        const p = [0, 0, 0];
        p[along] = a;
        p[across] = b;
        return p;
    };
    for (let i = -cells; i <= cells; i++) {
        const at = i * size.spacing;
        // A line along 'u', at 'at' along 'v'; then one along 'v'.
        for (const [along, across] of [
            [u, v],
            [v, u],
        ]) {
            positions.push(...point(along, across, -size.extent, at), ...point(along, across, size.extent, at));
            const color = i === 0 ? AXIS_COLORS[along] : LINE_COLOR;
            colors.push(color.r, color.g, color.b, color.r, color.g, color.b);
        }
    }
    return { positions, colors };
}

/** One plane's grid, in PartCAD's frame, its geometry and material its own. */
export function gridObject(plane: GridPlane, size: GridSize): THREE.LineSegments {
    const { positions, colors } = gridLines(plane, size);
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
    const material = new THREE.LineBasicMaterial({
        vertexColors: true,
        transparent: true,
        opacity: GRID_OPACITY,
        // The colours as they are, as an axes triad's: the scene tone-maps
        // whatever does not say otherwise.
        toneMapped: false,
        // Behind the model where it is behind it, without hiding the model
        // where two planes of it cross.
        depthWrite: false,
    });
    const lines = new THREE.LineSegments(geometry, material);
    lines.name = `grid-${plane}`;
    // Not part of the model: nothing picks it.
    lines.raycast = () => undefined;
    return lines;
}
