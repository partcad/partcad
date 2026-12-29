#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a user decided about building an object, and what they build it with, kept on their own machine.

A "garage" is a workshop of the user's: what they have chosen to make themselves
and what they will buy, and the tools they make it with. It holds two things.

The Build vs Buy choice of every line item of an object (see
`partcad.build_plan`), one file per object browsed:

    <internalStateDir>/garage/<garage>/bvb/<escaped object name>.json
    {"object": "//pkg:name", "choices": {"//pkg:part": "build", ...}}

And the tools there are, each a part or an assembly that says what kind of tool
it is ('tool:', see `partcad_utils.tool_kinds`), at most one of each type marked
as the one that is used where nothing says otherwise:

    <internalStateDir>/garage/<garage>/tools.json
    {"tools": [{"object": "//pkg:mk4", "type": "3d-printer", "default": true}, ...]}

The type is the object's to say. It is kept beside its name so that a client can
list the tools, and say which is the default printer, without a daemon: it is
what the object said when it was added, or updated ('pc manuf tools update').

There is always a garage called 'default', which cannot be removed; 'pc manuf
garage' makes others -- a workshop beside a home one. Which of them the commands
that build something read is the 'garage' option of the user configuration
('PC_GARAGE'), 'default' unless it says otherwise ('current').

In the internal state directory, which is '~/.partcad' unless something says
otherwise (see 'UserConfig' and `pc system set internal-state-dir`), and not
beside the configuration file. A state directory is what a workload is given:
one for each line of work, with its own storage and quota, or one shared by a
team -- and the choices of what to build and what to buy belong to the work,
not to the account. With the default state directory the path is what it always
was.

It is written and read by **clients** only -- the IDE's host process and the
CLI -- and never by a daemon. A daemon can be remote, and these are the
decisions of whoever sits in front of the client: a daemon is handed them with
the request that needs them, like the user configuration is.

It lives here, beside the rest of what both clients share, for the reason the
rendezvous does: the editor extension reimplements the path and the escaping in
TypeScript ('ide/vscode/src/common/garage.ts'), and a copy that drifts is a
choice saved by one client that the other cannot find. The escaping is spelled
so that both languages have it built in: every byte of the UTF-8 name outside
'[A-Za-z0-9_.~-]' becomes '%XX' -- 'urllib.parse.quote(name, safe="")' here,
'encodeURIComponent' plus '!'()*' there. A name holds '/' and ':', which no
file name may, and an escaping that maps two names to one file (replacing both
with '_', say) would hand one object the other's choices.
"""

import contextlib
import json
import os
import re
import shutil
import urllib.parse
from typing import Optional

# The workshop everybody has. It is there whether or not anything was ever kept
# in it, and is never removed or renamed. ('user_config' says the same word, and a
# test holds the two together: this module does not import that one for it.)
DEFAULT_GARAGE = "default"

BUILD = "build"
BUY = "buy"
CHOICES = (BUILD, BUY)

# How long a change of the choices waits for another one to finish. Each holds
# the lock for one read and one write of a file.
LOCK_TIMEOUT = 10

# A garage's name is its directory's, on every system there is: letters, digits,
# '.', '_' and '-', starting with a letter or a digit and not ending with a '.'.
# The IDE has the same rule ('ide/vscode/src/common/garage.ts').
_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9_-])?")
# What Windows gives to devices, with any extension.
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", re.IGNORECASE)

# What a garage says about itself, where it says anything.
_ABOUT = "garage.json"
_TOOLS = "tools.json"


class GarageError(ValueError):
    """What was asked of the garages cannot be done, as the sentence that says why."""


def garage_root(state_dir: Optional[str] = None) -> str:
    """Where every garage of a state directory lives: '<state dir>/garage'.

    ``state_dir`` defaults to the one this process resolved -- the command
    line's ``--internal-state-dir``, ``PC_INTERNAL_STATE_DIR``, the
    configuration file, then '~/.partcad' -- which is what every client means.
    """
    if state_dir is None:
        from .user_config import user_config

        state_dir = user_config.internal_state_dir
    return os.path.join(state_dir, "garage")


def name_problem(name) -> Optional[str]:
    """Why 'name' cannot be a garage's, or None where it can."""
    if not isinstance(name, str) or not name:
        return "a garage has a name"
    if not _NAME.fullmatch(name) or _RESERVED.fullmatch(name):
        return (
            "'%s' cannot be the name of a garage: write up to 64 letters, digits, '.', '_' and '-', "
            "starting with a letter or a digit" % name
        )
    return None


