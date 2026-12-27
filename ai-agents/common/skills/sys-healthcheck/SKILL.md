---
name: sys-healthcheck
description: Diagnose and repair the machine and the workspace PartCAD runs on - `pc healthcheck` and its fixes, the per-workspace daemon (its version, configuration, logs and restart), what `pc daemon reset`, `pc system reset` and `pc system prune` each delete, and `pc upgrade`. Use for /pc:sys-healthcheck or when the user asks to check their setup, find out why PartCAD is slow, stuck, failing or out of date on this machine, restart the daemon, clear the caches, rebuild the sandboxes, free disk space, remove PartCAD's containers, or upgrade or update PartCAD itself. With no PartCAD installed use /pc:sys-setup; for a defect in PartCAD itself use /pc:sys-issue-report.
---

# pc:sys-healthcheck
Find out what is wrong with the machine or the workspace PartCAD runs on, and
repair it with the least destructive step that does. `$ARGUMENTS` says what the
user saw or asked for.

Most of what this skill can do changes nothing: the health check, the versions,
the status and the logs only read. Everything that deletes, installs or leaves
the machine -- `pc healthcheck --fix`, `pc daemon reset`, `pc system reset`,
`pc system prune`, `pc upgrade` -- is run **only after the user has said yes to
that exact command**: say what it will delete or install, and what it will cost
to get back (a rebuilt sandbox is minutes of downloads and gigabytes of disk),
and wait. None of them asks for confirmation itself.

## 1. Work out which case you are in

- **No PartCAD at all** (§2 finds nothing): that is `/pc:sys-setup`, not this.
- **A command failed or hangs**: read its error first. A message that names the
  cause (a missing file, a refused parameter) is about the package, not the
  machine, and is fixed there. Come here when it names the machine: no sandbox,
  no OpenSCAD, no disk, "the service stopped responding", a version mismatch.
- **It behaves like older code**, or ignores an edit: a warm daemon (§4).
- **The user asked for an operation** -- clear a cache, free space, upgrade: go
  straight to §5 or §6, still asking first.

## 2. Make sure PartCAD is available

Resolve a command as `/pc:sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc:sys-setup executable` first. `command -v pc` also says *which* installation
answers, which matters when there are two.

Pass `--no-ansi` on every run, before the subcommand, and read both streams:
`pc --no-ansi healthcheck 2>&1`.

## 3. Run the health check

```sh
pc --no-ansi healthcheck 2>&1                     # every check that applies here
pc --no-ansi healthcheck --dry-run 2>&1           # list the checks, run none
pc --no-ansi healthcheck --filters sandbox 2>&1   # only checks with a tag matching 'sandbox'
```

It runs in this process, on this machine, and needs no package. `--filters`
takes comma-separated tags, matched as substrings. Only `SandboxAvailable` makes
it exit non-zero; every other finding is a warning, since each alone leaves most
things working.

| Check | Tags | What it looks at | `--fix` does |
| --- | --- | --- | --- |
| `AgentSkills` | skills, agents, claude, cursor, ... | skills `pc init` installed here were written by another PartCAD | reinstalls them, as `pc init --skills-only` |
| `AvailableDiskSpace` | disk, space | at least 5 GB free | nothing |
| `CondaAvailable` | conda, sandbox | conda, which provisions any Python version | nothing |
| `CpuCores` | cpu, cores, performance | at least 4 cores | nothing |
| `DockerAvailable` | docker, container, sandbox | a container runtime that answers | nothing |
| `GStreamer` | gstreamer, video, render | the encoder `pc design render`'s video types need | nothing |
| `OpenSCAD` | openscad | an `openscad` to build `.scad` parts | installs one: `sudo apt-get install -y openscad` on Linux, `brew install --cask openscad@snapshot` on macOS, a download added to the user's `PATH` on Windows |
| `PythonVersion` | python | this Python is one PartCAD supports | nothing |
| `SandboxAvailable` | sandbox, conda, docker, container | somewhere to run CAD scripts; **the one error** | nothing |
| `SharedStateDir` | disk, permissions, shared | in a state directory other users share, this one can write where they did | nothing; it names the ACL recipe |
| `StaleGitLocks` | git, lock, cache | lock files in the git cache no process holds | deletes them |
| `LongPathsEnabledCheck`, `NoDefaultCurrentDirectoryCheck` (Windows) | windows, registry | two registry settings | writes the registry, which needs an administrator |

Missing conda *and* no container runtime is what fails `SandboxAvailable`; either
one alone is enough. A sandbox the user declared (`pythonSandbox` in
`~/.partcad/config.yaml`, or `PC_PYTHON_SANDBOX`) is checked against what *it*
needs, so `venv` passes with neither. `useDocker: false` / `PC_USE_DOCKER=false`
is the deliberate opt-out of Docker, not a fault. Behind a proxy, `HTTPS_PROXY`,
`HTTP_PROXY`, `NO_PROXY`, `SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE` are what the
sandbox's `pip` reads (`docs/source/troubleshooting.rst`).

`--fix` repairs **every** failing check in the run that has a fix, so narrow it
with `--filters` to the one the user agreed to, and say beforehand what it will
do -- the OpenSCAD fix installs software with `sudo`, the Windows fixes write the
registry:

```sh
pc --no-ansi healthcheck --filters openscad --fix 2>&1
```

A fix that fails says "Auto fix failed"; report it, and give the user the
command to run themselves.

## 4. The daemon

Most `pc` commands are served by a background daemon, one per workspace, which
keeps the loaded packages and the sandboxes warm between commands. It is also
the commonest cause of "it ignores my change":

```sh
pc --no-ansi version 2>&1
```

