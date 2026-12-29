#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2024-01-01
#
# Licensed under Apache License, Version 2.0.
#

# This script contains code shared by all wrapper scripts.

# import fcntl  # TODO(clairbee): replace it with whatever works on Windows if needed
import locale
import os
import sys
from typing import Any

import ocp_serialize

# The name/label the request carried, echoed onto the shape a response returns
# (the sandbox does not otherwise know a shape's PartCAD name).
_request_name = None
_request_label = None

# What the request asks to be done to the part on its way out, or None: see
# 'finished()'. Only a part factory sends one.
_request_finish = None

# The response channel, once it has been taken away from everything else. See
# 'protect_response_channel()'.
_response_fd = None

# Whether the request came as a frame, which is what the answer then is too
# (see 'handle_output()'). Nothing read yet answers in JSON, which every reader
# of an answer reads.
_answer_framed = False

# The request's record of which of its values are paths, and the command line
# argument they follow: see 'adopt_paths()'. Twins of 'partcad.request_paths'
# KEY and ARGUMENT.
PATHS_KEY = "__paths__"

# The file an exact projection of the file being written makes as it begins, if
# its request names one: set by 'wrapper_export.run' for each file, made and
# cleared by 'projection._begun'.
projecting = None
PATHS_ARGUMENT = "--request-paths"

# Each path the request carried that is somewhere else here, as '(here, there)':
# where it is in this sandbox, and where PartCAD said it was. See 'to_host()'.
_carried = []


def protect_response_channel():
    """Give the response a file descriptor nothing else can write to.

    A wrapper answers PartCAD on its standard output, so anything else that
    writes there corrupts the answer -- and "anything else" is not hypothetical.
    OCCT's STEP writer prints a transfer summary on every 'Write()'; gmsh prints
    unless told twice not to; a script's own 'print()' lands there, as do the
    diagnostics in 'custom_cqgi.py' beside this file. A native library's output
    goes to file descriptor 1 directly, so 'contextlib.redirect_stdout' does not
    catch it and neither does reassigning 'sys.stdout' -- the only thing that
    does is taking the descriptor away.

    So descriptor 1 is pointed at standard error and the real one is kept here
    for 'handle_output()'. Everything that prints keeps working and its output
    lands in the log, where it is useful; the one thing that changes is that it
    can no longer be mistaken for part of the response.

    Called by 'handle_input()', which every wrapper starts with, so a wrapper
    need not know this happened. Best effort: a platform or a context where the
    descriptors cannot be moved leaves the channel as it was, which is what
    every wrapper had before this.
    """
    global _response_fd
    if _response_fd is not None:
        return
    try:
        sys.stdout.flush()
    except Exception:
        pass
    try:
        _response_fd = os.dup(1)
        os.dup2(2, 1)
    except OSError:
        _response_fd = None


def quiet_occt():
    """Let only OCCT's failures through to the console, and none of its chatter.

    OCCT reports through one messenger shared by the whole process, and its
    default printer writes everything it is sent: a STEP writer's "Statistics on
    Transfer" banner and "Write Done" on every file, a reader's per-entity
    notes. In a wrapper that lands on standard error (see
    'protect_response_channel()'), and the runtime reports anything a wrapper
    that succeeded wrote there as a warning, with the wrapper's command line -
    so every STEP file a part or an assembly import wrote put a screenful of
    banners in front of the user, as a warning, about nothing. Whether a
    transfer worked is what its return value says, and every caller checks it.

    'handle_input()' has it done for every wrapper the moment OCP is loaded,
    by whatever loads it ('quiet_occt_when_loaded()'); a wrapper calling it
    again beside a reader or a writer does no harm. Idempotent and cheap; a
    sandbox without OCP has nothing to quieten.
    """
    try:
        from OCP.Message import Message, Message_Gravity
    except ImportError:
        return
    for printer in Message.DefaultMessenger_s().Printers():
        printer.SetTraceLevel(Message_Gravity.Message_Fail)


class _QuietWhenOcctLoads:
    """A finder on 'sys.meta_path' that quietens OCCT as OCP is first imported, by whoever imports it.

    Most wrappers load OCP only as they decode their request, or as the script
    they run imports a CAD library, after 'handle_input()' could look for it:
    one call there saw nothing to quieten, and a call of its own in one wrapper
    left the other twenty saying OCCT's banners (review T8 of stage 8 B1). So
    the loader of OCP is wrapped, once, to quieten OCCT when it is done, and
    the finder takes itself off the path then.
    """

    def find_spec(self, fullname, path=None, target=None):
        if fullname != "OCP":
            return None
        for finder in list(sys.meta_path):
            if finder is self or not hasattr(finder, "find_spec"):
                continue
            spec = finder.find_spec(fullname, path, target)
            if spec is not None:
                break
        else:
            return None
        loader = spec.loader
        if loader is None or not hasattr(loader, "exec_module"):
            return spec
        exec_module = loader.exec_module

        def exec_and_quiet(module):
            exec_module(module)
            if self in sys.meta_path:
                sys.meta_path.remove(self)
            quiet_occt()

        loader.exec_module = exec_and_quiet
        return spec


def quiet_occt_when_loaded():
    """Quieten OCCT now if OCP is loaded, or the moment it is: the one place every wrapper passes through."""
    if "OCP" in sys.modules:
        quiet_occt()
    elif not any(isinstance(finder, _QuietWhenOcctLoads) for finder in sys.meta_path):
        sys.meta_path.insert(0, _QuietWhenOcctLoads())


