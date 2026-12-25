# server

The PartCAD server **as something to run and deploy**: service files, configurations, Compose, a chart, Terraform. The
Python that runs is `src/partcad_server`, and the design, with the reasons and the limits of each cloud, is
[`docs/design/server.md`](../docs/design/server.md) -- read the section a change touches, and change it in the same commit.

- `config/` -- an example `server.yaml` for each way of saying who is calling. The server's own `--check` accepts each.
- `compose/` -- one machine with Docker: `compose.yaml`, and two that go over it (`-f compose.yaml -f compose.caddy.yaml`),
  each with a `server.<variant>.yaml` of its own.
- `helm/partcad-server/` -- the chart. `values.schema.json` is written by `helm/values_schema.py` out of the server's schema:
  run that after a change to either (`poetry run python server/helm/values_schema.py`). `ci/` has the values the tests
  render, one for each cloud's cluster.
- `service/` -- the systemd units, the `sysusers.d` snippet, the launchd plists and the configuration a system service
  begins with, each **rendered** from `src/partcad_server/service/templates.py` with the defaults. Do not edit them: change
  the template, and write them again from the repository's root with

  ```bash
  poetry run python -c 'import pathlib; from partcad_server.service.templates import rendered; [(p := pathlib.Path("server/service", n), p.parent.mkdir(parents=True, exist_ok=True), p.write_text(t)) for n, t in rendered().items()]'
  ```

  `tests/partcad_server/test_service.py` fails until they agree.
- `terraform/modules/` -- a module for each cloud, and `vm-boot`, which the machines share: the script one starts with, and
  the configuration in it. `common.tf`, the variables every module has, is the same file in each. `terraform/examples/`
  has one for each, and `tests/live/` a script that makes that example in the account of whoever runs it: **do not run
  one, or `terraform apply`, on your own initiative.**

## What must hold

- **One configuration.** Whatever a tool writes for the server is `server.yaml`, and takes the user's own structure merged
  over what the tool decides, so that a key the server gains is one a deployment can use without the tool knowing of it.
- **No credential in what a tool keeps**: not in a Compose file, a chart's values or Terraform's state. A machine makes the
  first token itself and puts it into the cloud's secret store.
- **A CAD script is not the machine**: a container is kept from the cloud's metadata service unless `instance_identity`
  says otherwise.
- **The release is stated once in each tool**, as a default, and is in `dev-tools/bumpversion.toml`.
- Nothing here is run against a cloud by a test, and nothing says it was: section 14.4 of the design lists what has not been.

## Tests

`server/tests`, a job of its own in CI ("Server (deployment tooling)"); a test skips where the program it needs is not
here, and fails there under `PC_TEST_SERVER_TOOLS=1`.

```bash
poetry run pytest server/tests -p no:warnings --no-cov -n logical
```
