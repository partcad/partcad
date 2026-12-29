# Publishing, the icon and the marketplace identity

A note of [ide/vscode/AGENTS.md](../../../ide/vscode/AGENTS.md).

## Publishing to the Marketplace

A release publishes both packages to the Visual Studio Marketplace by itself: `deploy.yml`, on a push to `main`,
hands the artifact it just attached to the GitHub release to `.github/workflows/vsix-publish.yml`, which
publishes `PartCAD.partcad-official` and then `OpenVMP.partcad`, in that order (see `ide/vscode-shim/AGENTS.md`
for why). Nothing is rebuilt for it, and `--skip-duplicate` makes re-running a release finish what it did not.

It signs in with **Microsoft Entra ID, not a personal access token**. `vsce` takes a PAT only if it was created
for "All accessible organizations", which makes it a global PAT, and Azure DevOps stops accepting global PATs on
2026-12-01. There is no secret to store or rotate: GitHub's OIDC token is exchanged for an Entra token through a
federated credential, and that credential is bound to the `vscode-marketplace` environment, which only `main`
may enter.

One-time setup, for a maintainer who owns both the `PartCAD` and the `OpenVMP` publishers:

1. **An app registration.** In the Azure portal, Microsoft Entra ID → App registrations → New registration
   (single tenant, no redirect URI). Note its *Application (client) ID* and *Directory (tenant) ID*. It needs
   no API permissions, no client secret and no Azure subscription.
2. **A federated credential on it.** Certificates & secrets → Federated credentials → Add credential →
   "GitHub Actions deploying Azure resources": organization `partcad`, repository `partcad`, entity type
   *Environment*, environment `vscode-marketplace`. The subject it shows is
   `repo:partcad/partcad:environment:vscode-marketplace`, and the audience stays `api://AzureADTokenExchange`.
3. **The GitHub environment.** Settings → Environments → New environment `vscode-marketplace`. Under
   *Deployment branches and tags* choose "Selected branches and tags" and add `main`. Under *Environment
   variables* add `AZURE_CLIENT_ID` and `AZURE_TENANT_ID` from step 1. These are variables, not secrets:
   neither is a credential, and the federated credential's subject is what keeps anyone else from signing in.
   (A required reviewer here would make every release wait for a click, like `pypi` does; leave it out unless
   that is wanted.)
4. **The identity's profile ID.** A publisher takes a member by its Azure DevOps profile ID, and that can only
   be read while signed in as the identity. Running `Extension (publish)` by hand (Actions → Run workflow, on
   `main`) prints it -- *"Azure DevOps profile ID: ..."* -- and publishes nothing. Before this workflow is on
   `main`, add `devel` to the environment's branches for the duration and run it on `devel`.
5. **Membership of both publishers.** On <https://marketplace.visualstudio.com/manage/publishers/partcad> and
   on <https://marketplace.visualstudio.com/manage/publishers/openvmp>: Members → Add → paste the profile ID →
   role *Contributor*. Run the workflow by hand again; it checks both (`vsce verify-pat --azure-credential`)
   and goes green. Take `devel` back out of the environment if step 4 put it there.

A release whose environment is not set up fails this one job after everything else has been released, with an
error saying what is missing; re-run the job once it is fixed.

## The icon

`resources/logo.svg` is the PartCAD mark, and it is the only drawing here: the activity bar container, the
three views in it, the `partcad.yaml`/`.assy`/`.world` file icons and the `PartCAD` terminal view all point at
that one file, and so does the PartCAD IDE, which renders its application icons from it
(`ide/standalone/tools/make_icons.py`). `resources/logo_128x128.png` is the same mark rasterized, which is
what `package.json`'s `icon` has to be: `vsce` refuses an SVG there.

That `.png` is the one image in this repository that is **not** in Git LFS, and it has to stay that way. No
checkout in `.github/workflows` asks for LFS, `vsce package` copies the file into the `.vsix` without looking
at it, and the result is an extension whose icon is a 130-byte pointer -- which is exactly what every release
up to 0.8.35 shipped. `.gitattributes` names the file and says so.

The corollary is that this package should carry **no other image**. `docs/` used to hold `image1.png` and
`image2.png`, which were byte-identical copies of `docs/source/images/vscode1.png` and `vscode2.png` at the
repository root -- nothing referenced them (`README.md` links the originals by absolute URL, which is what the
marketplace needs), and they shipped in every `.vsix` as two more LFS pointers. They are gone. An image this
package genuinely needs has to be added the way the icon is: named in `.gitattributes` and kept out of LFS, or
it arrives as text.

After changing `partcad` core code while developing through this extension, click "Restart PartCAD" in the
PartCAD `Context` view (or restart VS Code) to pick up the change.

## The marketplace identity

This extension is `PartCAD.partcad-official`. It used to be `OpenVMP.partcad`, and a publisher is half of an
extension's identity, so that was a different extension rather than an earlier name for this one -- nothing
in the marketplace or the editor carries an installation across.

The `name` is the other half, and it is `partcad-official` rather than `partcad` because the marketplace does
not let two publishers share an extension name: `partcad` belongs to the old entry, which `ide/vscode-shim`
still publishes to, so this one cannot also be called that. `displayName` is unaffected -- the extension is
"PartCAD: Digital Thread" in the Extensions view, which a user searching for "PartCAD" finds. Do not try `partcad_official`:
`vsce` validates both `name` and `publisher` against `/^[a-z0-9][a-z0-9\-]*$/i` and rejects an underscore.

Three things follow, and all are already done:

* **The old entry is not abandoned.** `ide/vscode-shim` is published to it: no code, one
  `extensionDependencies` on `PartCAD.partcad-official`, so an installation of the old entry updates into a
  dependency on this one. Its `AGENTS.md` has the rest, including the ordering rule -- **this extension has to
  be published first**, because the editor fails an install whose dependency cannot be resolved.

* **`globalStorageUri` moved with the identity, twice.** It is named after the extension, so bundles this
  extension had downloaded into `globalStorage/openvmp.partcad/` (before the publisher moved) or
  `globalStorage/partcad.partcad/` (before the name did) are not in
  `globalStorage/partcad.partcad-official/` where it now looks. `resolveServicePath` reads both old roots as
  fallbacks (`legacyBundleRoots` in `src/common/provision.ts`) -- without them, an upgrade across a move tells
  a user whose PartCAD is sitting right there that none was found, and downloads a second copy. They are
  fallbacks and not the download target: new bundles go to the current root, so the old directories are
  superseded rather than kept in step.

* **The id is not a prefix of `PartCAD.partcad-ide-bootstrap` any more.** It was, and the checks in
  `.github/workflows/build-ide-standalone.yml` that look for the extension inside a built IDE still require a
  version digit after the id rather than a bare `*`, which is what kept them from accepting the bootstrap
  extension in its place. Keep that -- it costs nothing and the next id may share a prefix again.

The extension id appears outside this package too -- `ide/standalone/build.sh` installs it into the IDE by id,
`.github/workflows/build-ide-standalone.yml` checks the built IDE contains it (matched case-insensitively,
since the editor lowercases the directory it installs into), `.devcontainer/devcontainer.json` lists it,
`ide/standalone/tests/` asserts on it, and `src/test/suite/extension.test.ts` activates the extension by it.
`ide/vscode-shim/package.json` depends on it. Those are the places to change together if it ever moves again,
along with the install instructions in `README.md`, `docs/source/installation.rst` and
`ai-agents/common/skills/sys-setup/SKILL.md`.
