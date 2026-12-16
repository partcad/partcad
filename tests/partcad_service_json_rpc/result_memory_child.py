#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The daemon's own work on a result, in a process of its own, saying how much memory that process came to hold.

Run as a script by 'test_result_daemon_memory.py' (and by hand, for the numbers
of review K1): '<workspace> <result>...'. For each result file it has a fixture
solver hand that file over as its run's result, and asks what a client asks -
'cae.analyze' (the model 'pc cae fea' hands back), 'cae.render -t png' and
'cae.export -t vtu' - then prints one JSON line: the file, how large it is, this
process's high-water mark of memory before and after, and how each request
ended. The work of reading the result happens in processes of their own (the
drawing process, 'result_prepare.py', and the renderer), which this one is not.
"""

import asyncio
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "partcad", "unit"))

import test_sim_check as sim_fixtures  # noqa: E402

import partcad  # noqa: E402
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

CURRENT = {"data": b""}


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


def session_of(root, state):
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
            with open(os.path.join(directory, "result.glb"), "wb") as f:
                f.write(CURRENT["data"])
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


def main(argv):
    root, files = argv[0], argv[1:]
    workspace(root)
    os.chdir(root)
    session = session_of(root, os.path.join(root, ".state"))
    base = {"object": "bracket", "analyses": ["fea"], "scenario": "loaded"}
    for path in files:
        with open(path, "rb") as f:
            CURRENT["data"] = f.read()
        size = len(CURRENT["data"])
        before = high_water()
        started = time.monotonic()
        requests = (
            (
                "analyze",
                lambda: operations.cae_analyze(session, {"object": "bracket", "analysis": "fea", "scenario": "loaded"}),
            ),
            ("export", lambda: operations.cae_export(session, dict(base, format="vtu"))),
            ("render", lambda: operations.cae_render(session, dict(base, format="png"))),
        )
        outcomes = {}
        for name, call in requests:
            outcomes[name] = ended(call)
            # Said as each ends: a request that never does leaves the others' numbers.
            print(json.dumps({"file": os.path.basename(path), "request": name, "outcome": outcomes[name],
                              "high_water": high_water()}), flush=True)  # fmt: skip
        CURRENT["data"] = b""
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