def handle_input(decode=True):
    """Read the (path, request) pair a wrapper is invoked with.

    'decode' off keeps the request exactly as it travelled, with shape and
    assembly envelopes left as their dicts instead of being rebuilt into live
    OCCT geometry. A wrapper that needs a node's 'name' or 'label', or its
    location as separate data, needs that: decoding mirrors the tree in nested
    compounds but keeps geometry alone, dropping the names and baking the
    placements in (see ocp_serialize.decode, which hands each envelope it finds
    to decode_shape - the per-node walk that does this).
    """
    if len(sys.argv) < 2:
        sys.stderr.write("Usage: %s <path>\n" % sys.argv[0])
        sys.exit(1)

    # Before the script runs, and before anything it imports can print.
    protect_response_channel()
    # Before the request is decoded, which is what loads OCP for most.
    quiet_occt_when_loaded()

    try:
        locale.setlocale(locale.LC_ALL, "en_US.UTF-8")
    except locale.Error:
        # Same fallback as the CLI: the sandbox interpreter inherits the host's
        # locales, and a bare machine may have only "C" generated.
        try:
            locale.setlocale(locale.LC_ALL, "C.UTF-8")
        except locale.Error:
            pass

    # Handle the input
    # - The request's paths, as they are here: off the end of the command line
    #   before anything reads it by position (see 'adopt_paths()')
    here = take_paths_argument(sys.argv)
    # - Comand line parameters
    path = os.path.normpath(sys.argv[1])
    if len(sys.argv) > 2:
        os.chdir(os.path.normpath(sys.argv[2]))
    # - Content passed via stdin
    # #   - Make stdin blocking so that we can read until EOF
    # flag = fcntl.fcntl(sys.stdin, fcntl.F_GETFL)
    # fcntl.fcntl(sys.stdin, fcntl.F_SETFL, flag & ~os.O_NONBLOCK)
    #   - Read until EOF, as bytes: see '_read_request()'
    input_str = _read_request()
    #   - Unpack the content received via stdin
    request = ocp_serialize.deserialize(input_str) if decode else ocp_serialize.deserialize_raw(input_str)
    request = adopt_paths(request, here)
    remember_request(request)
    return path, request


def take_paths_argument(argv):
    """The paths after 'PATHS_ARGUMENT', taken off 'argv' with it; None when there is none.

    They are the last thing on the command line ('partcad.request_paths.carry'),
    so everything a wrapper reads by position - its 'path', where it runs, a
    script - is where it always was once they are gone. Nothing before them is
    the argument itself: a path a sandbox rewrote is absolute.
    """
    if PATHS_ARGUMENT not in argv[1:]:
        return None
    at = argv.index(PATHS_ARGUMENT, 1)
    here = list(argv[at + 1 :])
    del argv[at:]
    return here


def adopt_paths(request, here):
    """'request' with the paths it names pointed at where they are here, both spellings kept for 'to_host()'.

    A sandbox that is sent files rather than sharing them unpacks them where it
    likes and rewrites every argument naming one, and never the request: it is
    one opaque string on standard input, and a path in it is where the file is
    on PartCAD's side. So PartCAD puts those paths on the command line too,
    after everything else, and says in the request which of its values they are
    ('PATHS_KEY': '[key, index]' each, the index None for a value that is a path
    and a position for one in a list). 'here' is what followed 'PATHS_ARGUMENT',
    in the same order, as the sandbox left it.

    Where nothing was rewritten - a sandbox sharing the files - each value is
    replaced with itself. A request and a command line that disagree about how
    many paths there are is said, and the request is left as it came: its paths
    are right wherever the files are shared.
    """
    places = request.pop(PATHS_KEY, None) if isinstance(request, dict) else None
    if places is None and here is None:
        return request
    if not isinstance(places, list) or here is None or len(places) != len(here):
        sys.stderr.write(
            "wrapper_common: the request names %s paths and the command line carries %s; "
            "the request's are used as they are\n"
            % (len(places) if isinstance(places, list) else "no", len(here) if here is not None else "none")
        )
        return request
    for place, local in zip(places, here):
        if not isinstance(place, (list, tuple)) or len(place) != 2:
            continue
        key, index = place
        value = request.get(key)
        if index is None:
            there = value
        elif isinstance(value, list) and isinstance(index, int) and 0 <= index < len(value):
            there = value[index]
        else:
            continue
        if not isinstance(there, str):
            continue
        if index is None:
            request[key] = local
        else:
            assert value is not None
            value[index] = local
        if local == there:
            continue
        _remember(local, there)
        # A file that kept its name was sent in its directory, which a sandbox
        # unpacks whole, so that directory is the other's: what is beside the
        # file - a layer a stage composes, a mesh a URDF names - is beside it
        # over there too, and an answer naming it names a file in it.
        here_dir, here_name = os.path.split(local)
        there_dir, there_name = _split_any(there)
        if here_name == there_name and here_dir and there_dir and here_dir != there_dir:
            _remember(here_dir, there_dir)
    return request


def _remember(here, there):
    if (here, there) not in _carried:
        _carried.append((here, there))


def _split_any(path):
    """'(head, tail)' of a path spelled on either kind of machine: split at its last '/' or '\\'."""
    at = max(path.rfind("/"), path.rfind("\\"))
    return (path[:at], path[at + 1 :]) if at >= 0 else ("", path)


def _host_separator(there):
    """The separator of the machine a path is spelled for: Windows' for a drive or a share, '/' otherwise."""
    if len(there) >= 2 and there[1] == ":" and there[0].isalpha():
        return "\\"
    if there.startswith("\\\\"):
        return "\\"
    return "/"


def _path_to_host(text):
    """'text', if it is a path the request carried or one below such a path, as PartCAD spells it; else 'text'."""
    for here, there in sorted(_carried, key=lambda pair: len(pair[0]), reverse=True):
        if text == here:
            return there
        rest = None
        for separator in {os.sep, os.altsep or os.sep}:
            if text.startswith(here.rstrip(separator) + separator):
                rest = text[len(here.rstrip(separator)) + 1 :]
                break
        if rest is None:
            continue
        separator = _host_separator(there)
        parts = rest.replace(os.altsep, os.sep).split(os.sep) if os.altsep else rest.split(os.sep)
        return there.rstrip("/\\") + separator + separator.join(parts)
    return text


