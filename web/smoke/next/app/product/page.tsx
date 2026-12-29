// A Server Component giving a product to the configurator, a Client Component.
import type { Product } from '@partcad/core'

import json from '../../product.json'
import { Shelf } from './Shelf'

export default function Page() {
  return <Shelf product={json as unknown as Product} />
}
