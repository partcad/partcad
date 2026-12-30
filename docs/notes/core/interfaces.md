# Interfaces, ports and parameters

Where the ports of an object are, what an interface inherits, and what a parameter or a `%...%` expression means. A note of [src/partcad/AGENTS.md](../../../src/partcad/AGENTS.md).

- **Where an object's ports are, and who has one** (`./src/partcad/shape_ports.py`,
  `./src/partcad/assembly_ports.py`): one answer, for every caller that asks. `shape_ports.own_ports()` is the
  per-object enumeration (a lookup: what `implements:` already placed, plus what a `map:` externalized),
  `ports_async()` adds the optional walk through an assembly's children, and `interface_index()` answers the
  same fact from the other side — which objects of a package implement an interface, for `pc search
  --interface`. All of it is plain arithmetic on `geom.Location` plus what the declarations say, so the core
  stays free of OCP, and all of it is lazy: nothing is computed while a package loads, because `pc list` does
  not ask. The index in particular is built from the *declarations* (`implements:` keys and the interfaces a
  `map:` names), so finding every part with an M3 hole does not instantiate a package.

  **An assembly is taken at its word.** Its ports are the ones it externalizes, and what is inside it is its
  own business — the same boundary `pc info`, the viewer, a `connect:` and `pc search` all see.
  `ports_async(deep=True)` (`pc render --with-internals`) is the one caller that looks inside anyway, plus
  `cae.py`, whose boundary conditions are applied to a face of one of the parts.

- **`map:`** (`./src/partcad/assembly_ports.py`): what an assembly externalizes of what it is made of. Two
  elements are a node and one of its ports, three are a node, an interface it implements and the instance of
  it — by ASSY *node* name, because an assembly places the same part six times. A mapped interface instance
  becomes an ordinary `InterfaceInherits` and goes through `Interface.adopt_inherit()`, the same method
  `implements:` goes through, so the port naming, the inherited freedom of movement and the ancestor walk
  happen once rather than twice. Resolution needs the assembly's tree rather than its declaration, so it is
  asynchronous (`shape_ports.prepare_async()`, a no-op for everything that declares no `map:`) and every
  reader of an object's ports calls it first. It runs *before* `ports:` and `implements:` are read, which is
  what lets an `implements:` instance sit at a mapped port (`port:` on the instance).

