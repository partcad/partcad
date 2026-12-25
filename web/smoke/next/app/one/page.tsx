// A Server Component using the primitives, which are Client Components.
import { Model, Parameters, Stage } from '@partcad/react-prerendered'

import { content } from '../../content'

export default function One() {
  return (
    <Model object={content.assemblies!.stand!} theme='dark'>
      <Stage />
      <Parameters />
    </Model>
  )
}