def to_host(model):
    """'model' with every path in it that is in a directory the request carried spelled as PartCAD spells it.

    What a wrapper answers with is read on PartCAD's side, and a path in it -
    the file a reader's part is read from, a file a partType read - is where
    the file is in this sandbox. Where the sandbox shares PartCAD's files that
    is the same place; where it was sent them ('adopt_paths') it is not, and the
    path is spelled again from the carried path it is in, which is where the
    sandbox found it and, for a directory written into, where it is sent back.

    In place, through dicts and lists, and only a string that is such a path as
    a whole: a message that mentions one keeps the spelling it was written
    with. Returns 'model'.
    """
    if not _carried:
        return model
    if isinstance(model, str):
        return _path_to_host(model)
    if isinstance(model, dict):
        for key, value in model.items():
            if isinstance(value, str):
                model[key] = _path_to_host(value)
            elif isinstance(value, (dict, list)):
                to_host(value)
    elif isinstance(model, list):
        for index, value in enumerate(model):
            if isinstance(value, str):
                model[index] = _path_to_host(value)
            elif isinstance(value, (dict, list)):
                to_host(value)
    return model


def files_were_sent():
    """Whether this sandbox was sent the files the request names rather than sharing them.

    Then it holds the directories the command line named, and no others: a
    reader looking for a file elsewhere - above its source file, say - finds
    nothing, where on PartCAD's side it would. Said, so that such a reader can
    say what to declare.
    """
    return bool(_carried)


def remember_request(request):
    """Keep what the response needs to know of 'request', and take off what is not the wrapper's.

    The name and label are echoed onto the shape the response returns. What the
    request asks to be done to a part on its way out is taken off rather than
    left in: it is addressed to 'finished()', not to the wrapper - and least of
    all to the package's own script, which a partType wrapper hands the request
    on to.
    """
    global _request_name, _request_label, _request_finish
    if isinstance(request, dict):
        _request_name = request.get("name")
        _request_label = request.get("label")
        finish = request.pop(ocp_serialize.KEY_FINISH, None)
        _request_finish = finish if isinstance(finish, dict) else None


def _read_request():
    """Everything on standard input, noting whether it is a frame, which the answer then is too.

    As bytes: a frame's attachments are raw (see 'ocp_serialize.serialize'),
    and text is only what a JSON request - a container's - decodes to. A
    standard input that something replaced with text has no bytes to offer,
    and is read as the JSON it can only be.
    """
    global _answer_framed
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        return sys.stdin.read()
    data = stream.read()
    _answer_framed = ocp_serialize.is_frame(data)
    return data


def handle_output(model, end=""):
    """Answer PartCAD, on the descriptor `protect_response_channel()` kept.

    Written with 'os.write' rather than through a file object, because the
    descriptor is deliberately not 'sys.stdout' any more -- that one is standard
    error now, and is where everything else in this process prints.

    In the form the request came in. A request of PartCAD's own is a frame, and
    so is its answer: the document, then each distinct payload behind it as the
    bytes 'encode_shape()' wrote ('ocp_serialize.frame'). A request that came as
    JSON - a wrapper run in a container is sent that - is answered in JSON, with
    a payload the answer carries more than once written once all the same (see
    'ocp_serialize.KEY_BREPS'). The core reads both forms of every answer.

    'end' follows an answer in JSON: a wrapper that answers more than once, a
    line at a time as each answer is ready, passes a newline (see
    'wrapper_export'). A frame says itself where it ends, and is followed by
    nothing.
    """
    # The paths in it as PartCAD spells them, where this sandbox was sent the
    # files rather than sharing them (see 'to_host()').
    model = to_host(model)
    # Echoing the request's name/label onto the shape.
    out = None if _response_fd is not None else getattr(sys.stdout, "buffer", None)
    if _answer_framed and (_response_fd is not None or out is not None):
        pieces = ocp_serialize.frame(model, name=_request_name, label=_request_label)
    else:
        serialized = ocp_serialize.dumps(model, name=_request_name, label=_request_label, share=True) + end
        pieces = [serialized.encode("utf-8")]
    if _response_fd is None:
        # The channel is shared with everything that prints, so what printed
        # first goes out first: past the text layer's buffer, not around it.
        sys.stdout.flush()
        if out is None:
            sys.stdout.write(pieces[0].decode("utf-8"))
            sys.stdout.flush()
            return
        for piece in pieces:
            out.write(piece)
        out.flush()
        return
    for piece in pieces:
        # Through a view: 'os.write' may take less than it is given (a pipe, a
        # signal), and slicing the bytes themselves would copy what is left of a
        # multi-megabyte payload after every write that fell short.
        view = memoryview(piece).cast("B")
        while view:
            view = view[os.write(_response_fd, view) :]


