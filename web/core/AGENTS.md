# @partcad/core, for AI agents

Framework-free TypeScript: stores and views over the static files
`prerender.py` writes. ESM only, no side effects. For a website made with a
framework use its adapter (`@partcad/react-prerendered`,
`@partcad/vue-prerendered`, `@partcad/svelte-prerendered`) or `@partcad/elements`,
which all re-use what is described here.

## Rules

- The data does not exist until `prerender.py` ran. It is in this package
  (`node_modules/@partcad/core/prerender.py`), needs Python with `partcad`
  installed, and has to be of the same version as the library. Do not write or
  edit `partcad.json` by hand.
- A package made by `pc init` has the public index below it. Export it with
  `--exclude //pub` (`--package //` is a package without a `name:`), or the whole
  index is rendered, for hours.
- A store does nothing until it is subscribed to. `get()` alone never fetches.
- A state is replaced and never changed: compare by identity, do not mutate.
- `assetsUrl` is what the addresses in `partcad.json` are relative to. It is not
  the address of `--output`: with the default `--url-prefix`, files are at
  `<assetsUrl>/partcad/...`.
- An object is addressed as `<basePath>/<kind><package>:<name>`, such as
  `/part/std/metric:bolt`; a package as `<basePath>/package/std/metric`. Make
  them with `objectUrl` and `packageUrl`, not by hand: names are encoded.
- `external` packages have no children by design. Do not try to list them.
- Re-rendering with other parameters needs PartCAD and is not possible here. To let
  a visitor choose them, render the combinations ahead of time: `configurator.py`.

## Entries

| Import                       | What it is                                                                              |
| ---------------------------- | --------------------------------------------------------------------------------------- |
| `@partcad/core`              | Everything below but the stage                                                          |
| `@partcad/core/stage`        | `createStage`, with the types `Stage`, `StageOptions`, `StageView`: three.js, loaded lazily by `Model.attach` |
| `@partcad/core/styles.css`   | The stylesheet                                                                          |
| `@partcad/core/styles`       | `styles`, the same as a string, for a shadow root                                       |
| `@partcad/core/prerender.py` | The exporter                                                                            |
| `@partcad/core/configurator.py` | The one of a product in every configuration on offer                                 |

## Stores

`Store<S>` is `{ get(): S, subscribe(listener): () => void }`; `WritableStore<S>`
adds `set(change)`. `createStore(initial, start?)` makes one: `start` runs at the
first subscriber, and what it answers a moment after the last one left.

`createRepository(options: RepositoryOptions): Repository`, a browser of packages:

| Option            | Default                                  |                                                     |
| ----------------- | ---------------------------------------- | --------------------------------------------------- |
| `content`         |                                          | The index (`Content`). This, or `src`               |
| `src`             |                                          | Its address, to be fetched                          |
| `assetsUrl`       | the directory of `src`; `/` for `content` | What addresses in the index are relative to        |
| `basePath`        | `''`                                     | The path everything is below                        |
| `navigation`      | `'hash'`                                 | A `NavigationKind`, or a `Navigation` of a router   |
| `initialLocation` |                                          | The address to begin with, on a server              |

Its `RepositoryState` has `status` (`loading`, `ready`, `failed`, `incompatible`),
`message`, `index`, `location`, `target`, `pkg`, `object`, `details` and `tab`.
It has `navigate(to, { replace })`, `openTab('design/3d')`, `href(to)`,
`follow(navigation)` for a router whose address changed, and `explorer`, an
`Explorer` with an `ExplorerState` (`search(text)`, `open(path, open)`).

`createObject({ object, assetsUrl }: ObjectOptions): ObjectStore`, one object:
`ObjectState` has `status`, `details`, `groups`, `defaultTab` and `model`.

`createModel(details, asset): Model`, a 3D view; `createObject` makes it for you.
`ModelState` has `status` (`none`, `loading`, `ready`, `failed`), `rows`,
`ticked`, `opacity`, `aim`, `drawing`. Change it with `tick(id, shown)`,
`look('Isometric')` (a `ViewName`), `setOpacity(0.5)`, `setPorts(true)`,
`setAnimate(true)`; draw it with `attach(element)`, which answers what removes it.
`Asset` is the function from a path in the index to its address.

