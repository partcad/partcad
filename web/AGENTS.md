# web/

An npm workspace of the six `@partcad/*` packages. The `AGENTS.md` in each is for
those who **use** it and is published with it; this one is for changing them.

## Layout

- `core/` has everything that is not a framework's: reading the content, stores,
  navigation, the three.js stage, the stylesheet, and the **views**. A view is
  plain data (`ViewElement` and `Region` in `core/src/view.ts`), so there is one
  copy of the markup.
- `react-prerendered/`, `vue-prerendered/`, `svelte-prerendered/` and `elements/`
  each have a renderer of that data, their framework's way to follow a store, and
  components. Something a visitor sees is changed in `core/src/views/`, never in
  an adapter.
- `react-configurator/` is one product to choose the parameters of, on top of
  `react-prerendered/`. Its logic is `core/src/product.ts`, its views
  `core/src/views/product.ts`, and what it shows is made by `core/configurator.py`.
  What it is sold with is `core/src/order.ts`, for a server, `core/src/checkout.ts`, for
  a browser, and `core/stripe.mjs`, a command: no package needs a payment service's own.
- `testing/contract.ts` is the behaviour all four adapters have to have, run by
  each with its own `render`. A new behaviour is tested there.
- `testing/site/` is what `prerender.py` makes of `testing/package/`, checked in.
  The command is at the top of `testing/package/partcad.yaml`. Make it again when
  `prerender.py` writes something else. `configurator.py` makes the product in it of
  `testing/shop/`, in the same way.
- `smoke/` has a project per framework, which `scripts/smoke.mjs` installs the
  packed packages into, builds, and opens in Chrome.
- `scripts/check-packages.mjs` reads the packed packages: their files, types,
  `'use client'`, versions, tree-shaking, and that `AGENTS.md` names every export.

## Rules

- **`FORMAT`** is in `core/prerender.py` and in `core/src/content.ts`. Change both
  together, when what is written changes meaning. A product has one of its own:
  `FORMAT` in `core/configurator.py` and `PRODUCT_FORMAT` in `core/src/product.ts`.
- **Only `core/src/stage.ts` and `core/src/geometry.ts` import three.js**, and
  they are reached by `import('./stage.js')` alone: a page that draws nothing does
  not load it.
- **A store does nothing until it is subscribed to**, which is what makes all of
  this safe on a server. Do not read `window` or fetch anywhere else.
- **Every React file begins with `'use client'`.** `tsc` keeps it, and one file
  per module; a bundler would not, so do not add one there.
- **A rule in `core/src/styles.css` weighs one class**, so that a page's own class
  wins. `--partcad-*` variables are for pages, `--pc-*` ones are the file's.
- **A class `pc-<part>` and a variable `--partcad-*` are API.** Removing one breaks
  websites.
- One version for all, the repository's, written by `dev-tools/bumpversion.toml`.
  They need each other at exactly that version.
- No package has an `install` or `postinstall` script, and none may get one.

## Checks

```bash
npm ci && npm test && npm run test:smoke
```

`vitest` reads `core/dist`, not its sources: build after a change there. The tests
of `prerender.py` and `configurator.py` are `tests/dev_tools/test_web_prerender.py`
and `test_web_configurator.py`, run by pytest.
Prettier formats everything but Markdown.

## What it is for, and how it is published

PartCAD packages on a website: six npm packages, `@partcad/core` and, each a thin adapter over it,
`@partcad/react-prerendered`, `@partcad/vue-prerendered`, `@partcad/svelte-prerendered` and `@partcad/elements`
(`<partcad-viewer>`, for a page of anything else). The core has `prerender.py`, which walks a package tree with
PartCAD in process and writes static files, and the TypeScript that shows them the way the `Digital Thread` does;
its views are plain data, so what a visitor sees is changed there, once, and never in an adapter. A website runs no
PartCAD, so what would take it (new parameters, other revisions) points at the PartCAD IDE instead. A
dependency of `type: external` is described from its declaration and **never opened**: it is a catalogue of any
size, and enumerating one is what `Context.get_all_packages()` would do, so the exporter does not call it. The
two halves agree on `FORMAT` (in `prerender.py` and `core/src/content.ts`); change them together.

`@partcad/react-configurator`, on top of the React one, is a page of **one** product: its parameters to choose, its 3D
view with nothing around it unless the page asks (`view`), its price, and a Buy button that does what the page's
`onBuy` does and is disabled without one. `core/configurator.py` builds every combination of the values it is
told to offer, ahead of time. It works out the price as well, and writes only the result: the expression, and `cost`
-- what the package's suppliers quote -- must never reach a file that is published. **A price that comes from a
browser is never charged**: `core/src/checkout.ts` runs there and sends none, `orderOf` (`core/src/order.ts`) looks
it up on the seller's server, and `core/stripe.mjs` (`npx partcad-stripe`) puts it into a Stripe Payment Link for each
combination, for a website without a server.

`.github/workflows/npm.yml` builds, tests and packs them, with no credentials; `publish-npm` in `deploy.yml` puts
those same tarballs on npm from `main`, after the PyPI approval, trusted by npm by that workflow's **file name** and
the `npm` environment and by no token -- so neither may be renamed, and nothing but npm may be installed in that job.
A package npm does not have yet is skipped with a warning: a maintainer publishes its first version by hand
("npm packages" in `docs/source/contributing.rst`).

[examples/feature_web_react](../examples/feature_web_react/README.md) is a website made with it, showing the
packages in `examples/`. It is not a PartCAD package itself, so nothing that walks `examples/` meets it.
`.github/workflows/web.yml` tests both, and publishes the website to GitHub Pages from the version bump on
`devel` -- once the repository's Pages are set to be published by GitHub Actions.
