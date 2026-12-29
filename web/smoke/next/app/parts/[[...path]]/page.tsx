// A Server Component, with a page for every package and object.
import { pagesOf } from '@partcad/core'
import { Repository } from '@partcad/react-prerendered/next'

import { content } from '../../../content'

export const dynamicParams = false

export const generateStaticParams = () =>
  pagesOf(content).map((path) => ({ path }))

export default function Parts() {
  return <Repository content={content} basePath='/parts' />
}
