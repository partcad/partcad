// @vitest-environment node
import type { Component } from 'svelte'
import { render } from 'svelte/server'
import { expect, it } from 'vitest'

import { content } from '../../testing/fixture'
import { Repository } from '../src'

it('is made on a server with its content in it', () => {
  const { body } = render(Repository as Component<object>, {
    props: {
      content,
      navigation: 'history',
      basePath: '/parts',
      initialLocation: '/parts/package/std/metric'
    }
  })
  expect(body).toContain('A bolt')
  expect(body).toContain('href="/parts/part/std/metric:bolt"')
})