def current() -> str:
    """The garage the commands that build something read: the 'garage' option of this client's configuration.

    Raises:
        GarageError: it is not a name a garage can have.
    """
    from .user_config import user_config

    name = str(user_config.garage or DEFAULT_GARAGE)
    problem = name_problem(name)
    if problem:
        raise GarageError("The 'garage' option of the user configuration: %s" % problem)
    return name


def garage_dir(garage: str = DEFAULT_GARAGE, state_dir: Optional[str] = None) -> str:
    """A garage's directory.

    Raises:
        GarageError: no garage can have that name, and the path would not be one of a garage.
    """
    problem = name_problem(garage)
    if problem:
        raise GarageError(problem)
    return os.path.join(garage_root(state_dir), garage)


def list_garages(state_dir: Optional[str] = None) -> list:
    """Every garage of the state directory, by name: 'default' first, whether or not it holds anything."""
    try:
        entries = sorted(os.listdir(garage_root(state_dir)), key=lambda name: (name.lower(), name))
    except OSError:
        entries = []
    found = [
        name
        for name in entries
        if name != DEFAULT_GARAGE
        and name_problem(name) is None
        and os.path.isdir(os.path.join(garage_root(state_dir), name))
    ]
    return [DEFAULT_GARAGE] + found


def garage_exists(garage: str, state_dir: Optional[str] = None) -> bool:
    return garage in list_garages(state_dir)


def require_garage(garage: str, state_dir: Optional[str] = None) -> str:
    """'garage', which is there.

    Raises:
        GarageError: it is not, and the sentence says which are.
    """
    problem = name_problem(garage)
    if problem:
        raise GarageError(problem)
    names = list_garages(state_dir)
    if garage not in names:
        raise GarageError(
            "There is no garage '%s': there %s %s. 'pc manuf garage add %s' makes it"
            % (garage, "is" if len(names) == 1 else "are", ", ".join("'%s'" % name for name in names), garage)
        )
    return garage


def garage_info(garage: str) -> dict:
    """What there is to say of a garage: its name, its description, and how much it holds."""
    try:
        with open(os.path.join(garage_dir(garage), _ABOUT), encoding="utf-8") as f:
            about = json.load(f)
    except (OSError, ValueError):
        about = None
    desc = about.get("desc") if isinstance(about, dict) else None
    return {
        "name": garage,
        "desc": desc if isinstance(desc, str) and desc else None,
        "tools": len(load_tools(garage)),
        "choices": sum(1 for choices in load_all_bvb(garage).values() if choices),
    }


