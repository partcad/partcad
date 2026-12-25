// The stage of a 3D view: three.js in an element, and nothing around it.
//
// Its types name none of three's, so that using them takes no '@types/three'.
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { ViewHelper } from 'three/addons/helpers/ViewHelper.js'
import {
  CSS2DObject,
  CSS2DRenderer
} from 'three/addons/renderers/CSS2DRenderer.js'

import type { Drawable, Look } from './geometry.js'
import { DEFAULT_COLOR, loadShapes, lookOf, place } from './geometry.js'
import type { ViewName, ViewOptions } from './model.js'
import type { ModelRow } from './tree.js'
import { isChecked } from './tree.js'
import type { Tree, TreeNode } from './types.js'

export interface StageOptions {
  tree: Tree
  /** The rows of the tree: `rowsOf(tree.root)`. */
  rows: ModelRow
  /** Where the shapes are. */
  geometryUrl: string
  signal: AbortSignal
  /** Told how many bytes arrived, file by file. */
  onProgress(bytes: number): void
}

/** What a stage shows of its model. */
export interface StageView {
  ticked: Record<string, boolean>
  ports: boolean
  portNames: boolean
  opacity: number
  animate: boolean
  axes: boolean
  aim: { view: NonNullable<ViewOptions['from']> }
}

export interface Stage {
  /** How many shapes could not be loaded. */
  readonly missing: number
  update(view: StageView): void
  /**
   * Draw another model in the place of this one, which is seen until the other
   * is there. The camera keeps its side, and how near it is for a model's size.
   */
  replace(options: StageOptions): Promise<void>
  dispose(): void
}

const VIEWS: Record<ViewName, [number, number, number]> = {
  Isometric: [1, -1, 0.8],
  X: [1, 0, 0],
  '-X': [-1, 0, 0],
  Y: [0, 1, 0],
  '-Y': [0, -1, 0],
  // Not quite straight down: the camera's up is Z, and has to mean something.
  Z: [0, -0.001, 1],
  '-Z': [0, -0.001, -1]
}

const PORT_LOOK: Look = { color: '#3794ff', opacity: 0.8, oneSided: false }

const LINES = {
  line: THREE.Line,
  lineLoop: THREE.LineLoop,
  lineSegments: THREE.LineSegments
}

/** A material, and how opaque it is before the visitor's own opacity. */
interface Painted {
  material: THREE.MeshStandardMaterial
  opacity: number
}

function paint({ own }: Drawable, inherited: Look): Painted {
  const finish = own.finish ?? {}
  const map = own.map ?? null
  const opacity =
    (own.opacity ?? inherited.opacity) * (1 - (finish.transmission ?? 0) * 0.8)
  const material = new THREE.MeshStandardMaterial({
    color: map ? '#ffffff' : (own.color ?? inherited.color),
    map,
    normalMap: own.normalMap ?? null,
    roughness: finish.roughness ?? 0.55,
    metalness: finish.metallic ?? 0.1,
    emissive: finish.emission?.color ?? '#000000',
    emissiveIntensity: finish.emission?.strength ?? 0,
    side: inherited.oneSided ? THREE.FrontSide : THREE.DoubleSide
  })
  return { material, opacity }
}

/** Light from every side, made here rather than fetched: metal has to reflect something. */
function light(renderer: THREE.WebGLRenderer, scene: THREE.Scene): () => void {
  const generator = new THREE.PMREMGenerator(renderer)
  const room = new RoomEnvironment()
  const target = generator.fromScene(room, 0.04)
  room.dispose()
  generator.dispose()
  scene.environment = target.texture
  const sky = new THREE.HemisphereLight('#ffffff', '#404040', 0.6)
  sky.position.set(0, 0, 1)
  const sun = new THREE.DirectionalLight('#ffffff', 1.2)
  sun.position.set(1, -2, 3)
  scene.add(sky, sun)
  return () => target.dispose()
}

/** One model on a stage: what is replaced when another is drawn. */
interface Content {
  rows: ModelRow
  model: THREE.Object3D
  /** What the camera is to see of it: all that is there by now. */
  measure(): THREE.Sphere
  painted: Painted[]
  labels: CSS2DObject[]
  missing: number
  /** What is there of every row; a port comes when it is first shown. */
  groups: Map<ModelRow, THREE.Object3D>
  port(row: ModelRow): THREE.Object3D
  dispose(): void
}

