'use client'
// What a button does is a function, which a Server Component cannot give.
import type { Product } from '@partcad/react-configurator'
import { Configurator } from '@partcad/react-configurator'

export function Shelf({ product }: { product: Product }) {
  return (
    <Configurator
      product={product}
      title='Small shelf'
      view={{ from: [1, -2, 1], controls: true }}
      onBuy={({ sku, price }) =>
        `?${new URLSearchParams({ sku, price: String(price) })}`
      }
    />
  )
}
