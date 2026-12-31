#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A sandbox on a machine that is not this one.

The ``docker`` sandbox mounts the caller's files into a container, which needs
the caller and the container to be the same machine. This one assumes nothing of
the sort: it sends the directories a command reads, sends the command, and
receives what it wrote. What it talks to is ``partcad-service-remote-docker``,
which owns the environment and prepends its interpreter -- so this class holds
no environment, creates nothing, and installs nothing. It says what is wanted.

That division is the reason the class is short. Provisioning guards belong on
the disk holding the thing they describe, and that disk is over there; a client
tracking what is installed would be guessing about a machine it cannot see, and
would guess wrong the first time somebody removed the volume.

What is *not* free is knowing which directories to send. A caller that runs a
script knows the script's path and nothing about what the script imports beside
it, and most callers here -- the part factories -- do not think about containers
at all. So the directories are **inferred from the command**: any argument that
names a file on this machine contributes the directory it is in. That is enough
because of how the far end works -- the service inside the container extracts
each directory and rewrites the arguments that point into it, matching by prefix
-- and it means every existing caller works unchanged.

Inference cannot answer the other half. What a command *writes* is not in the
command, so a caller that produces a file has to name it; ``Shape`` does, the
same way it does for a container. A caller that only reads standard output needs
nothing.
"""

import os
import secrets
import threading
import typing
from typing import Any, Callable, Optional

from partcad_utils.utils import redacted_url

from . import logging as pc_logging
from . import runtime, runtime_python, sandbox_versions, telemetry
from .runtime_json_rpc import RuntimeJsonRpcClient

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project

# Never sent, whatever an argument points into. A sandbox needs none of them,
# `.git` alone can be most of what a package weighs, and `pack_directory` skips
# them too -- this is the coarser cut that keeps a directory from being packed
# at all.
NEVER_SEND = {"/", "/usr", "/bin", "/etc", "/var", "/tmp", "/home", os.path.expanduser("~")}


def _is_root(path: str) -> bool:
    """Whether a path is a filesystem root, on whichever platform this is.

    `NEVER_SEND` above is spelled in POSIX, and that is not enough: on Windows
    `os.path.abspath("/")` comes back as the *current drive's* root -- `D:\\` on
    a GitHub runner -- which the set does not name and `rstrip(os.sep)` does not
    reduce to anything in it. So the whole drive was eligible to be packed and
    sent, which is the exact failure the set exists to prevent, and the worst
    case of it.

    Asked structurally rather than by name, because the names differ per
    platform and per drive: a root is the only path that is its own parent.
    That covers `/`, `C:\\`, and a UNC share root alike.
    """
    return os.path.dirname(path) == path


def _short(image: str) -> str:
    import hashlib

    return hashlib.sha256(image.encode()).hexdigest()[:12]


def input_dirs_for(command, cwd: Optional[str] = None) -> list:
    """The directories this command needs, worked out from the command itself.

    Every argument naming a file on this machine contributes the directory it
    is in -- because a script needs the siblings it imports, which is exactly
    what `runtime.pack_directory` exists for and what naming the one file would
    miss.

    Nested directories are dropped in favour of the one containing them, so a
    package sent whole is not also sent piecemeal, and the far end's
    longest-prefix substitution has one answer rather than two.
    """
    found = set()
    for argument in list(command) + ([cwd] if cwd else []):
        if not isinstance(argument, str) or not argument:
            continue
        path = os.path.abspath(argument)
        if os.path.isdir(path):
            candidate = path
        elif os.path.isfile(path):
            candidate = os.path.dirname(path)
        else:
            continue
        if _is_root(candidate) or candidate.rstrip(os.sep) in {p.rstrip(os.sep) for p in NEVER_SEND}:
            # A file sitting directly in one of these is a system file, and the
            # directory around it is not a package to send.
            continue
        found.add(candidate)

    kept = []
    for path in sorted(found, key=len):
        if not any(path == outer or path.startswith(outer.rstrip(os.sep) + os.sep) for outer in kept):
            kept.append(path)
    return kept


def outputs_for(output_files, output_dirs, sent) -> tuple:
    """What comes back of what a command writes, as (files, directories).

    A file the caller names comes back as the directory it is in, when nothing
    is there yet and nothing in it is being sent. An implementation may write
    more than the file it was told to -- a world's meshes beside the world, a
    URDF's beside the URDF -- and the service sends back a named file alone,
    having written it under a name of its own ("2.world"), so what was written
    beside it, named after it ("2_meshes"), was left in the container and the
    file came back pointing at nothing. A directory comes back whole, under the
    names written into it.

    Only a directory that is empty or not there: one that already holds files
    is somebody's, and one that is being sent is the package the command reads,
    which would come back to be written over itself. A file there comes back
    alone, as before.
    """
    files, directories = [], list(output_dirs or [])
    for path in output_files or []:
        directory = os.path.dirname(os.path.abspath(path))
        sending = any(directory == outer or directory.startswith(outer.rstrip(os.sep) + os.sep) for outer in sent or [])
        system = _is_root(directory) or directory.rstrip(os.sep) in {p.rstrip(os.sep) for p in NEVER_SEND}
        if sending or system or (os.path.isdir(directory) and os.listdir(directory)):
            files.append(path)
        elif directory not in directories:
            directories.append(directory)
    return files, directories


@telemetry.instrument()
def _loopback(host: str) -> bool:
    """Whether an address reaches this machine and nothing else.

    The whole of 127.0.0.0/8, "::1" with or without the brackets a URL puts
    around it, and the name a person actually types. Anything this cannot read
    as loopback is treated as reachable, which is the safe way round: the
    question it answers is whether a request may go out unencrypted.
    """
    import ipaddress

    if not host:
        return False
    candidate = host.strip("[]")
    try:
        return ipaddress.ip_address(candidate).is_loopback
    except ValueError:
        return candidate.lower() in ("localhost", "localhost.localdomain")


class RemotePythonRuntime(runtime_python.PythonRuntime):
    # What tells a caller that this sandbox wants to be told what a command
    # writes. Read rather than isinstance-checked, so that a caller says "if it
    # exchanges files" instead of naming this class.
    EXCHANGES_FILES = True

    # What the sandbox is called, before the image's digest. A subclass that is
    # the same sandbox reached another way says so here.
    SANDBOX_PREFIX = "remote-"

    # The interpreter is on the other side of the service (see 'sandbox_zygote').
    FORK_WRAPPERS = False
    CONTAINED = True

    # A sandbox in a container has Pillow, which PartCAD's container images
    # carry a wheel of: what decodes an image other than a PNG - a JPEG a 3MF
    # export splits, a texture a shaded picture draws - without every package
    # having to ask for it (see 'pillow_required').
    EXTRA_BASE_REQUIREMENTS = (sandbox_versions.PILLOW,)

    def __init__(self, ctx: "Context", version=None, image=None, endpoint=None):
        # Whether the environment is of whichever Python the image carries: a
        # package names the image, and nobody a version (see 'Environments.version_in').
        self.image_decides = image is not None and isinstance(version, sandbox_versions.Default)
        if image is None:
            from . import runtime_python_docker

            image = runtime_python_docker.image_for(version or sandbox_versions.DEFAULT_PYTHON_VERSION)
        super().__init__(ctx, self.SANDBOX_PREFIX + _short(image) + ("-default" if self.image_decides else ""), version)

        self.image = image
        # What each command running now declared may be asked of it while it
        # runs, by the kind and the path it is asked with: '(id, path as the
        # request spells it)' (see '_declare').
        self._live = {}
        self._live_guard = threading.Lock()
        self.endpoint = endpoint or getattr(ctx.user_config, "remote_sandbox", None)
        if not self.endpoint:
            raise runtime.SandboxUnavailable(
                "The 'remote' sandbox needs a service to run its containers, and none is configured. "
                "Start 'partcad-service-remote-docker' and set 'remoteSandbox' (or PC_REMOTE_SANDBOX) "
                "to its host:port."
            )

        # What the environment over there has to hold. Collected as callers ask
        # for it and sent with every request: the service installs what it does
        # not already have, and a list it has seen before costs a dictionary
        # lookup rather than a round trip.
        self.requirements = []

        # Nothing is provisioned here, so nothing has to be found here.
        self.exec_name = "python"
        self.exec_path = None

    # ------------------------------------------------------------ provisioning --
    #
    # All of it is somebody else's, so all of it is a note to self. The service
    # builds the environment on the first request that names one.

    def once(self):
        self._want_base()
        self.provisioned = True

    async def once_async(self):
        self._want_base()
        self.provisioned = True

    def _want_base(self) -> None:
        """What every sandbox has before anything runs in it -- asked for here, installed over there.

        Without it the environment held only what a package or a shape named,
        and every wrapper, which deserializes its request with OCP, failed on
        the import before doing anything at all.
        """
        for requirement in self.base_set():
            self._want(requirement)

    def base_set(self) -> list:
        """What the environment over there holds whatever is run in it: what a session's layer is told apart from."""
        zstd = self.zstd_requirement()
        return [str(each) for each in ([zstd] if zstd else []) + self.sandbox_base_requirements(self.version)]

    def zstd_requirement(self):
        """The backport of zstd where the Python over there needs it, which only it can say where the image decides."""
        if self.image_decides:
            return sandbox_versions.Default(
                '%s; python_version < "%s"' % (sandbox_versions.ZSTD, sandbox_versions.MIN_PYTHON_VERSION_ZSTD_STDLIB)
            )
        return super().zstd_requirement()

    def installed_onced(self, python_package, path, force=False) -> bool:
        """Whether every environment over there holds this: nothing is installed here, so nothing here says it is."""
        return path == self.path and str(python_package) in self.base_set()

    def _as_installed_here(self, python_package) -> str:
        """As it was asked for: a package on this machine is not on that one."""
        return python_package

    def ensure(self, python_package, session=None, path=None, force=False):
        self.once()
        if session:
            self.ask_of_session(session, python_package)
        else:
            self._want(self._for_the_base(python_package))

    async def ensure_async(self, python_package, session=None, path=None, force=False):
        await self.once_async()
        if session:
            self.ask_of_session(session, python_package)
        else:
            self._want(self._for_the_base(python_package))

    async def prepare_for_package(self, project: "Project", session=None):
        for dep in runtime_python.package_requirements(project):
            await self.ensure_async(dep, session=session)

    async def prepare_for_shape(self, config, session=None):
        for req in runtime_python.shape_requirements(config):
            await self.ensure_async(req, session=session)

    def use_index_urls(self, session, index_urls) -> None:
        """Not done: the service installs from its own configuration, and is told no index.

        Said rather than ignored, so that a requirement only another index
        serves fails with the reason beside it -- each index redacted, since
        what it carries to sign in with is not this sandbox's to log.
        """
        urls = [url for url in index_urls or () if url]
        if urls and not getattr(self, "_index_urls_warned", False):
            self._index_urls_warned = True
            pc_logging.warning(
                "The 'remote' sandbox installs from PyPI alone; %s %s not searched for what is installed in it"
                % (", ".join(redacted_url(url) for url in urls), "is" if len(urls) == 1 else "are")
            )

    def _want(self, requirement) -> None:
        requirement = str(requirement)
        if requirement and requirement not in self.requirements:
            self.requirements.append(requirement)

    # --------------------------------------------------------------- running --

    def _token(self):
        """The shared secret the service was started with, if the user set one.

        Read at request time rather than kept from construction, so that a
        `pc --python-sandbox remote` run and a long-lived daemon both see what
        the configuration says now.
        """
        return getattr(self.ctx.user_config, "remote_sandbox_token", None)

    def _client(self) -> RuntimeJsonRpcClient:
        """Who to talk to, and whether it may be talked to in the clear.

        'remoteSandbox' is 'host:port', optionally with a scheme in front of it.
        The scheme is what a deployment behind a TLS-terminating proxy needs, and
        the absence of one means plain HTTP -- which is what a container on this
        machine speaks and what a tunnel's near end speaks.
        """
        endpoint = str(self.endpoint)
        scheme = "http"
        for prefix in ("https://", "http://"):
            if endpoint.lower().startswith(prefix):
                scheme = prefix[:-3]
                endpoint = endpoint[len(prefix) :]
                break
        host, _, port = endpoint.rpartition(":")
        # The port as well as the host: 'remoteSandbox' is something a person
        # typed, and 'host:' or 'host:abc' would otherwise reach int() and come
        # back as a traceback rather than as the sentence below.
        if not host or not port.isdigit():
            raise runtime.SandboxUnavailable(
                "'%s' does not name a host and a port for the remote sandbox service." % self.endpoint
            )
        # Every request carries the shared secret and the package's own source,
        # and plain HTTP carries both in the clear. Loopback is nobody else's
        # business -- it is a container on this machine, or the near end of a
        # tunnel, which is how a remote service is reached securely. Anything
        # else has to say 'https://', and a deployment that has not got that far
        # is told so rather than quietly shipping its token across a network.
        if scheme == "http" and not _loopback(host):
            raise runtime.SandboxUnavailable(
                "'%s' would send this machine's requests -- the shared secret among them -- to another "
                "machine in the clear. Put the service behind TLS and say 'https://%s', or reach it "
                "through a tunnel and point 'remoteSandbox' at the near end of that." % (self.endpoint, endpoint)
            )
        return RuntimeJsonRpcClient(host, int(port), token=self._token(), scheme=scheme)

    @staticmethod
    def _exchanged(cmd, cwd, input_dirs, output_files, output_dirs):
        """What is sent and what comes back, worked out once for the request and its answer."""
        if input_dirs is None:
            input_dirs = input_dirs_for(cmd, cwd)
        output_files, output_dirs = outputs_for(output_files, output_dirs, input_dirs)
        # A directory PartCAD holds open - a record ('records.opened'), or one it
        # made for this ('records.staging') - is written back through what it
        # holds, never by its path ('container_files.write_back').
        from . import records

        held = []
        for directory in output_dirs or ():
            owner, relative = records.holder(directory)
            held.append(owner if owner is not None and relative == "" else directory)
        output_files = [records.held_file(name) for name in output_files or ()]
        return input_dirs, output_files, held or None

    def _what_is_wanted(self, session, client) -> dict:
        """What the service needs to know besides the command: which container, which environment, holding what.

        What the session of a run needs beyond every environment is a layer, as
        in any other sandbox, and the service makes it. One from before it kept
        layers has a single environment, which everything asked for goes into in
        the order it was asked: it can have the default stack that way, and what
        is laid over it, and not another version of the stack beside it.
        """
        requirements = list(self.requirements)
        wanted = {"image": self.image, "python_version": str(self.version), "requirements": requirements}
        if self.image_decides:
            wanted["python_default"] = {"minimum": getattr(self.version, "minimum", None)}
        if not session or not session["dirty"]:
            return wanted
        if not session["own"]:
            self.refuse_unavailable(session["missing"])
        from partcad_utils import container_service

        if self._speaks(client, container_service.LAYER_PROTOCOL):
            wanted["layer"] = {"name": os.path.basename(session["path"]), **self.layer_of(session).described()}
        elif session["own"]:
            raise RuntimeError(
                "%s asks for %s, which takes an environment of its own, and the remote sandbox service at %s is of a"
                " release that keeps one for everybody. Update 'partcad-service-remote-docker' there."
                % (
                    session["name"],
                    ", ".join("'%s'" % each for each in self._said_by_somebody(session)),
                    self.endpoint,
                )
            )
        else:
            requirements += [str(each) for each in session["missing"] if str(each) not in requirements]
        return wanted

    @staticmethod
    def _speaks(client, protocol_needed: int) -> bool:
        """Whether ``client``'s service is of a release that speaks 'protocol_needed' (see `_speaks_frames`)."""
        protocol: Optional[Callable[[], Optional[int]]] = getattr(client, "protocol", None)
        found = protocol() if callable(protocol) else None
        return bool(found) and found >= protocol_needed

    @classmethod
    def _speaks_frames(cls, client) -> bool:
        """Whether ``client``'s service takes frames (see `partcad_utils.container_service`).

        Asked, because `partcad-service-remote-docker` runs on another machine
        and is installed there on its own: it may be a release from before
        frames, which answers this question with a 501 and is spoken to in
        JSON, as it always was.
        """
        from partcad_utils import container_service

        return cls._speaks(client, container_service.FRAME_PROTOCOL)

    def _params(
        self, cmd, stdin, cwd, input_files, output_files, input_dirs, output_dirs=None, live=None, wanted=None
    ) -> dict:
        """The request in the JSON dialect, for a service that does not take frames."""
        if input_dirs is None:
            input_dirs = input_dirs_for(cmd, cwd)
        params = self._rpc_params(stdin, cwd, input_files or [], output_files or [], input_dirs, output_dirs)
        params.update(wanted or {})
        if live:
            params["live"] = live
        return params

    def _declare(self, live, output_files, output_dirs, ident=None):
        """What a command is sent as its 'live' declaration, recorded for 'collect', 'deliver' and 'tail' to ask by.

        ``live`` is '{"collect": [directories], "deliver": [directories],
        "tail": [files]}', each the path it will be asked by, or None for
        nothing; what is sent is each spelled as the request spells it (a file
        of 'output_files', a directory of 'output_dirs', by the same absolute
        path), under the id ``ident`` - drawn here unless given - which nobody
        else knows: the service answers those three of this command, for that
        id, and of nothing else, and 'stop' stops it by that id
        ('partcad_utils.container_service').
        """
        live = live or {}
        named = [str(name) for name in output_files or ()] + [str(name) for name in output_dirs or ()]

        def spelled(path):
            path = str(path)
            if path in named:
                return path
            for name in named:
                if os.path.abspath(name) == os.path.abspath(path):
                    return name
            return path

        declared: dict[str, Any] = {"id": ident or secrets.token_urlsafe(24)}
        entries = []
        for kind in ("collect", "deliver", "tail"):
            declared[kind] = []
            for path in live.get(kind) or ():
                declared[kind].append(spelled(path))
                entries.append(((kind, str(path)), (declared["id"], declared[kind][-1])))
        with self._live_guard:
            self._live.update(entries)
        declared["_entries"] = entries
        return declared

    def _undeclare(self, declared) -> None:
        """The command 'declared' was sent with is answered: nothing more is asked of it."""
        with self._live_guard:
            for key, value in declared["_entries"]:
                if self._live.get(key) == value:
                    del self._live[key]

    def _declared(self, kind, path):
        """'(id, path as the request spells it)' a command running now declared ``path`` under for ``kind``, or None."""
        with self._live_guard:
            return self._live.get((kind, str(path)))

    def _answer(self, cmd, response, output_files, output_dirs=None, frames=False):
        if not response:
            return self._no_response(self.name)
        if response.get("error"):
            return 1, "", str(response["error"].get("message") or response["error"])
        if "result" not in response:
            # Neither an answer nor an error is still a failure, and saying so
            # is better than the KeyError that reading it blind produced.
            return 1, "", "The remote sandbox service answered without a result: %s" % response
        if frames:
            from partcad_utils import container_files

            from .process_output import answer as stdout_of
            from .process_output import decode as decode_output

            result = response["result"]
            container_files.write_back(result, output_files, output_dirs, who="The remote sandbox")
            # Empty as a string, as a process run here reports it (see
            # '_rpc_result'), and read the way a process run here is read: a
            # Python wrapper's answer is a frame of raw bytes, which stays the
            # bytes it is for 'shape_envelope.deserialize', and anything else is
            # text (see 'process_output.answer'). Decoded as text, a frame lost
            # every byte of its payloads that was not UTF-8.
            stdout = stdout_of(bytes(result.get("stdout") or b""))
            stderr = decode_output(bytes(result.get("stderr") or b""))
            returncode = result.get("exit_code")
            returncode = int(bool(stderr)) if returncode is None else returncode
            return self._finished(cmd, stdout, stderr, returncode)
        # The service answers with the container's payload rather than its
        # envelope, and '_rpc_result' reads an envelope -- so it is given one.
        stdout, stderr, returncode = self._rpc_result({"result": response["result"]}, output_files or [], output_dirs)
        return self._finished(cmd, stdout, stderr, returncode)

    def _send(
        self,
        cmd,
        stdin,
        cwd,
        timeout,
        input_files,
        output_files,
        input_dirs,
        output_dirs,
        live=None,
        ident=None,
        session=None,
    ):
        """One command, from what it reads to what it wrote: blocking, and the whole of it.

        Blocking on purpose: everything here is I/O -- walking and hashing the
        directories sent, the request, writing back what came -- and
        `run_async` runs all of it on an executor thread. It used to pack the
        directories on the event loop and hand only the request to a thread,
        which held every other coroutine for as long as a package took to tar.
        """
        input_dirs, output_files, output_dirs = self._exchanged(cmd, cwd, input_dirs, output_files, output_dirs)
        declared = self._declare(live, output_files, output_dirs, ident)
        sent = dict((key, value) for key, value in declared.items() if key != "_entries")
        try:
            client = self._client()
            wanted = self._what_is_wanted(session, client)
            if not self._speaks_frames(client):
                params = self._params(cmd, stdin, cwd, input_files, output_files, input_dirs, output_dirs, sent, wanted)
                answer = client.execute(list(cmd), params, timeout=timeout)
                return self._answer(cmd, answer, output_files, output_dirs)

            from partcad_utils import container_files

            request = container_files.Request(
                stdin=runtime.stdin_bytes(stdin) or None,
                cwd=cwd,
                input_files=input_files or (),
                output_files=output_files or (),
                input_dirs=input_dirs or (),
                output_dirs=output_dirs or (),
            )
            request.params.update(wanted)
            request.params["live"] = sent
            answer = client.run(list(cmd), request, timeout=timeout, route={"image": self.image})
            return self._answer(cmd, answer, output_files, output_dirs, frames=True)
        finally:
            self._undeclare(declared)

    def stop(self, ident) -> None:
        """Stop the command running under ``ident`` over there: what a run nobody waits for any more asks.

        Nothing is said of a service that cannot: one from before 'stop'
        answers that it knows no such method, and the command runs on to its
        end as it always did.
        """
        try:
            self._client().call("stop", {"live": ident}, timeout=10.0)
        except Exception as e:  # pylint: disable=broad-except
            from . import logging as pc_logging

            pc_logging.debug("The command could not be stopped in the remote sandbox: %s" % e)

    def collect(self, directory) -> dict:
        """What a command running now wrote into its output directory ``directory`` so far: '{name: bytes}', removed there.

        The service's `collect`, asked beside the `execute` still running (see
        `partcad_utils.container_service`). Nothing - an empty answer - from a
        service too old to answer it: what the command wrote then comes back
        with its answer, all together.
        """
        from partcad_utils import container_service, framing

        client = self._client()
        protocol: Optional[Callable[[], Optional[int]]] = getattr(client, "protocol", None)
        found = protocol() if callable(protocol) else None
        if not found or found < container_service.COLLECT_PROTOCOL:
            return {}
        declared = self._declared("collect", directory)
        if declared is None:
            # Nothing running here said it may be asked: nothing to ask.
            return {}
        answer = client.call("collect", {"directory": declared[1], "live": declared[0]}, timeout=30.0)
        if not answer or answer.get("error"):
            return {}
        collected = {}
        for name, data in ((answer.get("result") or {}).get("files") or {}).items():
            data = framing.as_bytes(data)
            if isinstance(name, str) and data is not None:
                collected[name] = data
        return collected

    async def collect_async(self, directory) -> dict:
        """`collect`, off the event loop: it is a request to the service."""
        import asyncio

        return await asyncio.to_thread(self.collect, directory)

    def live_files(self) -> bool:
        """Whether a command here can be sent files and read from while it runs (`deliver`, `tail`).

        What a video drawn as a run's frames land needs of the container it is
        drawn in (`partcad.run_render`). A service too old to answer either -
        `partcad-service-remote-docker` is installed on its own machine, and may
        be any release - draws it once the run is over, as it always did.
        """
        from partcad_utils import container_service

        protocol: Optional[Callable[[], Optional[int]]] = getattr(self._client(), "protocol", None)
        found = protocol() if callable(protocol) else None
        return bool(found) and found >= container_service.LIVE_PROTOCOL

    def deliver(self, directory, files: dict):
        """Write ``files`` - '{name: bytes}' - into the directory ``directory`` a command running now was sent.

        The names written, or None where nothing running there was sent it yet
        - it has not started, or it is over - which the caller asks again for,
        or lets be.
        """
        declared = self._declared("deliver", directory)
        if declared is None:
            return None
        answer = self._client().call(
            "deliver", {"directory": declared[1], "files": dict(files), "live": declared[0]}, timeout=30.0
        )
        if not answer or answer.get("error"):
            return None
        return list((answer.get("result") or {}).get("written") or [])

    async def deliver_async(self, directory, files: dict):
        """`deliver`, off the event loop."""
        import asyncio

        return await asyncio.to_thread(self.deliver, directory, files)

    def tail(self, file, offset: int):
        """What the file ``file`` a command running now writes holds from ``offset`` on: '(bytes, size, file)', or None.

        ``file`` is which file that is, as the container says it
        ('container_service.handle_tail'), or None where it says none. None
        where nothing running writes it - not started yet, or over: the file
        then comes back whole with the command's answer.
        """
        from partcad_utils import framing

        declared = self._declared("tail", file)
        if declared is None:
            return None
        answer = self._client().call(
            "tail", {"file": declared[1], "offset": int(offset), "live": declared[0]}, timeout=30.0
        )
        if not answer or answer.get("error"):
            return None
        result = answer.get("result") or {}
        ident = result.get("file")
        return (
            framing.as_bytes(result.get("data")) or b"",
            int(result.get("size") or 0),
            ident if isinstance(ident, str) and ident else None,
        )

    async def tail_async(self, file, offset: int):
        """`tail`, off the event loop."""
        import asyncio

        return await asyncio.to_thread(self.tail, file, offset)

    def run(
        self,
        cmd,
        stdin: runtime.Stdin = "",
        cwd=None,
        session=None,
        input_files=None,
        output_files=None,
        input_dirs=None,
        output_dirs=None,
        live=None,
    ):
        # As the base class does on its way to every command: these overrides
        # skipped it, so the base stack was never asked for and every wrapper
        # died on its first import.
        self.once()
        return self._send(
            cmd, stdin, cwd, None, input_files, output_files, input_dirs, output_dirs, live, session=session
        )

    async def run_async(
        self,
        cmd,
        stdin: runtime.Stdin = "",
        cwd=None,
        session=None,
        timeout=None,
        input_files=None,
        output_files=None,
        input_dirs=None,
        output_dirs=None,
        live=None,
    ):
        """One command, as 'run' runs it; ``live`` is what may be asked of it while it runs ('_declare')."""
        import asyncio

        await self.once_async()
        # Resolved here, on the loop, as every other launch point resolves it:
        # a request may be the callable that writes it (see 'stdin_bytes'),
        # and what it serializes is not this thread's to hand to another.
        data = runtime.stdin_bytes(stdin)
        # The id the command is sent under: what stops it over there.
        ident = secrets.token_urlsafe(24)
        # The bound the caller was given, honoured. Dropped, it meant an
        # unresponsive service held the render open with nothing to wait for.
        try:
            return await asyncio.to_thread(
                self._send,
                cmd,
                data,
                cwd,
                timeout,
                input_files,
                output_files,
                input_dirs,
                output_dirs,
                live,
                ident,
                session,
            )
        except asyncio.CancelledError:
            # Cancelled where it waits - its request stopped, its client gone:
            # the command over there is stopped too, rather than run on to its
            # end for nobody. Beside this, which is being cancelled, and waited
            # for by nothing.
            threading.Thread(target=self.stop, args=(ident,), name="pc-remote-stop", daemon=True).start()
            raise
