//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Showing where one named feature of a result is: the face or the edge selected
// in the Warpage tab's list ('warpage.ts'), on the model beside it.
//
// By fading everything else rather than by a colour of its own, because the
// colours of a result are the answer. Only the types of three.js are used, so
// that it is tested outside a browser; 'cae.ts' is what draws.
//

import type * as THREE from 'three';

/** How much is left of what is not highlighted: enough to see whose face it is, too little to read a value from. */
const FADED_OPACITY = 0.12;

/** How each material that is faded was drawn before it was: a result's own may be see-through to begin with. */
const unfaded = new WeakMap<THREE.Material, Pick<THREE.Material, 'transparent' | 'opacity' | 'depthWrite'>>();

/** What the file calls the feature a mesh draws: its own node's name, or the nearest named one's above it. */
function featureOf(mesh: THREE.Object3D): string | undefined {
    for (let node: THREE.Object3D | null = mesh; node !== null; node = node.parent) {
        // As written: three takes the ':' of 'face:3' out of the name it gives a node.
        const name: unknown = node.userData?.name;
        if (typeof name === 'string') {
            return name;
        }
    }
    return undefined;
}

/**
 * Draw every mesh but those of 'feature' as a ghost, or - null, or a name the
 * model does not have - every one as it was. The colours are left as they are,
 * and so is a material that was never faded.
 *
 * A ghost writes no depth, so that what is selected is seen through whatever is
 * in front of it. Each mesh is taken to have materials of its own, which every
 * mesh of a file that states none does (see 'ownMaterials').
 */
export function fadeAllBut(object: THREE.Object3D, feature: string | null): void {
    const meshes: THREE.Mesh[] = [];
    object.traverse((node) => {
        if ((node as THREE.Mesh).isMesh) {
            meshes.push(node as THREE.Mesh);
        }
    });
    const known = feature !== null && meshes.some((mesh) => featureOf(mesh) === feature);
    for (const mesh of meshes) {
        const faded = known && featureOf(mesh) !== feature;
        for (const material of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) {
            const was = unfaded.get(material);
            if (faded === (was !== undefined)) {
                continue;
            }
            if (was === undefined) {
                const { transparent, opacity, depthWrite } = material;
                unfaded.set(material, { transparent, opacity, depthWrite });
                Object.assign(material, { transparent: true, opacity: FADED_OPACITY, depthWrite: false });
            } else {
                unfaded.delete(material);
                Object.assign(material, was);
            }
            material.needsUpdate = true;
        }
    }
}