def solidify(shape) -> Any:
    """Replace every closed shell in 'shape' with the solid it already bounds.

    A shell is a skin: faces joined along their edges, with nothing said about
    which side of them is material. A solid is a shell that has been declared to
    bound a volume, and the declaration is the whole difference. It changes
    nothing about how the shape looks and everything about what can be computed
    from it: two 10 mm cubes overlapping by 5 mm share 500 mm^3 and add up to
    1500, and asking OCCT for either against the second one's *shell* returns a
    result with no solid in it and a volume of zero. So a part handed back as a
    shell builds, renders, exports and measures its right size while being
    useless for interference, CAM, FEA or a bill of materials, and nothing about
    it looks wrong.

    Which is worth fixing here rather than reporting, because a *closed* shell
    and the solid it bounds are the same geometry: the solid states what the
    shell already is. So a script that hands back 'Shell' instead of 'Solid' -
    which cadquery and build123d both let it do, as does a partType wrapper
    meshing triangles - produces the part that was meant.

    A shell that is **not** closed is left alone. There is no solid it bounds,
    and declaring one anyway would replace a shape that is honestly a surface
    with a solid OCCT reports as invalid and computes nonsense from - a worse
    thing than the shell, and a silent one. Such a shape reaches the core as a
    shell, which is what 'partcad.brep_inspect' looks for and the 'shell' check
    reports.

    A compound is descended into and rebuilt with the shells in it converted,
    which is the case that matters most in practice: both wrappers compound
    whatever a script returns, so a shell usually arrives inside one rather than
    on its own. Solids are left as they are, boundary shell included - a solid's
    shell is not a free shell, and rebuilding it would be the one way to break a
    shape this is supposed to leave alone.

    Returns the argument itself when nothing changed, so a part with no shell in
    it serializes to exactly the bytes it did before: rebuilding a compound bakes
    the parent's location into its children, and a shape nobody asked about must
    not move.
    """
    import OCP.TopAbs  # noqa: F401
    import OCP.TopoDS  # noqa: F401

    if shape is None or not isinstance(shape, OCP.TopoDS.TopoDS_Shape) or shape.IsNull():
        return shape

    shape_type = shape.ShapeType()
    if shape_type == OCP.TopAbs.TopAbs_SHELL:
        solid = _shell_to_solid(shape)
        return shape if solid is None else solid
    if shape_type != OCP.TopAbs.TopAbs_COMPOUND:
        return shape

    children = []
    changed = False
    iterator = OCP.TopoDS.TopoDS_Iterator(shape)
    while iterator.More():
        child = iterator.Value()
        solidified = solidify(child)
        changed = changed or solidified is not child
        children.append(solidified)
        iterator.Next()
    if not changed:
        return shape

    # Iterated cumulatively (TopoDS_Iterator's default), so each child comes out
    # with this compound's own location composed into it; the replacement is
    # therefore built at the identity rather than carrying that location twice.
    builder = OCP.TopoDS.TopoDS_Builder()
    rebuilt = OCP.TopoDS.TopoDS_Compound()
    builder.MakeCompound(rebuilt)
    for child in children:
        builder.Add(rebuilt, child)
    return rebuilt


def solid_problems(shape):
    """What keeps 'shape' from being a part made of solids. Empty when nothing does.

    The one definition of it, for every part whatever produced it - a script, a
    file importer, a partType plugin - and for everything that relies on it:
    the core validating a part as it is built, and the interference check
    deciding which parts it can intersect at all. A part fails it when:

    - it has no solid in it;
    - it has faces that belong to no solid (a shell, or loose faces beside the
      solids) - 'solidify' has already turned every closed shell into a solid,
      so what is left is open;
    - a solid in it is open: an edge carries one face only, which is a hole in
      the surface (an edge a face carries inside itself, INTERNAL, is not);
    - OCCT finds it invalid;
    - a solid in it has no volume, or a negative one - inside out.

    Each of those is a shape a boolean against answers with a number unrelated
    to any geometry, while it renders and measures like the part. That is the
    whole reason to ask.
    """
    import OCP.BRep
    import OCP.BRepCheck
    import OCP.BRepGProp
    import OCP.GProp
    import OCP.TopAbs
    import OCP.TopExp
    import OCP.TopoDS
    import OCP.TopTools

    if shape is None or not isinstance(shape, OCP.TopoDS.TopoDS_Shape) or shape.IsNull():
        return ["nothing was built"]

    found = []
    solids = []
    explorer = OCP.TopExp.TopExp_Explorer(shape, OCP.TopAbs.TopAbs_SOLID)
    while explorer.More():
        solids.append(explorer.Current())
        explorer.Next()
    if not solids:
        found.append("it holds no solid")
    if OCP.TopExp.TopExp_Explorer(shape, OCP.TopAbs.TopAbs_FACE, OCP.TopAbs.TopAbs_SOLID).More():
        found.append("it has faces that belong to no solid")
    for solid in solids:
        edges = OCP.TopTools.TopTools_IndexedDataMapOfShapeListOfShape()
        OCP.TopExp.TopExp.MapShapesAndAncestors_s(solid, OCP.TopAbs.TopAbs_EDGE, OCP.TopAbs.TopAbs_FACE, edges)
        for i in range(1, edges.Extent() + 1):
            edge = OCP.TopoDS.TopoDS.Edge_s(edges.FindKey(i))  # pyright: ignore[reportAttributeAccessIssue]
            if (
                edges.FindFromIndex(i).Extent() == 1
                and not OCP.BRep.BRep_Tool.Degenerated_s(edge)
                and edge.Orientation() in (OCP.TopAbs.TopAbs_FORWARD, OCP.TopAbs.TopAbs_REVERSED)
            ):
                found.append("a solid in it is open")
                break
        props = OCP.GProp.GProp_GProps()
        OCP.BRepGProp.BRepGProp.VolumeProperties_s(solid, props)
        if props.Mass() <= 0.0:
            found.append("a solid in it has no volume inside it (%.3f mm^3)" % props.Mass())
    if solids and not OCP.BRepCheck.BRepCheck_Analyzer(shape).IsValid():
        found.append("OCCT finds it invalid")
    # Said once each: a part of a hundred open solids has one problem.
    return list(dict.fromkeys(found))


