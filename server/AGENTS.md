# server

The PartCAD server **as something to run and deploy**: service files, configurations, Compose, a chart, Terraform. The
Python that runs is `src/partcad_server`, and the design, with the reasons and the limits of each cloud, is
[`docs/design/server.md`](../docs/design/server.md) -- read the section a change touches, and change it in the same commit.

- `service/` -- the systemd units, the `sysusers.d` snippet, the launchd plists and the configuration a system service
  begins with, each **rendered** from `src/partcad_server/service/templates.py` with the defaults. Do not edit them: change
  the template, and write them again from the repository's root with

  ```bash
  poetry run python -c 'import pathlib; from partcad_server.service.templates import rendered; [(p := pathlib.Path("server/service", n), p.parent.mkdir(parents=True, exist_ok=True), p.write_text(t)) for n, t in rendered().items()]'
  ```

  `tests/partcad_server/test_service.py` fails until they agree.
