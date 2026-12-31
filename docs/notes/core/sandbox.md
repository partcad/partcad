# Sandbox processes

How a wrapper is started, forked, waited for and killed, and what environment it runs in. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **The file types of one object are written by one sandbox call** (`Shape.render_async` given a list,
  `_OutputBatch`, `Shape._run_together_locked`, `wrapper_export.run_together`). `Project.render_async` asks for
  every file type of a shape at once; each is still worked out, cached under its own key, logged under its own
  `Render<TYPE>` action and reported on its own, and only the ones the cache does not hold go to the sandbox -- one
  interpreter per environment (`_sandbox_of`: the interpreter, the image, and whose implementation it is, every
  built-in package counting as one; a container's runs alone; and within a sandbox the layer a file type's
  requirements put it in, `_layer_of_async` -- the 3MF exporter in CadQuery's, PNG and JPEG in the one that
  rasterizes, the rest in the base), which imports the CAD stack once and runs each
  implementation as it would have run alone, in its own working directory and with `sys.argv`/`sys.path` as it
  would have found them. Nothing is lost in parallelism: a shape's files never ran at once (`Shape.locked()`), and a
  call is one process slot and one task however many files it writes. Each file is answered as soon as it is
  written, by a frame of its own (a line of JSON in a call asked in JSON; `shape_envelope.deserialize_all` reads
  either), and one left unanswered -- the process died, the wrapper failed before reaching it, or its frame was cut
  off -- is written again by a call of its own, so it fails exactly as it does alone and takes nothing else with it. Nor
  does one that fails before it is handed in (a file type that does not resolve): the render raises once every
  other one has finished (`_together`), since whichever is handed in last writes them all, and raising first left
  them running for a caller that had gone; a cancelled render writes nothing nobody waits for (`_OutputBatch._run`).
  Two rules are load-bearing. The requirements of several file types are asked for in `sandbox_versions.install_order`,
  which re-imposes "what build123d overwrites goes after it" on their union rather than inheriting an order that
  no single list has (the `remote` sandbox installs into one environment in the order asked); never
  `asyncio.gather` them. And two file types that write one path (glTF and three.js are
  both `.json`) never share a call (`_rounds`), or the first one's run would be remembered as the second one's file.

  The object is decoded once for the files that may share a decoding, which is what an implementation's
  `TESSELLATION` literal says (read, never run, like `CACHE_VERSION`): the only thing it leaves on the shape is a
  mesh made the way it names with the parameters it names, so a second file finds the first one's mesh -- the mesh
  it would have made itself -- and comes out byte for byte as it does alone. Saying nothing means a decoding of its
  own, and so does every file of an object that arrived with a mesh on it. Declare it only when a file written
  after another one has been shown to come out the same: glTF meshes like STL and 3MF and does not declare it,
  because build123d turns the shape to Y-up first and a relative mesh of the turned shape differs by a few triangles.

- **A sandbox process is waited for until it is dead, not until its pipes are** (`runtime.communicate`,
  `runtime.communicate_sync`, `partcad_utils.container_service.communicate`): `communicate()` -- asyncio's
  and `subprocess`'s alike -- returns when stdout and stderr reach their end, and whatever a sandbox interpreter
  starts inherits both. So an interpreter the out-of-memory killer took while a child of it lived on was
  waited for as long as the child lived, holding its process slot, the environment's lock, the shape's lock
  and the daemon's one request at a time (it serves one for each context now): every later command, `pc daemon status`
  included, stalled behind it. The
  process is watched as well now: once it has exited, its output drains for `EXIT_GRACE` seconds, whatever
  can still write into its pipes is found by the pipe (`pipe_holders`: through `/proc` on Linux, and on macOS
  through `lsof`, which names the kernel handle each end of a pipe is joined to) and killed,
  and the pipes are closed from this end; the caller sees the signal (`process_crash.describe_termination`
  says SIGKILL is probably out of memory) seconds after the death. Every launch point goes through one of
  those three, and a bare `communicate()` on a sandbox process is this bug again. Nor is a pip that was killed
  mid-install, or that ran to the end and failed, recorded as having installed anything
  (`record_install_unless_killed`): the failure is raised as the failure of whatever needed the package -- the
  package, the environment, pip's status and the end of what it said -- and the next run installs it afresh. A
  failed install used to be recorded, and the sandbox was then taken for provisioned without the package: every
  later run died on a missing module ('No module named OCP') far from the install, and nothing tried it again. The container service
  passes `wait_after_success`, because a command that exited 0 there may be an application's launcher that
  handed its window to a child -- the wait `pc ide open` exists to make.

  A container is a sandbox process too. A `docker exec` client reports a death by signal inside the
  container as 128 plus the signal, which `runtime_python_docker.exec_status` turns back into the signal; and
  a command that failed asks `containers.stopped` whether the *container* stopped, and if it did, says how
  and lets go of it, so the next command starts it again (`DockerPythonRuntime._ended`, `Runtime._ended` /
  `_endpoint_ended` for KiCad's and a plugin's container, `ContainerPool.discard` for the remote pool).