function contentOf(
  element: HTMLElement,
  tree: Tree,
  rows: ModelRow,
  loaded: Awaited<ReturnType<typeof loadShapes>>
): Content {
  const { shapes, failed, dispose: disposeShapes } = loaded
  const materials: THREE.Material[] = []
  const painted: Painted[] = []
  const labels: CSS2DObject[] = []
  const arrows: THREE.AxesHelper[] = []
  let size = 1
  const groups = new Map<ModelRow, THREE.Object3D>()

  const drawn = (node: TreeNode, look: Look) =>
    (shapes.get(node.gltfRef ?? '') ?? []).map((drawable) => {
      const { geometry, matrix, line } = drawable
      let object: THREE.Object3D
      if (line) {
        const material = new THREE.LineBasicMaterial({ color: look.color })
        materials.push(material)
        object = new LINES[line](geometry, material)
      } else {
        const paints = paint(drawable, look)
        painted.push(paints)
        materials.push(paints.material)
        object = new THREE.Mesh(geometry, paints.material)
      }
      object.matrixAutoUpdate = false
      object.matrix.copy(matrix)
      return object
    })

  /** A port's sketch: drawn by the same rules, in one look, with no rows. */
  const sketched = (node: TreeNode): THREE.Object3D => {
    const group = new THREE.Group()
    place(group, node.location)
    const inside = [
      ...drawn(node, PORT_LOOK),
      ...(node.assembly ?? []).map(sketched)
    ]
    for (const object of inside) group.add(object)
    return group
  }

  const port = (row: ModelRow): THREE.Object3D => {
    const { location, sketch, name } = row.port!
    const group = new THREE.Group()
    place(group, location)
    const arrow = new THREE.AxesHelper(1)
    arrow.scale.setScalar(size * 0.12)
    arrows.push(arrow)
    const text = element.ownerDocument.createElement('div')
    text.className = 'pc-port-name'
    text.setAttribute('part', 'port-name')
    text.textContent = name
    const label = new CSS2DObject(text)
    label.center.set(0, 0)
    labels.push(label)
    group.add(arrow, label)
    const outline = sketch && tree.root.sketches?.[sketch]
    if (outline) group.add(sketched(outline))
    return group
  }

  const build = (row: ModelRow, inherited: Look): THREE.Object3D => {
    const node = row.node!
    const look = lookOf(node, inherited)
    const group = new THREE.Group()
    place(group, node.location)
    for (const object of drawn(node, look)) group.add(object)
    for (const child of row.children) {
      if (child.node) group.add(build(child, look))
    }
    groups.set(row, group)
    return group
  }
  const model = build(rows, DEFAULT_COLOR)

  return {
    rows,
    model,
    measure() {
      const box = new THREE.Box3()
      model.updateMatrixWorld(true)
      model.traverse((object) => {
        // The arrows of a port are as long as the model says, not the other way round.
        if ('geometry' in object && !(object instanceof THREE.AxesHelper)) {
          box.expandByObject(object)
        }
      })
      const sphere = box.isEmpty()
        ? new THREE.Sphere(new THREE.Vector3(), 10)
        : box.getBoundingSphere(new THREE.Sphere())
      size = sphere.radius ||= 1
      for (const arrow of arrows) arrow.scale.setScalar(size * 0.12)
      return sphere
    },
    painted,
    labels,
    groups,
    port,
    missing: failed.length,
    dispose() {
      model.removeFromParent()
      // A name is an element, which only leaves the page with what it is of.
      for (const label of labels) label.element.remove()
      for (const arrow of arrows) arrow.dispose()
      for (const material of materials) material.dispose()
      disposeShapes()
    }
  }
}

/**
 * Draw a model in `element`, which has to be empty and to have a size.
 *
 * Throws where the browser has no WebGL. A shape that cannot be loaded is left
 * out and counted in `missing`.
 */