def _shell_to_solid(shell):
    """The solid a closed shell bounds, or None if the shell is not closed.

    'BRepCheck_Shell.Closed()' asks the geometry rather than reading the shell's
    'Closed' flag: the flag is set by the algorithms that happen to know, so a
    shell that came out of sewing or out of a mesher can be closed with the flag
    unset, and trusting it would leave exactly the shapes this is for as shells.

    The solid is oriented after it is built. A closed shell whose faces point
    inward bounds the space *outside* it, and the solid made from it measures a
    negative volume - the failure 'partcad.qual.basic.solidity' exists to report. So
    converting without orienting would turn a shell nothing computed from into a
    solid everything computes from wrongly; 'BRepLib.OrientClosedSolid_s'
    reverses it when needed and is what makes this conversion safe.

    Which is why its answer is read rather than assumed. It returns False for a
    solid it cannot orient - "open or incoherent" - and a shell can reach it in
    that state: 'BRepCheck_Shell.Closed()' asks whether the faces leave a free
    edge, not whether their orientations agree with each other, so a shell whose
    faces are coherently joined and inconsistently turned passes the check above
    and cannot be oriented here. The shell is then kept as it is, which is the
    same answer an unclosed one gets and for the same reason: the solid that
    would be returned is exactly the one this is written to avoid making.

    The solid is placed where the shell was, and the shell sits in it as it
    sits in its own definition: a solid found in a placed shape says where it is
    by its 'Location()', and so does this one. Left on the shell inside, the
    placement would be where nothing asks - a STEP assembly places each body by
    where it is in its component ('wrapper_import_assy._within'), and a body
    that said it was nowhere would be written with its component's placement
    in its file, a file per placement.
    """
    import OCP.BRep  # noqa: F401
    import OCP.BRepCheck  # noqa: F401
    import OCP.BRepLib  # noqa: F401
    import OCP.TopLoc  # noqa: F401
    import OCP.TopoDS  # noqa: F401

    try:
        shell = OCP.TopoDS.TopoDS.Shell_s(shell)  # pyright: ignore[reportAttributeAccessIssue]
        if OCP.BRepCheck.BRepCheck_Shell(shell).Closed() != OCP.BRepCheck.BRepCheck_Status.BRepCheck_NoError:
            return None

        location = shell.Location()
        builder = OCP.BRep.BRep_Builder()
        solid = OCP.TopoDS.TopoDS_Solid()
        builder.MakeSolid(solid)
        builder.Add(solid, shell.Located(OCP.TopLoc.TopLoc_Location()))
        if not OCP.BRepLib.BRepLib.OrientClosedSolid_s(solid):
            return None
        if solid.IsNull():
            return None
        return solid.Located(location)
    except Exception as e:
        # Whatever it was, the shell is still a usable answer; say so where it
        # can be read rather than failing the part over an improvement.
        sys.stderr.write("wrapper_common: could not turn a closed shell into a solid: %s\n" % e)
        return None


def finished(shape, metadata=None, cmf=None):
    """A part as it leaves the wrapper that built it: finished as its request asked, and encoded.

    Every part leaves its factory through one step (see 'Shape.get_wrapped'):
    a closed shell becomes the solid it bounds ('solidify', unless the part is
    read from a file that is the authority on it), the result is judged
    ('solid_problems'), and then it is moved by its 'offset' and scaled by its
    'scale'. All of it is work on the geometry, and the core used to ask for
    each step in a sandbox of its own: a fresh interpreter importing OCP and
    parsing the BREP this one had just written, to do what is cheap here, where
    the shape is still live. So the request says which of it to do
    ('ocp_serialize.KEY_FINISH', from 'Shape.finish_request()'), and this does
    it with the very functions those sandboxes ran, in the same order.

    What was done is said in the envelope's METADATA_FINISHED section, each
    step echoing what it was asked, so that the core does exactly what is left:
    a step that fails here - an exception from OCCT, say - is not claimed, and
    nothing after it is attempted, and the core takes it from there as it
    always did, failing or warning in its own words. Nothing is written to
    standard error for it, which on a run that succeeds would be a warning of
    its own: whatever the core's sandbox then says is all that is said.

    'metadata' is what the wrapper learnt that the geometry cannot answer, as
    'ocp_serialize.encode_shape' takes it, and 'cmf' the CMF section of 'shape'
    as its source stated it (see 'carried_cmf'). A request that asks for
    nothing - a sketch, built by the same script wrappers - and has nothing to
    add gets the shape back as it was, for 'handle_output' to encode as it
    always has; and so does anything that is not an OCCT shape, for
    'handle_output' to encode or refuse.
    """
    if shape is None or (not _request_finish and not metadata and cmf is None):
        return shape
    import OCP.TopoDS  # noqa: F401

    if not isinstance(shape, OCP.TopoDS.TopoDS_Shape):
        return shape
    before = shape
    shape, combined = _finished_live(shape, metadata)
    return ocp_serialize.encode_shape(
        shape, name=_request_name, label=_request_label, metadata=combined, cmf=carried_cmf(cmf, before, shape)
    )


def _count(shape, kind) -> int:
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedMapOfShape

    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, kind, found)
    return found.Extent()


def carried_cmf(section, before, after):
    """'section', a CMF section addressing 'before', as it addresses 'after', what finishing made of it.

    A section addresses faces and solids by their place in 'before'
    ('TopExp::MapShapes' order). Moving and scaling keep every face where it
    was in that order - a moved shape is the same shape, a scaled one a copy of
    it, made face by face - and so does 'solidify', which closes a shell into a
    solid out of the faces it had. So the section holds as it is where the
    faces are as many as they were, less its solid runs where finishing made
    solids that were not there (a solid set for a solid that does not exist
    yet is one nothing can have stated). Where finishing rebuilt the faces,
    what the source stated of them is dropped, and said to be: never silently.
    """
    if section is None or before is after:
        return section
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID

    if _count(before, TopAbs_FACE) != _count(after, TopAbs_FACE):
        sys.stderr.write("The colours and materials the source stated are dropped: finishing rebuilt its faces\n")
        return None
    if section.uvs:
        section = _moved_uvs(section, before, after)
    if section.solids and _count(before, TopAbs_SOLID) != _count(after, TopAbs_SOLID):
        import cmf_section

        sys.stderr.write("The materials the source stated per solid are dropped: finishing rebuilt its solids\n")
        return cmf_section.Section(section.sets, section.default, [], section.faces, section.uvs).compacted()
    return section


