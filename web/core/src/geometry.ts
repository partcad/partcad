// The shapes of a model: fetched, and made into three's meshes in the colours
// PartCAD gives them.
//
// PartCAD is in millimetres with Z up, glTF in metres with Y up. Here the stage
// is PartCAD's frame, so that every location is applied as PartCAD states it,
// and each shape is turned back from glTF's (`FROM_GLTF`).
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'

import type { Location, TreeNode } from './types.js'

/** What a shape is drawn in. */
export interface Look {
  color: string
  opacity: number
  oneSided: boolean
}

interface Finish {
  roughness?: number
  metallic?: number
  transmission?: number
  emission?: { color?: string; strength?: number }
}

/** What a file says of a primitive's own look, over that of its node. */
export interface OwnLook {
  color?: string
  opacity?: number
  finish?: Finish
  map?: THREE.Texture
  normalMap?: THREE.Texture
}

export interface Drawable {
  geometry: THREE.BufferGeometry
  matrix: THREE.Matrix4
  line?: 'line' | 'lineLoop' | 'lineSegments'
  own: OwnLook
}

export interface Shapes {
  shapes: Map<string, Drawable[]>
  failed: string[]
  dispose(): void
}

// Goldenrod, the colour PartCAD draws a shape nobody coloured in.
export const DEFAULT_COLOR: Look = {
  color: '#daa520',
  opacity: 1,
  oneSided: false
}

const FROM_GLTF = new THREE.Matrix4()
  .makeRotationX(Math.PI / 2)
  .scale(new THREE.Vector3(1000, 1000, 1000))

// How many files are fetched at once.
const WORKERS = 6

/** Put `object` where a location says, or leave it where it is without one. */
export function place(
  object: THREE.Object3D,
  location: Location | undefined
): void {
  if (!location) return
  const [position, axis, degrees] = location
  const direction = new THREE.Vector3(...axis)
  object.position.set(...position)
  if (direction.lengthSq() > 0) {
    object.quaternion.setFromAxisAngle(
      direction.normalize(),
      THREE.MathUtils.degToRad(degrees)
    )
  }
}

/** `#RRGGBB` or `#RRGGBBAA`, as a colour and an opacity; undefined for anything else. */
export function parseColor(
  text: string | undefined
): Pick<Look, 'color' | 'opacity'> | undefined {
  const match = /^#?([0-9a-f]{6})([0-9a-f]{2})?$/i.exec(text ?? '')
  if (!match) return
  return {
    color: `#${match[1]!.toLowerCase()}`,
    opacity: match[2] ? parseInt(match[2], 16) / 255 : 1
  }
}

/** What a node is drawn in: what it states, else what the node above it is drawn in. */
export function lookOf(node: TreeNode, inherited: Look): Look {
  const { color, oneSided } = node.properties ?? {}
  return {
    ...inherited,
    ...parseColor(color),
    ...(typeof oneSided === 'boolean' && { oneSided })
  }
}

/** What the file says of a primitive's own look: its colour, image and finish, whichever it has. */
function ownLook(
  material: THREE.MeshStandardMaterial | undefined,
  fromFile: boolean
): OwnLook {
  if (!fromFile || !material?.color) return {}
  const { partcadColor, partcadFinish: finish } = material.userData
  const look: OwnLook = {
    finish,
    map: material.map ?? undefined,
    normalMap: material.normalMap ?? undefined
  }
  // Null is a finish that says no colour: the node's shows through.
  if (partcadColor !== null) {
    look.color = `#${material.color.getHexString()}`
    look.opacity = material.transparent ? material.opacity : 1
  }
  return look
}

/** Every drawable of one file: `{ geometry, matrix, line, own }`. */
async function parse(buffer: ArrayBuffer): Promise<Drawable[]> {
  const gltf = await new GLTFLoader().parseAsync(buffer, '')
  const drawables: Drawable[] = []
  gltf.scene.updateMatrixWorld(true)
  gltf.scene.traverse((object) => {
    const isMesh = object instanceof THREE.Mesh
    if (!isMesh && !(object instanceof THREE.Line)) return
    const { geometry, material } = object
    if (isMesh && !geometry.attributes.normal) {
      geometry.computeVertexNormals()
    }
    drawables.push({
      geometry,
      matrix: FROM_GLTF.clone().multiply(object.matrixWorld),
      line: isMesh
        ? undefined
        : object instanceof THREE.LineSegments
          ? 'lineSegments'
          : object instanceof THREE.LineLoop
            ? 'lineLoop'
            : 'line',
      // three makes up a white material for a primitive that has none.
      own: ownLook(
        material,
        gltf.parser.associations.get(material)?.materials !== undefined
      )
    })
  })
  return drawables
}

/**
 * Fetch every shape of a model, `sizes` being `{ digest: bytes }`.
 *
 * `onProgress(bytes)` is told of each file as it arrives. Answers
 * `{ shapes: Map(digest -> drawables), failed: [digest], dispose() }`.
 */
export async function loadShapes(
  base: string,
  sizes: Record<string, number>,
  {
    signal,
    onProgress
  }: { signal: AbortSignal; onProgress: (bytes: number) => void }
): Promise<Shapes> {
  const shapes = new Map<string, Drawable[]>()
  const failed: string[] = []
  const queue = Object.keys(sizes)
  const dispose = () => {
    for (const { geometry, own } of [...shapes.values()].flat()) {
      geometry.dispose()
      own.map?.dispose()
      own.normalMap?.dispose()
    }
  }
  const work = async () => {
    for (
      let digest: string | undefined;
      !signal.aborted && (digest = queue.pop());
    ) {
      try {
        const response = await fetch(`${base}/${digest}.glb`, { signal })
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
        shapes.set(digest, await parse(await response.arrayBuffer()))
      } catch (error) {
        if (signal.aborted) break
        console.error(`PartCAD: the shape ${digest} cannot be drawn`, error)
        failed.push(digest)
      }
      onProgress(sizes[digest] ?? 0)
    }
  }
  await Promise.all(Array.from({ length: WORKERS }, work))
  if (signal.aborted) {
    dispose()
    throw signal.reason
  }
  return { shapes, failed, dispose }
}