def _write(path: str, data) -> None:
    """Write 'data' as JSON over 'path', so that a reader never sees half a file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # One per process, as the IDE's is: two that wrote to one would each take
    # the other's away.
    temporary = "%s.%d.tmp" % (path, os.getpid())
    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(temporary, path)


@contextlib.contextmanager
def changing_garages():
    """Hold the list of garages for the body, which adds, renames or removes one."""
    from filelock import FileLock

    os.makedirs(garage_root(), exist_ok=True)
    with FileLock(os.path.join(garage_root(), ".lock"), timeout=LOCK_TIMEOUT):
        yield


def _refuse_taken(name: str, but: Optional[str] = None) -> None:
    # One directory to a file system that does not tell the case of a letter,
    # so one name everywhere: a state directory may be shared.
    for taken in list_garages():
        if taken.lower() == name.lower() and taken != but:
            raise GarageError("There is a garage '%s' already" % taken)


def add_garage(name: str, desc: Optional[str] = None) -> None:
    """Make an empty garage. Within 'changing_garages'."""
    problem = name_problem(name)
    if problem:
        raise GarageError(problem)
    _refuse_taken(name)
    os.makedirs(garage_dir(name), exist_ok=True)
    describe_garage(name, desc)


def describe_garage(name: str, desc: Optional[str]) -> None:
    """Say what a garage is, in words; nothing, or None, takes what was said away."""
    path = os.path.join(garage_dir(name), _ABOUT)
    if desc:
        _write(path, {"desc": desc})
    elif os.path.exists(path):
        os.remove(path)


def rename_garage(name: str, new_name: str) -> None:
    """Call a garage something else, with everything in it. Within 'changing_garages'."""
    require_garage(name)
    if name == DEFAULT_GARAGE:
        raise GarageError("The garage 'default' is always there, and cannot be renamed")
    problem = name_problem(new_name)
    if problem:
        raise GarageError(problem)
    if new_name == name:
        return
    _refuse_taken(new_name, but=name)
    os.rename(garage_dir(name), garage_dir(new_name))


def remove_garage(name: str, holding: bool = False) -> None:
    """Remove a garage, and with 'holding' one that has tools or choices in it. Within 'changing_garages'.

    Raises:
        GarageError: it is 'default', it is not there, or it holds something and 'holding' was not said.
    """
    if name == DEFAULT_GARAGE:
        raise GarageError("The garage 'default' is always there, and cannot be removed")
    require_garage(name)
    about = garage_info(name)
    if (about["tools"] or about["choices"]) and not holding:
        raise GarageError(
            "The garage '%s' holds %d tool%s and the Build vs Buy choices of %d object%s"
            % (
                name,
                about["tools"],
                "" if about["tools"] == 1 else "s",
                about["choices"],
                "" if about["choices"] == 1 else "s",
            )
        )
    path = garage_dir(name)
    if os.path.islink(path):
        # Somebody keeps it elsewhere. What is taken away is its being a garage here.
        os.remove(path)
    else:
        shutil.rmtree(path)


def tools_path(garage: str = DEFAULT_GARAGE) -> str:
    return os.path.join(garage_dir(garage), _TOOLS)


def load_tools(garage: str = DEFAULT_GARAGE) -> list:
    """The tools of a garage, as '{"object", "type", "default"}', in the order they were added.

    What does not read as a tool is passed over, and so is a second default of
    one type: whoever asks which printer to use gets one answer, or none.
    """
    try:
        with open(tools_path(garage), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    entries = data.get("tools") if isinstance(data, dict) else None
    found: list = []
    seen = set()
    defaults = set()
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        name, kind = entry.get("object"), entry.get("type")
        if not isinstance(name, str) or not name or not isinstance(kind, str) or not kind or name in seen:
            continue
        seen.add(name)
        default = entry.get("default") is True and kind not in defaults
        if default:
            defaults.add(kind)
        found.append({"object": name, "type": kind, "default": default})
    return found


@contextlib.contextmanager
def changing_tools(garage: str = DEFAULT_GARAGE):
    """Hold a garage's list of tools for the body, which reads it, changes it and saves it."""
    from filelock import FileLock

    os.makedirs(garage_dir(garage), exist_ok=True)
    with FileLock(os.path.join(garage_dir(garage), ".tools.lock"), timeout=LOCK_TIMEOUT):
        yield


def save_tools(tools: list, garage: str = DEFAULT_GARAGE) -> str:
    """Save a garage's tools, and say where they went. Within 'changing_tools'."""
    path = tools_path(garage)
    _write(
        path,
        {
            "tools": [
                {"object": tool["object"], "type": tool["type"], "default": bool(tool["default"])} for tool in tools
            ]
        },
    )
    return path


def with_tool(tools: list, name: str, kind: str, default: Optional[bool] = None) -> list:
    """'tools' with the object 'name' among them, a tool of type 'kind': added at the end, or updated where it is.

    'default' marks it as the one of its type, and the one that was no longer
    is; False marks it as not; None leaves an old one as it was and makes a new
    one the default of its type where there is none -- the first printer of a
    garage is the one that is printed on.
    """
    found = [dict(tool) for tool in tools]
    entry = next((tool for tool in found if tool["object"] == name), None)
    if entry is None:
        entry = {"object": name, "type": kind, "default": False}
        found.append(entry)
        if default is None:
            default = default_tool(tools, kind) is None
    elif entry["type"] != kind:
        # Another tool than it was. The default of what it is now is not decided by what it was.
        entry["type"] = kind
        entry["default"] = False
    if default is not None:
        if default:
            for tool in found:
                if tool["type"] == kind:
                    tool["default"] = False
        entry["default"] = bool(default)
    return found