def _vertex_points(shape):
    """The points of the vertices of 'shape', in 'TopExp::MapShapes' order, as a list of '(x, y, z)'."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_VERTEX, found)
    points = []
    for index in range(1, found.Extent() + 1):
        point = BRep_Tool.Pnt_s(TopoDS.Vertex_s(found.FindKey(index)))  # pyright: ignore[reportAttributeAccessIssue]
        points.append((point.X(), point.Y(), point.Z()))
    return points


def _moved_uvs(section, before, after):
    """'section' with the corners of its faces' 'UvMap's where finishing moved them, from 'before' to 'after'.

    Finishing may move or scale the geometry it was handed, baked into it
    ('offset', 'scale'), and a face's map is in the frame its face was in. Its
    corners are corners of the face - the polygon it was read from - so each is
    found among the vertices of 'before' and put where that vertex is in
    'after', which has them in the same order: whatever finishing did, a face
    is laid where it was laid. A map whose corners are not all vertices is
    dropped, and its face laid by the box.
    """
    import cmf_section
    from OCP.TopLoc import TopLoc_Location

    # In the frame a map is in: the geometry's own, its root's location left out.
    old = _vertex_points(before.Located(TopLoc_Location()))
    new = _vertex_points(after.Located(TopLoc_Location()))
    if old == new:
        return section
    if len(old) != len(new):
        return cmf_section.Section(section.sets, section.default, section.solids, section.faces)
    where = {}
    for index, point in enumerate(old):
        where.setdefault(tuple(round(value, 9) for value in point), index)
    moved = []
    for uv_map in section.uvs:
        if uv_map is None:
            moved.append(None)
            continue
        found: list[Any] = [where.get(tuple(round(value, 9) for value in point)) for point in uv_map.points]
        moved.append(None if None in found else cmf_section.UvMap([new[index] for index in found], uv_map.uvs))
    return cmf_section.Section(section.sets, section.default, section.solids, section.faces, moved)


def _finished_live(shape, metadata=None):
    """'(shape, metadata)': 'shape' finished as the request asks, and what to encode it with (or None).

    'finished()' without the encoding, for a caller that encodes the shape
    with others ('encode_combined()').
    """
    done = {}
    if _request_finish:
        shape, done = _finish(shape, _request_finish)
    combined = dict(metadata or {})
    if done:
        combined[ocp_serialize.METADATA_FINISHED] = done
    return shape, combined or None


def finished_shapes(shapes):
    """'finished()' for a wrapper whose answer is a list of shapes: the one part they make.

    A partType script, and an SDF script, may hand back several shapes, and a
    part is one: the core compounded them, in a sandbox of its own, before it
    validated the compound in another. Here they are compounded the way that
    sandbox did ('ocp_serialize.compound_of', skipping what is not a shape or is
    a null one) and finished as one shape, and the answer is a list holding it,
    which the factory already takes as the part itself.

    Without a request to finish, the list as it was: what the core asks for is
    what the core gets. And as it was, too, when anything in it is something
    'handle_output' would refuse to encode, so that it is refused as it always
    was; an OCCT object that is not a shape (a location a script showed) is
    dropped with the same warning it was dropped with on the way out.
    """
    if not _request_finish or not isinstance(shapes, list) or not shapes:
        return shapes
    if len(shapes) == 1:
        return [finished(shapes[0])]

    import OCP.TopoDS  # noqa: F401

    def is_occt(value):
        return type(value).__module__.split(".")[0] == "OCP"

    if any(shape is not None and not is_occt(shape) for shape in shapes):
        return shapes
    kept = []
    for shape in shapes:
        if isinstance(shape, OCP.TopoDS.TopoDS_Shape):
            if not shape.IsNull():
                kept.append(shape)
        elif shape is not None:
            ocp_serialize.encode(shape)  # warns, as it did when every shape travelled
    return [finished(ocp_serialize.compound_of(kept))]


def _finish(shape, finish):
    """Do to 'shape' what 'finish' asks, as far as that goes: '(result, what to claim)'."""
    done = {}
    validate = finish.get("validate")
    if isinstance(validate, dict):
        solid = bool(validate.get("solidify"))
        try:
            judged = solidify(shape) if solid else shape
            problems = solid_problems(judged)
        except Exception as e:
            # Unclaimed, and so is everything after it: the core validates and
            # then moves the part, and it cannot validate a part already moved.
            done[ocp_serialize.FINISHED_DECLINED] = "validating it: %s" % exception_to_str(e)
            return shape, done
        shape = judged
        done[ocp_serialize.FINISHED_VALIDATED] = {"solidify": solid, "problems": problems}
    for operation in ("offset", "scale"):
        if operation not in finish:
            continue
        try:
            # The fallback's own functions, so that there is one definition of
            # what moving a part means; imported only by a part that moves.
            import wrapper_transform

            apply = wrapper_transform.relocate if operation == "offset" else wrapper_transform.scale
            moved = apply(shape, finish[operation])
        except Exception as e:
            done[ocp_serialize.FINISHED_DECLINED] = "%s: %s" % (operation, exception_to_str(e))
            break
        shape = moved
        done[operation] = finish[operation]
    return shape, done


def unwrapped(value):
    """'value' with every build123d object in it replaced by the OCP shape it wraps; lists are walked.

    What a type's script hands back (see wrapper_part_type.py) may be OCP
    shapes or anything holding one in 'wrapped', so a script need not unwrap
    its build123d objects itself.
    """
    if isinstance(value, (list, tuple)):
        return [unwrapped(item) for item in value]
    wrapped = getattr(value, "wrapped", None)
    return value if wrapped is None else wrapped


def flattened(shapes):
    """The leaves of a tree of shapes (lists may nest), in order."""
    for shape in shapes:
        if isinstance(shape, list):
            yield from flattened(shape)
        else:
            yield shape


def sketch_answer(shapes):
    """The answer for a sketch built by a sketchType: its edges, wires and faces compounded, with the components.

    A solid among 'shapes' fails the sketch rather than being dropped by
    'combine', and so does a tree with no edge, wire or face in it.
    """
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS_Shape

    for shape in flattened(shapes):
        if isinstance(shape, TopoDS_Shape) and not shape.IsNull() and TopExp_Explorer(shape, TopAbs_SOLID).More():
            message = "A sketch is made of faces, wires and edges, and the sketchType's script handed back a solid"
            return {"success": False, "exception": message}
    compound, components = combine(shapes, "sketch")
    # 'combine' keeps the nesting of what it was handed, so '[[]]' is a tree of
    # components with no component in it.
    if not any(True for _ in flattened(components)):
        message = "The sketchType's script handed back no edge, wire or face"
        return {"success": False, "exception": message}
    compound, components = encode_combined(compound, components)
    return {"success": True, "exception": None, "shape": compound, "components": components}


def carry_dependencies(output, answer):
    """Put what a type's script reported reading into 'answer', for a type that 'reportsDependencies'."""
    if "dependencies" in output:
        dependencies = output["dependencies"]
        if dependencies is None:
            answer["dependencies"] = None  # not known: see 'TypeWrapperFactory.record_reported_async'
        elif isinstance(dependencies, (list, tuple)):
            answer["dependencies"] = [str(entry) for entry in dependencies if isinstance(entry, str)]


