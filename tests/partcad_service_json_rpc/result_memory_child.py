#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The daemon's own work on a result, in a process of its own, saying how much memory that process came to hold.

Run as a script by 'test_result_daemon_memory.py' (and by hand, for the numbers
of reviews K1, N1 and R2): '<workspace> [--cache] [--requests=a,b,...] <result>[@axis:from:to]...'.
For each result file it has a fixture solver hand that file over as its run's
result, and asks what a client asks (all of 'REQUESTS' unless '--requests'
names some):

  - 'analyze': 'cae.analyze', the model 'pc cae fea' writes beside the package;
  - 'inline': 'cae.analyze' with 'inline', the model the Analysis tab is sent;
  - 'section': the same, cut to the section after the file's name ('@x:0:0.5'
    unless it names one), from the copy 'inline' held;
  - 'export': 'cae.export -t vtu';
  - 'render', 'render-section', 'glb' and 'webm': 'cae.render' of those types,
    'render-section' a PNG cut to the section.

A request may be named more than once ('--requests=analyze,render,render,glb').
With '--cache' the file cache is on, as it is for every user: the run is solved
once and its record restored from the cache by every request after the first,
and what is drawn is stored there too (review R2 of the N re-check: the daemon
grew by what it packed and unpacked) - so one file only, since every file is
the answer to the same question. Without it every request solves afresh.

Before the first request one line says what this process held as it started
('cold': its high-water mark and its resident size), which every later line is
measured against.

Each request prints one JSON line as it ends: how it ended, this process's
high-water mark of memory, the largest child process's ('ru_maxrss' of
RUSAGE_CHILDREN: the drawing process, 'result_prepare.py', and the renderer, in
processes of their own) and, where '/proc' says so, how many bytes this
process's own threads read ('read') and how many of those were a file copied
('copied': 'shutil.copyfileobj', 'shutil.copyfile' and 'records.result_copy' -
review N7: the daemon
opens a result or a model made from it for nothing else; what is handed on as
an attachment is read as it is sent, which nothing here does). Each file then prints
one line with its size, the high-water mark before and after, and every
request's outcome. The fixture solver's own copy of the file is no read of the
daemon's, and is not counted.
"""

import asyncio
import json
import os
import shutil
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if __name__ == "__main__" and len(sys.argv) > 1:
    # The workspace's own state directory, said before PartCAD is imported: the
    # cache's tiers are made where the configuration says as a context is, and
    # a cache under '--cache' is this run's, not the user's.
    os.environ["PC_INTERNAL_STATE_DIR"] = os.path.join(os.path.abspath(sys.argv[1]), ".state")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "partcad", "unit"))

import test_sim_check as sim_fixtures  # noqa: E402

import partcad  # noqa: E402
from partcad import records  # noqa: E402
from partcad.shape import Shape  # noqa: E402
from partcad_service_json_rpc.core import operations  # noqa: E402
from partcad_service_json_rpc.core.session import Session  # noqa: E402

PACKAGE = """\
name: //
parts:
  bracket:
    type: step
    path: bracket.step
    fea:
      loaded:
        fix: [m3-screw]
        load: {hook: 5 kg}
cae:
  fea:
    path: solve.py
    extension: glb
    result: values