- **A parameter's `default` is what its package declares; its `value` is what the object is built with**
  (`partcad_utils.parameters`: `VALUE`, `parameter_value`, `as_declared`, `as_built`). `normalize_parameters`
  starts `value` at the default, and everything that gives a parameter another value sets `value` and leaves
  `default` alone: a reference (`apply_parameter_values`, which `;width=20` and an enrich's `with:` go through),
  the plugin enrich's `with:`, the package's value of a shared parameter (`shared_parameters`), and the user's
  overrides (`apply_user_parameter_overrides`). Each of those used to write over `default`, so what an object
  was checked against (a requirement on a `default`), written back into its package (`pc convert`) or copied
  from (`pc copy`) was whatever this process last built it with -- an override from one user's
  `~/.partcad/config.yaml` among them. So read a value with `parameter_value` (it falls back to `default` for a
  declaration made in code and never normalized), never `["default"]`; read `default` only where the
  declaration is meant (the bounds and the `enum` it is checked against, the README `pc` generates, a
  requirement). `value` is never written in `partcad.yaml` (the schema has no such key): the writers drop it
  (`as_declared`, in `set_part_config`/`set_sketch_config` and `serialize.declaration`, which makes an
  instance's values the copy's defaults), and a shape is keyed on `as_built`, which puts each value where the
  default was -- the key a shape had before there was a `value`, and one that `bracket;width=20` shares with a
  `bracket` declared to default to 20.

- **Parametric interfaces and ports** (`../partcad_utils/expr.py`, `interface_config.py`, `interface.py`,
  `Project.get_interface`): an interface is parametrized the way a part or a sketch is —
  `m-thru;size=4,depth=3` names an instance, `Project.get_interface` builds it from the declaration as a
  template, and the shared `parse_parameterized_name`/`format_parameterized_name`/`apply_parameter_values`
  are what read the suffix, so there is one answer to what `;size=4` means. Three things about it are
  load-bearing:

  **One `parameters:` section holds two kinds, told apart by content.** It has meant the freedom of
  movement a made connection keeps (`InterfaceParameter`) since interfaces existed, and it now also holds
  the construction values a reference sets — because "the same way as for a part" is the point of the
  feature. The split is `interface_config.is_movement_parameter`, and it is safe because the two
  vocabularies do not overlap: a movement parameter is one of the six predefined names, a `[min, max,
  default]` list, or states `min`/`max`/`dir` or `type: move`/`turn`. A construction parameter may state
  `min`/`max` too, now that every numeric parameter may be bounded (`partcad_utils.parameters.value_problem`,
  which also holds every value to a declared `enum`),
  and what tells it apart is that it states the type of a value (`type: float`), which a movement parameter
  never does -- so an interface's bounded construction parameter has to state its `type`, and the schema's
  `if` says the same. Every movement parameter the schema has ever accepted is caught — a custom name is *required* to
  state its `dir` — so nothing written before this changes meaning. `WithPorts` overrides both accessors:
  for a shape that section has only ever meant construction values, so none of it is movement.

  **The name is canonicalized before anything is looked up under it.** An interface's full name is what a
  mating is registered under, so `m-thru;size=4` and `m-thru;size=4.0` being two objects would be two
  halves of a connection that never find each other. `canonical_parameter_values` puts every value through
  the type it is declared as and formats it back the way `expr.format_value` writes one — which is also how
  an expression that produced it spelled it.

  **An inherited instance may restate its boundary** (`sketch:` beside the instance, read by
  `InterfaceInherits` and applied in `Interface.instantiate`). The same opening drawn differently: a slotted
  hole *is* a through hole — it inherits one, so it mates as one and keeps its port where the plain hole would
  have been — and what tells them apart is the outline and the freedom of movement. Without it a slotted hole
  is what it used to be in `//pub/std/metric/m`: an orphan with no parents, no compatibility and no mate.
  **Only an interface restates one.** The same class reads a part's or an assembly's `implements:`, and there
  `sketch:` is an error and is ignored: the outline is part of what the interface is, declared beside the
  freedom of movement that goes with it, and a part restating it could draw a slot on a through hole with no
  room to slide. A part with a slotted hole implements `m-thru-slotted`; one whose outline depends on its own
  parameters implements an interface parametrized by them (`nail-head;d=%head_d%`). The schema says the same
  with two pairs of definitions, `inherited-instances` and `implemented-instances`, identical but for that key
  (refused with a description saying what to implement instead, which `assy_lint` reports as the message).
  Keep the two in step: they once drifted apart the other way, and `implements:` refused the unnamed instance
  `""` that the loader reads, so a part that loaded failed its own `pc lint`.

  **`alias:` is what keeps a published name working.** It is spelled as inheriting exactly one interface,
  once, unnamed, at the origin — which is the shape of inheritance that leaves the ports named as the
  target names them and marks the interface a drop-in for it — plus `_adopt_alias_target()` for the handful
  of things an interface states rather than derives. `//pub/std/metric/m` is the reason it exists: eleven
  thousand enumerated names became aliases of nine parametric interfaces, with identical ports.

  Two things had to be fixed for any of it to mean anything, and both change what an *existing* package
  does — visibly, and for the better:

  * **An interface's own freedom of movement now wins over the inherited one.** The inherited declaration
    used to overwrite it, so a child could say nothing about the freedom it was given — which is what a
    slotted hole is entirely made of (it narrows `moveX` to the length of the slot). `//pub/std/metric/m`
    has always declared `moveZ: {max: length - 2}` on every `mN-screw-L`, and it had never taken effect:
    425 of its interfaces gain the movement they were written to have. Fifty of them gain a range that runs
    *backwards*, because `length - 2` is -1 for the 1mm screws its own lists name — `_check_movement_range`
    reports those and reads them as no movement, which is what they silently were before. Do not remove
    that check on the grounds that the package should be fixed instead: a bound may be an expression now,
    so the next package can write one that inverts too.
  * **`compatible_with` closes over the ancestors.** It used to be accumulated while inheriting, but
    inheriting only *creates* the parent — instantiating it is what fills in what it is in turn compatible
    with, and that had not happened yet — so the chain stopped at the first parent and an `m4-thru-3` never
    reached `m4-opening`. It is a lazy property now, and fifty of that package's interfaces reach one level
    further up than they used to. Nothing loses an entry.

  `expr.py` is the `%...%` syntax, generalized from the one `Interface.instantiate` used for inherited
  interface names. It is not Jinja2 and cannot be: `partcad.yaml` is rendered as a Jinja2 template before it
  is parsed, which is one step before the instance being asked for exists. Expressions are resolved only in
  the sections named in `Interface.EXPRESSION_SECTIONS` (`WithPorts` narrows it to `ports` and `implements`),
  because `%` is an ordinary character in a URL and in prose, and only for an object that declares
  parameters at all — a package written before this must not start reporting errors about a percent sign it
  has always had.

  The evaluator lives in `partcad_utils` (`partcad.expr` is that module, aliased in `__init__.py`), and so does
  the table of where each kind of declaration has its expressions worked out (`partcad_utils.expression_sites`,
  which those two tuples are): `pc lint` works out every expression there with the object's default
  parameters, in a client as well as on the daemon, and reports one that fails where it is written
  (`assy_lint.check_expressions`). A new place that resolves expressions -- a factory reading a field
  through `expr.resolve` -- goes into that table too, or `pc lint` goes on saying nothing about it, and
  `tests/partcad/unit/test_expression_sites.py` holds the fields the factories read to it.

  **What an expression may do is a whitelist over the syntax tree, and it is wider than arithmetic.** The
  form it replaced was an unrestricted `eval`, and one published package uses it as one:
  `//pub/std/metric/cqwarehouse` names its screw interface `%size:value[1:value.index('-')]%`, reading
  "M4-0.7" as 4. So `_ALLOWED_NODES` admits indexing and attribute access, and `SAFE_ATTRIBUTES` is what
  makes the second of those safe — emptying `__builtins__` stops nothing on its own, since
  `().__class__.__base__.__subclasses__()` walks from any literal to every class in the interpreter, and the
  defence is that no name on that list leads anywhere. `format` is off it deliberately: `"{0.__class__}"
  .format(x)` traverses attributes by name at run time, which is the whole of what the list prevents. Adding
  a name to it is a decision about what a package may run at *load* time, not a convenience.

  The table functions in `SAFE_NAMES` (`clamp`, `lerp`, `interpolate`, `pick`, `color_mix`,
  `interpolate_color`) are ordinary Python in `expr.py`, and each checks what it is handed before using it --
  numbers where a number belongs, stops strictly increasing, one value per stop -- because they are called with
  whatever a declaration wrote, and an error has to say what is wrong with the table. `NUMERIC_FUNCTIONS` lists
  the ones that answer a number whatever they are given, and `_is_numeric` treats `pick` as one only when its
  values are written out as numbers: the multiplication check is what keeps `'x' * 10**9` from allocating, and
  `pick` from a list of text would be that.
