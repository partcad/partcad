# Packages on a website

A small static website that explains what PartCAD is and shows the packages in
[`examples/`](../) in 3D. It is made with
[`@partcad/react-prerendered`](../../web/react-prerendered), and there is no
PartCAD behind it: everything is rendered once, ahead of time, into files any
web server can serve.

This directory is the website and not a PartCAD package, so it has no
`partcad.yaml`.

## Run it

Node.js 22.22 or newer is needed, and a Python environment with PartCAD in it.

```bash
# Once: build the packages it is made with, which are installed from this repository
(cd ../../web && npm ci && npm run build)
npm ci

# Render the packages into 'src/partcad.json' and 'public/partcad/'
npm run render

# Open it
npm run dev
```

The first `npm run render` takes a while, as PartCAD sets up the environments
the CAD scripts run in. To work on the pages alone, add `-- --metadata-only`: it
renders nothing, and takes about a minute. OpenSCAD and Docker (for the KiCad board)
have to be installed for all of the examples to render.

After changing those packages, build them again and run
`npm install --install-links ../../web/core ../../web/react-prerendered`.

A website outside of this repository installs them from npm instead:
`npm install @partcad/core @partcad/react-prerendered`.

## How it works

| File               | What it is                                                              |
| ------------------ | ----------------------------------------------------------------------- |
| `package.json`     | `npm run render` runs the `prerender.py` that comes with `@partcad/core` |
| `src/Examples.jsx` | `<Repository>`: every package, with its tree, search and object pages   |
| `src/Home.jsx`     | `<Model>`: one assembly in 3D, and data read out of what was rendered  |
| `src/main.jsx`     | The pages, with a `HashRouter`, since a static host serves one page     |
| `vite.config.js`   | Relative addresses, since GitHub Pages serves the site below a path     |
| `.npmrc`           | Installs those packages as copies, so that there is one React           |

The YAML and ASSY on the home page are the files of
[`feature_interface`](../feature_interface) themselves, and its bill of
materials is the one PartCAD made.

To show a package of your own, change `--workspace` and `--package` in
`package.json`.

## Published to GitHub Pages

[`web.yml`](../../.github/workflows/web.yml) renders the examples, builds the
website and publishes it for every version of PartCAD. It needs one setting of
the repository: **Settings > Pages > Build and deployment > Source** has to be
**GitHub Actions**. Until it is, the website is built and tested, and the
workflow says why it was not published.
