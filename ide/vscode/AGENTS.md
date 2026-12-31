# ide/vscode

Visual Studio Code extension providing navigation and UI for `partcad` projects. Node/TypeScript toolchain
(`npm`). Run all commands below from
this directory (`ide/vscode/`).

**This extension is a JSON-RPC client and nothing else.** It talks to the standalone `partcad-json-rpc`
executable, translating each `partcad.*` command the UI issues into the CLI-shaped JSON-RPC method and routing
the service's notifications back under the `?/partcad/*` names the handlers listen on. See
`src/common/backend.ts` and `src/common/provision.ts`.

**A second backend is not to be reintroduced**, and what a tab shows is not worked out again in TypeScript: extend the
JSON-RPC service, and ask it.

**There is no Inspector view.** What it said of an object is said where the object is shown: the header row at the
top of the Digital Thread, and the two drawers under it. The side bar is the Context, the Explorer and My Shops.

Read these before changing what they are about. The paths in them are relative to this directory:

| Changing | Read first |
| --- | --- |
| `src/common/backend.ts`, `src/common/provision.ts`: finding, starting and talking to the service | [backend](../../docs/notes/vscode/backend.md) |
| a tab of the viewer, the filter panel, comments, what a show carries: `src/viewer/`, `src/webview/viewer.ts` | [digital-thread](../../docs/notes/vscode/digital-thread.md) |
| the FEA, CFD, Warpage and Multibody tabs | [analysis-tabs](../../docs/notes/vscode/analysis-tabs.md) |
| `scene.ts` or any 3D pane, the CSP, the bundles, `protocol.ts`, the webview's tests | [webview](../../docs/notes/vscode/webview.md) |
| progress, errors, popups, the terminal views, what the Explorer says while starting | [activity](../../docs/notes/vscode/activity.md) |
| the Explorer, showing an object (`inspection.ts`), going from a name to its declaration, "Convert to", "Find in..." | [explorer](../../docs/notes/vscode/explorer.md) |
| the object header at the top of the viewer, its Parameters and Details drawers, the description and images of the Requirements tab | [object-header](../../docs/notes/vscode/object-header.md) |
| opening a file in FreeCAD, Blender or another application | [open-in-application](../../docs/notes/vscode/open-in-application.md) |
| workspace trust, installing dependencies, "Update PartCAD", the terminal's `PATH`, the MCP server | [installation](../../docs/notes/vscode/installation.md) |
| the first-run question, the form of the region, the address and the location: `src/locale.ts` | [locale](../../docs/notes/vscode/locale.md) |
| My Shops, which shop is in use, the kinds of tool, the Quotes view: `PartcadShops`, `common/shops`, `common/toolKinds`, `common/quotes`, `viewer/QuotesPanel`, `webview/quotes*` | [shops](../../docs/notes/vscode/shops.md) |
| the diagnostics of `partcad.yaml` and ASSY files, spelling | [diagnostics](../../docs/notes/vscode/diagnostics.md) |
| the end-to-end tests, or anything only the PartCAD IDE does | [testing](../../docs/notes/vscode/testing.md) |
| publishing, the icon, the name and the publisher | [publishing](../../docs/notes/vscode/publishing.md) |

[docs/partcad-viewer.md](./docs/partcad-viewer.md) walks through the Digital Thread end to end.

## Setup

```bash
npm install
```

## Test and validate changes

```bash
npm run lint                                # eslint on src/**/*.ts
npm run format-check                        # prettier check
npm test                                    # vscode-test extension tests (xvfb-run -a npm test on Linux)
```

`npm test` downloads a VS Code and opens `sampleWorkspace/` in it -- a directory that has to exist and has to
be free of PartCAD content, or the extension activates through `workspaceContains` before the test that
activates it. `.vscode-test.js` sets `PARTCAD_EXTENSION_NO_PROMPTS=1`, because a runner has no PartCAD
installed and activation would otherwise put up the modal "shall I download it?" dialog that nothing headless
can answer. Both of those are why the suite now runs on `windows-latest` in `npm-test.yml`, where it had been
disabled as "for some reason doesn't run test suite".

**Windows and macOS behaviour is tested from the Linux runner where it can be.** A platform-specific decision
belongs in a pure function that takes the platform (`pathKey`, `listenOptions`, `daemonEndpointIn`,
`resolveServicePath`'s `searched` list) so a test can ask what it would do somewhere else. Everything in this
file that starts "on Windows" was shipped broken at some point precisely because nothing asked.

## Build / package

```bash
npm ci && npm run vsce-package   # builds partcad.vsix (vscode:prepublish runs webpack)
code --install-extension partcad.vsix
```

That is the whole build, everywhere: `.github/workflows/vsix.yml` runs it once and attaches
`partcad-<version>.vsix` to the GitHub release, and `ide/standalone/build.sh` runs it for the copy that
ships inside the PartCAD IDE. It used to be `nox --session build_package`, which had to populate `bundled/libs`
first and had to run per platform because those were compiled wheels. There is no Python in this package any
more, so one build serves every platform.

The same workflow packages `ide/vscode-shim` beside it, into the same artifact and onto the same release. That
is the marketplace entry this extension used to be published under -- see "The marketplace identity" in [publishing](../../docs/notes/vscode/publishing.md).

## Commit

`pre-commit` hooks (`dev-tools/pre-commit-config.yaml`) run `eslint` on changed `.ts` files and are required to
pass in CI before a PR can merge.