"""

REQUESTS = ("analyze", "inline", "section", "export", "render", "render-section", "glb", "webm")

# The result the fixture solver hands over, and what this process read that was
# no work of the daemon's (the solver's copy) or was a copy (review N7).
CURRENT = {"path": None}
COUNTED = {"harness": 0, "copied": 0, "depth": 0}


def _rchar(path):
    """The 'rchar' of an 'io' file of '/proc', or None."""
    try:
        with open(path) as f:
            for line in f:
                if line.startswith("rchar:"):
                    return int(line.split()[1])
    except OSError:
        pass
    return None


def _thread(path):
    """The thread whose directory of '/proc' 'path' is: '(its number, when it was started)', or None where it is gone."""
    try:
        with open(path + "/stat") as f:
            stat = f.read()
    except OSError:
        return None
    # The start is the 22nd field, and the 3rd is the first past the name, which is in parentheses and may hold anything.
    return int(stat.split(" ", 1)[0]), int(stat.rpartition(")")[2].split()[19])


# What the threads that have ended read, each counted as it ends: '/proc/self/io'
# is no measure of this process, since it adds in what every child process it
# waited for read - the drawing process and the renderer among them.
#
# One that is counted here is still under '/proc/self/task' until the system has
# ended it, which joining it does not wait for before Python 3.13: named in
# 'gone', by its number and when it was started (a number is given out again),
# so that it is not counted there as well.
ENDED = {"read": 0, "gone": set()}
_ENDED_LOCK = threading.Lock()
_thread_run = threading.Thread.run


def _counted_run(self, *args, **kwargs):
    try:
        return _thread_run(self, *args, **kwargs)
    finally:
        with _ENDED_LOCK:
            read = _rchar("/proc/thread-self/io")
            if read is not None:
                ENDED["read"] += read
                ENDED["gone"].add(_thread("/proc/thread-self"))


threading.Thread.run = _counted_run


def read_so_far():
    """The bytes this process's own threads have read ('rchar' of each); None where '/proc' does not say."""
    try:
        threads = os.listdir("/proc/self/task")
    except OSError:
        return None
    with _ENDED_LOCK:
        # None ends while they are added up: each is here or in what ended.
        total = ENDED["read"]
        for tid in threads:
            if _thread("/proc/self/task/%s" % tid) in ENDED["gone"]:
                continue
            read = _rchar("/proc/self/task/%s/io" % tid)
            if read is not None:
                total += read
        return total


def thread_read():
    """The bytes this thread has read; None where '/proc' does not say."""
    return _rchar("/proc/thread-self/io")


def counted_as(key, function):
    """'function', the bytes read while it runs counted under 'key' (once, however it nests)."""

    def call(*args, **kwargs):
        if COUNTED["depth"]:
            return function(*args, **kwargs)
        before = thread_read()
        COUNTED["depth"] += 1
        try:
            return function(*args, **kwargs)
        finally:
            COUNTED["depth"] -= 1
            after = thread_read()
            if before is not None and after is not None:
                COUNTED[key] += after - before

    return call


shutil.copyfileobj = counted_as("copied", shutil.copyfileobj)
shutil.copyfile = counted_as("copied", shutil.copyfile)
# The record's result copied out, a piece at a time, for the drawing process to read.
records.result_copy = counted_as("copied", records.result_copy)
_solver_copy = counted_as("harness", shutil.copyfile)


def children_peak() -> int:
    """The resident size of the largest child process this one has waited for, in bytes."""
    import resource

    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def high_water() -> int:
    """This process's high-water mark of resident memory, in bytes: VmHWM, else ru_maxrss."""
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def workspace(root):
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, "partcad.yaml"), "w") as f:
        f.write(PACKAGE)
    with open(os.path.join(root, "solve.py"), "w") as f:
        f.write("def process(path, request):\n    return {'success': True}\n")
    with open(os.path.join(root, "bracket.step"), "w") as f:
        f.write("ISO-10303-21; bracket")


def resident() -> int:
    """This process's resident size now, in bytes (VmRSS), or its high-water mark where '/proc' does not say."""
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return high_water()


def session_of(root, state, cache=False):
    async def get_wrapped(shape, _ctx):
        return {"brep": b"geometry"}

    async def boundary(shape, _ctx, _config):
        return [{"interface": "m3-screw", "role": "fix", "location": [[0, 0, 0], [0, 0, 1], 0]}]

    original = Shape._run_implementation_async

    async def run(shape, ctx, impl, script, request, final_filepath):
        if getattr(impl, "section", None) == "cae":
            # The solver: its result, as the file handed over, written into its record.
            directory = request["record"]
            os.makedirs(directory, exist_ok=True)
            _solver_copy(CURRENT["path"], os.path.join(directory, "result.glb"))
            with open(os.path.join(directory, "record.json"), "w") as f:
                json.dump({"version": 1, "kept": {}, "result": "result.glb"}, f)
            return {"success": True, "findings": []}
        return await original(shape, ctx, impl, script, request, final_filepath)

    Shape.get_wrapped = get_wrapped
    Shape._analysis_boundary_async = boundary
    Shape._run_implementation_async = run
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(root)
    ctx = session.partcad_ctx
    ctx.user_config.cae_fea_implementation = "//:fea"
    ctx.user_config.internal_state_dir = state
    ctx.get_python_runtime = lambda *args, **kwargs: sim_fixtures.HostRuntime()
    if not cache:
        # Every run solved afresh: each file is its own run's result.
        ctx.cache_artifacts = None
    return session


