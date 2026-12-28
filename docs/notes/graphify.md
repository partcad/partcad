# Graphify: looking code up in a graph

[Graphify](https://github.com/Graphify-Labs/graphify) parses the checkout into a graph of what defines, imports and
calls what, which a coding agent queries instead of reading files. The commands to use are in
[AGENTS.md](../../AGENTS.md); this is what they get wrong in this repository, and why it is set up the way it is. The
figures are for version 0.9.137, the one `dev-tools/setup-graphify.sh` pins.

## Setting it up

The dev container installs it as it is created, and `dev-tools/setup-native.sh` as its last install. By hand, to upgrade it
or after either of them could not:

```bash
./dev-tools/setup-graphify.sh
```

It takes a minute the first time. Nothing depends on it: a checkout without a graph builds, tests and commits the same,
and neither caller fails when it does. CI never runs it.

* It has a Python environment of its own (`uv tool`, or a `venv`, or `conda` in the dev container), because it needs
  Python 3.11.5 and PartCAD supports 3.10.
* `graphify-out/` is ignored by git and stays that way. `graph.json` is over 20 MB, and stale with the next edit. Upstream's
  advice to commit it is for repositories where building it costs language model calls; here it is the parser alone.
* **Nothing leaves the machine.** `extract . --code-only` and `update .` only parse. A plain `graphify extract .` also sends the
  documents to whichever language model it finds an API key for, so do not run one: `GRAPHIFY_BACKEND=none` turns that
  off whatever keys there are.

## Do not install its integration

`graphify install --project` and `graphify claude install` write a section into `AGENTS.md` (through the `CLAUDE.md`
symlink), a skill of 800 lines, and a hook that runs before every search and every file an agent reads.
`graphify hook install` adds git hooks that rebuild the graph in the background after every commit and checkout, and a merge
driver to `.gitattributes`. The part of all that which helps here is the section of `AGENTS.md`, written for this
repository. If one of them was run, `git diff` shows what to take back, and `graphify hook uninstall` removes the hooks.

## What it misses

How many of the calls in `src/` the graph has, counting each pair of a caller and a function it calls once, where the name
says which function is meant:

| The call | In the graph |
| --- | --- |
| `function()` | all of them |
| `self.method()` | 95% |
| `module.function()` | 75% |
| `object.method()` | 30% |

PartCAD is mostly the last row, so these are **false**, and none of them says that it might be:

* `graphify chain Context.get_project Project.get_part` says "no call path".
* `graphify affected X` lists what it has, which for `Project.get_part` is one of its seven direct callers, and for other
  methods is "No affected nodes found".
* `graphify tests X` says "no tests found" for everything, because `tests/` is not in the graph (below).

`graphify callers X` is the one to use: under what the graph has, it lists the lines `rg` found that the graph has no edge
for. Those are matches of the text, comments and other classes' methods of that name included, so read them. It
needs `rg` on `PATH`, which the script installs, and says so when it has none. It searches the tests and the examples
too, whatever `.graphifyignore` says, and prints every match: 838 lines for `Project.get_part`, 28 without those two.

Broad questions (`graphify query "how is a part rendered"`) come back as long lists sorted by how connected a name is, not
by how relevant. Ask by name.

**PartCAD packages are not in it.** It reads a `partcad.yaml` as a tree of keys, with no edge from one package to another
or from an assembly to its parts. `pc ops used-by`, `pc ops deps` and `pc ops impact` (and the MCP tools of the
same names) answer those, by the rules PartCAD itself loads packages with.

## Writing code it can follow

An `object.method()` is followed when the object is a parameter, or an attribute set from one, that has a type hint. That is
why `ctx` and `project` are hinted throughout, and a new function should do the same:

```python
if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project

def build(ctx: "Context", project: typing.Optional["Project"] = None): ...
```

* Import the class under `TYPE_CHECKING` where importing it for real would be a cycle, which it usually is.
* `typing.Optional["Project"]` is followed. `"typing.Optional[Project]"`, the whole of it in quotes, is not.
* What a function returns is not followed: after `project = ctx.get_project(name)`, calls on `project` are not in the graph.
  A hint on the variable is.
* `pyright` checks what a function does with a parameter, and what its callers pass, once the parameter has a hint. Where
  callers may pass `None` and the body does not expect it, either say `Optional` and handle it, or leave the hint out:
  some parameters have none for that reason.

**One class of a name.** A hint is followed only while a single class in the whole graph has that name, and `Project`,
`_Project` and `PROJECT` are one name to it. A second one turns off every hint that says `Project`, everywhere, with no
message. The tests have dozens of stand-ins called `_Project`, `_Context` and `_Shape`, which is the reason
`.graphifyignore` leaves `tests/` out: with them in the graph, the last row of the table above was 8%, hints or no hints.
In `src/`, do not call a class what one of PartCAD's own is called. (`_Shape` in `brep_ascii.py` already is, so a hint
that says `Shape` is followed nowhere.)