prints `PartCAD Python Module version` -- the version the **daemon** loaded --
and `PartCAD CLI version`, this process's. If they differ, the daemon is running
code from before an upgrade, a `git pull` or a branch switch. It rereads a
changed `partcad.yaml` on its own; a changed ASSY file it does not. In both cases
stopping it is safe, and the next command starts a fresh one:

```sh
pc --no-ansi daemon stop 2>&1          # the daemon of this workspace
pc --no-ansi daemon stop --all 2>&1    # every one of yours in this state directory, waited for
pc --no-ansi daemon restart 2>&1       # let it finish what it is doing, and start another
pc --no-ansi daemon start 2>&1         # start one if needed, print its endpoint
```

The workspace may be served from **another machine**: `pc --no-ansi remote status
2>&1` says so, and by which server. There the daemon, its caches and its version
are the server's, a slow or failing build is the server's to look at, and `pc
daemon stop` ends only this machine's way to it. **`pc daemon restart` there restarts
the server for everybody on it**, which its administrators alone may ask: do not run
it unless the user asks for that. `pc --remote local ...` is this machine. See
`/pc:sys-server`.

A daemon belongs to one internal state directory (`pc --no-ansi system get
internal-state-dir 2>&1` prints the one that applies): a command given another
`--internal-state-dir`, or run with another `PC_INTERNAL_STATE_DIR`, has a
daemon of its own, and `--all` stops only those of the directory that applies.
`daemon start` prints the socket, `<state dir>/workspaces/<uid>/<id>/socket`;
that directory also holds `partcad.log` and `daemon.log`, which are what to read
when the daemon died or "stopped responding". A warning that no daemon can serve
from the state directory (a path too long for a socket, a directory another user
owns) means commands run without one -- correct, but cold every time -- until
it is fixed as the warning says. What each side sees:

```sh
pc --no-ansi daemon status 2>&1          # the daemon's version, state directory and sizes
pc --no-ansi daemon status config 2>&1   # the configuration the daemon resolved
pc --no-ansi daemon status env 2>&1      # the PC_* variables the daemon has
pc --no-ansi system status 2>&1          # the same for this installation, in this process
pc --no-ansi system status config 2>&1   # this side's configuration (also `pc config`)
pc --no-ansi system status env 2>&1      # this shell's PC_* variables
```

A daemon keeps the environment it was started with, so a `PC_*` variable set
since then is in `system status env` and not in `daemon status env` until the
daemon is restarted. Secrets are redacted in both.

## 5. Resets and prune: what each deletes

All three are run only on the user's yes (see the top). Each takes
`--cache-only`, `--sandbox-only` or `--repo-only` (reset) to narrow it; with none
of them it does all three.

| | where | `--repo-only` | `--sandbox-only` | `--cache-only` |
| --- | --- | --- | --- | --- |
| `pc daemon reset` | the daemon's machine and state directory; also drops its warm packages | `git/`, `tar/` | `sandbox/*`, `conda/` | `cache/*` |
| `pc system reset` | this process's state directory (`pc system get internal-state-dir`: `--internal-state-dir`, `PC_INTERNAL_STATE_DIR`, `internalStateDir` in `~/.partcad/config.yaml`, else `~/.partcad`) | the same | the same | the same |

`git/` and `tar/` are the fetched dependencies (fetched again from the network on
next use), `sandbox/` and `conda/` the Python environments CAD scripts run in
(rebuilt on the next build: minutes of `pip`, gigabytes), `cache/` the built
results (rebuilt as they are asked for). Neither touches `config.yaml`, the
daemon directories under `workspaces/`, or a package. Prefer `pc daemon reset`:
`pc system reset` deletes the files under a running daemon without dropping what
it holds in memory, so follow it with `pc daemon stop`. A daemon on another
machine is reset only with `pc daemon reset`. Both ask first when the state
directory looks shared with other users -- another user owns it, or others can
write to it -- since it empties theirs too; without a terminal to ask on they
refuse unless given `--yes`, which only the user can decide to pass.

`pc system prune` removes containers and images, nothing on disk:

```sh
pc --no-ansi system prune --stale 2>&1   # containers that exited or died; images built for another release
pc --no-ansi system prune 2>&1           # every container PartCAD started, running ones too, and every image built for it
```

Prefer `--stale`: without it a sandbox another workspace is using right now is
removed with force. It touches only what PartCAD labelled, never the PartCAD
image itself
(`ghcr.io/partcad/partcad`). Containers older releases left without labels
(`integration-kicad`, `partcad-freecad`) are not found; name them to the user to
remove with `docker rm -f` if they want. With no container runtime it says there
is nothing to remove.

## 6. Upgrading PartCAD

```sh
pc --no-ansi upgrade --check 2>&1
```

reports the installed version, the newest one, and the kind of installation, or
why this installation is not upgraded by `pc upgrade`: one inside the bundle the
editor extension downloaded (update the extension, or the PartCAD IDE, instead),
the PartCAD container image (`docker pull` a newer tag on the machine that runs
it), or a source checkout (update it with `git`). Under `--offline` it skips.

Run `pc --no-ansi upgrade 2>&1` (or `--to-version VERSION`) only when the user
has said to: it downloads and replaces this installation, and first stops
**every** PartCAD daemon of this user in the state directory that applies,
other workspaces' included. It does
not update installed agent skills; `AgentSkills` (§3) notices that afterwards.
`pc update` is unrelated: it moves the pins of a package's dependencies.

## 7. Report

Say what was wrong and the evidence (the check that failed, the two versions,
the log line), what you ran and what it changed, and what is left for the user
-- a fix that needs `sudo` or an administrator, an upgrade they have not agreed
to. A command the user agreed to is named exactly. If a failure persists on a
healthy machine, or PartCAD contradicts its own help, it is a defect in PartCAD:
`/pc:sys-issue-report`, with the output verbatim.
