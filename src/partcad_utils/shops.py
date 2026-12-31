#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a user decided about building an object, and what they build it with, kept on their own machine.

A "shop" is a workshop of the user's: what they have chosen to make themselves
and what they will buy, and the tools they make it with. It holds three things.

The Build vs Buy choice of every line item of an object (see
`partcad.build_plan`), one file per object browsed:

    <internalStateDir>/shops/<shop>/bvb/<escaped object name>.json
    {"object": "//pkg:name", "choices": {"//pkg:part": "build", ...}}

And the tools there are, each a part or an assembly that says what kind of tool
it is ('tool:', see `partcad_utils.tool_kinds`), at most one of each type marked
as the one that is used where nothing says otherwise:

    <internalStateDir>/shops/<shop>/tools.json
    {"tools": [{"object": "//pkg:mk4", "type": "3d-printer", "default": true}, ...]}

And the quotes it has asked suppliers for, one file each, until they run out
(see `partcad_utils.quotes`):

    <internalStateDir>/shops/<shop>/quotes/<request id>.json

The type of a tool is the object's to say. It is kept beside its name so that a client can
list the tools, and say which is the default driver, without a daemon: it is
what the object said when it was added, or updated ('pc manuf tools update').

A shop has two names. Its **alias** is what everything refers to it by -- the
command line, the configuration, the directory above -- and is plain enough to be
a directory's name anywhere. Its **name** is for people to read, in whatever words
they like, and nothing looks a shop up by it:

    <internalStateDir>/shops/<shop>/shop.json
    {"name": "The lab downstairs", "desc": "Two printers and a laser"}

There is always a shop whose alias is 'default', called "My garage" until it is
given another name. It cannot be removed, and its alias stays. 'pc manuf shops'
makes others. Which of them the commands that build something read is the 'shop'
option of the user configuration ('PC_SHOP'), 'default' unless it says otherwise
('current').

The directory was called 'garage' before there were shops, and held the choices
of the default one: 'shops_root' gives it its new name the first time anything
looks, and so does the editor extension.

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
TypeScript ('ide/vscode/src/common/shops.ts'), and a copy that drifts is a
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
import unicodedata
import urllib.parse
from typing import Optional

# The alias of the shop everybody has. It is there whether or not anything was ever
# kept in it, and is never removed or given another alias. ('user_config' says the
# same word, and a test holds the two together: this module does not import that
# one for it.)
DEFAULT_SHOP = "default"
# What it is called until somebody calls it something else.
DEFAULT_SHOP_NAME = "My garage"

BUILD = "build"
BUY = "buy"
CHOICES = (BUILD, BUY)

# How long a change of the choices waits for another one to finish. Each holds
# the lock for one read and one write of a file.
LOCK_TIMEOUT = 10

# An alias is a directory's name, on every system there is: letters, digits,
# '.', '_' and '-', starting with a letter or a digit and not ending with a '.'.
# The IDE has the same rule ('ide/vscode/src/common/shops.ts').
_ALIAS = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9_-])?")
_MAX_ALIAS = 64
# What Windows gives to devices, with any extension.
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", re.IGNORECASE)
# A name is one line of any words: what a list has room for.
_MAX_NAME = 80

# What a shop says about itself, where it says anything.
_ABOUT = "shop.json"
_TOOLS = "tools.json"

_ROOT = "shops"
# What that directory was called while there was only the one shop.
_FORMER_ROOT = "garage"


class ShopError(ValueError):
    """What was asked of the shops cannot be done, as the sentence that says why."""


def shops_root(state_dir: Optional[str] = None) -> str:
    """Where every shop of a state directory lives: '<state dir>/shops'.

    ``state_dir`` defaults to the one this process resolved -- the command
    line's ``--internal-state-dir``, ``PC_INTERNAL_STATE_DIR``, the
    configuration file, then '~/.partcad' -- which is what every client means.

    A directory by the former name is given this one here. Where that cannot be
    done -- it is somebody else's, or a file in it is open on Windows -- it is
    read and written where it is: what matters is that nothing is lost sight of.
    """
    if state_dir is None:
        from .user_config import user_config

        state_dir = user_config.internal_state_dir
    root = os.path.join(state_dir, _ROOT)
    former = os.path.join(state_dir, _FORMER_ROOT)
    if not os.path.lexists(root) and os.path.isdir(former):
        try:
            os.rename(former, root)
        except OSError:
            # Unless another process has just done it.
            return root if os.path.isdir(root) else former
    return root


