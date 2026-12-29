import * as THREE from 'three'
import { describe, expect, it } from 'vitest'

import { DEFAULT_COLOR, lookOf, parseColor, place } from '../src/geometry'
import type { Location } from '../src/types'
import { isChecked, rowsOf } from '../src/tree'

describe('the rows of a model', () => {
  const root = rowsOf({
    name: '//pub:table',
    assembly: [{ label: 'leg', ports: [{ name: 'top' }] }, { label: 'leg' }]
  })

  it('tell apart what shares a label', () => {
    expect(root.label).toBe('table')
    expect(root.children.map((row) => row.label)).toEqual(['leg', 'leg'])
    expect(new Set(root.children.map((row) => row.id)).size).toBe(2)
  })

  it('draw shapes, and ports only when asked', () => {
    const leg = root.children[0]!
    const port = leg.children[0]!
    expect(isChecked(leg, {}, false)).toBe(true)
    expect(isChecked(port, {}, false)).toBe(false)
    expect(isChecked(port, {}, true)).toBe(true)
    expect(isChecked(port, { [port.id]: false }, true)).toBe(false)
  })
})

const placed = (location: Location | undefined) => {
  const object = new THREE.Object3D()
  place(object, location)
  return object
}

describe('a location', () => {
  it('is a position, and degrees around an axis of any length', () => {
    const { position, quaternion } = placed([[1, 2, 3], [0, 0, 5], 90])
    expect(position.toArray()).toEqual([1, 2, 3])
    const turned = new THREE.Vector3(1, 0, 0).applyQuaternion(quaternion)
    expect(turned.distanceTo(new THREE.Vector3(0, 1, 0))).toBeCloseTo(0)
  })

  it('may be missing, or turn around nothing', () => {
    expect(placed(undefined).position.toArray()).toEqual([0, 0, 0])
    const { quaternion } = placed([[0, 0, 0], [0, 0, 0], 90])
    expect(quaternion.w).toBe(1)
  })
})

describe('a colour', () => {
  it('is read the way PartCAD writes it, and nothing else is one', () => {
    expect(parseColor('#FF000080')).toEqual({
      color: '#ff0000',
      opacity: 128 / 255
    })
    expect(parseColor('red')).toBeUndefined()
  })

  it('reaches what is inside until something says otherwise', () => {
    const blue = lookOf({ properties: { color: '#0000FF' } }, DEFAULT_COLOR)
    expect(lookOf({}, blue).color).toBe('#0000ff')
    expect(lookOf({}, DEFAULT_COLOR).color).toBe('#daa520')
    const wall = lookOf({ properties: { oneSided: true } }, blue)
    expect(wall).toMatchObject({ color: '#0000ff', oneSided: true })
  })
})
