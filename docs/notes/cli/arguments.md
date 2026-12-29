# Objects, packages and parameters on the command line

What a command does with the names it is given. A note of [src/partcad_cli/AGENTS.md](../../../src/partcad_cli/AGENTS.md).

## OBJECT, and what kind of object it is

A command takes an object by its name alone: a name is one object of its package whatever its kind
(`partcad_utils.object_names`), so the daemon looks the kind up (`operations._kind_of`). `-s`, `-i`, `-a`, `-S`
and `-w` are kept for whoever knows and would rather not pay for the lookup, and go over the wire as the
booleans they always were; `click/object_kind.py` holds the words every command describes them with, so that
they say the same thing everywhere. A command does not resolve the kind itself, for the reason it does not parse
`...` either: there are three clients of the daemon, and only the daemon has the package graph to ask.

`pc info` also takes the name of a colour, a material or a finish -- CMF declarations, which keep a namespace per
kind beside the objects'. The daemon looks for one only where no object of the package has the name, and reports
every kind that has it; `--color`, `-m`/`--material` and `--finish` say which kind it is, and are the way to a
declaration that shares its name with an object (`operations._info_kind`, `_cmf_kinds`).

## `...`: the package name that means "and everything below it"

`//pub/examples...` is that package and every package below it — the same request `-r` makes, written where
the package is named. It works on an object name too, in front of the `:`: `pc design render ...:bolt` is every bolt
from here down, and `//pub/examples...:bolt` is every bolt of that subtree whatever `-P` said. `-r` is kept
and still means what it meant; the documentation is written with `...`.

**A command does not parse it.** The package and object arguments go over the wire as the user typed them, and
`operations._request()` on the daemon reads both spellings into one answer — see "`package`, `object` and the
`...` suffix" in [the daemon's methods](../daemon/methods.md). There are three
clients of that daemon, and a syntax each of them parsed for itself is a syntax they would each get slightly
wrong. So adding the suffix to a command is a `--help` string here and, where the command has none yet, a
`recursive` branch there.

Two commands keep a `-r` that is **not** this: `pc supply find` and `pc supply quote`, where `-r` means "break
every assembly down to its parts" and has nothing to do with the package graph. Do not fold those in.

`-p`/`--param <name>=<value>` is the same kind of thing for an object's parameter values: `bolt -p length=10`
is the request `"bolt;length=10"` makes, with no `;` to quote. Every command about an *instance* of an object --
one that builds it, renders, exports, measures, checks or simulates it, or reports what it is -- takes it from
`click/parameters.py`, sends it as `params`, and the daemon writes it into the object's name (see "`params`" in
[the daemon's methods](../daemon/methods.md)) -- so a command of that kind that
gains an object argument gains `@param_option` and `**param_params(params)`, and nothing else.
`tests/partcad_cli/unit/test_param_option.py` lists the commands, and checks that `-p` means this on each: Click
lets the last of two options claiming one short flag win, silently.

**A command about the object's *declaration* is not held to that**, because nothing it does depends on the values:
it works on the one entry in `partcad.yaml`, and the files, that every instance is made from. That is `pc req add`
and `pc req remove`, which write the `requirements:` every instance shares -- a requirement that is to differ by
instance says so with `%...%`, which each instance works out with its own values when it is checked; `pc qual add`,
which declares a test the same way; `pc convert`, which rewrites the declaration; and all of `pc ops` but `pc ops hash` (whose hash is an instance's, so it takes `-p`), whose
revisions, staging, dependencies, users and impact are the declaration's (`ops._subject` drops the values from the
name it is handed). There a `-p` would only suggest an edit or an answer for one instance that the command does not
make, so such a command need not take it. Some take it all the same and ignore it -- `pc comment add|list`,
`pc ops rev list|diff`, `pc ops deps list` and `pc ops used-by` -- so that a command line written for an instance
is not refused; that is a convenience, not the rule, and one that does is tested like the others, so that `-p`
cannot come to mean something else there. Two neighbours that look like exceptions are not: `pc req list` and
`pc req test` check an instance, its constraints worked out over its values, and `pc copy` copies one, its
parameters defaulting to those values, so all three take `-p`. `pc compare` names two objects and takes `-p` for
neither, since it could not say whose values they are: each name carries its own (`'bolt;length=10'`).
