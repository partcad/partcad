# PartCAD on the web

The npm packages that show PartCAD packages on a website, one directory each:

| Package                                               |                                                            |
| ----------------------------------------------------- | ---------------------------------------------------------- |
| [`@partcad/core`](./core)                             | The logic, the 3D view, and what renders; no framework     |
| [`@partcad/react-prerendered`](./react-prerendered)   | React, Next.js, React Router                               |
| [`@partcad/react-configurator`](./react-configurator) | One product with its options, its price and a Buy button, in React |
| [`@partcad/vue-prerendered`](./vue-prerendered)       | Vue, Nuxt                                                  |
| [`@partcad/svelte-prerendered`](./svelte-prerendered) | Svelte, SvelteKit                                          |
| [`@partcad/elements`](./elements)                     | `<partcad-viewer>`, for any page                           |

[`examples/feature_web_react`](../examples/feature_web_react) is a website made
with them.

## Develop

Node.js 22.22 or newer:

```bash
npm ci
npm test             # lint, build, types, unit tests, and what would be published
npm run test:smoke   # installs the packages into five projects, and opens them in Chrome
```

[`AGENTS.md`](./AGENTS.md) says how the code is laid out, and
[Releasing](https://partcad.readthedocs.io/en/latest/contributing.html#npm-packages)
how it is published.