`hashNavigation()`, `historyNavigation()` and `memoryNavigation(initial)` make a
`Navigation`: `{ location, navigate(to, { replace }), href?(to), subscribe?(listener) }`.

`Model.show(details)` draws another object in the place of the one shown, which
stays until the other is there (`changing`), with the camera where it was.

`createConfigurator(options: ConfiguratorOptions): Configurator`, one product in the
configurations `configurator.py` made of it. `@partcad/react-configurator` is built on it.

| Option      | Default                                 |                                                         |
| ----------- | --------------------------------------- | ------------------------------------------------------- |
| `product`   |                                         | What the script wrote (`Product`). This, or `src`       |
| `src`       |                                         | Its address, to be fetched                              |
| `assetsUrl` | the directory of `src`; `/` for `product` | What the addresses in it are relative to              |
| `values`    | the parameters' defaults                | What is chosen at first, `{ size: 'M' }`                |

Its `ConfiguratorState` has `status`, `message`, `product`, `chosen`, `values` (an
`Option` by name), `configuration` (a `Configuration` with its `price`; undefined for
one nobody can have) and `model`. `choose(name, value)` changes it. A
`ProductParameter` has the `values` offered, and `choicesOf(state, name)` makes a
`Choice` of each: `value`, `chosen`, and `available` with the others as they are.
`formatPrice(price, currency, locale)` writes one, and `PRODUCT_FORMAT` is the format read.

## Functions over the content

| Function                                          | Answers                                                       |
| ------------------------------------------------- | ------------------------------------------------------------- |
| `indexContent(content)`                           | `ContentIndex`: every package, by address and by PartCAD name |
| `findReference(index, '//pub/std:bolt')`          | The object of that PartCAD name                               |
| `parseUrl(base, path)` → `Target`, `findObject(index, target)` | What an address names                            |
| `objectUrl(base, kind, pkg, name)`, `packageUrl(base, pkg)` | An address                                          |
| `pagesOf(content)`                                | Every page as path segments, for a site generator             |
| `resolve(index, base, packageName, name)`         | `Resolved`: where a reference leads, if anywhere               |
| `search(index, text, limit)`                      | Packages and objects                                          |
| `objectsOf(pkg, kind)`, `childrenOf(pkg)`, `pathTo(index, pkg)`, `shortName(pkg)` | What a package has and where it is |
| `tabsOf(details)` → `TabGroup[]` of `Tab`, `defaultTab(groups)`, `tabOr(asked, groups, fallback)` | The tabs of an object |
| `rowsOf(root)` → `ModelRow`, `isChecked(row, ticked, ports)` | The tree of a model                               |
| `parameterText(model, name)`                      | A parameter as text                                           |

`KINDS` describes every kind of object, `FORMAT` is the format this library
reads, `IDE_URL` is where a visitor is sent for the PartCAD IDE.

## Views, for writing an adapter

A `View` is plain data: a `ViewElement` (`tag`, `part`, `attributes`, `on`,
`control`, `mount`, `children`), a `Region` (a piece with a store of its own), text,
or a list. Its class is `pc-<part>`. `h` and `region` make them, `isElement` and
`isRegion` tell them apart, `classOf(element, classNames)` is the class attribute
with a page's own `ClassNames`, `VOID` lists elements without children, and
`ViewEvent` and `ViewEvents` are what handlers get and are.

`repositoryView`, `explorerView`, `searchView`, `packageTreeView`,
`breadcrumbsView` and `pageView` take a `Repository`. `modelView`, `stageView`,
`modelTreeView`, `viewControlsView` and `parametersView` take a `Model`, and
`objectModelView` an `ObjectStore`. `configuratorView`, `optionsView`, `priceView`,
`productStageView` and `productViewControlsView` take a `Configurator`, and `buyView`
nothing.

An adapter turns elements into those of its framework, subscribes to the store
of a region and calls `view()` again when that changes, calls `mount` with the
element once it is on the page, and sets `control` as properties. The shortest
complete one is
[`elements/src/render.ts`](https://github.com/partcad/partcad/blob/main/web/elements/src/render.ts).