def ended(call):
    try:
        answer = call()
    except Exception as e:  # pylint: disable=broad-except
        return "raised: %s" % str(e)[:160]
    if isinstance(answer, dict):
        failed = answer.get("failed")
        return "failed" if failed else "ok"
    return "ok"


def section_of(spec):
    """'x:0:0.5' as a section; the default when there is none."""
    if not spec:
        return {"x": [0.0, 0.5]}
    axis, low, high = spec.split(":")
    return {axis: [float(low), float(high)]}


def main(argv):
    root, rest = argv[0], argv[1:]
    asked = REQUESTS
    cache = bool(rest) and rest[0] == "--cache"
    if cache:
        rest = rest[1:]
    if rest and rest[0].startswith("--requests="):
        asked = tuple(name for name in rest[0].split("=", 1)[1].split(",") if name)
        unknown = sorted(set(asked) - set(REQUESTS))
        if unknown:
            raise SystemExit("not requests: %s (they are %s)" % (", ".join(unknown), ", ".join(REQUESTS)))
        rest = rest[1:]
    if cache and len(rest) != 1:
        raise SystemExit("--cache takes one file: every file is the answer to the same question")
    workspace(root)
    os.chdir(root)
    session = session_of(root, os.path.join(root, ".state"), cache=cache)
    print(json.dumps({"cold": high_water(), "resident": resident()}), flush=True)
    base = {"object": "bracket", "analyses": ["fea"], "scenario": "loaded"}
    analysis = {"object": "bracket", "analysis": "fea", "scenario": "loaded"}
    for spec in rest:
        path, _, cut = spec.partition("@")
        section = section_of(cut)
        CURRENT["path"] = path
        size = os.path.getsize(path)
        before = high_water()
        started = time.monotonic()
        requests = {
            "analyze": lambda: operations.cae_analyze(session, dict(analysis)),
            "inline": lambda: operations.cae_analyze(session, dict(analysis, inline=True)),
            "section": lambda: operations.cae_analyze(session, dict(analysis, inline=True, section=section)),
            "export": lambda: operations.cae_export(session, dict(base, format="vtu")),
            "render": lambda: operations.cae_render(session, dict(base, format="png")),
            "render-section": lambda: operations.cae_render(session, dict(base, format="png", section=section)),
            "glb": lambda: operations.cae_render(session, dict(base, format="glb")),
            "webm": lambda: operations.cae_render(session, dict(base, format="webm")),
        }
        outcomes = {}
        for index, name in enumerate(asked):
            read = read_so_far()
            COUNTED["harness"] = COUNTED["copied"] = 0
            begun = time.monotonic()
            # A request asked again is told apart by when it was asked: 'render', then 'render#2'.
            said = name if name not in asked[:index] else "%s#%d" % (name, asked[:index].count(name) + 1)
            outcomes[said] = ended(requests[name])
            line = {
                "file": os.path.basename(path),
                "request": said,
                "outcome": outcomes[said],
                "high_water": high_water(),
                "resident": resident(),
                "children": children_peak(),
                "seconds": round(time.monotonic() - begun, 1),
            }
            after = read_so_far()
            if read is not None and after is not None:
                line["read"] = after - read - COUNTED["harness"]
                line["copied"] = COUNTED["copied"]
            # Said as each ends: a request that never does leaves the others' numbers.
            print(json.dumps(line), flush=True)
        print(
            json.dumps(
                {
                    "file": os.path.basename(path),
                    "bytes": size,
                    "before": before,
                    "after": high_water(),
                    "seconds": round(time.monotonic() - started, 1),
                    "outcomes": outcomes,
                }
            ),
            flush=True,
        )
    asyncio.set_event_loop(None)


if __name__ == "__main__":
    main(sys.argv[1:])