def alias_problem(alias) -> Optional[str]:
    """Why 'alias' cannot be a shop's, or None where it can."""
    if not isinstance(alias, str) or not alias:
        return "a shop has an alias"
    if not _ALIAS.fullmatch(alias) or _RESERVED.fullmatch(alias):
        return (
            "'%s' cannot be the alias of a shop: write up to %d letters, digits, '.', '_' and '-', "
            "starting with a letter or a digit" % (alias, _MAX_ALIAS)
        )
    return None


def alias_for(name: str) -> str:
    """An alias made of a name -- 'The lab, downstairs' is 'the-lab-downstairs' -- or '' where it has nothing to go by.

    The IDE offers the same one ('aliasFor' in 'ide/vscode/src/common/shops.ts').
    """
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    alias = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:_MAX_ALIAS].rstrip("-")
    return "" if alias_problem(alias) else alias


def name_problem(name) -> Optional[str]:
    """Why 'name' cannot be what a shop is called, or None where it can."""
    if not isinstance(name, str) or not name.strip():
        return "a shop has a name"
    if len(name) > _MAX_NAME or not name.isprintable():
        return "a shop's name is one line of up to %d characters" % _MAX_NAME
    return None


def current() -> str:
    """The alias of the shop the commands that build something read: the 'shop' option of this client's configuration.

    Raises:
        ShopError: it is not an alias a shop can have.
    """
    from .user_config import user_config

    alias = str(user_config.shop or DEFAULT_SHOP)
    problem = alias_problem(alias)
    if problem:
        raise ShopError("The 'shop' option of the user configuration: %s" % problem)
    return alias


def shop_dir(shop: str = DEFAULT_SHOP, state_dir: Optional[str] = None) -> str:
    """A shop's directory, by its alias.

    Raises:
        ShopError: no shop can have that alias, and the path would not be one of a shop.
    """
    problem = alias_problem(shop)
    if problem:
        raise ShopError(problem)
    return os.path.join(shops_root(state_dir), shop)


def list_shops(state_dir: Optional[str] = None) -> list:
    """The alias of every shop of the state directory: 'default' first, whether or not it holds anything."""
    root = shops_root(state_dir)
    try:
        entries = sorted(os.listdir(root), key=lambda alias: (alias.lower(), alias))
    except OSError:
        entries = []
    found = [
        alias
        for alias in entries
        if alias != DEFAULT_SHOP and alias_problem(alias) is None and os.path.isdir(os.path.join(root, alias))
    ]
    return [DEFAULT_SHOP] + found


def shop_exists(shop: str, state_dir: Optional[str] = None) -> bool:
    return shop in list_shops(state_dir)


def require_shop(shop: str, state_dir: Optional[str] = None) -> str:
    """'shop', an alias, which is there.

    Raises:
        ShopError: it is not, and the sentence says which are.
    """
    problem = alias_problem(shop)
    if problem:
        raise ShopError(problem)
    aliases = list_shops(state_dir)
    if shop not in aliases:
        raise ShopError(
            "There is no shop '%s': there %s %s. 'pc manuf shops add %s' makes it"
            % (shop, "is" if len(aliases) == 1 else "are", ", ".join("'%s'" % alias for alias in aliases), shop)
        )
    return shop


def _about(shop: str) -> dict:
    """What a shop's own file says of it: 'name' and 'desc', each only where it says one."""
    try:
        with open(os.path.join(shop_dir(shop), _ABOUT), encoding="utf-8") as f:
            about = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(about, dict):
        return {}
    said = {}
    if name_problem(about.get("name")) is None:
        said["name"] = about["name"].strip()
    if isinstance(about.get("desc"), str) and about["desc"]:
        said["desc"] = about["desc"]
    return said


def shop_name(shop: str) -> str:
    """What a shop is called, for people to read: its alias, where nobody called it anything."""
    return _about(shop).get("name") or (DEFAULT_SHOP_NAME if shop == DEFAULT_SHOP else shop)


def label(shop: str) -> str:
    """A shop as a sentence names it: 'My garage' (default), or 'lab' where that is all it is called."""
    name = shop_name(shop)
    return "'%s'" % name if name == shop else "'%s' (%s)" % (name, shop)