- **A wrapper is forked from a zygote, not started afresh** (`sandbox_zygote.py`, `wrappers/zygote.py`,
  `pythonSandboxZygote` / `PC_PYTHON_SANDBOX_ZYGOTE`): a fresh interpreter is most of what a small call costs --
  28 ms bare, 1.45 s with OCP, 5 s and more with build123d, against 13 ms for the request and the answer of a
  2.3 MB part -- so a `venv`, `conda` or `none` sandbox on Linux keeps one interpreter per environment that has
  imported the CAD stack (`wrappers/zygote.py`'s `PRELOAD`, `pyexpat` first for the expat/VTK reason in
  `ocp_serialize`), and `PythonRuntime.run_async_onced` has it fork each wrapper (`_forked`). The child gets the
  request's argv, its directory and its standard streams -- pipes the runtime made and reads exactly as it reads a
  process it started, so the wrapper protocol is untouched -- and runs the script as `__main__`. A part's two calls
  (build, then the solidity check) went from seconds each to well under a tenth of a second. Forking per request
  is what answers crash isolation and state bleed by construction: every child is a copy of a parent that has run
  no request, and a child that segfaults takes only itself. Seven things about it are load-bearing:

  * **It must not fork with a thread in it** (a fork copies only the caller, and any lock another thread held is
    held for good). OCCT's and TBB's pools start on first use, which only a child reaches; OpenBLAS (numpy's, and
    scipy's own copy, both of which build123d imports) starts one as it loads and stops it at a fork, so the zygote
    forks once to nothing (`_settle`) and checks the kernel's thread count before every fork (`_threads`).
    Anything else that starts one makes the zygote refuse, and the environment runs fresh interpreters.
  * **It is retired whenever what it imported may have changed**, because a zygote holding an OCP module since
    overwritten on disk is the failure the install guards exist to prevent: `record_install` calls
    `sandbox_zygote.retire(path)` after every install -- which retires the zygotes of the layers inside `path` as
    well, since a layer sees the base's packages after its own -- and every call stats what the zygote imported from
    (`Zygote.stale`: the interpreter, each `sys.path` directory, the `wrappers/` modules it loaded) -- which is how
    an install by *another* process, an edited `ocp_serialize.py` or a deleted sandbox retires it too. A zygote
    whose directories moved *while* it imported is discarded at once.
  * **No call waits for one.** It is started in the background on an environment's `WARM_AFTER`-th call, under
    the environment's read lock and in a process slot of its own (`_start`), and calls run fresh until it is
    ready: a one-call command never pays for its larger import, and a burst at the start of a run is no slower
    than before. Any failure -- no zygote, a dead one, a refusal, a message that never comes -- is a fresh
    interpreter for that call; the zygote's `pid` message is the line, so nothing runs twice.
  * **Ending a child is not ending a fresh interpreter.** Full shutdown frees every inherited object, and so copies
    every page the child shares with the zygote (0.4 s of a 0.04 s call), so `_finish` does what shutdown does that
    anyone could see -- threads joined, `atexit` run, the child's own modules released the way the interpreter
    releases them, every file it left open flushed (`_flush_writers`: a cycle is finalized in no particular
    order), Python's and C's streams flushed -- and then `os._exit`. Exit status, `sys.exit` messages, tracebacks
    (which start in the script, not in the zygote) and an interrupt's SIGINT are a fresh interpreter's;
    `tests/partcad/unit/test_sandbox_zygote.py` compares them byte for byte.
  * **The zygote is the child's parent, so it is what says how the child ended** (`ZygoteProcess`): the exit
    status, signals included, which `process_crash` describes as before. `runtime.process_owner` checks a pid
    against `parent_pid`; a pidfd keeps `kill()` off a pid that was reused; a bounded run still leads a session
    (`setsid`), so `kill_process_tree` takes all of it; `runtime._output_pipes` / `_close_output` are how `_watch`
    finds and lets go of what holds a dead child's output. Closing a request's socket kills its child, which is
    how a cancelled call, and a runtime that is itself gone, reach it; a child dies with its zygote
    (`PR_SET_PDEATHSIG`) and is then reported killed, with a note (`zygote_lost`).
  * **One per environment, interpreter, flags and environment variables**, process-wide, at most `MAX_ZYGOTES`
    (2); one used within `EVICT_AFTER` does not give way to another environment's, so two do not take turns
    replacing each other. A layer is an environment of its own: its zygote is started with the layer's
    interpreter, so it imports from the layer's `sys.path` -- the layer's packages, then the base's through
    `LAYER_PTH` -- exactly as a fresh interpreter there would, and a run that asked for another layer, or for none,
    is never forked from it. CadQuery's layer has one with CadQuery and its VTK build of OCP preloaded; the base's
    has build123d, and finds no CadQuery to preload. Each holds some 400 MB of its own (USS; 700 MB RSS, the rest shared with its children),
    and goes after `IDLE` (10 minutes) unused, or with the process that started it. Its children are this
    process's grandchildren, so `psutil`'s recursive children -- and memory admission
    (`docs/design/memory-and-scheduling.md`, section 9) -- count them, and the zygote beside them; by PSS, which
    charges what a child shares with the zygote once rather than per child.
  * **Linux only.** Frameworks the CAD stack loads on macOS do not survive a fork without an exec, and Windows has
    no fork; both start a fresh interpreter per call. So do the container sandboxes (`FORK_WRAPPERS = False`):
    `docker` runs a `docker exec` per call, `remote` and upload mode a `container_service` execute, and a zygote
    inside the container -- which would remove the `docker exec` as well -- is a change of its own. So does `pypy`.

- **Sandbox environment** (`./src/partcad/python_env.py`): importing `partcad` sweeps every `PYTHON*` variable
  out of `os.environ` and puts back only `PARTCAD_PYTHON_ENV`. Everything PartCAD spawns — the wrappers, `pip`,
  `-m venv`, conda — inherits that, which is why a sandbox interpreter runs with plain `-sOOu` rather than the
  `-I` it used to: `-I` implies `-E`, and `-E` would have made the sandbox ignore PartCAD's own
  `PYTHONHASHSEED=0` along with the user's `PYTHONPATH`. So do not reintroduce `-I`/`-E` on a sandbox command
  the environment already covers, and add anything a sandbox interpreter has to be told through the environment
  to `PARTCAD_PYTHON_ENV`, where the sweep cannot take it away again. `PYTHONIOENCODING=utf-8` is there for that
  reason: what PartCAD reads off a child's pipe it decodes as UTF-8 (`process_output`), and a Python child on
  Windows otherwise prints in the ANSI code page -- where a part's script that printed an arrow died of it.
  It is the standard streams only; `PYTHONUTF8` would also change what `open()` reads a user's file as.

  Below `sandbox_versions.MIN_PYTHON_VERSION_SAFE_PATH` the environment does *not* cover it: `PYTHONSAFEPATH`
  arrived in 3.11 and an older interpreter ignores it, which would leave the directory PartCAD runs from first
  on `sys.path` for the `-m venv`/`-m pip` calls that provision a sandbox. Those calls — and only those — keep
  `-I` there, which is why `PythonRuntime` carries two flag lists (`python_flags` for a wrapper,
  `python_provisioning_flags` for a `-m` command) and picks between them in `flags_for()`. A wrapper is run by
  path, so its `sys.path[0]` is PartCAD's own `wrappers/` directory rather than anything a user writes to;
  giving it `-I` would buy no isolation and would cost it `PYTHONHASHSEED`, since `-I` implies `-E`. So do not
  collapse the two lists back into one, and do not hand `-I` to anything but a `-m` command.
  Which list a `-m` command gets, and every other version-dependent choice of what a sandbox installs (the
  `backports.zstd` that only an interpreter below 3.14 needs), is decided from
  `PythonRuntime.interpreter_version()`, not from the default a sandbox was chosen by. They are the same
  everywhere but where the interpreter is one that is there already -- `venv` and `none`, and a package's own image
  -- and that one is asked: deciding from the default installed the 3.11 backport into a 3.14 environment, where it
  has no release, and failed the command on pip after its work was done.
  `tests/partcad/unit/test_python_env.py` asserts the outcomes (a `venv.py`/`pip.py` beside the interpreter
  never wins; a wrapper's sibling import is never shadowed by a file in PartCAD's working directory; the hash
  seed is honored on every version) on whichever version is running, so both branches are covered by the CI
  matrix rather than by a comment.

- **A version somebody asks for is met, or it is an error; only a version PartCAD chose may give way**
  (`sandbox_versions.Default`). Every pin in `sandbox_versions` and `DEFAULT_PYTHON_VERSION` is a `Default`, a `str`
  whose type is all that tells it from a request, and what a package, an object or a file type declares is a plain
  `str`. So do not pass a default through `str()`, `%` or an f-string on its way to a sandbox: what comes out is a
  request, and fails where the default would have given way. Hand a version to `yaml.safe_dump` as `str(version)`:
  it represents no subclass. This replaced exchanging what a package asked for for PartCAD's pin with a warning,
  which rendered a package written for CadQuery 2.5 on 2.8.

  * **Requirements.** The base environment holds PartCAD's defaults alone. What a session asks for beyond them goes
    into one layer, resolved by *one* `pip install` of all of it, so that a real conflict is pip's to find and a
    failure names everything that was asked for. The layer is `linked` -- it sees the base through a `.pth` -- where
    what was asked for goes with the defaults, and its `own` -- it sees nothing of the base -- where a request
    `departs_from_defaults`, or where pip says that the linked set conflicts. In one of its own the stack's defaults
    are asked for by name alone, for pip to find the release that goes with the requests, and what gave way is said.
    `sandbox_layer.Layer` is that provisioning as a generator of steps, driven by the local sandboxes and, on the
    service's side of a container, by `remote_sandbox.Environments`: how a layer is made is written once.
  * **pip does not know what OCP is.** `cadquery-ocp` and `cadquery-ocp-novtk` write one module, and `ocpsvg` and
    `ocp-gordon` do not declare the OCP they were compiled against, so pip will put an `ocpsvg` for OCP 8 beside
    OCP 7.8. After an install `sandbox_layer` looks at what came of it (`_one_generation`,
    `sandbox_versions.companions_out_of_step`), and installs again with what pip was not told, until it holds. A
    build123d before 0.9 is the same the other way round: it takes any OCP, and runs on 7.7 alone. Each round starts
    from an emptied layer, because pip leaves what it no longer needs: a nanocct that came with the wrong `ocpsvg` and
    stayed is what `ocp-tessellate` then runs on, beside an OCP that everything else does.
  * **PartCAD's own wrappers run in a package's environment**, so an environment with an OCP they cannot use would
    install and then fail in PartCAD's code: `runtime_python.SUPPORTED_CONSTRAINTS` bounds it, and is given to pip
    for every environment ([occt.md](./occt.md) says what the wrappers do about the rest). `PIP_CONSTRAINTS`, which
    holds the *defaults* together, is given for the base and the linked layers only.
  * **A library's default that has no release for the Python asked for** is refused before pip is asked
    (`sandbox_versions.unavailable`), since pip says only that it found no version of it. One that is merely
    *offered* (`offer_async`: CadQuery for a plugin's script, which may not import it) is left out instead. On a Python
    *older* than the default is built for, which is CadQuery's 3.10, there is an older release to give way to
    (`sandbox_versions.gives_way_to_python`): the session gets a layer of its own, like one that asked for a version.
  * **Python.** `sandbox_versions.resolve_python_version` reads `pythonVersion:`: a version is a request; `">=3.12"`
    is a `Default` that carries its `minimum`; nothing is `DEFAULT_PYTHON_VERSION`. Only `Context.get_python_runtime`
    turns a default into what this machine has of it (`runtime_python_all.version_here`: `venv` and `none` run the
    host's), so a sandbox is named after the Python it is of. A request that the host or the image cannot meet is
    refused as the sandbox is *made* (`PythonRuntime.refuse_version`), not as the package loads: `pc list` has to
    work on a machine that cannot render. A package's image with no `pythonVersion:` runs on the Python the image
    carries, in a sandbox told apart from the one of whoever asked for the default's version by name
    (`DockerPythonRuntime.interpreter_version` reads `pyvenv.cfg`; `Environments.version_in` asks the image). Most
    images published for the index carry 3.11 and do not say so, which moving the default must not break.
  * **The default is the newest Python the whole default stack has wheels for** (3.14), and a factory that cannot be
    on it says so itself: `DEFAULT_PYTHON_VERSION` on the script factories, which `cadquery` and `dxf` set to
    `sandbox_versions.DEFAULT_PYTHON_VERSION_CADQUERY` - 3.13 on Intel macOS, where nlopt, numba and llvmlite stop at
    cp313, and the default everywhere else. It is a `Default` with a `maximum`, which is what keeps a `venv` sandbox
    from being built out of a newer Python of the host's. The cache key keeps the package's Python: a shape's hash
    must not differ between an Intel Mac and the machine that made the shared cache. The base leaves nlopt out where
    it has no wheel, and a container on a Mac is Linux: hence `here` on `unavailable` and `base_requirements`.
  * **An old release on the new default fails**, since most are built for no newer Python than there was. pip says
    only that it found none, so `Layer.advice` adds `pythonVersion` where nobody had set it.
  * **Node.js** follows the same rule: `NoneJavaScriptRuntime.verify_node`, and `PartFactoryChili3d` for one older
    than Chili3D runs on.
