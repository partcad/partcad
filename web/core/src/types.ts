// What `prerender.py` writes, as types. The two halves agree on `FORMAT`.

/** Every kind of object a package holds. */
export type Kind =
  | 'assembly'
  | 'part'
  | 'scene'
  | 'sketch'
  | 'interface'
  | 'software'
  | 'material'
  | 'color'
  | 'finish'

/** What a list of objects shows of one. */
export interface Row {
  desc?: string
  type?: string
  /** The address of its picture, relative to `assetsUrl`. */
  cover?: string
  /** The CSS colour a colour, a material or a finish is shown as. */
  display?: string
  error?: boolean
  /** The address of its details, relative to `assetsUrl`. */
  data: string
}

export type Rows = Record<string, Row>

/** An external repository: described from its declaration, and never listed. */
export interface External {
  plugin?: string
  type?: string
  source?: string
  settings?: unknown
}

export interface Package {
  /** The address of the package here: `/std/metric`, and `/` for the root. */
  name: string
  /** Its PartCAD name: `//pub/std/metric`. */
  package: string
  desc?: string
  url?: string
  cover?: string
  revision?: string
  requirements?: Record<string, unknown>
  plugins?: { kind: string; name: string; desc?: string }[]
  external?: External
  children?: Record<string, Package>
  assemblies?: Rows
  parts?: Rows
  scenes?: Rows
  sketches?: Rows
  interfaces?: Rows
  software?: Rows
  materials?: Rows
  colors?: Rows
  finishes?: Rows
}

/** The index `prerender.py` writes: the root package, with everything below it. */
export interface Content extends Package {
  format: number
}

/** An object, found: its row, and where it is. */
export interface FoundObject extends Row {
  kind: Kind
  name: string
  pkg: Package
}

export type Found = { kind: 'package'; pkg: Package } | FoundObject

export interface Parameter {
  type?: string
  default?: unknown
  enum?: unknown[]
  min?: number
  max?: number
  desc?: string
}

export interface Use {
  package: string
  name: string
  kind?: Kind
  how: string[]
  count?: number
}

export interface BomItem {
  name: string
  kind?: string
  count: number
  vendor?: string
  sku?: string
  desc?: string
}

export interface PlanStep {
  id?: string | number
  name: string
  type?: string
  title?: string
  count?: number
  children?: PlanStep[]
}

export interface Block {
  type: string
  text?: string
  items?: string[]
}

export interface Test {
  name: string
  title?: string
  subtype?: string
  verdict?: string
  blocks?: Block[]
}

export interface CmfReport {
  items: {
    name: string
    count?: number
    cmf?: {
      sets?: {
        display?: string
        color?: string
        material?: string
        finish?: string
      }[]
    }
    error?: string
    findings: string[]
    exempt?: string
  }[]
}

export interface Scenario {
  name: string
  desc?: string
  implementation?: string
  features?: unknown
  validation?: unknown
}

/** Everything `prerender.py` wrote of one object. */
export interface Details {
  /** `//package:name` */
  object: string
  package: string
  name: string
  kind: Kind
  desc?: string
  url?: string
  cover?: string
  /** The address of the tree the 3D view draws, relative to `assetsUrl`. */
  model?: string
  /** The address of the directory its shapes are in, relative to `assetsUrl`. */
  geometry?: string
  revision?: string
  parameters?: Record<string, Parameter>
  requirements?: {
    features?: unknown[]
    requirements?: { section: string; name: string; requirement?: unknown }[]
  }
  errors?: {
    object?: string
    geometry?: string
    picture?: string
    declaration?: string
  }
  cmf?: CmfReport
  declaration?: {
    display?: string
    displayText?: string
    facts?: Record<string, unknown>
    ids?: unknown
    reference?: string
    desc?: string
    alias?: string
  }
  analyses?: Record<string, Scenario[]>
  manufacturing?: Record<string, unknown>
  build?: { children?: PlanStep[] }
  bom?: { total: number; items: BomItem[] }
  vendor?: string
  sku?: string
  count_per_sku?: number
  qualification?: {
    file: string
    current?: boolean
    tests?: Test[]
    simulations?: Record<string, string>
  }
  simulations?: { name: string; desc?: string }[]
  dependencies?: Use[]
  usedBy?: Use[]
}

/** `[[x, y, z], [axis], degrees]`, in millimetres with Z up. */
export type Location = [
  [number, number, number],
  [number, number, number],
  number
]

export interface Port {
  name: string
  location?: Location
  interface?: string
  sketch?: string
}

export interface TreeNode {
  name?: string
  label?: string
  location?: Location
  /** The digest its shape is named by. */
  gltfRef?: string
  properties?: { color?: string; oneSided?: boolean }
  assembly?: TreeNode[]
  ports?: Port[]
  /** On the root alone: what the ports are drawn as. */
  sketches?: Record<string, TreeNode>
}

/** What the 3D view of one object draws. */
export interface Tree {
  root: TreeNode
  /** How many bytes each shape is, by its digest. */
  sizes: Record<string, number>
}