def default_tool(tools: list, kind: str) -> Optional[str]:
    """The object that is the default tool of type 'kind' in 'tools', or None."""
    return next((tool["object"] for tool in tools if tool["type"] == kind and tool["default"]), None)


def default_tools(garage: str = DEFAULT_GARAGE) -> dict:
    """The default tool of each type a garage has one of, as {type: object}.

    What a client sends with a request about how something is made ('tools'),
    beside its Build vs Buy choices ('bvb'), for the reason it sends those: the
    daemon keeps neither.
    """
    return {tool["type"]: tool["object"] for tool in load_tools(garage) if tool["default"]}


def workshop(garage: Optional[str] = None) -> dict:
    """What a request about how something is made is sent of this client's garage: '{"bvb": ..., "tools": ...}'.

    Of 'garage', or of the current one. A garage that is not there is said to
    be, rather than read as one that is empty: somebody named it.

    Raises:
        GarageError: there is no such garage.
    """
    garage = require_garage(current() if garage is None else garage)
    return {"bvb": load_all_bvb(garage), "tools": default_tools(garage)}


def bvb_dir(garage: str = DEFAULT_GARAGE, state_dir: Optional[str] = None) -> str:
    return os.path.join(garage_dir(garage, state_dir), "bvb")


def escape(name: str) -> str:
    """A file name standing for an object name, and for no other."""
    return urllib.parse.quote(name, safe="")


def bvb_path(object_name: str, garage: str = DEFAULT_GARAGE) -> str:
    return os.path.join(bvb_dir(garage), escape(object_name) + ".json")


def _clean(choices) -> dict:
    """Only what reads as a choice: a name, and 'build' or 'buy'."""
    if not isinstance(choices, dict):
        return {}
    return {str(name): value for name, value in choices.items() if value in CHOICES}


def load_bvb(object_name: str, garage: str = DEFAULT_GARAGE) -> dict:
    """The Build vs Buy choices saved for an object, or {} when there are none.

    A file that cannot be read or parsed is the same as none: these are
    preferences, and the defaults they override are always a valid answer.
    """
    try:
        with open(bvb_path(object_name, garage), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return _clean(data.get("choices") if isinstance(data, dict) else None)


def load_all_bvb(garage: str = DEFAULT_GARAGE) -> dict:
    """Every object's saved choices, as {object name: choices}.

    For a client that does not know the fully qualified name of the object it
    is asking about -- the CLI is handed whatever the user typed, and only the
    daemon resolves that against a package -- so it sends them all and lets the
    daemon pick. They are a few hundred bytes each. The name is read from the
    file rather than unescaped from its name, because the file says it.
    """
    found = {}
    try:
        entries = os.listdir(bvb_dir(garage))
    except OSError:
        return found
    for entry in sorted(entries):
        if not entry.endswith(".json"):
            continue
        try:
            with open(os.path.join(bvb_dir(garage), entry), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("object"), str):
            found[data["object"]] = _clean(data.get("choices"))
    return found


@contextlib.contextmanager
def changing_bvb(garage: str = DEFAULT_GARAGE):
    """Hold the choices for the body, which reads them, changes them and saves them.

    Two commands at once would otherwise both read a file as it was, and the
    one that saves last would undo the other with nothing said. TimeoutError
    when another change does not finish in time. The IDE takes no lock: it
    writes on a click, what it has on the screen.
    """
    # Imported here, as elsewhere on the client: most commands only read.
    from filelock import FileLock

    os.makedirs(bvb_dir(garage), exist_ok=True)
    with FileLock(os.path.join(bvb_dir(garage), ".lock"), timeout=LOCK_TIMEOUT):
        yield


def save_bvb(object_name: str, choices: dict, garage: str = DEFAULT_GARAGE) -> str:
    """Save an object's Build vs Buy choices, and say where they went.

    One that changes what is there reads and saves within 'changing_bvb'.
    """
    path = bvb_path(object_name, garage)
    _write(path, {"object": object_name, "choices": _clean(choices)})
    return path
