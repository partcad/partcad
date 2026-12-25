// A Server Component giving a product to the configurator, a Client Component.
import type { Product } from '@partcad/core'
import { Configurator } from '@partcad/react-configurator'

import json from '../../product.json'

export default function Shelf() {
  return (
    <Configurator
      product={json as unknown as Product}
      title='Small shelf'
      controls
    />
  )
}