def combine(shapes, kind):
    """Compound the script's result shapes and collect its components.

    This is the filtering the part/sketch factories used to do in the core
    process; it now happens here so the core never touches a live OCP object.
    'kind' picks the rule:
      - "sketch": keep only the 1D/2D geometry (edges/wires/faces) - a sketch is
        made of those - both in the compound and as components. A compound that
        wraps such geometry is descended into rather than dropped: cadquery and
        build123d routinely hand a sketch back as a compound of faces (cadquery
        2.8's Workplane.placeSketch is one), and discarding it would leave the
        sketch empty. A shell is descended into for the same reason: it is a set
        of faces, and a sketch has no volume for it to bound.
      - "part" (default): every shape is a component, and everything except bare
        edges/wires/faces goes into the compound. A closed shell becomes the
        solid it bounds first (see solidify), because a part that is a skin
        rather than a body computes nothing.
    Nested lists are walked and preserved in the components tree. Returns
    (TopoDS_Compound, components).
    """
    import OCP.TopoDS  # noqa: F401
    import OCP.TopAbs  # noqa: F401

    lower_dim = (OCP.TopAbs.TopAbs_EDGE, OCP.TopAbs.TopAbs_WIRE, OCP.TopAbs.TopAbs_FACE)
    builder = OCP.TopoDS.TopoDS_Builder()
    compound = OCP.TopoDS.TopoDS_Compound()
    builder.MakeCompound(compound)
    components = []

    def walk(items, out):
        for shape in items:
            if shape is None or isinstance(shape, str):
                continue
            if isinstance(shape, list):
                child = []
                walk(shape, child)
                out.append(child)
                continue
            if not isinstance(shape, OCP.TopoDS.TopoDS_Shape) or shape.IsNull():
                continue
            if kind == "sketch":
                shape_type = shape.ShapeType()
                if shape_type in (OCP.TopAbs.TopAbs_COMPOUND, OCP.TopAbs.TopAbs_SHELL):
                    # Descend into the wrapper and keep the edges/wires/faces it
                    # holds, instead of discarding it whole.
                    iterator = OCP.TopoDS.TopoDS_Iterator(shape)
                    while iterator.More():
                        walk([iterator.Value()], out)
                        iterator.Next()
                    continue
                if shape_type in lower_dim:
                    out.append(shape)
                    builder.Add(compound, shape)
            else:
                # The one place both wrappers funnel whatever a script returned,
                # so the one place to state a closed shell as the solid it is.
                shape = solidify(shape)
                out.append(shape)
                if shape.ShapeType() not in lower_dim:
                    builder.Add(compound, shape)

    walk(shapes, components)
    return compound, components


def encode_combined(compound, components, finish=False, cmf=None):
    """'combine()'s compound and components, encoded as the answer carries them.

    The compound holds the very shapes its components are, so each component it
    holds is sent as a reference to the compound's geometry rather than as a
    second copy of it - see 'ocp_serialize.encode_combined()', which also
    measures each of them once. Echoes the request's name and label onto all of
    them, as 'handle_output()' does onto a shape it encodes itself.

    'finish' is whether the compound is the part, to be finished on its way out
    as 'finished()' finishes one - validated, moved by its 'offset', scaled by
    its 'scale', and said to be. That is done to the live compound first, so
    that what the components refer into, and what is measured once, is the
    part the core is handed: the finished compound. Validating a compound
    'combine()' made changes nothing in it (every shell it could close is a
    solid already), so its components are still its children and still refer
    into it. A part that is moved or scaled is a copy, which holds none of
    them: its components are then shapes of their own, as they were before it
    was moved - the core has never moved a part's components with it.

    'cmf' is the compound's CMF section, as its source stated it (see
    'carried_cmf'); the components carry the compound's payload, and with it
    the section.

    Returns (shape object, components).
    """
    metadata = None
    before = compound
    if finish and _request_finish:
        compound, metadata = _finished_live(compound)
    return ocp_serialize.encode_combined(
        compound,
        components,
        name=_request_name,
        label=_request_label,
        metadata=metadata,
        cmf=carried_cmf(cmf, before, compound),
    )


