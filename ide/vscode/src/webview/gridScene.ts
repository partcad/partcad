//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The grid and the axes as they are put on a stage: the lines 'grid.ts' works
// out, with the axes' numbers and names as labels three's 'CSS2DRenderer' lays
// over the canvas. Shared by the two views that draw them - the 3D view
// ('scene.ts') and an analysis result's ('cae.ts') - which differ only in how
// PartCAD's frame sits on their stage, which each says by the group's matrix.
//

import * as THREE from 'three';
import { CSS2DObject } from 'three/examples/jsm/renderers/CSS2DRenderer.js';

import { el } from './dom';
import { GRID_PLANES, GridPlanes, GridSize, axesObject, axisMarks, gridObject } from './grid';
import { formatLength } from './section';

/** A number or a name on an axis, at 'at' in PartCAD's frame, pinned by its top-left corner just off the axis. */
function axisLabel(text: string, axis: number, at: number, className: string): CSS2DObject {
    const object = new CSS2DObject(el('div', `axis-label axis-label-${'xyz'[axis]} ${className}`, text));
    object.position.setComponent(axis, at);
    object.center.set(0, 0);
    return object;
}

/** The three axes, their ticks, and their numbers and names, for a grid of 'size'. */
function axesGroup(size: GridSize): THREE.Group {
    const group = new THREE.Group();
    group.name = 'axes';
    group.add(axesObject(size));
    for (const mark of axisMarks(size)) {
        if (mark === 0) {
            continue;
        }
        for (let axis = 0; axis < 3; axis++) {
            // A real minus sign, as wide as a digit's stroke, not a hyphen.
            group.add(axisLabel(formatLength(mark).replace('-', '\u2212'), axis, mark, 'axis-number'));
        }
    }
    const origin = new CSS2DObject(el('div', 'axis-label axis-number', '0'));
    origin.center.set(0, 0);
    group.add(origin);
    // Each axis's name, half a cell past its positive end.
    for (let axis = 0; axis < 3; axis++) {
        const name = axisLabel('XYZ'[axis], axis, size.extent + size.spacing / 2, 'axis-name');
        name.center.set(0.5, 0.5);
        group.add(name);
    }
    return group;
}

/** Take everything off 'group', giving back its lines' buffers and its labels' elements. */
export function clearGrid(group: THREE.Group): void {
    for (const child of [...group.children]) {
        group.remove(child);
        child.traverse((node) => {
            // A label is an element in the DOM, which three takes away only
            // when the label itself is what was removed ('disposeTree').
            if (node instanceof CSS2DObject) {
                node.element.remove();
            }
            const lines = node as THREE.LineSegments;
            if (lines.isLineSegments) {
                lines.geometry.dispose();
                (lines.material as THREE.Material).dispose();
            }
        });
    }
}

/**
 * Put on 'group' - in PartCAD's frame, millimetres and Z up - the grid on the
 * planes 'planes' says and, when 'axes', the three axes; all of it sized by
 * 'size', and nothing with no size. What was on it before is taken off.
 */
export function fillGrid(group: THREE.Group, planes: GridPlanes, axes: boolean, size: GridSize | undefined): void {
    clearGrid(group);
    if (size === undefined) {
        return;
    }
    for (const plane of GRID_PLANES) {
        if (planes[plane]) {
            group.add(gridObject(plane, size));
        }
    }
    if (axes) {
        group.add(axesGroup(size));
    }
}
