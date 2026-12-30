# Packaging

Read this before adding a runtime dependency, an optional extra or a file that is read at runtime, and before changing
anything that is published.

Eight artifacts ship from this repo: **one Python wheel** (`partcad`, carrying all six packages and all four entry
points, with a `partcad-cli` shim published beside it from `dev-tools/shim/` so the older install instruction keeps
working), the standalone PyInstaller bundles for users who have no Python, the PartCAD IDE, which carries those
bundles inside it, the VS Code extension's `.vsix` (with the `ide/vscode-shim` `.vsix` published beside it, for the
same reason the wheel has one), the npm packages in `web/`, the `pc` plugin for Claude Code, the snap, which wraps the Linux bundle and is
built but not published yet, the **PartCAD image**, `ghcr.io/partcad/partcad` (`tools/containers/partcad`), and the Helm
chart of the PartCAD server.

**The PartCAD image is PartCAD itself, for whoever would rather `docker run` it**, and not one of the
`partcad-container-*` images beside it, which PartCAD pulls for itself: GHCR only, plain multi-architecture tags
(`<version>`, `<major>.<minor>`, `latest`), and `partcad.app` so that `pc system prune` leaves it alone. It is the
release's own wheel on the GStreamer flavour of the Python base, with micromamba on `PATH` -- so the sandbox it
chooses is conda's, which provisions whatever Python a package asks for -- and OpenSCAD. With the host's Docker
socket mounted, PartCAD in it starts its sandboxes, KiCad and plugin containers as siblings on the host's daemon,
and **only in `upload` mode**, which the image sets: its installation is in its image layer, which no daemon can
bind into a sandbox, so `mount` mode would pass the `docker` sandbox over without a word. Its entrypoint runs
PartCAD as the owner of the working directory and adds the socket's group, because an MCP client starts it from a
JSON file where `--user` and `--group-add` cannot be computed. Inside it `partcad_utils.app_image` says so, and three
things change: `pc upgrade` refuses (pull instead), `pc init` writes `docker run ...` as the MCP server, and
`pc healthcheck` advises the socket rather than an installation. `dev-tools/ci/build-partcad-image.sh` is the one
way it is built -- by the "Container (PartCAD)" job in `test.yml` (gated on its own `app-image` subject, not on
`images`), which then runs it through `dev-tools/ci/test-partcad-image.sh`, and by `publish-image` in
`deploy.yml`, which rehearses on a version tag and publishes on `main` after the PyPI approval and before the
MCP Registry. **Docker Hub only ever has it as `mcp/partcad`**, which Docker builds from this directory for its MCP
Catalog (`tools/containers/partcad/docker-mcp-catalog/server.yaml`, at a release's commit, with no build arguments --
hence the Dockerfile's self-contained defaults); never publish to the `partcad` namespace there, which is not
PartCAD's. See `tools/containers/partcad/README.md`.

**The PartCAD server is not an artifact of its own but for its chart.** `partcad-json-rpc --http` is in the wheel, the bundles and
the image; `server/helm/partcad-server` is published to `oci://ghcr.io/partcad/charts/partcad-server` by `publish-chart` in
`deploy.yml`, after the image it installs, by `dev-tools/ci/publish-chart.sh`; and the Terraform modules are used at a
release's tag. Each states the release once, and `dev-tools/bumpversion.toml` moves it.

**The MCP server, `pc mcp`, is in the wheel, every bundle and the image, and is published five more ways**, none of
them an artifact of its own: `server.json` at the root is the **MCP Registry** entry (`io.github.partcad/partcad`,
run as `uvx partcad mcp`, or as the image with the workspace mounted at `/workspace` -- whose label
`io.modelcontextprotocol.server.name` is that image's ownership proof), which `deploy.yml` publishes after the
PyPI upload and the image on `main`, signing in with GitHub's OIDC
token -- no secret, because a workflow in a repository owned by `partcad` is what grants that namespace; the `pc`
plugin carries it in `ai-agents/claude/.mcp.json`; the VS Code extension registers it with the editor
(`ide/vscode/src/common/mcp.ts`); `pc init` writes it into each agent's project configuration in the folder an editor
opens, an entry per PartCAD root (`.mcp.json`, `.cursor/mcp.json`, `.codex/config.toml` and the rest -- `MCP_CONFIGS` in
`partcad.ai_agents`); and the Gemini CLI extension on `plugin-dist` declares it in its `gemini-extension.json`
(`ai-agents/scripts/gemini_extension.py`). It serves the agent skills as well -- as prompts, a `skill` tool and
resources, read with `partcad_utils.agent_skills` out of the running PartCAD. The registry proves the wheel is ours by finding `mcp-name: io.github.partcad/partcad` in
its PyPI description, which is `README.md` -- so **that line in the README is load-bearing**, and a published
version is final, which is why `server.json` is in `dev-tools/bumpversion.toml` and
`tests/dev_tools/test_mcp_registry.py` holds it to the release, the README and the `pc` command line.

There used to be five wheels pinning each other at `==`. Do not add a second distribution back: within one
distribution a pin is an import, and two distributions owning one import name break each other on uninstall
without pip noticing. Adding a runtime dependency, an optional extra, or a file that is read at runtime can be
invisible to the frozen bundle and break it while the wheel stays fine — see `dev-tools/pyinstaller/README.md`
before doing any of those. Note that the bundles fan out over
*OS versions* (`ubuntu-22.04-x86_64`, `macos-15-arm64`, …), and that the same platform ids appear in several
places that mostly nothing keeps in sync; the README says which, and which of them a pull request skips
without `#deepTest`. The
`.vsix` is built once by `.github/workflows/vsix.yml`, which `build.yml` and `deploy.yml` both call, and
`ide/standalone/build.sh` runs the same `npm run vsce-package` for the copy inside the IDE. One build
serves every platform: the extension is a JSON-RPC client with no Python and no compiled content in it. The
same workflow packages the transition shim beside it, under the extension's version — which the shim does not
state anywhere, but reads at package time, so the two cannot drift. A shim older than the entry it replaces is
one the marketplace never delivers, and a second literal to bump is how that happens. Changing
`.vscode/extensions.json` changes what the IDE ships with — see `ide/standalone/README.md`. The plugin is built
the same way, by `.github/workflows/plugin.yml`, and published two ways by `deploy.yml`: `pc-<version>.zip` on
the release, and the `plugin-dist` branch, which is what `/plugin marketplace add partcad/partcad@plugin-dist`
reads. It has no version of its own — `plugin.json` is in `dev-tools/bumpversion.toml` like everything else —
and it must not get one back: it had one, and stayed at 0.1.0 for twenty-three releases because publishing it
meant remembering a tag nobody pushed. **The skills it is made of also ship in the wheel**, through two symlinks
under `src/partcad/ai_agents` into `ai-agents/`, because `pc init` installs them into the repository it creates a
package in and the wheel is what a user has: the plugin for Claude Code, `pc-`-prefixed copies for Cursor, for
Kiro and for the agents sharing `.agents/skills` (Copilot, Codex, Gemini CLI, Zed, OpenCode, Devin). The
skills stay at the top of the repository where a visitor finds them, and there is one copy of each file.
So `ai-agents/common` is *both* the plugin and the distribution, which is why `.github/actions/changed-scopes`
classifies it into both buckets, why `pyproject.toml` and `dev-tools/pyinstaller/partcad.spec` both name it as
data, and why a new file under a skill has to be covered by the `package-data` patterns or it is simply absent
from what gets installed. **The build refuses a checkout that dropped those symlinks** — `pyproject.toml` names
an in-tree PEP 517 backend, `dev-tools/build-backend/`, which is `setuptools.build_meta` plus that one
precondition on `build_wheel` and `build_sdist`. Without it the artifact is silently empty: `skills/**/*`
matches nothing where `skills` is a text file holding a path, `plugin.json` matches that same kind of file and
is packaged as its content, and the wheel then installs, imports and runs `pc version` with no skills in it.
`build_editable` is *not* guarded, on purpose: an editable install reads the working tree live, and refusing
there would fail `poetry install` over a data file.

The installed copies have a lifecycle of their own. Re-running `pc init` updates them and **removes what
PartCAD no longer ships** — a retired skill left behind describes a CLI that has moved, and the agent follows
it anyway. The Claude plugin directory is entirely PartCAD's, so anything unshipped there goes; under
`.cursor/skills` the `pc-` prefix is not proof of authorship, so those copies carry a `metadata.partcad` stamp
and only stamped ones are removed. That stamp is `partcad.__version__` read at install time and **must not
become a literal**: a literal is one more `dev-tools/bumpversion.toml` entry and one more thing to forget,
which is how the plugin manifest sat at 0.1.0 for twenty-three releases. The `AgentSkills` healthcheck reads
the same stamp — `pc upgrade` replaces PartCAD and leaves the skills alone, so something has to notice. See `ai-agents/README.md`. The snap
carries whatever the bundle carries,
so it needs nothing extra of its
own; `dev-tools/snap/README.md` covers what is specific to it (confinement, aliases, the base, its state directory).
Its build tooling lives beside that README, but the recipe, `.snapcraft.yaml`, stays at the repository root and
cannot move down into `dev-tools/` with it: the directory `snapcraft` runs in is the project directory — what gets
copied into the build environment and what `source:` resolves against — and snapcraft looks for the recipe only at
four paths within it, the root itself, `snap/`, or `build-aux/snap/`. Running it from `dev-tools/` instead would
leave the `dist/standalone/partcad` bundle it packages outside that directory. The dotfile is the
root-level spelling that leaves no directory behind; the comment at the top of the file says all of this too.
