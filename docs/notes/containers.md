# Containers PartCAD starts

The `docker` Python sandbox, KiCad, a plugin's `container:`, and what a dev container adds to all of them.

## Every container is started in one place

**Every container PartCAD starts goes through `partcad_utils.containers`, and nothing else may start one.**
That is the `docker` Python sandbox, KiCad, a plugin's `container:`, the `partcad-service-remote-docker`
pool, and an `open:` plugin's `container:` for `pc ide open`. There used to be five spawn paths, and they disagreed: KiCad reused whatever answered
to the name `integration-kicad`, so imports for one release ran in a container another had made, unlabelled,
where `pc system prune` could not see it. Now a container is *described* -- a `ContainerSpec` -- and named
`partcad-<role>-<tag>-<identity>` from that description (the digest covers the image, mounts, environment,
allowlist, user and the service's own source); a container answering to the name with another identity, or
running an image its tag no longer resolves to, is replaced. Every one runs `partcad_utils.container_service`
-- stdlib only, copied in before the container starts -- so the protocol spoken is always this release's.
`tools/containers/_common/pc-container-json-rpc.py` is a byte-identical copy for images that bake it, and a
test fails if the two differ: edit the one in `src/` and copy it over. Its `PC_CONTAINER_TOKEN` is for keeping others
off its port, and is no secret from what the container runs: a command it starts is inside that container already, and
the service's initial environment is in `/proc/<pid>/environ`, which taking the token out of `os.environ` does not
clear - so the service makes itself undumpable as it starts (`not_dumpable`, `prctl(PR_SET_DUMPABLE, 0)` where Linux
has it), which leaves that file and `mem` to root.

## Mount and upload

Files reach a container two ways, and **both have to work for every caller**: `mount` (the default) binds
directories at the paths they have here; `upload` (`useDockerRemote: true`, `PC_USE_DOCKER_REMOTE=true`)
mounts nothing and sends what a command reads with the request and what it writes back with the answer. A
sandbox in `upload` mode is the `remote` sandbox talking to its container itself -- the same
`remote_sandbox.execute`, so one implementation of provisioning and forwarding, not two. What travels is
`partcad_utils.container_files`'s to decide, for every caller: bytes as bytes (the service's frame dialect, not
base64 in JSON), and a directory by content -- the container keeps what it has been sent in a bounded store
and is asked which digests it lacks, so the wrappers go once per container rather than once per command. The
JSON dialect stays in the service for one reader: a `partcad-service-remote-docker` is installed on its own
machine, so a client asks its `GET /` which it speaks, and an older client's JSON is forwarded as JSON. You can exercise
`upload` mode on an ordinary machine with a local daemon by setting the variable; the live suites in
`tests/partcad_utils/test_containers_live.py` run both modes against a real daemon, and
`PC_USE_DOCKER_REMOTE=true poetry run pytest tests/partcad/unit/test_part.py::test_part_example_kicad` is the
whole chain end to end.

What `upload` mode sends is worked out from the **command line**, and the container rewrites the arguments
naming what it unpacked -- never the request, which is one opaque string on standard input. So **every path a
wrapper reads from its request has to be on its command line too**: `partcad.request_paths.carry` appends them
behind `--request-paths` and records in the request which values they were, and `wrapper_common.handle_input`
points the request at where they landed before the wrapper sees it; `handle_output` spells every path in the
answer back the way PartCAD did, so a reader's `part_file` names the file on this side. A directory a wrapper
writes into is named to the runtime besides (`request_paths.written`), or what it wrote stays in the container.
A new wrapper whose request names a file uses this rather than a positional argument of its own; the older
`SCRIPT_ARGUMENT` / `PACKAGE_DIR_ARGUMENT` conventions in `wrapper_export` and `wrapper_simulate` predate it.
`tests/partcad/unit/test_request_paths.py` runs real wrappers through the real service with the caller's
files deleted first.

## Inside the dev container

The dev container holds the *host's* `/var/run/docker.sock`, so the daemon it talks to resolves bind mounts
against the host's filesystem rather than the container's -- and the `docker` Python sandbox works there anyway.
`mount_sources` in `partcad_utils/daemon_mounts.py` (re-exported by `runtime_python_docker`, and asked by `pc ide
open` for an application's container too) writes a file and has a throwaway container look for it; when it is
not found, PartCAD finds its own container on that daemon, binds each directory from where the daemon keeps the
mount holding it, and keeps the target, so inside the sandbox every path is still the one PartCAD sees. That is
why `devcontainer.json` puts `~/.partcad` and `/tmp` on per-container volumes (the workspace is a bind already):
a directory that lives only in the container's own layer is one the host's daemon cannot reach, and the sandbox
refuses, naming it, rather than binding an empty directory of the same name. `PC_DOCKER_MOUNT_SOURCES`
(`here=there;...`) says the same by hand. There the sandbox binds *every* directory mount of its dev container,
so that every process in it -- a test with a temporary `~` as much as the daemon with the real one -- asks for
one mount set. A sandbox container is named after its image **and** its mount set (`container_name`), on an
ordinary host too: named after the image alone, any process needing other mounts (another dev container on the
same machine, a package outside the home directory) replaced the shared container, and whoever had started it
went on running commands by name in a container without its files. Where the host's socket is not the container user's
to write (GitHub's runners, and a Linux host whose socket belongs to a `docker` group),
`.devcontainer/docker-socket-start.sh` proxies it with `socat`, and that proxy needs `-t`: with socat's default
half-second half-close timeout, `docker exec -i` returned exit 0 the moment its stdin closed while the command went on
running, which is what failed every dev-container CI job on the `docker` sandbox (#727). It also needs `setsid`: the VS
Code extension runs `postStartCommand` on a pseudo-terminal, whose hangup when the script exits killed a `nohup`ed socat
(socat replaces the ignored SIGHUP with a handler of its own) and with it `/var/run/docker.sock` -- in every container
started from the editor, while `devcontainer up` and CI, which use no terminal, kept theirs. A `DOCKER_HOST` on another
machine has no such answer and still falls back to conda; when a package's own `dockerImage` is skipped for any such
reason, PartCAD warns once and repeats the reason in the failure. It is one probe per process; see the docstring for
what a wrong answer costs in each direction.
