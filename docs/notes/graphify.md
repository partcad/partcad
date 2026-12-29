# Graphify: looking code up in a graph

[Graphify](https://github.com/Graphify-Labs/graphify) parses the checkout into a graph of what defines, imports and
calls what, which a coding agent can query instead of reading files. It is optional here, and measured no cheaper than
`grep` ([below](#what-it-is-worth)). This is how to set it up and ask it, what it is worth, and what it leaves out of its answers
without saying so. The figures are for version 0.9.137, the one `dev-tools/setup-graphify.sh` pins.

## Setting it up

Nothing sets it up for you: not the dev container, not `dev-tools/setup-native.sh`, and never CI. In a checkout where you
want it, from the root of the repository:

```bash
./dev-tools/setup-graphify.sh
```

It installs the `graphify` command and [ripgrep](https://github.com/BurntSushi/ripgrep), which `graphify callers` needs,
where they are missing, and builds the graph in `graphify-out/`. That takes a minute the first time. Run it again to update
the graph, or to upgrade once the version it pins has moved. `--install` installs the command and builds nothing.

* **What it needs:** a `uv`, a Python 3.11.5 to 3.14 or a `conda` on `PATH`; the dev container has the last. It installs into
  an environment of its own, because PartCAD supports Python 3.10 and Graphify does not.
* **`graphify: command not found` after that:** the command is in `~/.local/bin`, which is not on every `PATH`, the dev
  container's included. The script says so when it is not, and which directory to add.
* **To be rid of it:** delete `graphify-out/`, and `uv tool uninstall graphifyy` or delete `~/.local/bin/graphify` and
  `~/.local/share/partcad-dev/graphify`. Nothing depends on it: a checkout without a graph builds, tests and commits the same.
* `graphify-out/` is ignored by git and stays that way. `graph.json` is over 20 MB, and stale with the next edit. Upstream's
  advice to commit it is for repositories where building it costs language model calls; here it is the parser alone.
* **Nothing leaves the machine.** `extract . --code-only` and `update .` only parse. A plain `graphify extract .` also sends the
  documents to whichever language model it finds an API key for, so do not run one: `GRAPHIFY_BACKEND=none` turns that
  off whatever keys there are.

## Asking it

```bash
graphify update . >/dev/null       # only if the code has changed since the graph was built: 10 to 30 seconds
graphify callers Project.get_sketch | grep -vE '^  (tests|examples)/'
```

`callers` is the one with something to add to `grep`: it says which function each call is in and tells `Project`'s method
from `Context`'s, then lists the text matches it could not place, which are yours to sort. Keep that `grep` on it: without
it, `Project.get_part` is 838 lines, with it 28. `def`, `callees`, `outline <file>` and `importers <file or module>` answer
too, in about as many characters as `grep` does.

There is no need to keep the graph up to date with every change. Update it before asking.

## What it is worth

In tokens, nothing that could be measured, in December 2026:

* **Lookups alone.** For 120 functions that recent commits had changed, `callers` printed 2% more than `grep` for the
  same name, in total: a little less for most names, much more for common ones (`Runtime.run`). `outline` printed 8%
  more than `grep` for `def` and `class`, over 60 files. `def` printed a third less, of what is a line or two either way.
* **Agents at work.** 24 runs of one model over five tasks, with and without the graph and the section of `AGENTS.md` that
  said to ask it. Each run's tokens are weighted as they are priced (output 5, cache writes 1.25, cache reads 0.1):

  | Task | Without | With | Asked the graph |
  | --- | --- | --- | --- |
  | Fix a small bug in the CLI | 99k | 82k | in none of 4 runs |
  | Extend what a parameter's `enum` takes | 164k | 156k | in none of 2 |
  | Follow `pc cae fea` to the solver and the cache | 217k | 217k | in both of 2 |
  | List the calls of `Project.get_sketch` | 124k | 105k | in all 4 |
  | List the calls of `Project.get_interface` | 68k | 81k | in both of 2 |

  Over the three it was asked in, that is 2% less, where two runs of the same thing differed by up to 20%. In the first two
  the graph was never asked, so whatever made the difference was not the graph. The answers were as complete with it as
  without.

Two to four runs of each is few, so a difference of a tenth either way could be hidden in that; a large one could not. What
does save is [AGENTS.md](../../AGENTS.md) and its notes being short and split by subject: the first four tasks took 23% less
than with the single long files of before, run once each.

## Do not install its integration

Never run `graphify install`, `graphify claude install` or `graphify hook install` here.
`graphify install --project` and `graphify claude install` write a section into `AGENTS.md` (through the `CLAUDE.md`
symlink), a skill of 800 lines, and a hook that runs before every search and every file an agent reads.
`graphify hook install` adds git hooks that rebuild the graph in the background after every commit and checkout, and a merge
driver to `.gitattributes`. None of that is wanted here. If one of them was run, `git diff` shows what to take back, and
`graphify hook uninstall` removes the hooks.

## What it misses

How many of the calls in `src/` the graph has, counting each pair of a caller and a function it calls once, where the name
says which function is meant:

| The call | In the graph |
| --- | --- |
| `function()` | all of them |
| `self.method()` | 95% |
| `module.function()` | 75% |
| `object.method()` | 48% |

PartCAD is mostly the last row, so these are **false**, and none of them says that it might be:

* `graphify chain Context.get_project Project.get_part` says "no call path".
* `graphify affected X` lists what it has, which is less than there is, and for many
  methods is "No affected nodes found".
* `graphify tests X` says "no tests found" for everything, because `tests/` is not in the graph (below).

Under what the graph has, `graphify callers X` lists the lines `rg` found that the graph has no edge for. Those are
matches of the text, comments and other classes' methods of that name included, so read them. It needs `rg` on `PATH`,
which the script installs, and says so when it has none. It searches the tests and the examples too, whatever
`.graphifyignore` says, and prints every match.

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
* A method the class inherits is not found on it: after `part: "Part"`, a call of what `Shape` defines is not in the graph.
  Neither is one on an attribute that a base class sets.
* `pyright` checks what a function does with a parameter, and what its callers pass, once the parameter has a hint. Where
  callers may pass `None` and the body does not expect it, either say `Optional` and handle it, or leave the hint out:
  some parameters have none for that reason.

**One class of a name.** A hint is followed only while a single class in the whole graph has that name, and `Project`,
`_Project` and `PROJECT` are one name to it. A second one turns off every hint that says `Project`, everywhere, with no
message. The tests have dozens of stand-ins called `_Project`, `_Context` and `_Shape`, which is the reason
`.graphifyignore` leaves `tests/` out: with them in the graph, the last row of the table above was 8%, hints or no hints.
In `src/`, do not call a class what one of PartCAD's own is called.
