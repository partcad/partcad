// The rows of the tree beside a 3D view, and which of them are drawn.

import type { Port, TreeNode } from './types.js'

/** One row of a model's tree: a node of it, or a port of a node. */
export interface ModelRow {
  id: string
  label: string
  title?: string
  node?: TreeNode
  port?: Port
  children: ModelRow[]
}

/** The last part of `//package:name`, for a node nothing labels. */
const nameOf = (node: TreeNode) =>
  node.label || node.name?.split(':').pop() || 'shape'

/**
 * A model's nodes as rows: `{ id, label, title, node | port, children }`.
 *
 * An id is the path to the node by position, since labels repeat.
 */
export function rowsOf(root: TreeNode): ModelRow {
  const row = (node: TreeNode, id: string): ModelRow => ({
    id,
    label: nameOf(node),
    title: node.name,
    node,
    children: [
      ...(node.assembly ?? []).map((child, i) => row(child, `${id}/${i}`)),
      ...(node.ports ?? []).map((port, i) => ({
        id: `${id}/port${i}`,
        label: port.name,
        title: port.interface ?? port.sketch,
        port,
        children: []
      }))
    ]
  })
  return row(root, '0')
}

/**
 * Whether a row's own box is ticked: as the visitor left it, else its default.
 *
 * Shapes are drawn and ports are not, except for an interface, which is its
 * ports and nothing else.
 */
export function isChecked(
  row: ModelRow,
  ticked: Record<string, boolean>,
  ports: boolean
): boolean {
  return ticked[row.id] ?? (row.port ? ports : true)
}