export async function createStage(
  element: HTMLElement,
  options: StageOptions
): Promise<Stage> {
  // First, so that nothing is fetched where nothing can be drawn.
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
  renderer.toneMapping = THREE.ACESFilmicToneMapping
  // The axes in the corner are drawn over the model, in a second pass.
  renderer.autoClear = false

  const scene = new THREE.Scene()
  const load = async ({ tree, rows, ...options }: StageOptions) =>
    contentOf(
      element,
      tree,
      rows,
      await loadShapes(options.geometryUrl, tree.sizes, options)
    )
  let content: Content
  try {
    content = await load(options)
  } catch (error) {
    renderer.dispose()
    renderer.forceContextLoss()
    throw error
  }
  scene.add(content.model)

  const putOut = light(renderer, scene)
  const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 1000)
  camera.up.set(0, 0, 1)
  const names = new CSS2DRenderer()
  Object.assign(names.domElement.style, {
    position: 'absolute',
    inset: '0',
    pointerEvents: 'none'
  })
  const canvas = renderer.domElement
  canvas.style.display = 'block'
  element.append(canvas, names.domElement)

  const controls = new OrbitControls(camera, canvas)
  const axes = new ViewHelper(camera, canvas)
  axes.location = { top: 0, right: 0, bottom: 0, left: null }
  axes.setLabels('X', 'Y', 'Z')

  let frame = 0
  let animate = false
  let axesShown = false
  const render = () => {
    frame = 0
    if (animate) controls.update()
    renderer.clear()
    renderer.render(scene, camera)
    names.render(scene, camera)
    if (axesShown) axes.render(renderer)
    if (animate) invalidate()
  }
  const invalidate = () => {
    frame ||= requestAnimationFrame(render)
  }
  controls.addEventListener('change', invalidate)

  const resize = () => {
    const { clientWidth: width, clientHeight: height } = element
    if (width === 0 || height === 0) return
    renderer.setSize(width, height)
    names.setSize(width, height)
    camera.aspect = width / height
    camera.updateProjectionMatrix()
    invalidate()
  }
  const watcher = new ResizeObserver(resize)
  watcher.observe(element)
  resize()

  /** How far off all of the model is seen. */
  let fitting = 1
  /** Put the camera on one side of the model, as far off as that, or some times it. */
  const frameModel = (direction: THREE.Vector3, times = 1) => {
    const { center, radius } = content.measure()
    const half = THREE.MathUtils.degToRad(camera.fov / 2)
    const across = Math.atan(Math.tan(half) * Math.min(1, camera.aspect))
    fitting = (radius / Math.sin(across)) * 1.05
    camera.position
      .copy(center)
      .addScaledVector(direction.normalize(), fitting * times)
    camera.near = fitting / 1000
    camera.far = fitting * 100
    camera.updateProjectionMatrix()
    controls.target.copy(center)
    controls.update()
  }

  const show = (row: ModelRow, parent: THREE.Object3D, view: StageView) => {
    const visible = isChecked(row, view.ticked, view.ports)
    let group = content.groups.get(row)
    if (!group && visible) {
      group = content.port(row)
      content.groups.set(row, group)
      parent.add(group)
    }
    if (!group) return
    group.visible = visible
    for (const child of row.children) show(child, group, view)
  }

  let aim: StageView['aim'] | undefined
  let opacity: number | undefined
  /** Where the camera was when the model was replaced, until it is there again. */
  let kept: { direction: THREE.Vector3; times: number } | undefined
  return {
    get missing() {
      return content.missing
    },
    async replace(next) {
      const loaded = await load(next)
      if (next.signal.aborted) {
        loaded.dispose()
        throw next.signal.reason
      }
      const direction = camera.position.clone().sub(controls.target)
      kept = { direction, times: direction.length() / fitting }
      content.dispose()
      content = loaded
      scene.add(content.model)
      opacity = undefined
    },
    update(view) {
      show(content.rows, scene, view)
      for (const label of content.labels) label.visible = view.portNames
      if (view.opacity !== opacity) {
        opacity = view.opacity
        for (const { material, opacity: own } of content.painted) {
          const seen = own * opacity
          material.opacity = seen
          material.depthWrite = seen >= 1
          material.needsUpdate = material.transparent !== seen < 1
          material.transparent = seen < 1
        }
      }
      animate = controls.autoRotate = view.animate
      axesShown = view.axes
      if (view.aim !== aim) {
        aim = view.aim
        const { view: from } = aim
        const to = typeof from === 'string' ? VIEWS[from] : from
        frameModel(new THREE.Vector3(...to))
      } else if (kept) {
        frameModel(kept.direction, kept.times)
      }
      kept = undefined
      invalidate()
    },
    dispose() {
      cancelAnimationFrame(frame)
      // Nothing may ask for another one from here on.
      frame = -1
      watcher.disconnect()
      controls.dispose()
      axes.dispose()
      content.dispose()
      putOut()
      renderer.dispose()
      // A browser keeps a handful of contexts, and a page may show many models.
      renderer.forceContextLoss()
      element.replaceChildren()
    }
  }
}