def exception_to_str(exc):
    """Normalize an exception for the response envelope.

    The wire format carries plain data only, so an exception travels as its
    message. 'None' is preserved as 'None': several consumers distinguish
    "no exception" from "an exception whose message happens to be empty".
    """
    if exc is None:
        return None
    if isinstance(exc, ModuleNotFoundError) and exc.name:
        # Never the whole message: "No module named 'reportlab'" says neither
        # whose script wanted it nor what to do. A script's imports are
        # installed from the 'pythonRequirements' of the package it is in, and
        # of the file type that runs it (see 'output.Implementation').
        return (
            "%s: the script needs the Python package that provides '%s', and its sandbox does not have it. "
            "Name it in 'pythonRequirements' - of the file type, or of the package the script is in"
            % (exc, exc.name.split(".")[0])
        )
    return str(exc)


def _raised_at(exc, cqscript=None):
    """'(file, line number, line)' of the code 'exc' was raised from, one frame below the one that caught it; or a reason."""
    tb = exc.__traceback__
    if tb is None:
        return None, None, "No traceback available"
    # Try to move one level down if available
    if tb.tb_next is not None:
        tb = tb.tb_next
    # Check if tb is still valid
    try:
        fname = tb.tb_frame.f_code.co_filename
        if cqscript is not None and fname == "<cqscript>":
            fname = cqscript

        # Attempt to read the file and print the specific line
        try:
            with open(fname, "r", encoding="utf-8", errors="replace") as fp:
                lines = fp.read().split("\n")
                if tb.tb_lineno - 1 < len(lines):
                    return fname, tb.tb_lineno, lines[tb.tb_lineno - 1].strip()
                return fname, tb.tb_lineno, "Line number out of range"
        except Exception as read_err:
            return fname, tb.tb_lineno, f"Failed to read file {fname}: {read_err}"
    except AttributeError:
        return None, None, "No traceback details available"


def where(exc, cqscript=None) -> str:
    """The line of code 'exc' was raised from, as written: what 'handle_exception' writes after the message."""
    return _raised_at(exc, cqscript)[2]


def failure(exc, cqscript=None) -> dict:
    """A failure answered, and said nowhere else: its message, and the line it was raised on for '--verbose'.

    What a script that catches its own exception answers instead of writing
    it to standard error as well (review P10): there the core warned of it
    again, and the one failure was said two and three times.
    """
    fname, lineno, line = _raised_at(exc, cqscript)
    answer = {"success": False, "exception": exception_to_str(exc)}
    answer["where"] = "%s, line %s: %s" % (os.path.basename(fname), lineno, line) if fname else line
    return answer


def handle_exception(exc, cqscript=None):
    sys.stderr.write("Error: [")
    sys.stderr.write(str(exc).strip())
    sys.stderr.write("] on the line: [")
    sys.stderr.write(where(exc, cqscript))
    sys.stderr.write("]\n")
    sys.stderr.flush()


# --------------------------------------------------------------------------- #
# "Rendered by PartCAD"                                                       #
# --------------------------------------------------------------------------- #
#
# What a render script draws the credit line with (see 'credit' and
# 'partcad.output.CREDIT_KEY'): PartCAD's own, and a package's own render type
# alike, so that the line looks the same whoever drew the picture and means the
# same thing. PartCAD stamps no file somebody else drew - a script that does not
# call these writes no line - so these are the whole of how a package gives its
# pictures one.


def credit_wanted(request) -> bool:
    """Whether the file 'request' asks for carries the credit line: its 'credit', which PartCAD always sets."""
    return bool(request.get("credit", False))


def draw_credit_svg(path) -> bool:
    """Draw the credit line into the SVG at 'path', in a strip added under the drawing (see 'credit.with_strip')."""
    import credit

    return credit.add_to_svg(path)


def draw_credit_dxf(document, extents, layer="0") -> bool:
    """Draw the credit line into an ezdxf document, in a strip under '(xmin, ymin, xmax, ymax)'."""
    import credit

    return credit.add_to_dxf(document, extents, layer)


def credit_on_sheet(left, bottom, width, height, room, cap=None):
    """The credit line on a sheet of paper whose size is fixed: '(polylines, stroke width)' in its bottom margin.

    For a drawing sheet - '//builtin/draft''s - which keeps the paper's size and
    draws the line in the margin outside its frame rather than in a strip added
    under it (see 'credit.on_sheet'). The polylines are y upwards, in the
    sheet's units; the line is drawn in 'credit.COLOR_HEX'.
    """
    import credit

    return credit.on_sheet(left, bottom, width, height, room, cap)


def draw_credit_image(image, background=None):
    """Draw the credit line into a Pillow image, in place, and hand it back.

    In its bottom left corner, smaller where the picture is small, and not at
    all where it is too small ('credit_left_out' says which, for a note).
    'background' is what the picture was drawn on, '(r, g, b)', which the line
    is read against (see 'credit.draw_on_image'); None to take it from the
    picture.
    """
    import credit

    credit.draw_on_image(image, background)
    return image


def credit_drawer(background=None):
    """'draw_credit_image' against 'background', as a function of the image alone: what renderPM's hook takes."""
    return lambda image: draw_credit_image(image, background)


def credit_left_out(width, height):
    """What to note when a raster 'width' by 'height' pixels is too small for the credit line, or None.

    A render script that draws the line into a raster puts it in its result's
    'notes', which PartCAD says at INFO, once for the file.
    """
    import credit

    return credit.left_out(width, height)


def credit_corner(width, height):
    """'(w, h)' of a raster's bottom left corner the credit line takes, margin included; None where it is left out."""
    import credit

    return credit.raster_corner(width, height)


def credit_frame_drawer(width, height, background=None):
    """A function that draws the credit line into an RGB numpy frame 'width' by 'height', in place.

    It leaves frames too small for the line as they are ('credit_left_out').
    'background' is what the frames are drawn on, '(r, g, b)': the one look of
    the whole video is decided against it (see 'credit.frame_drawer').
    """
    import credit

    drawer = credit.frame_drawer(width, height, background)
    return drawer if drawer is not None else (lambda frame: frame)