def shop_info(shop: str) -> dict:
    """What there is to say of a shop: its alias, its name, its description, and how much it holds."""
    from . import quotes  # Which is about shops, and so imports this.

    return {
        "alias": shop,
        "name": shop_name(shop),
        "desc": _about(shop).get("desc"),
        "tools": len(load_tools(shop)),
        "choices": sum(1 for choices in load_all_bvb(shop).values() if choices),
        "quotes": len(quotes.load_quotes(shop)),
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
def changing_shops():
    """Hold the list of shops for the body, which adds, renames or removes one."""
    from filelock import FileLock

    os.makedirs(shops_root(), exist_ok=True)
    with FileLock(os.path.join(shops_root(), ".lock"), timeout=LOCK_TIMEOUT):
        yield


def _refuse_taken(alias: str, but: Optional[str] = None) -> None:
    # One directory to a file system that does not tell the case of a letter,
    # so one alias everywhere: a state directory may be shared.
    for taken in list_shops():
        if taken.lower() == alias.lower() and taken != but:
            raise ShopError("There is a shop '%s' already" % taken)


def add_shop(alias: str, name: Optional[str] = None, desc: Optional[str] = None) -> None:
    """Make an empty shop. Within 'changing_shops'."""
    problem = alias_problem(alias)
    if problem:
        # What was typed is as likely what they call it.
        better = alias_for(alias) if isinstance(alias, str) else ""
        raise ShopError("%s, as in '%s'" % (problem, better) if better else problem)
    if name:
        problem = name_problem(name)
        if problem:
            raise ShopError(problem)
    _refuse_taken(alias)
    os.makedirs(shop_dir(alias), exist_ok=True)
    describe_shop(alias, name=name, desc=desc)


def describe_shop(shop: str, name: Optional[str] = None, desc: Optional[str] = None) -> None:
    """Say what a shop is called, and what it is. None leaves what was said; '' takes it away.

    Raises:
        ShopError: no shop can be called that.
    """
    if name:
        problem = name_problem(name)
        if problem:
            raise ShopError(problem)
        name = name.strip()
    about = _about(shop)
    for key, value in (("name", name), ("desc", desc)):
        if value:
            about[key] = value
        elif value is not None:
            about.pop(key, None)
    path = os.path.join(shop_dir(shop), _ABOUT)
    if about:
        _write(path, about)
    elif os.path.exists(path):
        os.remove(path)


def change_alias(shop: str, alias: str) -> None:
    """Refer to a shop by another alias, with everything in it. Within 'changing_shops'."""
    require_shop(shop)
    if shop == DEFAULT_SHOP:
        raise ShopError("The shop 'default' is always there, and its alias stays: '--name' says what it is called")
    problem = alias_problem(alias)
    if problem:
        raise ShopError(problem)
    if alias == shop:
        return
    _refuse_taken(alias, but=shop)
    os.rename(shop_dir(shop), shop_dir(alias))


def remove_shop(shop: str, holding: bool = False) -> None:
    """Remove a shop, and with 'holding' one that has tools or choices in it. Within 'changing_shops'.

    Raises:
        ShopError: it is 'default', it is not there, or it holds something and 'holding' was not said.
    """
    if shop == DEFAULT_SHOP:
        raise ShopError("The shop 'default' is always there, and cannot be removed")
    require_shop(shop)
    about = shop_info(shop)
    if (about["tools"] or about["choices"] or about["quotes"]) and not holding:
        raise ShopError(
            "The shop %s holds %d tool%s%s and the Build vs Buy choices of %d object%s"
            % (
                label(shop),
                about["tools"],
                "" if about["tools"] == 1 else "s",
                ", %d quote%s" % (about["quotes"], "" if about["quotes"] == 1 else "s") if about["quotes"] else "",
                about["choices"],
                "" if about["choices"] == 1 else "s",
            )
        )
    path = shop_dir(shop)
    if os.path.islink(path):
        # Somebody keeps it elsewhere. What is taken away is its being a shop here.
        os.remove(path)
    else:
        shutil.rmtree(path)


def tools_path(shop: str = DEFAULT_SHOP) -> str:
    return os.path.join(shop_dir(shop), _TOOLS)


def load_tools(shop: str = DEFAULT_SHOP) -> list:
    """The tools of a shop, as '{"object", "type", "default"}', in the order they were added.

    What does not read as a tool is passed over, and so is a second default of
    one type: whoever asks which driver to use gets one answer, or none.
    """
    try:
        return _tools_in(tools_path(shop))
    except (OSError, ValueError):
        return []


def _tools_in(path: str) -> list:
    """The tools a file lists. Raises 'OSError' or 'ValueError' where it is no list of tools."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    entries = data.get("tools", []) if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ValueError("it does not have a list of 'tools'")
    found: list = []
    seen = set()
    defaults = set()
    for entry in entries:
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
def changing_tools(shop: str = DEFAULT_SHOP):
    """Hold a shop's list of tools for the body, which is given it, changes it and saves it.

    Raises:
        ShopError: there is a list and it cannot be read. 'load_tools' takes it
            for one with no tools, and saving that would be the end of the tools
            in it: whoever broke the file by hand can still mend it.
    """
    from filelock import FileLock

    os.makedirs(shop_dir(shop), exist_ok=True)
    with FileLock(os.path.join(shop_dir(shop), ".tools.lock"), timeout=LOCK_TIMEOUT):
        path = tools_path(shop)
        try:
            tools = _tools_in(path)
        except FileNotFoundError:
            tools = []
        except (OSError, ValueError) as e:
            raise ShopError(
                "The tools of the shop %s cannot be read, and are left as they are. Mend '%s', or remove it: %s"
                % (label(shop), path, e)
            ) from e
        yield tools


def save_tools(tools: list, shop: str = DEFAULT_SHOP) -> str:
    """Save a shop's tools, and say where they went. Within 'changing_tools'."""
    path = tools_path(shop)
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
    one the default of its type where there is none -- the first driver of a
    shop is the one that things are driven with.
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


def default_tools(shop: str = DEFAULT_SHOP) -> dict:
    """The default tool of each type a shop has one of, as {type: object}.

    What a client sends with a request about how something is made ('tools'),
    beside its Build vs Buy choices ('bvb'), for the reason it sends those: the
    daemon keeps neither.
    """
    return {tool["type"]: tool["object"] for tool in load_tools(shop) if tool["default"]}


def workshop(shop: Optional[str] = None) -> dict:
    """What a request about how something is made is sent of this client's shop: '{"bvb": ..., "tools": ...}'.

    Of 'shop', or of the current one. A shop that is not there is said to
    be, rather than read as one that is empty: somebody named it.

    Raises:
        ShopError: there is no such shop.
    """
    shop = require_shop(current() if shop is None else shop)
    return {"bvb": load_all_bvb(shop), "tools": default_tools(shop)}


def bvb_dir(shop: str = DEFAULT_SHOP, state_dir: Optional[str] = None) -> str:
    return os.path.join(shop_dir(shop, state_dir), "bvb")


def escape(name: str) -> str:
    """A file name standing for an object name, and for no other."""
    return urllib.parse.quote(name, safe="")


def bvb_path(object_name: str, shop: str = DEFAULT_SHOP) -> str:
    return os.path.join(bvb_dir(shop), escape(object_name) + ".json")


def _clean(choices) -> dict:
    """Only what reads as a choice: a name, and 'build' or 'buy'."""
    if not isinstance(choices, dict):
        return {}
    return {str(name): value for name, value in choices.items() if value in CHOICES}


def load_bvb(object_name: str, shop: str = DEFAULT_SHOP) -> dict:
    """The Build vs Buy choices saved for an object, or {} when there are none.

    A file that cannot be read or parsed is the same as none: these are
    preferences, and the defaults they override are always a valid answer.
    """
    try:
        with open(bvb_path(object_name, shop), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return _clean(data.get("choices") if isinstance(data, dict) else None)


def load_all_bvb(shop: str = DEFAULT_SHOP) -> dict:
    """Every object's saved choices, as {object name: choices}.

    For a client that does not know the fully qualified name of the object it
    is asking about -- the CLI is handed whatever the user typed, and only the
    daemon resolves that against a package -- so it sends them all and lets the
    daemon pick. They are a few hundred bytes each. The name is read from the
    file rather than unescaped from its name, because the file says it.
    """
    found = {}
    try:
        entries = os.listdir(bvb_dir(shop))
    except OSError:
        return found
    for entry in sorted(entries):
        if not entry.endswith(".json"):
            continue
        try:
            with open(os.path.join(bvb_dir(shop), entry), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("object"), str):
            found[data["object"]] = _clean(data.get("choices"))
    return found


@contextlib.contextmanager
def changing_bvb(shop: str = DEFAULT_SHOP):
    """Hold the choices for the body, which reads them, changes them and saves them.

    Two commands at once would otherwise both read a file as it was, and the
    one that saves last would undo the other with nothing said. TimeoutError
    when another change does not finish in time. The IDE takes no lock: it
    writes on a click, what it has on the screen.
    """
    # Imported here, as elsewhere on the client: most commands only read.
    from filelock import FileLock

    os.makedirs(bvb_dir(shop), exist_ok=True)
    with FileLock(os.path.join(bvb_dir(shop), ".lock"), timeout=LOCK_TIMEOUT):
        yield


def save_bvb(object_name: str, choices: dict, shop: str = DEFAULT_SHOP) -> str:
    """Save an object's Build vs Buy choices, and say where they went.

    One that changes what is there reads and saves within 'changing_bvb'.
    """
    path = bvb_path(object_name, shop)
    _write(path, {"object": object_name, "choices": _clean(choices)})
    return path
