Command Line (CLI)
##################

The command line tools are the complete set of PartCAD features: everything PartCAD can do, it can do from
here, and every other interface -- the editor extension, the Desktop Application, the FreeCAD add-on, the MCP
server -- is a client of the same ``partcad-json-rpc`` service these commands talk to. Whatever one of them
can do, a command can do too.

They come from the ``partcad`` package, which carries the Python module and that service with them, and the
main tool is called ``pc``. ``partcad`` is a second name for the same program. :doc:`/installation` has the
ways to get them.

This page lists every command. Run ``pc <command> --help`` at any time to see the full, up-to-date options
for a command.

Common options, such as ``-v``/``-q`` (verbosity), ``--no-ansi`` (plain-text logs), ``--offline``,
``--threads-max``, and ``-p PATH`` (select the package), apply to every command.

``--no-ansi`` is what a script, a CI job or an AI agent passes to get text it can parse: nothing ``pc`` writes
under it carries an ANSI escape code -- not the logs, not ``--help``, not a usage error and not ``Aborted.``.
``PC_NO_ANSI=1`` says the same from the environment, and so does ``NO_COLOR`` set to any non-empty value
(`no-color.org <https://no-color.org>`_).

What ``pc`` writes to a pipe or a file is UTF-8, on every platform. Python would otherwise write it in the
locale's encoding, which on Windows is the ANSI code page (cp1252, cp1251, ...): it has no code for the banner of
``pc --help``, a check mark or most of the names a package can use, and ``pc`` used to fail on them or write them
as ``\u2192``. So ``pc --help > help.txt``, a CI job and an AI agent reading ``pc`` all get UTF-8 -- which is also
what Python itself writes from 3.15 on. A terminal is not affected: Windows' console and every UTF-8 terminal
show exactly what they did. A reader that decodes with a code page of its own, such as ``more`` and ``findstr``
in ``cmd``, shows anything outside ASCII as mojibake; switch the console to UTF-8 (``chcp 65001``, or in
PowerShell ``[Console]::OutputEncoding = [Text.Encoding]::UTF8``), or ask ``pc`` for that code page with
``PYTHONIOENCODING`` (``set PYTHONIOENCODING=cp437``; ``chcp`` says which), and it writes ``?`` for whatever the
code page lacks instead of failing.

What is piped *into* ``pc`` is read as UTF-8 the same way -- a requirement for ``pc req add --stdin``, a traceback
for ``pc system issue draft --traceback -`` -- and a byte that is not UTF-8 is refused with a message rather than
read as something else. A file saved in a code page (by an older Notepad, say) is read if ``PYTHONIOENCODING``
names it: ``set PYTHONIOENCODING=cp1252``.

When ``pc`` cannot write its output it exits with status 1, whatever the command did. A reader that stopped
reading -- ``pc list parts | head`` -- is not reported, since there is nobody left to tell; anything else, such
as a full disk, is said once on standard error.

``--devel-index`` is one of those common options, and is worth calling out. The public index (the ``pub``
dependency, published at `partcad-index <https://github.com/partcad/partcad-index>`_) lives in a repository of
its own, and a package imports it at ``main``: the branch ``pc init`` has the dependency track and pins to the
commit it is at, and the one ``pc ops deps update --all`` moves that pin to the newest commit of. That is the released state.
``--devel-index`` imports its ``devel`` branch instead — the branch that a release fast-forwards ``main`` to — so
a change staged there can be exercised before it is released. It replaces the revision a package names rather
than deferring to it, which is what it exists to do. The redirect follows the repository rather than the
dependency name, so it applies wherever the index appears in the dependency tree and leaves every other dependency
alone. The same switch is available as the ``PC_DEVEL_INDEX`` environment variable, as ``develIndex`` in the user
configuration, and as the ``partcad.develIndex`` setting of the VS Code extension. It is off by default, except
where PartCAD runs from its sources (an editable install), which is PartCAD being developed and gets the index
being developed: ``PC_DEVEL_INDEX=false`` turns it off there (see :ref:`devel-index-from-sources`).

``--force-update`` is another, and is the "force auto-update" setting. Loading a package never moves a ``git``
dependency it has downloaded before -- ``pc ops deps update --all`` does that, by rewriting the dependency's ``revision:`` (see
:ref:`pinning-dependencies`). With ``--force-update`` every load fetches every ``git`` dependency again, and one
that has ``track:`` is used at the newest commit of that branch instead of at its ``revision:``, without anything
being written down. The same switch is ``PC_FORCE_UPDATE`` in the environment, ``forceUpdate`` in the user
configuration, and the ``partcad.forceUpdate`` setting of the VS Code extension.

Every boolean ``PC_*`` variable (``PC_DEVEL_INDEX``, ``PC_FORCE_UPDATE``, ``PC_OFFLINE``, ``PC_CACHE_FILES``, the
``PC_TELEMETRY_*`` switches, …) is read the same way: ``1``, ``true``, ``yes``, ``on`` turn it on, and ``0``,
``false``, ``no``, ``off`` or an empty value turn it off, ignoring case. Setting one to anything else turns it
on.

Most commands are served by a background daemon that stays warm between invocations, which raises the question
of *whose* configuration the work runs under. It is always yours, as of the moment you ran the command: ``pc``
resolves its user configuration — the config file, the ``PC_*`` environment and the options on the command line,
layered — and hands a copy to the daemon with every request, and the daemon builds the package context from
that copy rather than from the configuration it was started with. So ``pc --devel-index list`` means what it
says even when a daemon has been running since before you set it, and there is no daemon to restart after
changing a setting.

``--threads-max`` (``PC_THREADS_MAX``, ``threadsMax``) is one of those settings too: it says how many sandbox
processes run at once, and the daemon sizes them for each command it serves. It is never lower than 4 -- a lower
value is raised to 4 with a warning -- and when nothing sets it, it is one per CPU core, still at least 4. See
:ref:`threads-max`.

An assembly is built out of other assemblies, and the daemon builds those **one at a time, each in a request of
its own**. So asking for an assembly whose sub-assemblies have not been built yet prints a line naming them::

    Building these sub-assemblies first: //pub/examples/partcad/produce_assembly_assy:primitive

and then builds each one before building what you asked for. You will see a ``DONE:`` line per step rather than
one for the whole thing; nothing is built twice, since each one is cached as it is finished. This is why an
assembly that takes many minutes no longer has to fit into a single request, and it is entirely automatic --
there is nothing to turn on and no command of your own to run.

.. _object-names:

****************
Naming an object
****************

An object is named by its name and nothing else: ``pc design render bolt``, ``pc qual test //pub/std/metric/m:m3-screw``,
``pc info firmware``. Within a package a name means **one object, whatever kind of object it is** -- a part, an
interface, an assembly, a sketch, a scene or a piece of software -- so the name alone says which one it is, and
``pc`` finds out what kind it is rather than asking you.

That is a rule a package has to keep, and PartCAD holds it to it. A package that declares one name twice -- a
sketch and an interface both called ``m3``, or a part whose ``aliases:`` take the name of a scene -- keeps the
name for one of them and refuses the other, with an error saying which and why, when it loads; ``pc lint``
and the editor say the same where the second one is written. The one that keeps the name is the one a bare
name finds, of the kind looked for first in the order below. Colours, materials and finishes, providers,
repositories and part types have names of their own, beside the objects': a part names its material with
``material:``, and ``pc supply`` a provider with ``--provider``. ``pc info`` is the one command that also takes the
name of a colour, a material or a finish where an object's goes, and it looks for an object of that name first (see
:ref:`pc-info`).

Finding the kind costs almost nothing. Everything already in memory is asked first, about every kind --
which, for a package read from a ``partcad.yaml``, is the whole answer, since every declaration was read as it
loaded. Only a name none of that knows is looked for the slow way, and that is where a package served by a
repository plugin asks its repository: one kind at a time, the most frequent first -- parts, interfaces,
assemblies, sketches, scenes, then software -- so that a part costs the one request it would have cost anyway.

``-s``, ``-i``, ``-a``, ``-S`` and (for ``pc info``) ``-w`` are still accepted, and say the object is a sketch,
an interface, an assembly, a scene or software. They are no longer needed for anything: what they do now is
skip the lookup, for whoever knows the kind and would rather not pay for asking -- a script working through a
catalog a plugin serves, say. Given one, ``pc`` takes it at its word, and on a ``...`` walk (below) it narrows
the walk to the objects of that kind. ``pc info`` takes three more, ``--color``, ``-m``/``--material`` and
``--finish``, which say the name is a CMF declaration's.

A package may be named at a revision of its repository -- ``//pub/std/metric/m@v1.2:m3-screw``, or the package
you are in as it was at one commit, ``//@3f2a9c1e:widget`` -- which loads that revision beside what is checked out
and names the object in it (see :ref:`package-revisions`).

.. _recursive-names:

**********************************
Naming a package and what is below
**********************************

A package name ending in ``...`` means **that package and every package below it**, transitively::

    pc list parts //pub/examples...      # the parts of that package and of everything it imports
    pc install -P //pub/examples...      # prepare all of them
    pc qual test -P ...                       # test this package and everything below it

``...`` on its own is the current package and everything below it, and ``//...`` is the whole workspace from
the root down. The last path separator is optional, so ``//pub/examples/...`` is the same request as
``//pub/examples...``.

The suffix can also be written on an **object** name, in front of the ``:``, which is what makes it more than
a flag::

    pc design render ...:bolt                   # every object named 'bolt', here and below
    pc design render //pub/examples...:bolt     # every object named 'bolt' in that subtree
    pc design export -a ...:frame               # every assembly named 'frame', here and below
    pc info ...:bolt                     # what each of them is

An object name that carries the suffix also says where the walk starts, so it wins over ``-P`` — the same rule
a fully qualified ``//package:name`` already follows.

A walk over a named object asks every package of the subtree for its **own** object of that name, and passes
over the packages that declare none: a tree of forty packages in which three declare a ``bolt`` is three
renders, not thirty-seven complaints. Finding it nowhere in the subtree is the one failure, and it is reported
once. Each package also says what its own one is (see :ref:`object-names`), so the ``bolt`` of one package can
be a part and the ``bolt`` of the next an assembly; a kind flag such as ``-a`` above keeps only the ones of that
kind.

``-x``/``--exclude`` leaves a package **and everything below it** out of the walk, and can be given more than
once::

    pc qual test -P //pub... -x //pub/universe/lego/ldraw    # all of //pub but the LDraw library's twenty thousand parts
    pc list parts ... -x vendor -x experimental         # relative names are relative to the current package

An excluded package is not loaded by the walk at all, which is what makes it worth having for a package served
by a repository plugin: none of the requests its children would have cost are made. It does not make the package
unreachable -- an assembly elsewhere in the tree can still use one of its parts -- only absent from the walk.
Every command that walks a subtree takes it: ``pc qual test``, ``pc design render``, ``pc design export``, ``pc lint``, ``pc info``,
``pc design cam`` and the ``pc list`` commands.

``-r``/``--recursive`` is the older spelling of a ``...`` on the package name and still works everywhere it
did. It cannot say where the walk starts, it is not available on every command that could use one (``pc info``
has none), and the rest of this page is written with ``...``. Note that ``pc supply find -r`` and
``pc supply quote -r`` mean something else entirely — break every assembly down to its parts — and take no
``...``, and so does ``pc instructions -r``, which puts the steps of the sub-assemblies into the instructions.

.. _parameter-values:

************************************
Naming an object with its parameters
************************************

An object that declares ``parameters:`` is asked for with particular values by writing them into its name, after
a ``;`` and separated by commas -- every command that takes an object takes such a name, because an object with
particular values *is* that name::

    pc design render "bolt;length=30,size=M4"
    pc design export -t step "//pub/std/metric/m:m-thru;size=4,depth=2"

``-p``/``--param <name>=<value>`` says the same one value at a time, and is repeated for several. It is the
spelling with nothing to quote: a shell takes the ``;`` above for the end of the command, so that ``pc design render
bolt;length=30`` unquoted renders the bolt at its default length and then sets a shell variable::

    pc design render bolt -p length=30 -p size=M4        # the same request as the first one above
    pc design render "bolt;length=20" -p length=30       # a value given with -p wins over the name's
    pc design render ...:bolt -p length=30               # every bolt from here down, each thirty long

``pc design render``, ``pc design export``, ``pc design cam``, ``pc qual test``,
``pc cae`` (``info``, ``params``, ``export`` and ``render`` included), ``pc qual sim export``, ``pc qual sim render``,
``pc sim info``, ``pc sim params``,
``pc instructions``, ``pc info``,
``pc params``, ``pc bom`` and ``pc ide view`` take it. A list is written with commas, ``-p include=BEND_UP,BEND_DOWN``, and each
value is read as the type its parameter declares. ``-p`` with no object to give the values to is refused.

What either spelling produces is named by its values too -- in the log, in the cache, and in the files it is
written to. The name lists the parameters sorted by name, and a list by its items in the order they were given,
separated by commas, whether it was written ``include=BEND_UP,BEND_DOWN`` or handed over as a list by an
assembly's ``params:`` or the editor: one list of values is one object in memory and one entry in the cache
(see the ``array`` parameter type in :doc:`/config_parts`). A file name is made the same way:
``"bolt;size=M4,length=30"`` and ``bolt -p length=30 -p size=M4`` both render to ``bolt_length_30_size_M4.svg``,
and the list above to ``panel_include_BEND_UP_BEND_DOWN.svg``. The characters a shell or a filesystem would take
for something else are written as ``_``, so ``room;medium=//pub/std/materials:air`` renders to
``room_medium_pub_std_materials_air.svg``.

``--extra-param <object>.<parameter>=<value>``, given before the command, is a different thing: it changes the
*value* a parameter is built with wherever the object is used, inside other assemblies included, the way the
``parameters:`` section of the user configuration does. ``-p`` asks for one instance. Neither changes what the object
declares its parameters default to: that is the package's, and it is what a requirement on a ``default`` is checked
against and what ``pc convert`` writes back (see :ref:`parameters`).

.. _fast-only:

***********************************
Slow assemblies and ``--fast-only``
***********************************

``pc`` gives up on the daemon when it has said nothing for five minutes. That is a bound on *silence*, not on
the command -- a recursive render reports every object as it goes and can run for an hour -- and building or
rendering one large assembly is exactly a stretch of silence. An assembly (or a scene) that is known to take
longer says so where it is declared, in seconds:

.. code-block:: yaml

  assemblies:
    skyscraper:
      type: assy
      timeout: 1800

While the daemon works on it -- building it, rendering it, exporting it, testing it -- it tells ``pc`` so,
and ``pc`` waits up to 1800 seconds instead of 300 for as long as that lasts. A declared timeout only ever
lengthens the wait, never shortens it, and ``PC_DAEMON_IDLE_TIMEOUT`` still sets the default (``0`` waits
forever, whatever an assembly declares).

.. _timeout-lost:

**Declare it generously: what outlasts it is lost.** When the time runs out, ``pc`` gives up with "the PartCAD service
stopped responding" and is gone, and the daemon stops what it was doing for it, as it does after Ctrl-C. A solver that
had an hour to go is stopped where it is, and nothing of what it had worked out is kept: the next run of it starts from
the beginning. So write what the work took on your slowest machine, and half as much again at the least. In a sweep, the
seconds are for each point, not for all of them, and the points that were answered before it are kept: asked again, only
the rest is solved. For one run that you know to be longer than what is declared -- a finer mesh, a busy machine -- set
``PC_DAEMON_IDLE_TIMEOUT=0``, and it is waited for as long as it takes:

.. code-block:: shell

  PC_DAEMON_IDLE_TIMEOUT=0 pc cae cfd -I mesh_size=0.01 -f gale :chair

Setting up a sandbox is the same kind of silence, and ``pc`` waits it out without anybody declaring anything.
``pip`` says nothing while it downloads, and a new sandbox's first install fetches a couple of hundred megabytes
of wheels, so while the daemon creates a sandbox or installs into one, ``pc`` waits up to 30 minutes rather than
five. On a network that is slow or down, the command ends with ``pip``'s own error -- a host it could not
resolve, a package it could not fetch -- rather than with "the PartCAD service stopped responding".

A daemon runs one command at a time for each workspace. A command that is typed while another one runs there waits for it, and
says so after three seconds, unless it was asked to be quiet. It waits for as long as the one ahead has a declared
timeout open, or goes on saying what it does. Behind one that does neither it gives up after its own five minutes, even
if the one ahead was started with ``PC_DAEMON_IDLE_TIMEOUT=0``: set that for the one that waits as well.

Declaring a timeout is also saying the assembly is slow, and ``--fast-only`` (``-f``) leaves out every assembly
and scene that says so::

    pc design render --fast-only //pub...       # render everything quick in the whole public index
    pc qual test -r --fast-only               # test this package and everything below it, the quick parts

It is read from the declaration alone, so leaving an object out builds nothing. An assembly that *places* a
slow one is built by building that one, and is left out only if it declares a timeout of its own. An analysis scenario
of any object may declare one too, and is then left out of ``pc qual test`` by itself: the rest of its object is held to what it
declares, and a requirement that only such a scenario ensures is said not to have been run. The flag is
offered by ``pc design render``, ``pc design export``, ``pc qual test``, ``pc list`` and ``pc search``; on ``pc qual test``
it is ``--fast-only`` alone, since ``-f`` is its ``--filter``. Every recursive run over
``//pub`` in PartCAD's own CI passes it.

.. _sandbox-death:

**********************************
When a sandbox process is killed
**********************************

Every piece of geometry is computed in a sandbox process, and the operating system can end one -- on a large
model, most often the out-of-memory killer. The daemon notices within a couple of seconds, even when something
the process had started is still running, and fails the work that depended on it with the reason rather than
going quiet::

    ERROR:partcad:.../wrapper_build123d.py ... was killed by signal 9 (SIGKILL). Nothing in the sandbox chose
    this: something outside it ended the process, which on a large model is usually the out-of-memory killer.

What was held for the process is let go -- its process slot, the sandbox's lock -- and whatever it left running
is stopped, so the commands after it run as usual (``pc daemon status`` included), and the next one that needs
the sandbox starts a new process. In the ``docker`` and ``remote`` sandboxes a container that stopped is said
so, and started again for the next command. If it keeps happening, run fewer sandbox processes at once:
``--threads-max`` (``threadsMax``) caps how many run side by side.

*************
Host commands
*************

``pc version``
  Display the versions of the PartCAD Python module and CLI, then exit.

``pc config``
  Show the current user configuration.

``pc login <package>:<plugin>``
  Sign in to what a plugin is a client of -- a model site a repository plugin serves, a store a provider
  orders from -- and keep the credentials. The plugin's own ``login`` (see :ref:`plugin-login`) checks the
  credentials it has first; when the site no longer takes them it asks for your browser, and ``pc login`` opens
  your default one, in a profile of PartCAD's own (``~/.partcad/browser/<browser>``) with PartCAD's extension in
  it. The extension first asks, on a page of its own, whether you want this login -- naming the site, what it
  would take and where it would go -- and opens the site's sign-in once you press **Continue**. Sign in there: the
  extension picks up what that leaves behind -- a cookie, a token, an API key on a page, pointing at what to click
  where the plugin says -- hands it to a listener ``pc login`` runs on ``127.0.0.1``, and closes the window.

  .. code-block:: shell

    pc login //pub/universe/grabcad:grabcad_repo
    pc login --check //pub/universe/grabcad:grabcad_repo   # only check; exits non-zero if they do not work
    pc login --agent //pub/universe/grabcad:grabcad_repo   # nobody at the screen: print what to do instead
    pc login --agent --set session=... //pub/universe/grabcad:grabcad_repo

  The credentials are saved in your configuration file (``~/.partcad/config.yaml``, made readable by you only)
  under ``parameters``, as your overrides of the plugin's parameters -- the same place ``--extra-param`` and a hand
  written override go -- so every later command hands them to the plugin. A credential the plugin declares
  ``shared: true`` is its package's (see :ref:`shared-parameters`), and is saved for the package instead, so one
  login serves every plugin of the package sharing it. ``--browser`` (``PC_LOGIN_BROWSER``)
  picks another browser by path or by name (``chrome``, ``edge``, ``brave``, ``chromium``, ``firefox``), and
  ``--manual`` opens none: it prints the address of a page where what the site gave you is pasted by hand, which
  is also where a browser without the extension ends up. A default browser the extension cannot go into is
  passed over for an installed one it can. A window ``pc supply open`` left open in that profile has to be closed
  first; ``pc login`` says so, and waits.

  ``--agent`` (or ``--non-interactive``; ``--interactive`` is the default) is for an AI agent or a script with
  nobody at the screen: no browser is opened, and what a person would do in it -- where to sign in, what to copy,
  any other way in the plugin knows of, and the ``pc login --agent ... --set NAME=VALUE`` command that hands it
  over -- is printed instead, with exit status 3. ``--set`` hands values over in either mode; the plugin checks
  them with the site before anything is saved. ``pc mcp``'s ``login`` tool works this way by default.

  The browser, the listener and the configuration file are this machine's, so they are the client's; the plugin
  runs on the daemon, like every plugin, and is asked one step of its login at a time (``plugin.login``). There is
  no daemon method that opens a browser.

``pc system``
  Manage PartCAD's system-wide state and settings:

  - ``pc system status`` — Display the state of the internal data used by PartCAD, including the location of
    the local cache.
  - ``pc system status config`` — Dump the configuration this installation resolved, with the configuration
    file, the ``PC_*`` environment and the command line already applied. The same report as ``pc config``,
    beside the two below so that "what is this machine doing" is one command with three answers. An option
    whose value is a secret says only whether it is set; a ``git.auth`` entry keeps its host, username and
    key path and loses its password and passphrase; the ``parameters`` section keeps every override and loses
    the values of the credentials among them -- what ``pc login`` saves, a parameter whose name ends in
    ``token``, ``key``, ``secret``, ``password``, ``session``, ``cookie`` and the like -- and the ``user``
    section is reported as which of its fields are configured, never as the name and addresses in them.
  - ``pc system status env`` — Dump the ``PC_*`` environment variables this ``pc`` process was started with.
    Not the same thing as the report above: the configuration says what an option resolved to, this says what
    the environment asked for, and they disagree whenever a command-line option won or a value was rejected.
    A variable whose name says its value authenticates — ``PC_REMOTE_SANDBOX_TOKEN``, or anything else with
    ``TOKEN``, ``KEY``, ``SECRET``, ``PASSWORD``, ``CREDENTIAL``, ``AUTH``, ``SESSION`` or ``COOKIE`` between
    the underscores of its name — is listed but printed as ``<scrubbed>``, so the report stays something you can
    paste into a bug.
  - ``pc system reset`` — Reset all internal state maintained by PartCAD, for example to clear a corrupted
    cache.
  - ``pc system prune`` — Remove the containers and images PartCAD created for the ``docker`` sandbox, and the
    records analyses and simulations left under its state directory (``analyze/``, ``simulate/``); ``--stale``
    leaves the records. A record a run is using -- from the moment the run empties it until whoever asked for it
    has read it, which for ``pc cae export`` and ``pc qual sim export`` is after the run -- is left, and said: a
    run holds a lock on the file ``<record>.lock`` beside it, which a prune asks for without waiting. It also
    removes, whatever is asked, the copies of models a PartCAD process that has ended kept for the Analysis tab's
    sections: each process keeps them in a directory of its own, ``models/<pid>-<token>``, under its workspace's
    daemon directory (``workspaces/<user>/<workspace>/``), held the same way while it lives; one a killed daemon
    left is nobody's, and is removed too by the next daemon of that workspace as it starts. So, again whatever is
    asked, is a cache entry a process killed while it stored it left half written beside the cache's entries
    (``cache/<tier>/<entry>.<id>.tmp``) that nothing has written for an hour -- the cache is every process's at
    once, so its age is what says nobody is writing it -- which a daemon also sweeps as it starts.
    Only what carries PartCAD's labels (see ``tools/containers/README.md``), so an image somebody else put on
    the machine is never touched — and neither is a third-party sandbox image whose author did not adopt the
    convention, which has to be removed by hand. ``--stale`` narrows it to what is out of date: images built
    for another PartCAD release, and containers nothing is using.
  - ``pc system set`` — Set system-wide settings, such as the telemetry type, environment, and Sentry DSN.
  - ``pc system locale`` — Where you are, for ordering manufacturing or handling manufacturing orders (see
    :ref:`user-location-access`). ``show`` prints the country, language, currency, address and location this
    computer's configuration says, and what PartCAD works out where it says nothing; ``set`` writes any of them
    (an empty value removes one) together with ``--manufacturing-orders`` and ``--location-access``; ``locate``
    asks this computer's location service -- Windows' location service, Core Location, GeoClue -- and with
    ``--save`` keeps the answer, rounded to about a kilometre (``--if-allowed`` keeps it only while the configuration
    says ``locationAccess: true``, which is how the IDE's daily refresh runs it); ``settings`` opens the system's location privacy
    settings. Each takes ``--json``, which is how the PartCAD IDE and the VS Code extension run them.
  - ``pc system telemetry`` — Inspect or clear locally stored telemetry data (``info``, ``clear``).

``pc upgrade``
  Upgrade PartCAD itself to the latest version. This upgrades the installation on this machine; the packages a
  package imports are ``pc ops deps update --all``.

  PartCAD upgrades itself whichever way it was installed: the Python wheels are upgraded with ``pip``, and a
  standalone bundle downloads the matching release, verifies its checksum, and installs it beside the running
  copy. Nothing is downloaded and no daemon is disturbed until a newer version has actually been found; once
  one has, every PartCAD daemon running on the machine is asked to stop and waited for, because all of them are
  executing files that are about to be replaced. The new version goes in beside the old one, and the old one is
  then removed — including the copy the command is itself running from, which goes as soon as the command
  exits. An installation that runs from a source checkout is reported and skipped — update that one with
  ``git``.

  Use ``--check`` to report whether a newer PartCAD is available without installing anything, and
  ``--to-version`` to install a specific version instead of the latest one. Under the global ``--offline`` flag
  the version check is skipped entirely.

  The "Update PartCAD" command in the VS Code extension runs exactly this, so the two never drift apart.

``pc daemon``
  Manage the background daemon described above. There is one per workspace, it is started on demand by the
  first command that needs it, and it is not normally something to think about — these are here for when it
  is:

  - ``pc daemon start`` — Start this workspace's daemon if it is not already running, and print the endpoint
    it serves on — a socket path, or a named pipe on Windows. This is also how the VS Code extension finds the
    daemon, so that "where is it" has one implementation rather than one per language. The endpoint is printed
    once the daemon answers on it, so whoever reads it can connect straight away. With ``--json`` it
    prints an object: the ``endpoint``, and beside it the configuration of the workspace (``userConfig``), which an editor
    extension begins its session with. That can have credentials in it.
  - ``pc daemon stop`` — Stop the daemon serving this workspace, and say whether one was running.
    ``--all`` stops every PartCAD daemon on this machine and waits for each to exit, which is what
    the IDE's uninstaller and ``install.sh --uninstall`` run before removing the files a daemon runs
    from; it exits non-zero if one did not stop.
  - ``pc daemon restart`` — Have the daemon serving this workspace finish what it is doing and make way for a new one,
    which is started at once. Where a PartCAD server serves the workspace, it is the server that restarts, for everybody
    on it, and only its administrators may ask: see :doc:`server/machine`.
  - ``pc daemon status`` — Display the state of the internal data the daemon holds.
  - ``pc daemon status config`` — Dump the configuration the daemon itself resolved, the daemon-side
    counterpart of ``pc system status config``. The two differ on purpose: a daemon is warm and shared per
    workspace, so its own configuration is whatever its environment held when something first started it —
    possibly days ago, possibly from a VS Code window. It is not what your command ran under (that travels
    with the command, as explained above); it is what the daemon falls back on for a client that sends none.
  - ``pc daemon status env`` — Dump the ``PC_*`` environment variables the daemon process is running with.
    This is the one report that cannot be worked out from this side at all, because the shared daemon
    inherited the environment of whatever started it. Where no daemon can be started, ``pc`` falls back to a
    one-shot service spawned as its own child, and the answer is then the same as ``pc system status env`` —
    still the environment of the process doing the work, just not a different one. Credentials are scrubbed
    on the far side, so the value never reaches the wire.
  - ``pc daemon reset`` — Drop that state. ``--repo-only``, ``--sandbox-only`` and ``--cache-only`` narrow it
    to the cached dependencies, the sandboxed runtime environments, or the filesystem cache respectively;
    without them all of it goes.
  - ``pc daemon set telemetry`` — Set the daemon's telemetry settings (``type``, ``env``, ``sentryDsn``),
    the daemon-side counterpart of ``pc system set``.

  The three ``status`` reports reach the daemon serving this workspace and start one if none is answering yet
  — there is no reading the configuration or the environment of a process that does not exist. A daemon such
  a command started is one that inherited *this* shell, so ask when the daemon you mean is already up.

  There is no daemon to restart after changing a setting: every command hands the daemon its own resolved user
  configuration, as explained above. Stopping one is for upgrades and for clearing a wedged state.

  .. note::

    On Windows the daemon serves a named pipe rather than a Unix socket, and it is started as a detached
    process rather than by forking; ``pc daemon start``/``stop`` work the same way and print the same kind of
    answer, and every other command uses that daemon as it does elsewhere — the same warm context the editor
    extension is served from.

``pc server``
  Run a PartCAD *server* on this machine: the same service the daemon is, for clients on other machines, or for
  other users of this one. It listens where its configuration says, asks who is calling, and serves
  every workspace it is configured with, side by side. ``partcad-json-rpc --http`` is the same program without
  ``pc``.

  - ``pc server run`` — Run one in the foreground, until it is interrupted. With no configuration it serves
    the package it is started in, on ``127.0.0.1:8017``, to whoever has the token it prints the first time.
  - ``pc server check`` — Say whether a server would start with its configuration, and what is wrong with it if
    not. A listener that would serve the network without authenticating anybody, or be sent credentials in the
    clear, is refused rather than warned about.
  - ``pc server install`` — Have this machine keep one running: a systemd user unit or a LaunchAgent of yours, or with
    ``--system`` (and ``sudo``) a service of the whole machine, as a user of its own, configured by
    ``/etc/partcad/server.yaml``. ``pc server status`` says whether it runs and whether it answers (exit status 3 where it
    does not), and ``pc server uninstall`` takes it back and leaves the machine as it was. ``systemctl reload``, or
    ``SIGHUP``, reads the configuration and the certificates again and keeps the connections.
  - ``pc server token add <name>`` — Make a token and print it, once. It is kept nowhere: the token file holds
    its hash. ``--expires 90d`` (or ``12h``, ``30m``) makes one that ends. ``pc server token list`` shows the
    names and when they expire, and ``pc server token remove <name>`` takes one back at once.
    ``--file <path>`` names the token file itself, for a server elsewhere that is given it, such as a Secret of a
    cluster's.
  - ``pc server workspace list`` — The workspaces of the running server, where their files come from and how they
    stand. ``pc server workspace sync <name>`` fetches one the server cloned and moves it to its branch; one with
    changes of its own is left as it is, unless ``--discard`` throws them away. ``pc server workspace add <name>``
    has the server serve one more, a ``--directory`` of its machine or a repository (``--git <url> --ref <branch>``),
    and ``pc server workspace remove <name>`` one fewer. With ``pc --remote <name>`` these ask that server instead of
    this machine's.

  Each takes ``--config <file>``; without it the configuration is ``PC_SERVER_CONFIG``, else
  ``/etc/partcad/server.yaml``, else ``server/server.yaml`` in the internal state directory. For example:

  .. code-block:: yaml

    listen:
      - address: 127.0.0.1:8017
        auth: [token]
    roles:
      administrator: ["token:default"]
      editor: ["token:ana"]
      viewer: ["*"]
    workspaces:
      list:
        - name: robot
          directory: /srv/cad/robot
        - name: gripper          # cloned when somebody first asks for it
          git:
            url: https://github.com/example/gripper.git
            ref: main
            refresh: 300         # seconds, while nobody is connected

  A private repository is read with the credentials of the server's own user: what ``git`` has on that machine, or
  ``git.auth`` in that user's PartCAD configuration. A client's are never sent to a server.

  Every key can also be set from the environment, as ``PC_SERVER_<KEY>`` with ``__`` between levels
  (``PC_SERVER_WORKERS__MAX=4``). Beside its own tokens a server takes those of an identity provider (``auth: [oidc]``),
  what an identity-aware proxy in front of it says (``proxy.jwt``, ``proxy.headers``), and client certificates (``mtls``).
  Ten wrong credentials from one address turn it away for a minute; behind a load balancer, name it under the listener's
  ``trustedProxies``, or all of its clients are one address. A server runs on Linux and macOS. **Whoever may change a workspace runs code on the
  server**, since a workspace holds CAD scripts: serve two teams that must not see each other's work from two
  servers.

``pc remote``
  Have a PartCAD server on another machine do the work of this one's commands. A *remote* is a server with a name, in
  this user's configuration (``remotes``), and a command runs against one when ``--remote <name>`` or ``PC_REMOTE``
  says so, or when the workspace it runs in was given to one; otherwise against this machine's daemon, as always.

  - ``pc remote add <name> <url> --workspace <workspace>`` — Name a server and one of its workspaces. The URL is
    ``https://partcad.example.com``, ``unix:///path/of/server.sock`` for a server on this machine,
    ``http://localhost:<port>`` for one behind a tunnel, or ``ssh://ana@host/srv/cad/robot``, which needs no server at
    all: PartCAD is run on that host over SSH, in that directory, for as long as the command runs. ``--ca-file`` names
    who signed the server's certificate where this machine does not know them, and ``--credential-command`` a command
    that prints a token, such as ``gcloud auth print-identity-token``. ``--cert-file`` and ``--key-file`` are the
    certificate to show a server that asks for one.
  - ``pc remote login <name>`` — Read a token from standard input, or ask for it, try it, and keep it for this user
    alone. For a remote added with ``--auth oidc``, log in with the server's identity provider in a browser instead, or
    with ``--device-code`` by typing a code into a page on any machine; the login is renewed as it runs out.
    Behind a proxy that lets nobody past without a login, name the provider as well: ``--issuer``, ``--client-id``,
    ``--login-token``.
    ``pc remote logout <name>`` forgets it. ``PC_REMOTE_TOKEN`` is a token for a script that logs in to nothing. It goes
    with ``PC_REMOTE`` (or ``--remote``), and is sent only to the remote those name: never to one that serves the
    directory a command happens to run in.
  - ``pc remote use <name>`` — Have that remote serve this workspace from now on, and no other: it is written into
    the checkout's own settings (see :doc:`maintenance/automation`), so another workspace of yours can be served by
    this machine at the same time. A server with a cache in a bucket has what this machine does for the workspace read
    that too, and never write it. With ``--cache-only`` this machine goes on serving the workspace and reads that cache;
    with ``--no-cache`` the remote serves it and its cache is left alone. ``pc remote use --local`` uses no remote,
    whatever the repository says.
    ``--save`` writes it into the repository instead, into ``.partcad/config.yaml``, for everybody who checks it out;
    ``pc remote use --local --save`` takes it out again. See :doc:`server/clients` for what such a file may say.
  - ``pc remote status [<name>]`` — Ask the server who you are to it, what release it runs, and which workspaces it has
    for you and in which role; and where its cache is, how this workspace uses the two, and which file says so.
  - ``pc remote list`` — The remotes, and which of them serves this workspace. ``pc remote remove <name>`` forgets one.

  .. code-block:: bash

    pc remote add farm https://partcad.example.com --workspace robot
    pc remote login farm < token.txt
    pc remote use farm
    pc list parts                 # there
    pc --remote local list parts  # here, this once
    pc remote use farm --cache-only --save   # for the repository: built here, with what the server has built

  A server that cannot be reached is an error, and never this machine's daemon instead: the two hold different copies of
  the workspace, and what a command reads and writes is the server's. Paths in what it says are this machine's, so that
  a message still names a file you can open once you have both. ``pc daemon start`` in such a workspace prints an
  endpoint of this machine that leads to the server, which is how the editor extension and the FreeCAD addon work with
  one; ``pc daemon stop`` ends that and leaves the server alone.

  What needs this machine stays on it: ``pc adhoc`` works on files of yours, so it runs here unless ``--remote`` is
  given with it, and ``pc ide open`` starts the application here on a copy of the server's file. ``pc ide view`` has the
  server build the object and draws it in the editor on this machine.

****************
Package commands
****************

``pc init``
  Create a new PartCAD package (a ``partcad.yaml`` file) in the current directory. Use ``-i`` for interactive
  mode, and options such as ``--desc``, ``--url``, and ``--manufacturable`` to prefill package metadata.

  Unless it is ``-p`` (private), the package depends on the public index as ``pub``, with ``track: main`` and
  ``revision:`` pinned to the commit ``main`` is at as the package is created -- what ``pc ops deps add`` writes, so
  the package builds the same way from its first commit on and ``pc ops deps update --all`` is what moves it (see
  :ref:`pinning-dependencies`). With ``--offline``, or when the index cannot be reached, the package is still
  created, without the ``revision:`` line, and a warning says to run ``pc ops deps update --all``.

  It also sets up the folder your editor opens: a **Render** command in ``.vscode/launch.json``, and the
  AI agent skills that teach a coding agent to drive PartCAD -- the ``pc`` plugin in
  ``.claude/skills/`` for Claude Code, and ``pc-``-prefixed skills in ``.cursor/skills/`` for Cursor. Both come
  out of the installed PartCAD, so they state the version that wrote them. Neither is a reason for the command
  to fail.

  That folder is ``--editor-folder DIR`` when given -- a folder holding several repositories, or one inside a
  repository, if that is what your editor or agent opens, since none of them reads these files from anywhere
  else. Otherwise, in a terminal of Visual Studio Code or the PartCAD IDE with the PartCAD extension, the folder
  that window has open (``PARTCAD_WORKSPACE_FOLDER``), when the package is inside it; otherwise the root of the
  git repository the package is in, or, outside a repository, the package's PartCAD root (the topmost package
  above it). ``pc -p <directory> init`` creates the package in that directory. Each package gets a **Render**
  command of its own, the first one named ``Render`` and the others ``Render (<path>)``.

  ``--no-skills`` skips the skills. ``--skills-only`` installs *just* them and touches no package at all, which
  is how a repository that has a package already gets them, or gets a newer PartCAD's -- there is nothing to
  create, so an existing ``partcad.yaml`` is neither read nor replaced. ``--agents`` chooses which agents to
  install for: ``all`` (the default), or a comma-separated list of ``claude`` and ``cursor``. An agent PartCAD
  does not know is an error, because a typo that installs nothing looks exactly like an agent that is not
  supported yet.

  With the skills, each agent is also given the **MCP server**, ``pc mcp`` (see :doc:`/ai_agents/mcp`): an entry
  in its project configuration -- ``.mcp.json`` for Claude Code (which Visual Studio Code reads as well),
  ``.cursor/mcp.json`` for Cursor, ``.codex/config.toml`` for Codex, and so on. A server serves a whole PartCAD
  root, so there is one entry per root: ``partcad`` for the first, ``partcad-<path>`` for each other one in the
  same folder -- a subpackage is served by its root's entry, and a folder set apart with a ``.pcignore`` is a root
  of its own. Each entry names its root relative to the folder holding the file, never as an absolute path, since
  the file is committed. Run again, ``pc init`` updates the entry already serving the root, under the name it
  has, and removes PartCAD's entries for folders that are gone; the other servers in those files are left as they
  are. ``--skills-only`` run where there is no package gives every PartCAD root below the folder an entry.
  ``--mcp-via docker`` has the agents start the PartCAD image rather than ``pc`` (see :ref:`docker-image`).
  ``--no-mcp`` leaves the files alone.

  Installing again updates what is there and **removes the skills PartCAD has stopped shipping**: a retired
  skill left behind describes a CLI that has moved on, which is worse than no skill at all because the agent
  follows it anyway. Only PartCAD's own are removed -- the Cursor copies carry a ``metadata.partcad`` stamp
  saying which release wrote them, and a ``pc-`` skill without one is somebody else's and is left alone.

  And it installs a git **pre-commit hook** into the repository holding the package's PartCAD root, which runs
  ``pc qual test --pre-commit`` on that root before every commit and stops the commit when a test does not pass
  or when a qualification receipt it prints has changes that are not staged, so that a commit carries the receipt
  of what it commits (see :ref:`qualification-receipt`); ``git commit --no-verify`` skips it. PartCAD's part of ``.git/hooks/pre-commit`` is a
  block between two marker lines: added after the first line of a shell script that is there already, rewritten
  where it is when run again, and nothing else in the file is touched. A hook in another language, and hooks
  ``core.hooksPath`` keeps elsewhere, are left alone with a warning saying what to add. The hook runs the ``pc``
  on the ``PATH``, and the PartCAD that installed it when there is none. ``--no-pre-commit-hook`` leaves it out,
  and ``--pre-commit-hook-only`` installs just the hook, beside a package that exists already.

``pc install``
  Download everything the current package needs to be built - the PartCAD counterpart of ``npm install``.
  It fetches all imported packages at the revisions they are pinned to -- a dependency downloaded before is not
  moved, which is ``pc ops deps update --all``'s job -- then prepares every sketch, part and assembly by computing its cache key:
  that downloads the files behind ``fileFrom`` and resolves each alias, enrich, compound and assembly link,
  which loads the packages the objects really depend on. Every piece of :ref:`software` is prepared too, by
  fetching its file - it has no cache key, being a file rather than something built out of one. Nothing is
  built. Use ``-P`` to install a package
  other than the current one, and name it as ``-P <package>...`` to prepare the objects of the packages below
  it too (see :ref:`recursive-names`).

``pc update``
  The old name of ``pc ops deps update --all``: every tracked dependency of the workspace moved to the newest
  commit of its branch, then the workspace's dependencies fetched again -- and with ``-r`` everything below them
  too, as ``pc update`` always did. Kept so that it goes on working.

``pc lint``
  Run linting checks on the files within packages. Name the package as ``-P <package>...`` to check the
  packages below it too (see :ref:`recursive-names`), and use
  ``-f`` to run only checks whose name starts with a given prefix. ``--file PATH`` (repeatable) checks the
  named files instead, in this process rather than through the daemon; add ``--json`` for machine-readable
  findings and ``--stdin`` to check unsaved content supplied on standard input. ``--schema`` says which schema
  an ASSY ``--file`` is checked against -- ``assembly``, ``scene`` (the same one with ``how:`` forbidden), or
  ``auto``, the default, which reads the declaration out of the package that names the file.

***************
Object commands
***************

``pc list``
  List components. Subcommands select what to list: ``all``, ``parts``, ``sketches``, ``assemblies``,
  ``scenes``, ``interfaces``, ``mates``, ``providers``, ``software``, and ``packages``.

  Each takes the package to list as its argument, the current one by default. Name it as ``<package>...`` to
  list the packages below it too — ``pc list parts //pub/examples...`` (see :ref:`recursive-names`).

  ``pc list packages <package>`` lists the **sub-packages** of the package, not the package itself: its
  folders and its dependencies, every one of them, whether or not it holds anything of its own. That is what
  makes a tree walkable a level at a time -- ``pc list packages //pub``, then a section of it, then a
  distributor's catalog, then one of its categories -- including the packages that are nothing but more
  packages. ``pc list packages <package>...`` (or ``-r``) lists every package below it that has something in
  it: a sketch, a part, an assembly or a scene, listed or found with its own search. ``-a``/``--all`` lists
  the complete subtree instead -- the package and every package below it, empty ones included, by name -- and
  implies ``-r``.

``pc add``
  Add an object to a package. Subcommands: ``sketch``, ``part``, ``assembly``, ``scene``, and ``software``; and
  ``dep``, the old name of ``pc ops deps add``.

  Each object subcommand takes a file the package already has, **or an http(s) URL**. Given a URL, the file is
  fetched once so that the declaration can be written with the ``fileHash`` of what came back -- an object
  added from a URL is pinned, and therefore reproducible, from the moment it exists (see :ref:`file-hash`).
  The fetched copy is not kept: the package deliberately does not carry the file, and ``pc install`` fetches
  it when it is first needed. A fetch that fails adds nothing, because a declaration written without the hash
  is the unpinned one this exists to avoid.

  .. _pc-add-replace:

  A name the package declares already is **refused**, whatever kind of object has it -- a name is one object of a
  package (see :ref:`object-names`) -- and the message says what has it; nothing is written. ``--replace``
  replaces it: a declaration of the same kind is written over, and any of another kind is taken out. A name
  another declaration's ``aliases:`` asks for is refused even then, since replacing it would change that other
  object -- an alias of an object of the same kind included -- and so is a declaration whose name only a template
  in ``partcad.yaml`` spells (``"{{ ... }}"`` as the key), which is changed by editing the file. The same holds
  for ``pc import`` and ``pc ops deps add``, and the daemon refuses as well (a usage error whose data's ``code``
  is ``exists`` where ``--replace`` would get past it, and ``replace: true`` in the request), so the editor
  extension -- which asks before it replaces -- and an MCP agent's ``execute`` are held to it too. An import
  refuses a file it would write over as well, and writes nothing into the package until it has asked about every
  one. Two things no ``--replace`` gets past: a folder where the import writes a file, and a file a ``.gltf``
  names beside it (its ``.bin``, its textures) that differs from the one the package has -- another part may name
  that one too. Rename the companion, in the ``.gltf`` and beside it, or import the file into another package.

  What the command says it added is the name it declared: the path in the package without the type's
  extension, so ``pc add part stl cad/Bracket_v2.STL`` says ``Part 'cad/Bracket_v2' added``.

  .. code-block:: shell

    pc add part stl bracket.stl              # refused: '//' already declares the part 'bracket'
    pc add part stl bracket.stl --replace    # parts: {bracket: {type: stl}}

  ``pc add part <type> <file>`` takes the part's type first: a script (``cadquery``, ``build123d``,
  ``sdf``, ``scad``, ``chili3d``), a file PartCAD reads itself (``step``, ``brep``, ``stl``, ``3mf``,
  ``obj``, ``gltf`` -- compressed web assets included, see :ref:`gltf-files`), or one of the CAD file formats
  PartCAD ships as declarations (``fcstd``,
  ``f3d``, ``sldprt``, ``ipt``, ``catpart``, ``sat``, ``pvz`` -- read through cadmpeg -- ``iges``, read
  by OpenCASCADE, ``usd``, an OpenUSD stage, read by usd-core, and ``ifc``, an IFC model of a building or a
  plant, read by IfcOpenShell; see :ref:`cad-files` and :ref:`IFC files <ifc-files>`), or measured data
  made solid (``heightmap``, ``dem``, ``pointcloud``, ``e57``, ``voxels``; see :ref:`measured-data`). The part
  is named after the file, without its extension. Where the file is ``<name>.<extension>`` with the
  extension spelled as the type declares it -- ``design.FCStd``, ``bracket.SLDPRT``, ``bracket.CATPart`` --
  the declaration names no ``path``; any other spelling of it keeps one: another case (``design.fcstd``), or
  another extension of the same format (``plate.igs`` for ``iges``, ``body.sab``, ``.smt`` or ``.smb`` for
  ``sat``, ``part.stp`` for ``step``, ``model.glb`` for ``gltf``). Adding a part reads nothing: a file that does not hold what its type
  says -- for the native formats, one that does not read into a whole solid -- is added, and fails when the
  part is built.

  .. code-block:: shell

    pc add part f3d controller.f3d       # parts: {controller: {type: f3d}}
    pc add part iges plate.igs           # parts: {plate: {type: iges, path: plate.igs}}

``pc import``
  Import an existing object into a package. Subcommands: ``part`` (import an existing part and optionally
  convert its format), ``assembly`` (import an assembly from a STEP, glTF, IFC or URDF file, creating the
  parts and an Assembly YAML file: a glTF file becomes a ``gltf`` part per mesh, in its materials' colours, an
  IFC file an ``ifc`` part per element, each declaring the ports the file gives it, connected by them where
  the file connects them (``connectPorts:``, turned and moved apart as the file has them with ``turnZ`` and
  ``moveZ``, see :ref:`assembly-ifc`), and an AP242 file that states its
  mechanism becomes an assembly per link and a joint per pair, see :ref:`assembly_step_kinematics`), and
  ``scene`` (import an arrangement file -- a Gazebo world, an MJCF model -- creating the
  parts and an Assembly YAML scene). ``pc import scene -t`` names the format where the file's extension does
  not say, or says the wrong thing, and is how a format a *package* reads is named: ``sim-gazebo:world``,
  ``sim-mujoco:mjcf``.
  ``pc import`` is a one-shot conversion; to keep reading the source file itself,
  declare it as an assembly of the ``step``, ``gltf`` or ``ifc`` type or a scene of that reader's type instead
  (see :ref:`assembly_step`, :ref:`assembly-gltf`, :ref:`assembly-ifc` and :ref:`scenes`).

  ``pc import part`` of an IFC file declares the part with the **ports** the file gives it (``ports:``), where
  the file puts them, and describes it as the file describes the element; a part added with ``pc add part``
  declares none, and ``pc info`` lists the ports its file defines that it does not declare, under
  ``UndeclaredPorts``, beside the ones it declares (see :ref:`IFC files <ifc-files>`).

  Like ``pc add``, an import refuses a name the package declares already -- the assembly or the scene, or any
  part it would write -- and a different file at a path it would copy to, before it writes anything;
  ``--replace`` replaces both (see :ref:`replacing a declaration <pc-add-replace>`). It says the name it declared: ``pc import assembly
  Arm.step`` writes the assembly ``Arm/arm`` (the file's root product, ``arm``, in a folder named after the
  file) and says so.

  ``pc import assembly --compound`` imports the assembly as **one part** instead: its compound, every item
  in one shape, in the colours and materials each states (see :ref:`part-compound`). A STEP, glTF or IFC file
  is that already when it is read as a part, so it is copied and declared as a ``step``, ``gltf`` or ``ifc``
  part as it is; a URDF, which has no part type, is read as the robot it is and its compound written into the package as
  a ``step`` part.

  ``pc import part`` refuses a file that holds an **assembly** rather than a part, because reading it as one
  throws away what it is made of: a STEP file whose product structure places more than one component, a glTF
  scene that places more than one mesh, an IFC model of more than one element, and a URDF. The message says which of two things to do instead:
  ``pc import part --compound`` imports it as one part, its compound -- the same part ``pc import assembly
  --compound`` makes, converted to ``-t <format>`` if one is given -- and ``pc import assembly`` keeps its
  items and where each is placed. ``pc add part`` declares a file where it lies, as it always has, whatever it
  holds.

.. _pc-req:

``pc req list``, ``pc req add``, ``pc req remove`` and ``pc req test``
  What an object is required to be: its ``requirements:`` section (see :ref:`requirements`), listed, changed
  one requirement at a time, and tested. Of a part, an assembly, a scene, a sketch or a software object, found
  by its name. Each kind may require only what means something of it (see :ref:`requirements-by-kind`), and
  ``pc req add`` refuses the rest, saying why: a sketch has no ``match`` and no ``price`` and of ``physics`` its
  ``dimensions`` alone, a scene has no ``match``, and software, a file, has its features and nothing else --
  which nothing is run to check, so ``pc req test`` has nothing to say of one.

  ``pc req list <object>`` prints the section as PartCAD reads it, as YAML -- or JSON with ``--json``;
  ``--yaml`` asks for the default by name. ``--kind`` keeps only the requirements of a kind (``feature``,
  ``param``, ``port``, ``interface``, ``physics``, ``match``, ``price``, ``has``; repeat it for several), and ``--verify`` adds
  ``checks:``, each requirement with whether the model meets it, and ``features:``, how many features are ensured by a
  scenario, are not, are not known to be, and state no conditions -- of the instance ``-p <name>=<value>`` says, for
  an object with parameters; what is required is the declaration's, which every instance shares. An alias's
  requirements are its source's, which ``from:`` names. ``--no-run`` beside ``--verify`` runs no scenario for it: a
  feature that would take one is listed with no verdict. What it prints reads back: any part of it is what
  ``pc req add --stdin`` takes.

  ``pc req add <kind> <object> <name>`` writes one requirement into the object's package, a command per kind
  since each is written differently::

    pc req add feature bracket mount "Takes an M3 screw from either side"
    pc req add feature bracket holds "Carries a full shelf" --condition kind=fea --condition 'load.shelf=>=200 N' \
        --expect 'peak_displacement <= 1'                      # ensured by a scenario that names it
    pc req add param bracket width                             # declared, and used by the design
    pc req add param bracket width --type float --min '<=30' --max '>=90' --desc "Sold 30 to 90 mm wide"
    pc req add param bracket finish --enum plain --enum oak --default plain
    pc req add port bracket top --direction 0 0 -1                 # faces down
    pc req add port bracket side --position null null '>=5' --angle 90 --boundary m3-hole
    pc req add interface bracket m3-hole --instance left --instance right
    pc req add interface bracket m3-hole --direction 0 0 1         # some instance faces up
    pc req add physics bracket mass --value '>0,<=0.05'            # kg
    pc req add physics bracket centerOfMass --vector null null '<5'
    pc req add physics bracket inertia.ixx --value '>0'
    pc req add physics bracket dimensions --vector '%width%' '<=40' null    # its bounding box, in mm
    pc req add param bracket lip --value '<=%width / 4%'          # what it is built with
    pc req add price bracket USD --value '<=%width * 0.1%'        # what buying one may cost
    pc req add match bracket :bracket-v1 --mass 5 --volume 10%
    pc req add has bracket material                                # has_material: true
    pc req add has bracket private_dependencies --not              # has_private_dependencies: false

  Everything can be said with options, and each value given on the command line is one word, read as the same
  text is read in ``partcad.yaml`` -- ``5`` is the number, ``null`` no value -- except that it needs no YAML
  quoting: ``'>5'`` is quoted only for the shell (``">5"`` in Windows' ``cmd.exe``, where a single quote quotes
  nothing). ``--stdin`` reads the requirement from standard input
  instead, as the YAML (or, with ``--json``, the JSON) of what its place in the section holds, with YAML's
  quoting (see :ref:`quoting a comparison <requirements-quoting>`)::

    echo "[null, null, '<5']" | pc req add physics bracket centerOfMass --stdin
    echo '{"position": [0, 0, ">=5"]}' | pc req add port bracket side --stdin --json

  A requirement that is there already is refused unless ``--replace``. An interface is looked up, and the
  object of a ``match`` found, before anything is written, and one that is not there is refused; so is a value
  PartCAD could not read, and the file is left as it was. The options of a kind may come anywhere after the
  kind: ``pc req add port --replace bracket top --direction 0 0 -1``.

  A feature given a ``--condition`` or an ``--expect`` is checked rather than read: one of the scenarios naming it
  has to be asked under those conditions, pass, and measure what is expected (see :ref:`requirements-ensured`).
  ``--condition <name>=<value>``, repeated, is one condition as a scenario of the kind ``kind`` names states it, what
  lands on one interface being ``load.<interface>=<value>``; ``--expect``, repeated, is a criterion as a ``validation:``
  is written, and all of them have to hold. ``pc req test`` and ``--verify`` run the scenarios such a feature needs.
  With ``--replace``, a sentence alone leaves the conditions and the expectation there were, and ``--stdin`` is the
  whole feature.

  A parameter's ``--type``, ``--min``, ``--max`` and ``--default`` are each a value its declaration's field of
  that name has to be -- ``--min 30`` a range starting at 30 exactly, ``--min '<=30'`` one that reaches down to 30
  or further -- ``--enum``, repeated, the values its ``enum`` has to list and no others, and ``--default`` repeated
  the list an ``array`` defaults to. ``--desc`` is what it is for, and is not checked. ``--value`` is not of
  the declaration but of what the object is built with -- its default, or an instance's own -- and repeated, the
  list an ``array`` is built with. Whatever is said, ``pc qual test`` also checks that the design uses the
  parameter.

  Any value may be a constraint: ``%...%`` expressions worked out over the object's parameters, as for
  ``'<=%width / 4%'`` above (see :ref:`requirements-constraints`), quoted for the shell as any other value.
  A POSIX shell leaves a ``%`` alone; Windows' ``cmd.exe`` replaces a ``%name%`` when a variable of that name
  is set, and in a batch file each ``%`` is written ``%%``.
  ``pc req add price <object> <currency>`` keys the price by the currency's ISO 4217 code, which is written in
  capitals whatever was typed.

  ``pc req remove <kind> <object> <name>`` (or ``pc req rm``) takes one out: ``--instance`` only that instance
  of an interface, ``--volume``, ``--displacement`` or ``--mass`` only that amount of a match, and ``pc req
  remove price <object> <currency>`` the price in that currency. A feature that a
  simulation or an analysis scenario names (``feature:``) is refused unless ``--with-references``, which takes
  it out of those as well.

  ``pc req test`` is ``pc qual test --basic --filter requirements``: the ``requirements`` check alone, with
  every option of ``pc qual test`` that does not choose the tests.

  An alias or an enrich is refused: its requirements are read off what it points at, so they are changed
  there. So is an object its package's ``partcad.yaml`` does not declare, a ``partcad.yaml`` that is a
  Jinja2 template, and requirements shared with another object through a YAML anchor or a ``<<:`` merge
  key, which an edit of one would change in both. The rest of the file is kept as it was written, and
  what is written is quoted wherever PartCAD would otherwise read it as something else (a feature called
  ``off``).

``pc qual test``
  Run the qualification tests of a part, an assembly, a scene or a sketch -- or of every object of a package
  with ``-P <package>...`` (see :ref:`recursive-names`). Every test is of one of four subtypes, told apart by
  what it produces (see :doc:`/digital_thread/lifecycle/qualification`): ``--basic`` (findings in words),
  ``--topology`` (findings that are places on the object, left behind as geometry to look at: parts that
  overlap, faces and edges of a part to be made that nothing tolerances), ``--simulation`` (the simulations the
  object declares under ``multibody:``; ``--multibody`` is the same flag) and ``--other`` (tests other tools supply through plugins). The flags
  combine; with none, every subtype is run. ``-f`` filters by name prefix, and the object is found by its name
  as for ``pc qual test``. The built-in tests are always applied; a plugin's test runs only on an object that
  declares it. The tests and what each takes are listed in
  :doc:`/digital_thread/lifecycle/qualification_tests`.

  Name the package as ``-P <package>...`` to test the packages
  below it too, or the object as ``...:<name>`` to test every object of that name from here down (see
  :ref:`recursive-names`). Use ``-f`` to filter
  by name prefix. The object is found by its name whatever its kind (see :ref:`object-names`), and
  ``-s``/``-i``/``-a``/``-S`` say it is a sketch, interface, assembly, or scene instead of looking it up.
  The tests cover whether the object builds (``cad``), whether it can be manufactured or purchased
  (``manufacturability`` and the methods below it), whether an assembly's connection instructions can be
  followed (``connect``; see "Testing the instructions" in :doc:`/assy`), whether the route a machine would cut
  it with can be produced (``cam``; see :ref:`pc design cam <cam>`), whether every scenario of the engineering
  analyses it asks for comes back clean (``fea``, ``dynamic``, ``thermal``, ``cfd``, ``warpage`` and
  ``multibody``, whether a part, an assembly or a scene does what its simulations say it does; see
  :ref:`pc cae <cae>`, and :ref:`-I/--impl-param <cae-params>` for tuning their implementations for one run), and
  whether the object has the parameters (declared, in range and used by the design), ports, interfaces and
  physical properties its ``requirements:`` say it has to (``requirements``; see :ref:`requirements`). Those last seven apply only to an object that declares the
  matching section, so a package that declares none pays nothing for them. Every check is listed, with when it
  applies and what to do when it fails, in :doc:`/digital_thread/lifecycle/qualification_tests`. ``requirements`` fails a
  requirement on something it cannot find out -- a mass with no material to work it out from -- rather than
  passing it, and says, for each requirement not met, what it found instead. A feature that
  states its conditions is held to the scenarios that name it, which the check runs (see
  :ref:`requirements-ensured`); one that is a sentence is prose, and is for the ``/pc:qual-test`` agent skill to judge.

  ``manufacturability`` answered to the name ``cam`` until :ref:`pc design cam <cam>` existed, at which point one word
  was answering two questions -- "can this be made at all" and "here is the program that makes it". They are
  different checks now, and ``-f`` filters by name *prefix*: ``-f manufacturability`` selects that check and its
  seven method-specific siblings, and ``-f cam`` selects the route check alone. ``multibody`` was called ``sim``,
  and ``-f sim`` still selects it; ``-f dynamic``, the one check whose name another starts with, selects the
  frequencies of a part alone.

  Three of them ask something else: not whether the object built, but whether what was built is what
  somebody meant. ``shell`` fails a part that came back as a *surface* rather than as a body -- a set of
  faces with nothing said about which side of them is material, which renders and exports like the part
  that was meant while every boolean against it comes back with no solid in it, so interference, CAM, FEA
  and any mass computed from it are wrong. ``degenerate`` fails one that has no size left in some
  direction: a 2 x 2 brick that meshed into a flat disc because a subfile could not be fetched. ``solidity``
  fails one whose faces are oriented inward, which measures the right size and reports a *negative* volume.
  All three are about an object that looks entirely correct in a picture, which is why they have to be asked
  rather than noticed, and none of them needs a solver. ``shell`` needs nothing at all: its answer is read
  straight out of the geometry the object has already produced, so it is asked of every part.

  None of the three can be turned off on an object. A part that is a surface, or has collapsed in one
  direction, or is inside out, is a part nothing downstream can compute with -- whatever it was meant to be --
  and a check an object can exclude itself from is a check that reports on the objects that did not need
  checking. A kind of object that is exempt is exempt on what it *is*: a sketch is not measured for having
  size in every direction, and an assembly is checked through its parts.

  The manufacturability test asks for exactly what ``pc supply`` would order. An assembly that is sold
  assembled (see :ref:`procurement`) passes once a supplier carries it, and is not taken apart: the parts
  inside it are the seller's problem. Every other assembly has to declare how it is assembled, and everything
  it is procured from -- its parts, and the sub-assemblies that are ordered assembled -- has to be obtainable
  on its own.

  It also requires what is to be made to be *reproducible*: an object read from a file the package fetches
  rather than carries has to pin it with ``fileHash``, or nothing says which bytes it was made from and the
  next run may quietly make something else (see :ref:`reproducibility`). The same is asked of the
  :ref:`software` an object declares -- every reference has to resolve, and the file it resolves to has to be
  obtainable and be the one that was meant. A board nobody can flash is not a board anybody can make.

  Every run leaves a **qualification receipt** in each package of the workspace it qualified anything of,
  ``partcad-qual.yaml`` unless the package's ``qual: receipt:`` names another file or ``false``: every object it
  asked anything of, its hash (the one ``pc ops hash`` prints), and the verdict of each test on it with the hash of
  that test -- its version or its plugin, and what it was asked -- rewriting only what the run ran (see
  :ref:`qualification-receipt`). ``--simulation`` on its
  own records each simulation it ran, and the IDE's Requirements and Qualification tabs write it
  too, as they run. A run over a whole package also checks the package's own ``requirements:``. ``--pre-commit`` is the run the git hook ``pc init`` installs
  makes: it exits as any run does, and prints where each receipt it left is, one per line on standard output
  and relative to the current directory, for the hook to ask git whether the commit carries it -- so pass it
  with ``--no-ansi``, which keeps the log off standard output.

  ``--simulation``, or ``--multibody``, on its own runs the simulations a part, an assembly or a scene declares under
  ``multibody:``, and checks the
  ``validation:`` condition each of them states. The object is found by its name whether it is a part, an
  assembly or a scene -- a stack of blocks is an arrangement rather than a product, so it is a scene (see
  :ref:`sim-bodies`) -- and ``-a`` or ``-S`` says which instead of looking it up (see :ref:`object-names`). Use ``-P <package>...`` or ``...:<name>`` to run everything the packages below declare
  too (see :ref:`recursive-names`), ``-f`` to run only the simulation of a given name, and ``--json`` to
  print the whole of what each simulation plugin reported. A validation that does not hold exits non-zero.
  A run whose plugin drew the scene -- before and after, from the scene's ``render: png:`` viewpoint -- also
  says where the two pictures were written, and where the video of the whole run it recorded from the same
  viewpoint was (see :ref:`sim-video`); a plugin that draws none has not failed.

  ``--plugin <package>:<name>`` runs with another simulation plugin than the one each declaration names, such
  as ``//pub/feature/simulate/gazebo:gazebo`` for a simulation written against MuJoCo; everything else the
  declaration says is asked of that plugin instead. ``--before <path>`` and ``--after <path>`` save the state
  the simulation started from and the state it ended in -- the very ``before`` and ``after`` its
  ``validation:`` is evaluated over -- as YAML, or as JSON with ``--json`` or a path ending in ``.json``. They
  save one simulation's state, so name the object and, when it declares several, the simulation with ``-f``.
  ``--video <path>`` saves the video of the run the plugin recorded, a WebM file, in the same way and on the
  same terms. The files are written on the machine the command runs on, whichever machine ran the simulation.

  It asks whether an object *works*: it places the object in the scene the declaration names, at the
  ``offset:`` the declaration states, runs the scene through the simulation plugin the declaration names, and
  evaluates the ``validation:`` expression over the ``before`` and ``after`` the plugin hands back. Nothing
  needs installing to run one -- the plugin runs in a PartCAD sandbox that installs whatever it needs.

  ``pc qual test`` asks the same thing every time it runs, as its ``multibody`` check: an object passes when every
  simulation it declares ran and every ``validation:`` held, and fails naming the simulation and the reason
  otherwise. A simulator that could not run is a failure there, with the one excuse the ``fea`` and ``cfd``
  checks have -- a plugin that names an image, on a machine with no container runtime -- and a plugin that
  cannot be found is never excused. A declaration with no ``validation:`` is not run by ``pc qual test``: it is
  skipped when a package is tested and fails when the object is tested by name. ``pc cae multibody`` is for asking on
  purpose: one simulation by name, and everything the plugin reported, which is why it does run such a
  declaration and says it ran, as ``--simulation`` does. See "Running a simulation" in :doc:`/digital_thread/lifecycle/simulation`.

  PartCAD implements no simulator: a package that provides one declares it in its ``analysis:`` section,
  and a simulation names it as its ``implementation:`` -- ``//pub/feature/simulate/mujoco:mujoco``, which is
  also what runs one that names none (``caeMultibodyImplementation``); :ref:`sim-engine-table` lists the others.
  The *scene* has a default too -- an empty world holding the object -- so a simulation of a part standing on its
  own is a few lines. See :doc:`/digital_thread/lifecycle/simulation` and ``examples/feature_simulate``.

.. _qual-sim-export:

``pc qual sim export``
  Write what a simulation's run kept, of one type, or the state it started from or ended at -- the export
  ``pc cae export`` is for an analysis (see :ref:`pc cae export <cae-export>`), and what ``pc cae export
  --multibody`` writes: the two are one. A run leaves a *record*: its run directory,
  holding what the plugin keeps -- the model exactly as it was simulated, the scene the simulator was started
  with -- cached whole with the run. ``-t <type>`` names a type the plugin keeps, written byte for byte, and
  ``-t yaml`` or ``-t json`` a state, with ``--at before`` or ``--at after`` (the default) saying which: the
  same file ``--before`` and ``--after`` of ``pc qual test --simulation`` save, written by the same code. It
  takes the object, ``-a``, ``-S``, ``-f``, ``--plugin`` and ``-p`` as that command does, plus ``-I <name>=<value>``
  for a parameter of the plugin for this run (``pc sim params`` lists them; an unknown name is refused before
  anything runs), and runs whatever of the simulation is not cached::

      pc qual sim export -t yaml --at before -f sinks :block   # block.sinks.before.yaml
      pc qual sim export -t json :block                        # block.<simulation>.after.json, for each one
      pc qual sim export -t mjcf :block      # block.<simulation>.mjcf/: MuJoCo's scene, its meshes, its names
      pc qual sim export -t csv -f sinks :block                # block.sinks.csv: the trajectory

  ``-t csv`` is **the trajectory**, which no plugin writes: PartCAD writes it from the poses a plugin that hands
  them over (``feed: poses``) handed over -- the run made, or read back from the cache with its frames -- one row
  per body per frame: ``time_s,frame,body,x_mm,y_mm,z_mm,qw,qx,qy,qz``, where each body's origin is in
  millimetres in the scene's frame and how it is turned as a unit quaternion. A body a frame does not place has
  no row of that frame, and a body is one PartCAD named in the scene it wrote for the run: any other name a frame
  gives -- ``=1+1``, which a spreadsheet reads as a formula -- is refused, named, once, and has no row. A run its
  ``simulation.maxFrames`` cut says where, wherever its frames are handed out. It is declared under
  ``analysis: multibody: export:`` of ``//builtin/render`` (``trajectory.py``),
  and a plugin that hands over no poses -- nor keeps a ``csv`` of its own -- is refused before anything runs.

  A kept file is written as ``<object>.<simulation>.<extension>``, several or a directory under
  ``<object>.<simulation>.<type>/``, and a state as ``<object>.<simulation>.<at>.<yaml|json>``, under ``-O`` or
  the current directory -- the daemon sends their bytes, and no path of its own. A type the plugin does not
  keep is refused naming the ones it does, as ``keeps:`` on its ``analysis:`` declaration says (see
  :doc:`/plugins/simulations`), and ``--at`` with a type that is not a state is refused. An export judges
  nothing: a ``validation:`` that does not hold does not make it exit non-zero, and it writes no receipt. A
  simulation that could not be run does, once what the others kept is written, and so does one that kept none
  of the type asked for; each is said once, with why.

.. _qual-sim-render:

``pc qual sim render``
  Draw a simulation's run from what it left -- the render ``pc cae render`` is for an analysis (see
  :ref:`pc cae render <cae-render>`), and what ``pc cae render --multibody`` draws: the two are one. The run is the
  one ``pc cae multibody`` makes, read back from the
  cache when nothing it depends on has changed, and it is never simulated again to be drawn: the pictures the
  plugin took before anything moved and when it was over, and the recording of the whole run, are what is
  drawn from::

      pc qual sim render -f climbs -t png :rover               # the run on one sheet
      pc qual sim render -f climbs -t png --at after :rover    # one frame: 'before', 'after', or a time
      pc qual sim render -f climbs -t png --at 2.5 :rover      # the recording's frame at 2.5 s
      pc qual sim render -f climbs -t mp4 --from 1 --to 3 :rover   # two seconds of the recording, as MP4

  A ``png`` or a ``jpeg`` with no ``--at`` is **the sheet** of the run: the simulation's ``desc`` across the
  top, the picture before on the left and the one after on the right, each captioned with its time, an arrow
  from one to the other, and under them whether the ``validation:`` held (or that it states none), the
  criteria, how much time was simulated, the plugin (``<nickname> (<package>:<name>)``) and the scene.
  ``--no-legend`` leaves those last rows off. With ``--at`` it is **one frame**: ``before`` and ``after`` are
  the two pictures the sheet is made of, and a time in seconds is the frame of the recording then; a time past
  its end is refused with the run's length. A video type -- ``webm``, ``mp4`` and the rest of the ten a
  design's video takes -- is **the recording**, trimmed to ``--from`` and ``--to`` (its start and its end by
  default) and encoded again, by GStreamer, or by FFmpeg where there is no GStreamer (see
  :ref:`video-encoders`), in the type's own codec -- VP9 in a WebM -- or the one ``--codec`` names among those its
  container carries (``--codec vp8``, the one the Digital Thread asks for: its player plays no VP9). Every picture
  and every frame carries "Rendered by PartCAD" unless ``--no-credit``; the pictures a plugin hands back are not
  stamped, what PartCAD draws of them is.

  **A recording is from one viewpoint, at one size**, fixed when the run was asked for (by the scene's own
  ``render: png:`` -- see :doc:`/digital_thread/lifecycle/simulation`). So the viewpoint is part of which run it is:
  ``--view``, ``--viewport-origin``, ``--viewport-up`` and ``--turn`` name the run made from there -- read back from the
  cache, or run as any run is -- while ``--section``, ``--style`` and ``--background`` are refused before anything
  runs, saying which viewpoint it is from; ``--size`` scales what was recorded. ``output.formats`` says the same: a
  recorded run's types read no viewpoint.

  **A run whose plugin writes its poses** (``feed: poses`` on its ``analysis:`` declaration, as
  ``partcad-sim-mujoco`` and ``partcad-sim-gazebo`` do) is drawn by PartCAD itself, from where every body was frame by
  frame, so none of that is refused: any viewpoint, any size, any moment, any stretch, and ``-t glb`` -- the run as an
  animated glTF, its geometry once and each body moved by its poses, with no credit line and no legend::

      pc qual sim render -f climbs -t webm :rover                          # drawn by PartCAD, as the run goes
      pc qual sim render -f climbs -t png --view front --at 2.5 :rover     # another look; nothing runs again
      pc qual sim render -f climbs -t glb :rover                           # the run as an animated glTF
      pc qual sim render -f climbs -t glb --at after :rover                # the scene as the run left it, still

  ``-t glb --at before`` and ``--at after`` are **the scene with every body where that state puts it**, a node for each
  named as the state names it, and need no poses handed over: PartCAD holds the geometry of the scene it wrote, so any
  engine whose state says where its bodies are can be looked at so. ``--at <seconds>`` does need them, and none of the
  three goes with ``--from`` or ``--to``, nor with a run that handed over a mesh.

  A run whose plugin writes a mesh (``feed: mesh`` -- what deforms: a soft body, a free surface; see
  :ref:`sim-feeds`) is drawn the same way from the points of each frame: a frame at ``--at`` and the sheet on
  PartCAD's ramp, with a row saying the value's range, where the frames carry a value per point, and lit where they
  carry colours or nothing; a video of every frame of the stretch, drawn once the run is over; and ``-t glb``, the
  mesh once and a morph target a frame. A trajectory (``-t csv``) is refused, a mesh having no bodies, and a type a
  package supplies that says ``frames: mesh`` is handed the frames themselves -- as ``pc cae render`` hands such a
  type an analysis's steps, or a mode swinging, made into frames (see :ref:`a type that takes frames
  <output-frames>`).

  The frames are kept in the cache under the run's key, so another look at the same run runs nothing, and the
  scene's own viewpoint aims the run's pictures as it aims the design's. A video is drawn as the run goes and
  written as it grows -- a run that fails, times out or is stopped leaves the video of what ran -- in a sandbox
  that shares this machine's files and in one that is sent them (``useDockerRemote``, the ``remote`` sandbox)
  alike: there the frames are sent in as they land and the video is read out as it grows. While it grows a WebM or
  Matroska file says no length -- it is written as a stream, so that what has arrived plays -- and once it is closed
  it is written again as a file that says how long it is and where each moment is, and the pieces that changed are
  sent again, so the file written here is that one. A run's video is framed on where its bodies start, with as
  much room again around them, however it is drawn; drawn afterwards, a run that goes further than that is framed
  on all it went through. So one drawn as the run went, of a run that stayed in its picture, is the run's video,
  and is kept: the next ``pc qual sim render`` of the same video -- the same type, size, rate, viewpoint and codec --
  reads it back rather than drawing it again. A video of a run is at the run's own rate -- its feed's, 25 frames a
  second, or its recording's -- unless ``--fps`` asks fewer: then each of its frames is the run's nearest to it, and
  it lasts as long as the run; more than the run hands over is the run's own. The renderer of a video drawn as the
  run goes is started, and its scene loaded, before the run is -- in a sandbox that shares this machine's files it
  says so, and the run waits for it, a first one on a new state directory included -- so that no frame waits for
  it; and it says how far it has got, as a video of a result does: so many frames drawn of so many the run has
  handed over. Stopped with Ctrl-C, ``pc`` stops the run and says that the
  video of what ran is being closed, and waits for it, writing what arrives, so that the file left here says how long
  it is and plays what ran; a second Ctrl-C leaves at once, with the file as it is, and tells the daemon to stop
  closing it -- as a ``pc`` that is killed tells it by having gone. However a render is stopped -- Ctrl-C once or
  twice, ``pc`` killed, a timeout -- it leaves nothing beside the file it was writing under ``-O``, and nothing in the
  system's temporary directory: whatever its renderer made as it worked is named after that file and removed once
  the renderer is gone, as ``pc design render`` of a video does too. A
  ``partcad-service-remote-docker`` older than this release draws it once the run is over. A run read back from
  the cache is drawn straight away. It takes the object, ``-a``, ``-S``, ``-f``,
  ``--plugin``, ``-p`` and ``-I`` as ``pc qual sim export`` does, and ``-e`` for a package whose ``analysis:
  multibody: render:`` the file type is also read from. Each is written as ``<object>.<simulation>.<extension>`` -- with
  ``--at``, ``<object>.<simulation>.<at>.<extension>`` -- under ``-O`` or the current directory: the daemon sends
  the bytes, and no path of its own. A render judges nothing: a validation that did not hold is what the
  sheet says, and no failure of the command. A simulation that could not be run, or drawn, is said once and
  makes it exit 1 once the others are written. How a run's pictures are configured is in
  :ref:`how a run's result is drawn <record-render-config>`.

``pc qual add``
  Declare a qualification test of an object, writing ``<object>.qual.<subtype>.<name>`` into its package:
  ``pc qual add --other --path <package>:<plugin> --set lockfile=rover.yaml rover budgets`` declares a test
  a plugin supplies, resolved before anything is written; ``pc qual add --topology --set minArea=1.0 bracket
  tolerance-surfaces`` sets a built-in test's parameters; ``pc qual add --multibody
  --set validation=... block stands`` declares a simulation, a scenario of the object's ``multibody:``, which
  ``--path <package>:<engine>`` names the engine of. (``--simulation``, its name before, writes the same.)
  ``--set KEY=VALUE`` may be repeated, each value
  read as the same text is read in ``partcad.yaml`` (a value YAML would refuse or misread there, such as
  ``>5``, is the text itself). A test the object declares under that name already is refused unless
  ``--replace``.

``pc sim info``
  Show everything about a simulation engine -- the plugin a ``multibody:`` scenario names as its
  ``implementation:`` and ``pc cae multibody`` runs it in: its package and what the package says of itself, its script, the
  format a scene reaches it in (``format:``, ``formatOptions:``), what it runs in, and every parameter it
  declares. ``-e <package>:<name>`` names the engine; or an object -- a part, ``-a`` an assembly, ``-S`` a scene
  -- reads it from the object's simulation that ``-f <name>`` names, or from its first, and lists every
  simulation the object declares besides: its description, feature, scene, offset, engine, validation and
  ``params:``. ``--json`` prints the answer as a JSON object::

      pc sim info -e //pub/feature/simulate/mujoco:mujoco
      pc sim info -f sinks :block

``pc sim params``
  List the parameters a simulation engine declares -- what a simulation's ``params:`` sets -- as
  ``pc cae params`` lists an analysis implementation's, for the engine ``pc sim info`` would describe and with
  the same options. A package declares them as an analysis implementation does (see :ref:`cae-section`)::

      pc sim params -e //pub/feature/simulate/mujoco:mujoco

``pc comment add``
  Write a comment on an object -- or, with no object named, on the package -- into its ``partcad.yaml`` (see
  :ref:`comments`). ``pc comment add bracket -m "This face is **too thin**." --ref face:12`` starts a thread
  about one face of a part, and ``--ref 'faces(">Z")'`` or ``--ref 'faces().sort_by(Axis.Z)[-1]'`` about the
  face a CadQuery or a build123d selection selects; ``--reply <n>`` answers thread ``n`` instead, by the index ``pc comment list``
  shows; ``--attach <file>`` names a file of the package that goes with it, and may be repeated. The text is
  Markdown, and ``-m -`` reads it from standard input. The comment is signed with ``git config user.name`` on
  the machine the command runs on -- never the daemon's, which can be somebody else's -- and dated now, in UTC;
  ``--author`` signs it with another name. The object is found by its name whatever its kind, and ``--kind``
  names any kind, a provider's or a colour's included. ``-p <name>=<value>`` is taken as every command that
  names an object takes it, and changes nothing: a comment is on the object's declaration, whatever the values.
  Text that ``partcad.yaml`` would render as a Jinja2 template (``{{``, ``{%``, ``{#``) is refused, as is a
  declaration a YAML anchor shares with another: write those by hand.

``pc comment list``
  The threads of comments on an object -- or, with no object named, on the package -- each with the index
  ``pc comment add --reply`` answers it by, what it is about, and every comment of it, oldest first.
  ``--json`` prints them as the daemon answered.

.. _pc-info:

``pc info``
  Show detailed information about a part, assembly, scene, or software, including its parameters -- or about a
  colour, a material or a finish. Name the object as ``...:<name>`` to report every object of that name from here
  down, or pass ``<package>...`` as the package with no object at all to report each package of a subtree (see
  :ref:`recursive-names`).

  A **colour, material or finish** (see :ref:`cmf`) is named the way an object is::

      pc info //pub/std/manufacturing/material/metal:steel-1018
      pc info :pla                                       # one of the current package
      pc info "//builtin/color:rgba;color=C91A09FF"      # an instance of a parametric one; or -p color=C91A09FF
      pc info ...:water                                  # the one of that name in each package from here down

  It prints the declaration's configuration -- an instance of a parametric one with the values it was named with,
  and its fields rendered with them -- and what it says of itself. For a material that is what a part made of it
  reports as ``Material``: its formal and full names and description, its ``Density`` in kg/m³, a fluid's
  ``Viscosity`` in Pa·s, its ``Youngs modulus``, ``Poissons ratio`` and ``Yield strength`` in Pa, its ``Thermal
  conductivity`` in W/(m·K), its coefficient of friction ``Mu``, the colour it claims, its tags and its URL. A colour
  says what it is drawn in, a finish how rough and how metallic it looks. An **alias** (``type: alias``) is shown as
  itself -- its name, ``Alias of`` what it names as written, and ``Resolves to`` the declaration at the end of the
  chain -- with the facts of that declaration, which are the ones it has; one that resolves to nothing says why.

  A name is looked for among the package's **objects first**, as every command looks for one, so a name an object
  has is that object, as it always was. Only a name no object of the package has is looked for among its colours,
  materials and finishes, and since each of those three kinds keeps names of its own, it is **every** one of them
  that has the name, each under a heading naming its kind (``COLOR:``, ``MATERIAL:``, ``FINISH:``): a vendor's
  ``Zinc-Plated`` is often a colour and a finish both. ``--color``, ``-m``/``--material`` and ``--finish`` say which
  kind the name is. They skip the lookup, and they are how a declaration that shares its name with an object is
  reached: ``pc info -m bolt`` is the material when the package also has a part called ``bolt``. A name that is
  nothing at all is reported as missing in the words a missing object is.

  Where the object says what it is made of, the material it names is resolved and reported as
  ``Material`` — the formal and full names, the density in kg/m³, the coefficient of friction and the
  tags the catalogue states — rather than as the bare reference the configuration beside it already
  shows. A reference nothing answers to is reported as it was written, with the error, which is why no
  mass and no friction came from it. See :ref:`materials`.

  A part or an assembly with a solid in it also gets ``MassProperties``: its ``volume``, ``density``,
  ``mass``, ``centerOfMass`` and ``inertia``, each as its ``value``, its ``unit`` and its ``source`` —
  ``stated`` where the part says so itself, the material that lent it, or how it was derived from the
  solid. An assembly's are its parts' added up, in the assembly's own frame: the masses summed, the centres
  combined, and each part's inertia moved to the combined centre and added. A part whose mass is not
  known — it states none, and is made of nothing that states a density — is reported as such rather than
  given one, and an assembly says which of its parts those were. A part that names no material is weighed at the
  one its source makes every solid of, where there is one (see :ref:`properties`). These are the values an export whose file
  type declares ``properties: true`` is handed -- URDF, and the simulation formats the plugins write -- so
  what ``pc info`` says a part weighs is what a simulation of it weighs. See :ref:`properties`.

  For anything with geometry it also reports what PartCAD **measured** when it built it:
  ``BoundingBox`` as ``min``, ``max`` and ``size`` in millimetres, and -- for anything holding a solid --
  its ``Volume`` in cubic millimetres with ``Solids`` saying how many solids that is the volume of. Neither
  can be read off a declaration: a part is a script, a file or a boolean of two others, and the only way to
  know how big it is, is to have built it. A sketch, a shell or a wire has a box and no volume; a negative
  volume means the faces are oriented inward and is reported as it stands.

  For an object read from a **file**, it also reports what the file itself states -- a STEP part or assembly
  (and a ``kicad`` part, which produces one) its header, products, layers and user-defined properties; a DXF
  sketch its layers, units and the elements carrying extended data. That last is where a sheet metal bend
  states its ``angle``, ``radius`` and ``direction``; see :ref:`sketch-annotations` and :ref:`sheet-metal`.
  Both formats report those pairs the same way, keys lower-cased and values as the file states them, so what
  reads them need not know which format answered.

  Reporting every layer rather than only the ones a sketch reads is deliberate: a layer filter that matched
  nothing and a layer that is not in the file both produce a sketch with nothing in it, and this is what
  tells them apart.

  An **IFC** part reports what the file says of itself (``IFC``: its schema, the application that wrote it,
  the project and its length unit) and of its element (``IfcElement``: its class, type, name, description,
  predefined type, the storey it is in, its material -- the layers of one made of several -- and its property
  sets and quantities); an IFC assembly reports the file and what it holds (``IfcElements``: how many of each
  class, and how many port connections). See :ref:`IFC files <ifc-files>`.

  Every object reports the ports it declares under ``Ports``, each with its ``location``. A part whose file
  defines ports of its own -- an IFC element's ``IfcDistributionPort`` -- also reports, separately, the ones
  the file defines that the part does **not** declare, under ``UndeclaredPorts``: each with the ``location``
  the file puts it at, in the part's own frame and moved with its ``offset`` and ``scale``, and with what the
  file says of it (its flow direction, its system, the port of the element it is connected to). A port the
  part declares under the same name is the part's, wherever it declares it, and is not listed there. That is
  how a part added with ``pc add part`` -- which declares no ports -- says where it can be connected, and
  what to copy into its ``ports:``; ``pc import part`` declares them all.

``pc params``
  List the parameters an object declares -- what ``-p <name>=<value>`` and ``<object>;<name>=<value>`` set --
  one line each: its name, type, default, bounds (``min``/``max``) or allowed values (``enum``) and
  description, the last three where declared. The object is found as ``pc info`` finds it, by its name whatever
  its kind, or with ``-i``/``-a``/``-s``/``-S``; ``--json`` prints the list as a JSON object. ``pc info``
  says everything else about the object::

      pc params :spacer
      pc params --json //pub/robotics/parts/gobilda:gear-28t

.. _compare:

``pc compare <reference> <current>``
  Read one part or assembly against another: the second, the *current* object, against the first, the
  *reference* it is held to -- a redesign against the part it replaces, a generated part against the STEP file it
  was asked to reproduce, a printed part's scan against its model. Each name is resolved the way any object's is
  (``-P`` selects the package of a bare one), and an object with parameters is named with its values,
  ``'bolt;length=10'``::

      pc compare bracket-v1 bracket-v2
      pc compare //pub/std/metric/cqwarehouse:fastener/hexhead-iso4017 :my-bolt --surface-distance 0.5
      pc compare :bracket-v1 :bracket-v2 --max-mass-difference 2 --json
      pc compare :housing-v1 :housing-v2 --max-displacement-difference 1

  It reports, for each of the two and then the difference (the current one's less the reference's, and as a
  percentage of the reference's):

  - the **volume**, in mm³ -- a part's measured solid, an assembly's parts added up, as ``pc info`` reports it;
  - with ``--displacement``, the **displacement**, in mm³ -- what the object would push aside if it were
    submerged: its volume and every void sealed inside it, which a hole right through it is not, since water
    reaches that. Each solid displaces what its outer shell encloses, and an assembly what its parts' solids
    each do, added up -- a space only several of them close off together is not in any one of them. Two
    objects of the same material and different voids have the same volume and different displacements, and it
    is the displacement that says whether one fits where the other did. It is measured in a sandbox, so only
    when it is asked for; the JSON says how many sealed voids each holds (``cavities``);
  - the **mass**, in kg -- stated, or worked out from the volume and the material's density (see
    :ref:`properties`). A mass that cannot be known is said to be, with the reason, rather than given one; an
    assembly some of whose parts weigh nothing known has none here, because the total of the others held
    against another object's would be a difference that is not there;
  - the **tolerance** each is to be made to (its ``tolerance:``, or what its STEP file states), and the two
    added up: the **allowance**, how far apart two surfaces each made within its own tolerance can be. A
    tolerance nobody stated counts as nothing; a STEP file that tolerances each feature differently states no
    one number, and there is then no allowance.

  ``--surface-distance <mm>`` also measures how far the current object's **surface** is from the reference's.
  Points are chosen on the reference no two of them closer than that many millimetres: every vertex, whatever
  the spacing; then points along every edge, each at least that far from every point already taken; then points
  over every face, the same way. Each is measured along the reference's normal there, out of its material: the
  distance is how far along that line the current object's surface is -- positive where the current object
  stands outside the reference, negative where it stands inside. A vertex or a point of an edge is on several
  faces and is measured along each of their normals, the nearest answer counting, so a box grown by a millimetre
  is a millimetre away at its corners too. A point none of whose normals meets the current object -- the rim of
  a reference larger than it -- is measured to its nearest point instead, and counted apart. The report gives
  how many points were measured where, the signed minimum and maximum, the mean and the RMS, the median, 95th and
  99th percentiles of the distance, how many points are further apart than the allowance, and where the furthest
  ``--worst`` of them are (ten by default).

  Choosing the points is linear in the number of candidates (a spatial hash answers "is anything closer than
  the spacing" for each), and every point is one intersection in the sandbox, so the spacing is what decides how
  long it takes: about the surface's area over the spacing squared points. A spacing that would need more than
  200,000 points is refused, and the message says which spacing would do. The two objects are compared where
  they are: nothing moves one onto the other, so two of the same shape whose origins differ are as far apart
  as their origins are.

  It exits non-zero when something it was held to does not hold: the surface, whenever it was measured, against
  the allowance -- every point within it, and none with nothing to measure to -- and ``--max-volume-difference``,
  ``--max-displacement-difference`` (which measures the displacements, as ``--displacement`` does) and
  ``--max-mass-difference`` (in percent of the reference's) when they are given. Held to nothing, it is a
  report and exits zero. ``--json`` prints the whole comparison as one JSON object on standard output. The same
  limits can be written into the current object's declaration, as a ``match:`` requirement that ``pc qual test``
  checks -- ``pc req add match <current> <reference> --mass 5 --volume 10`` writes one (see :ref:`pc-req` and
  :ref:`requirements`).

.. _pc-manuf:

``pc manuf``
  What you make things with, and what you make rather than buy: ``pc manuf shops``, ``pc manuf tools`` and
  ``pc manuf bvb``. All three are about your own machine, in its internal state directory, and change no package.

.. _pc-manuf-shops:

``pc manuf shops``
  List, make, change and remove your shops: where your tools and your Build vs Buy choices are kept (see
  :ref:`tools-shop`). A shop is referred to by its *alias*; its *name* is what it is called, for people.

  .. code-block:: shell

    pc manuf shops list                               # '*' marks the one in use; '-j' for JSON
    pc manuf shops add lab --name "The lab at work"   # an empty one
    pc manuf shops update lab --name "Room 12"        # or '--desc' to say what it is
    pc manuf shops update lab --alias room12          # refer to it by another alias
    pc manuf shops remove room12                      # '--force' removes what it holds as well

  ``default`` ("My garage", until you call it something else) is always there: it is neither removed nor given
  another alias. Which shop is in use is the ``shop`` option of the user configuration, or ``PC_SHOP``.

.. _pc-manuf-tools:

``pc manuf tools``
  Find tools, and list, add, change and remove the ones in a shop: ``--shop <alias>``, or the one in use (see
  :ref:`tools-list`).

  .. code-block:: shell

    pc manuf tools find                                # the tools there are to add, '*' on those the shop has
    pc manuf tools add //builtin/tools:screwdriver     # the first of its type is the default of it
    pc manuf tools add --default //our/tools:large     # and so is one that is said to be
    pc manuf tools list                                # '-t driver' for one type, '-j' for JSON
    pc manuf tools update --no-default //our/tools:large
    pc manuf tools remove //our/tools:large            # the object it is stays where it is

  A tool is a part or an assembly with a ``tool:`` section. ``add`` asks the daemon what it says, keeps its full path
  and its type, and refuses one that is no tool. ``update`` reads the type again.

.. _pc-bvb:

``pc manuf bvb``
  Show what of a part or an assembly is built and what is bought, and choose. Every line is an object it is made
  of -- a part, a stock or a sub-assembly -- with how many are needed, whether it is built or bought, and, where
  only one of the two is possible, why.

  .. code-block:: shell

    pc manuf bvb :frame                              # show the lines
    pc manuf bvb --build bracket :frame              # build the brackets rather than buy them
    pc manuf bvb --buy bracket --build panel :frame  # several at once
    pc manuf bvb --reset bracket :frame              # forget what was chosen; '--reset-all' forgets everything

  These are the choices of the IDE's **Build vs Buy** tab (see :ref:`dt-manufacturing-bvb`): kept on this machine,
  for this object and no other, and followed by ``pc bom``, ``pc supply find|quote``, ``pc instructions`` and ``pc
  qual test``. A line that can be either is bought until it is chosen to be built. A line is named in full, or by
  its name alone -- looked for in the object's own package first, and in the others if only one has it.

  A choice that would not be followed is refused and nothing is saved: the other one of a line that can only be one of
  the two, either of one that can be neither, and any for one used only in what is bought whole. Choices made for the
  contents of a sub-assembly are forgotten when it goes back to being bought, and named as they are; every other
  choice stays, one that cannot be followed today included. A sub-assembly that can be neither bought nor built is
  listed as *incomplete*, and its contents after it, since ``pc bom`` lists those in its place.

  An assembly that is sold itself is a line of its own table. Until ``--build`` is given for it, ``pc supply`` buys
  it whole, whatever is chosen for what it is made of, and the table says so; ``pc bom`` and ``pc instructions``
  are always about what it is made of. Use ``-P`` to name the package, ``-p <name>=<value>`` to set parameters, and
  ``-j``/``--json`` for JSON on standard output. ``--shop <alias>`` makes the choices in another shop than the one
  in use. ``pc bvb`` is this command under the name it had first, and still works.

``pc bom``
  Print the bill of materials of a part, an assembly or a scene: what has to be procured to have it, with how
  many of each are needed and, where the object says so, the vendor and the SKU to order it by.

  - A part is what one of it is procured as: the part itself when it declares a ``vendor`` and an ``sku``, or
    says neither how it is bought nor how it is made; the stock it is made from when it has ``manufacturing:``
    instructions -- followed while that stock is made in turn, down to what is bought, and listed with
    ``kind: stock``; and nothing at all when it is made from nothing it names (printed, formed).
  - A sub-assembly that declares a ``vendor`` and an ``sku`` is one line item, ordered whole, and its own
    contents are left out. Any other sub-assembly is expanded into its own bill of materials, by these same
    rules.

  What is built and what is bought is also what was chosen with ``pc manuf bvb``, or in the IDE's **Build vs Buy** tab,
  for this object, kept on this machine under ``~/.partcad/shops/<shop>/bvb/`` and sent with the request, as ``pc
  instructions`` sends it: a part chosen to be built is listed as its stock although it declares an ``sku``,
  and a sub-assembly chosen to be built as what it is made of although it is sold assembled. Where nothing was
  chosen, the rules above apply, which is what buying everything that can be bought means.

  This is the rule ``pc supply`` fills its cart by, so the two agree on every count -- except of an assembly that is
  itself sold and was not chosen to be built, which ``pc supply`` buys as one item and ``pc bom`` still looks into.
  Whether a supplier has
  something today is the supply quote's question; the bill of materials goes by what the model declares, and
  answers offline. Use ``-P`` to name the package the object comes from, ``-p <name>=<value>`` to set
  parameters, and ``-j``/``--json`` to produce JSON on standard output instead of a table.
  ``-s``/``--stop-at-purchasable`` is still accepted and changes nothing: a sub-assembly that declares a vendor
  and an SKU is always ordered whole now.

  The :ref:`software` the parts and the assembly ship with is listed under a heading of its own, counted
  apart from the hardware. Each software line names the package it came from and the revision of that
  package, because a firmware image — unlike a bracket — is a different file once its package publishes
  again.

.. _cae:

``pc cae``
  Run the scenarios of an engineering analysis of a part -- or, for a flow, of an assembly -- and report what each
  one found. Subcommands, each its own question:

  - ``fea`` — finite element analysis: does the part hold up under what it carries;
  - ``dynamic`` — dynamic (modal) finite element analysis: at which frequencies does it ring, held as it is;
  - ``thermal`` — heat transfer: how hot does it get, heated and cooled as it is;
  - ``cfd`` — computational fluid dynamics: how does a fluid flow through it, or around it;
  - ``multibody`` — what does it do once it is placed in a world and the world is switched on: does it stand, does
    it stay stacked, where does it end up (see :ref:`below <cae-multibody>`: it leaves a run rather than a model, and
    is asked of a part, an assembly or a scene);
  - ``warpage`` — how far does a print come out from its design (see :ref:`below <cae-warpage>`: it declares no
    scenarios).

  Most of what follows is about the first four.

  Each takes one object, and runs every scenario of the analysis it declares, one after another -- or with
  ``-f <scenario>`` only the one of that name::

      pc cae fea :bracket                 # every FEA scenario of the bracket
      pc cae fea -f loaded :bracket       # one of them
      pc cae dynamic :bracket
      pc cae thermal :heatsink
      pc cae cfd -i //pub/feature/cae/openfoam:cfd :duct
      pc cae info fea :bracket            # who analyses the bracket, with what, and its scenarios
      pc cae params fea                   # what the FEA implementation can be tuned with
      pc cae fea -I mesh_size=0.02 :bracket   # a finer mesh, for this run only
      pc cae fea --remesh //pub/feature/remesh/quadwild-bimdf:quadmesh :bracket   # remeshed into quads first
      pc cae fea --no-remesh :bracket     # as it is, whatever the scenario's 'remesh:' says

  The part declares its boundary conditions in a section named after the analysis, as a map of named
  **scenarios** -- every question of that kind it is asked, each under a name of its own. The name is what ``-f`` selects, what a report prints beside the findings, what names the
  model file, and what the IDE lists on the analysis's tab. Each analysis reads its own keys. Every key names
  interface types the part implements, in one of two shapes. A *set* — ``fix:``,
  ``outlet:`` — is a list of interface types, or a map from an interface type to the instances of it meant. A
  *value* — ``load:``, ``temperature:``, ``heat:``, ``convection:`` — is a map from an interface type to one
  value for all of its instances, or a nested map naming the instance::

      parts:
        bracket:
          type: build123d
          path: bracket.py
          fea:
            loaded:               # a scenario, by name
              desc: A full shelf on it
              feature: carries-a-shelf   # the requirement it demonstrates
              fix:
                - m3-screw        # every instance of it is held
              load:
                hook: 5 kg        # every instance carries this
                rail:
                  left: 30 N      # one named instance carries this
                  right: 30 N
              # what the answer has to be, in N, mm and MPa
              validation: peak_von_mises <= 120 and peak_displacement <= 0.5
            hook-only:            # another, asked of the same part
              fix:
                - m3-screw
              load:
                hook: 10 kg
          dynamic:
            bolted-down:
              fix:
                - m3-screw        # held, and left to ring
          thermal:
            in-use:
              temperature:
                m3-screw: 40 C    # held at a temperature
              heat:
                hook: 2 W         # heat put in through the port's surface
              convection:
                rail: 10          # cooled by the air, W/(m^2*K)

  A condition is applied to the ports of the instances it names. A part keeps one port of a name, so two
  interfaces it implements unnamed whose ports have one name (``p`` of each) leave it one port ``p``, at the place
  of one of them: PartCAD warns when a condition names either one, rather than applying it at the other's place
  without a word. Naming the instances (``implements: {left: one, right: two}``) tells their ports apart
  (``one-p``, ``two-p``).

  Beside its conditions, every scenario takes ``desc:``; ``feature:``, the feature of the part's
  :ref:`requirements <requirements>` it demonstrates (a name or a list, which the IDE's Requirements tab lists
  beside the simulations that name it, and which ``pc qual test`` fails when the requirements declare no such
  feature); ``implementation:`` (see below); and ``params:``, the implementation's parameters for this scenario
  alone -- a finer ``mesh_size`` where the load is concentrated, say -- over what its configuration says, and
  under what ``-I``/``--impl-param`` says for one run (see below). ``-p`` is not that: it sets the *part's*
  own parameters, as it does for every command. A scenario cannot be named after any of those keys or after a condition,
  which is what tells a map of scenarios from the one unnamed set of conditions a section used to be. That form
  -- ``fea: {fix: [...], load: {...}}`` -- is still read, as one scenario named ``default`` whose model keeps the
  name it always had, and PartCAD warns once that it is deprecated.

  .. list-table::
     :header-rows: 1

     * - section
       - keys
       - meaning
     * - ``fea:``
       - ``fix:``, ``load:``
       - held still; pulled on
     * - ``dynamic:``
       - ``fix:``
       - held still; the natural frequencies of the rest are found
     * - ``thermal:``
       - ``temperature:``, ``heat:``, ``convection:``
       - held at a temperature; a power put in; cooled by a film coefficient against the ambient. Every other
         surface is insulated
     * - ``cfd:``
       - ``load:``, ``outlet:``, ``fix:``
       - where the flow is driven in; where it leaves, at the reference pressure; walls. The part is the fluid
         volume, and every surface that is neither an inlet nor an outlet is a wall
     * -
       - ``domain:``
       - where the fluid is: ``self``, the part itself, which is what a scenario means that does not say;
         ``inside``, the cavity the solids enclose; or ``around``, the world around the object, which takes none
         of the three keys above. An assembly states ``inside`` or ``around``
     * -
       - ``scene:``, ``medium:``
       - with ``domain: around``, the world the object is in: a :ref:`scene <scenes>`, with its gravity, its
         medium, its surface and its ground; and a medium of the scenario's own, over the scene's, written as a
         scene writes one. One of the two has to name a fluid: nothing flows in a vacuum. No implementation in
         the public index answers ``around`` yet (see :ref:`cfd-around`)
     * -
       - ``stream:``, ``ground:``, ``reference:``, ``offset:``, ``disk:``
       - with ``domain: around``, how fast the fluid goes and which way; the floor under the object; what the
         coefficients are made with; where the object is in its scene; and a rotor's push on the fluid. Each is
         described in :ref:`cfd-around`

  **A sweep.** ``speed``, ``yaw`` and ``pitch`` under ``stream:`` may each be a list. The scenario is then run at each
  combination of them, a **point**, its measurements are lists in the order of the points, and one ``validation:`` is
  held to all of them. ``pc cae cfd`` prints what each point measured on a line of its own, and writes a model for each,
  ``<object>.cfd.<scenario>.<point>.<extension>`` (``chair.cfd.gale.yaw_45.glb``). ``pc cae export`` and ``pc cae
  render`` write a file for each, or, with ``--point yaw=45``, for that one alone.

  **What each is asked of.** ``fea``, ``dynamic``, ``thermal`` and ``warpage`` are a part's: a load on the whole of
  an assembly says nothing about which of its members bears it, so an assembly is analysed part by part. ``cfd`` is
  asked of a part or of an assembly, which a fluid meets as one body; ``-a`` says that the object is one, and is not
  needed, since a name is one object of its package. ``multibody`` is asked of a part, an assembly (``-a``) or a scene
  (``-S``). A section on an object it is not for is refused, by PartCAD and
  by ``pc lint`` alike.

  .. _cae-multibody:

  ``pc cae multibody`` **places the object in a world, switches the world on, and says what became of it.** Its
  scenarios are the object's ``multibody:`` section: the scene the object is placed in and where, who runs it, and
  the ``validation:`` that has to hold over the state the run began in (``before``) and ended in (``after``), and over
  what PartCAD knows of the object (see :doc:`/digital_thread/lifecycle/simulation`)::

      pc cae multibody :block                        # every scenario of the block
      pc cae multibody -f sinks :block               # one of them
      pc cae multibody -S -i //pub/feature/simulate/gazebo:gazebo stable    # a scene, in another engine
      pc cae multibody --json :block                 # each run whole: both states, and what each criterion read
      pc cae export --multibody -t yaml --at before :block   # block.<scenario>.before.yaml
      pc cae render --multibody -t webm :block       # block.<scenario>.webm: the run

  It prints, for each criterion, whether it held, and what PartCAD measured for the ones that did not; it exits
  non-zero when one does not hold or a run could not be made. A scenario that states no ``validation:`` is run and
  said to have run. It writes no model, so it takes no ``-O`` and no ``--remesh``, and no receipt, which is ``pc qual
  test``'s to write: ``pc qual test -f multibody`` holds the object to the same scenarios.

  Which frequencies a part rings at is another analysis: ``pc cae dynamic``, Dynamic FEA.

  What a run left is handed out by the same commands as any analysis's, ``pc cae export --multibody`` and ``pc cae
  render --multibody``, asked for on its own rather than beside another analysis, and with no analysis named when it
  is all the object declares. They are ``pc qual sim export`` and ``pc qual sim render`` under another name -- the same
  files, the same names -- and take what is a run's alone: ``--at before|after|<seconds>``, ``--from``, ``--to`` and
  ``--style`` (see :ref:`pc qual sim export <qual-sim-export>` and :ref:`pc qual sim render <qual-sim-render>`).
  ``pc cae info multibody`` says who runs the scenarios and lists the state a criterion reads, and ``pc cae params
  multibody`` the engine's parameters.

  .. _cae-warpage:

  ``pc cae warpage`` **is asked of a part printed on a filament printer**, one whose ``manufacturing:`` has an
  ``fff:`` section, and it needs nothing else: what the part is printed at is the printer's, under ``fff:``, what it
  does as it cools is the material's, and what it is held to is the general tolerance of the design ``source:``
  names. So it has no scenarios and no ``-f``, and no remeshing. It prints the faces and edges that are out of
  tolerance, the furthest first, and how close the rest come, and exits non-zero when one is out or cannot be judged;
  ``--json`` prints all of them::

      pc cae warpage :bracket-printed
      pc cae warpage -I element_size=1.2 :bracket-printed     # coarser, and faster

  A figure nothing states is an error that names it and where it goes. A ``warpage:`` section is what makes
  ``pc qual test`` check it, and may hold ``feature:``, ``implementation:`` and ``params:`` and nothing
  else: neither it nor ``-I`` says what the part is printed at. See
  :doc:`/digital_thread/lifecycle/analysis_warpage`.

  An analysis refuses a key it does not read: ``outlet:`` on a stress analysis, or ``fix:`` on a heat one, would
  read as a boundary condition and not be one.

  A ``load`` value is a **force**. It may be written as a number and a unit — ``n``, ``nm``, ``mn``, ``kn`` or
  ``newton`` for force, ``mg``, ``g``, ``kg``, ``ton``, ``tonne``, ``lb`` or ``pound`` for mass — matched
  case-insensitively, with or without a space in front of it and with or without a plural ``s``. A bare number
  is a **mass in kilograms**, which is what "the shelf carries 5" means. A mass is weighed into a force at
  9.8 N/kg, so what is stored and handed to the solver is always newtons.

  A force so written is a magnitude, and the implementation applies it the way it always has — CalculiX straight
  down, along -Z, which is where a weight goes. A ``load`` may also be **three** of them, ``[x, y, z]`` in the
  part's own frame: a force *with a direction*, which is what a simulation measures acting on a part (see
  :ref:`sim-loads`). And an ``fea:`` scenario takes one key that names no interface, ``gravity:``, the
  acceleration of free fall the part is analysed in, in m/s² and the part's own frame — for a part a simulation
  found upside down, or accelerating, whose weight is then its mass times ``g - a``. Without it the
  implementation weighs the part under its own gravity::

      fea:
        dropped:
          fix:
            //pub/robotics/parts/gobilda:4xM4-16mm-pattern-threaded-thru-4mm: [outer]
          load:
            "//pub/robotics/parts/gobilda:gear-28t;module=1.25,shift=0.2":
              "13-tooth": [0 N, -2.7 N, -155.2 N]    # the tooth the worm holds it by
          gravity: [0, -8.962, -3.990]               # the gear stands on its edge here

  A name under an interface is one of its instances, or one of their **ports**: a gear draws each tooth as a
  port of one instance, so a tooth is loaded by its port's name. That is a whole example, in
  ``examples/feature_simulate_fea``: the gear in a robot arm's knee, under what the worm holds it with at the end
  of a simulation of the arm -- the scenario the ``/pc:cae-fea-from-sim`` skill adds, named after the
  simulation it came from.

  Both have to be *read* by the implementation, and one that does not would answer as if they had not been
  written. So an implementation says which it reads (``reads:`` on its file type, see :ref:`cae-section`), and an
  analysis that states one is refused by an implementation that does not, naming it and what to do about it.
  ``//pub/feature/cae/calculix:fea`` reads both. A ``temperature`` is in **degrees
  Celsius**, and ``300 K`` or ``100 F`` are converted; a ``heat`` is a **power**, in watts (``mW`` and ``kW``
  are understood), put in through the whole of the port's surface; a ``convection`` is a **film coefficient** in
  W/(m²·K).

  **Where a condition lands** is the surface its port stands for. A port is a coordinate frame; when its
  interface draws it with a sketch — ``sketch:`` on the port, often a ``basic`` ``circle:`` — the sketch,
  placed by the port's frame with Z out of the surface, is that surface. PartCAD imprints every port's sketch on
  the part before the implementation runs and hands it the faces each port covers, and their area is what a
  force or a power is spread over: an inlet drawn as the bore's circle is exactly the bore. A port with no
  sketch covers the face it lies on, when it lies on one.

  A sketch that lies on no surface — a gear tooth's cross-section at its pitch circle, a hole's outline drawn
  over the hole — still says where its port is, and the condition is applied to the surface around it instead:
  everything within ``port_radius`` of the port (a fraction of the part's largest dimension, 5 % unless the
  implementation says otherwise — the same neighbourhood an implementation that loads mesh nodes near a port
  takes). PartCAD divides a plane, a cylinder, a cone, a sphere or a torus where that neighbourhood ends, and takes
  a freeform face that comes that near whole, because a curve drawn on one is what a mesher fails on. Either
  way the analysis warns, naming the port and the area it loaded: the port's frame is still worth correcting.

  The model each scenario produces is written to ``<part>.<analysis>.<scenario>.<extension>``
  (``bracket.fea.loaded.glb``, with a ``/`` in the name written ``_``) and saved as it stands. Two scenarios of
  one section whose models would be one file -- ``arm/held`` and ``arm_held``, or ``Loaded`` and ``loaded``,
  which are one file wherever a filesystem ignores case -- are refused rather than left to overwrite each
  other's. Which format the model is — 3D or 2D — is the implementation's choice, and PartCAD does not convert
  it. The **findings** are the other half of the answer: a JSON array of
  what the analysis has to say about the part, printed as a table under the scenario it is of, or with
  ``--json`` as one array of every scenario's findings, each carrying the ``scenario`` it is of. ``--json
  --whole`` prints the scenarios themselves, as ``pc cae multibody --json`` prints its runs: each with its
  ``measurements``, what its ``validation`` came to, its ``findings`` and, of a sweep, its ``points``.

  .. _cae-validation:

  **What the answer has to be** is the part's to say, beside the load it is for. The findings are the
  implementation's opinion, against thresholds of its own (CalculiX's ``safety_factor`` and
  ``max_displacement``); a scenario that states ``validation:`` holds the part to a limit of its own instead -- a
  Python expression, the kind ``multibody:`` writes, over the numbers the implementation **measured**, true when
  the part is what it has to be. So the limit lives with the part and the solver is neutral -- it measures, and
  the part judges. The names an expression reads are PartCAD's, in PartCAD's units, so that it means the same
  whichever implementation ``-i`` picks. They are the numbers every implementation in the index can work out for
  the analysis:

  =============  ======================  =========  ===============================================================
  Analysis       Name                    Unit       What it is
  =============  ======================  =========  ===============================================================
  ``fea``        ``peak_von_mises``      MPa        the highest von Mises stress anywhere in the part
  ``fea``        ``peak_displacement``   mm         the furthest any point of the part moves
  ``fea``        ``reaction``            N          the magnitude of the total force the fixtures hold the part with
  ``dynamic``    ``first_frequency``     Hz         the lowest natural frequency of the part, held as it is
  ``dynamic``    ``frequencies``         Hz         the natural frequencies found, lowest first, as a list
  ``thermal``    ``peak_temperature``    °C         the highest temperature anywhere in the part
  ``thermal``    ``min_temperature``     °C         the lowest temperature anywhere in the part
  ``cfd``        ``flow_rate``           m³/s       the volume of fluid leaving through the outlets each second
  ``cfd``        ``peak_speed``          m/s        the highest speed of the fluid anywhere
  ``cfd``        ``mean_speed``          m/s        the flow rate over the outlets' area
  ``cfd``        ``pressure_drop``       Pa         the static pressure the flow is driven across, inlets to outlets
  ``cfd``        ``reynolds``                       the Reynolds number at the outlets: laminar below about 2300
  =============  ======================  =========  ===============================================================

  A structural analysis is in N, mm and MPa -- one consistent set, since a newton per square millimetre is a
  megapascal -- a temperature is in degrees Celsius, as a part states one, and a flow is in SI, which every flow
  solver works in and every flow threshold is written in. A lower bound on ``reaction`` is how a validation proves
  the load actually landed on the part; ``frequencies`` is a list, so ``min(frequencies) > 200`` and
  ``len(frequencies) >= 3`` read as they look. An implementation reports these as ``measurements`` beside its
  findings, and may measure more under names of its own, which an expression reads the same way; all of them are
  ``measurements`` too, which is how a name that is not a Python name is read. An expression that reads a name the
  implementation did not measure fails its scenario and says what it did measure, rather than letting the part
  pass unjudged. ``pc cae info <analysis>`` lists the names; the run prints the expression, whether it held and
  every measurement it was judged on. A validation is not part of what the implementation is asked, so editing
  one judges the last solve again without solving again, and one that is not a Python expression is refused
  before anything is solved. It may be several criteria, a list or a map of names, each judged on its own; it may
  read what PartCAD knows of the part itself (``mass``, ``weight``, ``bounds``...); and a ``%...%`` in it is worked
  out over the part's parameters. See :ref:`criteria`.

  A scenario that states a validation is judged by it **and** by every finding the validation does not replace.
  A finding made by one of the implementation's own thresholds says which, as ``limit`` -- the parameter that
  decided it, such as ``max_displacement`` -- and is printed with ``[limit: max_displacement, which the
  'validation' replaces]``: it does not decide. Any other finding still fails the scenario, because it says that
  the numbers are not to be trusted rather than that they are too high -- a port that reached no material, a flow
  that did not settle -- and a limit held against numbers like that holds nothing. An implementation that marks
  none of its findings is judged by all of them.

  ``pc cae`` exits non-zero when a scenario fails by that rule -- its validation does not hold, or it found
  something its validation does not replace, or, for a scenario that states none, it has any finding at all -- or
  when a scenario did not run: each says why in the log, and the others are run all the same, so it can be used
  as a gate. A validation that does not hold is one of the findings ``--json`` prints, with ``where:
  validation``.

  Who runs the analysis is ``<package>:<file type>``. It defaults to the :doc:`user configuration
  </maintenance/automation>` option named after the analysis — ``caeFeaImplementation`` (``//pub/feature/cae/calculix:fea``),
  ``caeDynamicImplementation`` (``//pub/feature/cae/elmer:dynamic``), ``caeThermalImplementation``
  (``//pub/feature/cae/elmer:thermal``), ``caeCfdImplementation`` (``//pub/feature/cae/openfoam:cfd``),
  ``caeMultibodyImplementation`` (``//pub/feature/simulate/mujoco:mujoco``)
  and ``caeWarpageImplementation`` (``//pub/feature/cae/dawn:warpage``) — a
  scenario's own ``implementation:`` outranks that, and ``-i``/``--implementation`` outranks both for one run. PartCAD
  ships no solver: an implementation is a package like any other, declared in an ``analysis:`` section exactly as an
  export or a render implementation is declared in its own (see :ref:`output-files`), and installed as a
  dependency.

  .. _cae-export:

  **What a run kept** is ``pc cae export``. Beside its model, a run leaves a *record*: what the solver wrote in
  its own formats that the implementation keeps -- CalculiX's deck (``inp``) and results (``frd``), OpenFOAM's
  case directory -- cached whole with the run, under the same key. ``pc cae export -t <type>`` writes the files
  of one type exactly as the solver wrote them, byte for byte, for the next tool -- ParaView, the solver run
  again by hand, a report. It takes the options ``pc cae <analysis>`` takes, with the analysis as a flag
  (``--fea``, ``--dynamic``, ``--thermal``, ``--cfd``, ``--multibody``, ``--warpage``; none is every analysis the
  part declares but ``multibody``, which is asked for on its own, and which
  for how its print warps is a ``warpage:`` section), and runs
  whatever of the analysis is not cached::

      pc cae export --fea -f loaded -t inp :bracket       # bracket.fea.loaded.inp
      pc cae export --cfd -t case -O out :duct            # out/duct.cfd.inlet.case/system/controlDict, ...

  One file is written as ``<part>.<analysis>.<scenario>.<extension>``; several, or a directory, under
  ``<part>.<analysis>.<scenario>.<type>/`` as the record keeps them, since a case's files refer to each other by
  those names. They go under ``-O`` or the current directory: the daemon sends their bytes and names, and no
  path of its own, so this works the same against a daemon on another machine. **A type the implementation
  does not keep is refused before anything runs**, naming the ones it does -- a CalculiX implementation keeping
  its deck and its results, and writing no mesh, answers ``'<package>:fea' keeps no 'msh': it keeps 'frd',
  'inp'``. Which types it keeps is what its package declares on its file type (``keeps:``, see
  :ref:`cae-section`), so it is known without running anything. A type it keeps that a run did not write after
  all -- or none of whose files can be handed out -- leaves the command nothing of that run to write, which is a
  failure: it is said once, with why, and the command exits 1 once what the other runs kept is written. An
  implementation that declares no ``keeps:`` keeps nothing,
  and every type is refused: its record is the model alone, which is what an implementation written before
  records leaves -- the solver packages of the public index declare theirs as each is updated. One type is
  every implementation's: ``vtu``, a VTK grid of every field of the result at every step, for ParaView. Elmer
  keeps its own; for a solver that keeps none, PartCAD writes it from the result its record holds (see
  :ref:`pc cae render <cae-render>`), and a run whose solver handed over no result -- a coloured model alone -- says so and writes
  nothing. PartCAD's VTU has its points in millimetres, the unit a displacement is in, so that ParaView's *Warp By
  Vector* moves the part by what it moved; each field at each step is an array of its own (``von_mises``, or
  ``von_mises_step2`` in a result of several steps), and the grid's *field data* says what they are --
  ``length_unit``, each field's ``quantities`` and ``units`` in the order of ``fields``, and every step's number
  (``step``) with, where the result says them, its ``time_s``, its ``mode`` and its ``frequency_Hz``::

      pc cae export --fea -f loaded -t vtu :bracket       # bracket.fea.loaded.vtu, every field, ParaView's

  An export judges
  nothing, so a finding of the analysis does not make it exit non-zero; a scenario that could not be run does,
  once what the others kept is written, since what was asked for is then missing. The daemon reads what it hands
  out into its memory to send it, so one request -- every file of every run it covers, an export, a render
  (``pc cae render``, ``pc qual sim render``, ``pc design render``) or the pictures of ``pc qual test
  --simulation`` alike -- is bounded by ``exportMaxSize`` (``PC_EXPORT_MAX_SIZE``, 2 GB unless set): a request
  over it is refused by its size, which the file system is asked before anything is read, naming the size and the
  setting.

  A run's result is at most ``resultMaxSize`` (``PC_RESULT_MAX_SIZE``, 1 GB unless set -- a run of a million points
  over ten steps). One larger is not kept, and the run is not lost for it: its findings and the files it kept are
  the answer, and ``pc cae <analysis>`` says that there is no model of it to hand back, with its size, the limit and
  the setting. The daemon reads nothing of a result: it is read, coloured, cut, planned for a video and written as a
  VTU by a process of its own, which holds no more than ``drawMaxMemory`` (``PC_DRAW_MAX_MEMORY``, 4 GB) over what
  it held as it started (the interpreter and NumPy, a quarter of a gigabyte), makes no more triangles than ``drawMaxTriangles`` (``PC_DRAW_MAX_TRIANGLES``, 20 million) cutting or deforming it, writes no
  more than ``drawMaxSize`` (``PC_DRAW_MAX_SIZE``, 1 GB) and draws no more than ``drawMaxOverdraw``
  (``PC_DRAW_MAX_OVERDRAW``, 64) layers over the pixels of a picture on average, counted as they are drawn. A video does no more than
  ``drawMaxWork`` (``PC_DRAW_MAX_WORK``, 2 billion) triangles and pixels drawn -- its frames times their triangles
  and pixels, and every surface coloured afresh: once for a turn, once a step for a transient -- and a video of a
  transient reads its steps for its one scale only while they are no more than that many numbers. Both are worked out
  from the result's own counts before anything is drawn, and refused naming what to ask for instead: fewer frames
  (``--fps``, ``--duration``), a smaller picture (``--size``), or one step (``--step``). A video under way says what
  it draws (so many frames of so many triangles), waits for it in a window sized by its work rather than the
  client's five minutes, and says how far it has got; a default video (100 frames at 1280x720) of a result of a
  hundred thousand points took 27 seconds on the machine it was measured on, of half a million 54 and of a million
  73. A result past any of these bounds is said in one sentence naming the setting, as soon as it is known: the
  triangles a result says it has before any of it is read, and what cutting it at the scale's stops makes at
  least, and the model that writes at least, before anything is cut; and a section, what its cut would hold and
  the triangles it works over, from the counts the model says, before any of it is cut. A cut of a million
  triangles and cells or more says what it cuts and is waited for in a window of its own (a section of seven
  million triangles took 46 seconds where it was measured). The defaults agree: whatever is inside the
  triangle bound is drawn inside the memory bound (twenty million triangles are made into a model in 2.3 GB and drawn
  in 2.4 GB), and one step of a result of many steps is drawn holding that step alone. A value of one of these
  settings that is no whole number above nought is said once and the default used instead; one past what a machine
  can use is said once and capped. On Linux the drawing process also bounds its address space -- to what it has
  mapped when the bound is set, plus ``drawMaxMemory``, plus a gibibyte, which every program it starts inherits --
  so that whatever it does not check fails there rather than taking the machine; macOS takes such a
  bound and does not enforce it, and Windows has none, so there what the process holds is checked as it draws (its
  peak on macOS, its working set on Windows) and the daemon says once that its address space is not bounded. A run's record is one cache entry, at most ``cacheFilesMaxEntrySize``:
  one over it is cached without the files it kept, so that each export of one solves the run again, and one whose
  model and result alone are over it is not cached, so that every analysis, render and export of it solves it again
  -- which is said, with the size and the setting. The limit is on what is stored: a record, or a picture, a model
  or a video drawn from it, whose files are larger is packed to see whether it fits (an 85 MB model of half a
  million points packs to 29.5 MB), into a file and never into memory; one whose files are more than eight times
  ``cacheFilesMaxEntrySize`` is known from their sizes not to fit, and is neither packed nor cached. A cache
  directory nothing can be stored in -- full, or read-only -- is said once in each command, with why: what is asked
  for is still made, and made again every time until there is room.

  .. _cae-render:

  **A picture of a result** is ``pc cae render``. It is drawn from the run's record -- the *result* the solver
  handed over: its surface, and what it worked out as values, each field with its name, unit and kind (a scalar,
  a vector such as the displacement, a tensor such as the stress), per point or per face, at each step or mode,
  and the limits it was judged against with the peak each reached -- by a file type of ``analysis: render:`` (see
  :ref:`how a run's result is drawn <record-render-config>`), and the run is the one ``pc cae <analysis>`` makes, read back from the cache
  when nothing it depends on has changed: drawing it from elsewhere, at another size, cut by a section, with
  another background, of another field or over another range solves nothing again. It takes the options
  ``pc cae export`` takes, and the camera (``--view``, ``--viewport-origin``, ``--viewport-up``, ``--turn``), the
  cut (``--section``), ``--background``, ``--size``, ``--quality``, ``--no-credit`` and ``--no-legend`` -- and
  what is coloured:

  * ``--field <name>`` -- which field (``von_mises``, ``displacement``, ``temperature``); what the result says to
    show when not given. A vector is coloured by its magnitude, a tensor by its von Mises equivalent. A field the
    result does not hold is refused, naming the ones it does.
  * ``--range auto|allowable|<low>:<high>`` -- the values the colours span: the field's own (``auto``), from
    nought to the limit it was judged against (``allowable``: red at the yield strength over the safety factor),
    or two numbers in the field's unit. ``allowable`` of a field judged against nothing is drawn over its own
    range, and said.
  * ``--deformation <factor>`` -- the surface moved by its displacement times the factor, which the legend says.
  * ``--step <n>`` -- the step drawn, or a mode by its number; its frequency is in the legend. A video of a mode
    is that mode swinging. A result of one static answer has no steps to ask for, and says so.
  * ``--fps``, ``--duration``, ``--preset``, ``--codec`` -- a video's frames a second (25 by default), its length
    in seconds (4 by default: a mode swings once a second, a transient's steps play over all of it, one step turns
    once), its encoder's preset, and its codec where the container carries more than one (``vp9``, the default,
    or ``vp8`` in a WebM -- the Digital Thread's **Play** asks for VP8, which its player plays).

  ::

      pc cae render --fea -f loaded -t png :bracket                  # bracket.fea.loaded.png, with its legend
      pc cae render --fea -t png --view front --no-legend :bracket   # every FEA scenario, from the front
      pc cae render --fea -f loaded -t png --field von_mises --range 0:200 --deformation 50 :bracket
      pc cae render --fea -f loaded -t png --range allowable :bracket  # red at what the part is held to
      pc cae render --warpage -t png --deformation 20 :bracket-printed # how its 3D print warps, 20 times as far
      pc cae render --dynamic -t webm --step 3 :bracket              # the third mode, swinging
      pc cae render --thermal -t mp4 --duration 10 --fps 30 :bracket # a transient, its steps over ten seconds
      pc cae render --fea -f loaded -t glb :bracket                  # the coloured model itself

  ``png`` and ``jpeg`` are **the result with its legend** beside it (5.1 of the design record): what it is of
  -- the part, the scenario and its ``desc``, the implementation that ran it, as ``<nickname> (<package>:<type>)``
  -- and the verdict ``pc cae <analysis>`` gives: passed, or failed -- which it is on any finding, as the
  command exits 1 on any -- with how many findings of each kind (``Failed: 1 error and 2 warnings``). Where a
  finding carries its numbers -- a part that yields, from a solver using PartCAD's verdicts -- it says the
  material failed, naming the material, its yield strength and the peak; a finding that says so only in words
  is shown as it is, and nothing is said of the material. Under that come the other findings, worst first,
  each once and in its own words, led by its kind where it is no error (``Warning: ...``, ``Note: ...``) --
  the three worst, and how many more ``pc cae <analysis>`` lists; two that say the same are one line saying
  how many it stands for -- so a part that yields is said to yield once. Where the result carries the limit its
  stress was judged against, the material's row is the result's own numbers: ``Material held: steel - von Mises
  stress peaks at 120 MPa, under its yield strength over a safety factor of 1.5 of 167 MPa (28% to spare)``, or
  ``Material failed: ... past its ...``; a limit of anything else is said as ``Held:`` or ``Failed:``. A limit the
  result says is not held and no finding of the run says so is a warning of its own (``Warning: ... past its ...;
  the run reported no finding of it``), never under a headline that says nothing was found -- the run passes on
  its findings, and its headline says ``reported no finding - 1 warning from its record`` -- and PartCAD says it
  when it reads such a record, and the command's summary line under that warning says the same
  (``<part>: FEA 'loaded' reported no finding - 1 warning from its record``). Then the
  scale: what is coloured, in which unit and over which range (``Colour: von Mises stress (MPa), from nought to
  its yield strength``), the step or mode (``Mode 3, 412 Hz``), the deformation (``Deformed x50``), and a colour
  bar, low to high, with its numbers and unit at its ends and **the limit marked** on it as a line across it --
  or, where the limit is past either end, said under it. It says nothing the run did not: a result whose solver
  handed over a coloured model and no values (a solver package from before results) is drawn as that model,
  with a bar with no numbers, and ``--field``, ``--range``, ``--deformation`` and ``--step`` are said to be
  unused. **The colours are the values', drawn unlit**: a pixel inside a face is the ramp's colour of the value
  there, whatever the viewpoint, with no light, shade or tone mapping on it (the corners' colours blended
  across each triangle as it is seen in depth, the triangles cut at the ramp's stops first). ``glb`` is the
  field asked for, coloured over the range asked, as a 3D file, with no legend and no credit. ``--section``
  cuts the result first, through its volume where it keeps one, as the Analysis tabs' section sliders do.

  **A video of a result** (``webm``, ``mp4``, ``mkv``, ``mov`` and the other containers ``pc design render``
  writes) moves as the result does: a mode swings -- its shape moved by a sine of the deformation, its field
  that sine's size, on the scale of the whole swing, the deformation chosen to show the shape where
  ``--deformation`` does not say, since a mode's amplitude is arbitrary, and the legend saying which; a field
  of several steps plays them in order, on one scale for every step; and a result of one step turns about the
  vertical once. Every frame carries the legend of a picture, its step or mode said as it changes. A video of a
  result whose solver handed over no values is refused, and so is ``--section`` of one.

  **A type a package supplies that says** ``frames: mesh`` (``-t <package>:<type>``) is handed the result made into
  mesh frames, as a run whose plugin writes a mesh hands them over: the same steps or the same swing a video
  shows, over ``--duration`` at ``--fps``, ``--field`` and ``--deformation`` as asked -- made by PartCAD's reader of
  results in the type's own sandbox, so the result is read one way for both (see :ref:`a type that takes frames
  <output-frames>`)::

      pc cae render --dynamic --step 2 --duration 1 --fps 10 -t //pub/render/vdmc:vmesh :bracket   # MPEG V-DMC

  Each is written as ``<part>.<analysis>.<scenario>.<extension>`` under ``-O`` or the current directory, the
  daemon sending the bytes and no path of its own. A render judges nothing: a finding is what its legend says,
  and no failure of the command; a scenario that could not be run or drawn is said once, and makes it exit 1
  once the others are written. ``--at``, ``--from`` and ``--to`` are a simulation's and are refused here.

  .. _cae-params:

  **Everything about an analysis** is ``pc cae info <analysis>``: which implementation runs it and why that one
  -- ``-i``, a scenario's own ``implementation:``, or the ``caeFeaImplementation`` option and its siblings --
  and what that implementation is: its package and what the package says of itself, its script and the model
  format it writes, what it reads (``reads:``), what it runs in (its Python, its requirements, its image or
  container), every parameter it declares, and the measurements a ``validation:`` reads. Given a part, it lists the part's scenarios of the analysis
  too, each with its conditions as PartCAD hands them over, its ``params:`` and its ``validation:``, and adds a ``VALUE`` column to
  the parameters where the part's package re-tunes one. ``-f <scenario>`` says whose ``implementation:`` to
  read, and ``--json`` prints the answer as a JSON object::

      pc cae info fea                        # the configured default, described
      pc cae info fea :bracket               # the solver the bracket's scenarios run under, and the scenarios
      pc cae info cfd -i //pub/feature/cae/calculix:cfd

  **The implementation's parameters** -- how fine the mesh is, the solver's settings, what counts as a finding
  -- are the ones its package declares on its file type (see :ref:`cae-section`). ``pc cae params <analysis>``
  lists them alone, for the same implementation ``pc cae info`` would describe and with the same options.
  Each line is a parameter's name, its type, its default, its bounds (``min``/``max``) or allowed values
  (``enum``) and its description, the last three where the package declares them. ``pc info -P <package>``
  lists them as well, for every analysis and simulation engine a package implements::

      pc cae params fea
      pc cae params cfd -i //pub/feature/cae/calculix:cfd
      pc cae params fea -f loaded :bracket    # the solver that scenario names
      pc info -P //pub/feature/cae/calculix

  The default listed is the implementation's own; an ``analysis:`` section of the package being analysed may re-tune
  it (``pc cae info`` with the part shows what it ends up as), and a scenario's ``params:`` again.

  ``-I``/``--impl-param <name>=<value>`` sets one of them for one run, over all of those, and is repeated for
  several. It is checked against the declaration before anything is run: a name the implementation does not
  declare is an error that lists the ones it does, a value is read as the declared type (a short-form
  parameter whose default is a whole number takes a fraction all the same), and a value outside its
  ``min``/``max`` or not in its ``enum`` is refused. ``timeout``, the seconds a run may take, is PartCAD's
  own and always accepted. ``<analysis>.<name>=<value>`` says which analysis a value is for; ``pc cae`` refuses
  one for another analysis, and ``pc qual test``, which runs them all, gives each of its ``fea``, ``dynamic``,
  ``thermal``, ``cfd`` and ``warpage`` checks only the values for it and the unscoped ones, and its ``multibody`` check
  only the ones that say ``multibody.``. ``pc qual test --multibody`` on its own runs simulations and nothing else, and
  takes either::

      pc cae fea -I mesh_size=0.02 -I safety_factor=2 :bracket
      pc qual test -f fea -I fea.mesh_size=0.02 :bracket

  An analysis that produces no answer is reported the same way by ``pc cae`` and by ``pc qual test``: which
  implementation was asked, what it said, and which platform it did not work on. The remedies differ — install a
  solver, use another machine, fix the part — and only the implementation's own sentence says which, so it is
  relayed as it stands rather than classified. The command and the check say it identically on purpose: a user
  who ran one of them and then the other must not be told two different things about the same machine.

  ``pc qual test`` runs the same analyses. Its ``fea``, ``dynamic``, ``thermal``, ``cfd`` and ``warpage`` tests apply to a part that declares the matching
  section — and to nothing else, so a package of bolts pays nothing for them — and run every scenario of it,
  failing the part on any of them and naming which. **One thing passes: every scenario ran, and its**
  ``validation:`` **held with nothing else found -- or, for a scenario that states none, it reported no
  findings** (see :ref:`what a validation reads <cae-validation>`, which says what "nothing else" leaves out). A malformed section fails, a validation that is not a Python expression among it; a plugin that cannot be resolved fails (the
  package is not a dependency, did not load, or declares no such file type — the configuration is wrong
  wherever the package is opened); a plugin that resolves and cannot run fails too, whether what is missing is
  the solver, the mesher, or a sandbox that will not build. That last one is not a skip on purpose: a part
  declaring ``fea:`` has asked a question, and a plugin that answered nothing has failed. So declaring ``fea:``
  in a shared package does make ``pc qual test`` fail for everyone who has not installed what the implementation
  needs — that is what declaring it means, and a package unwilling to ask that of its readers should not
  declare the section. It is the one verdict ``pc qual test`` does not remember — installing a solver changes
  nothing a cache key is built from, so a remembered one would go on failing a part that now analyses perfectly
  well.

  **A machine with no container runtime is the one excuse.** An implementation naming a ``container:`` or a
  ``dockerImage`` (see :doc:`/config_package`) is saying that a container is how what pip cannot install
  arrives; where there is no container runtime to run it in, nothing was ever asked, and the check skips with
  a ``WARNING`` carrying the whole report. It still declares the requirements that let it run in a ``conda``
  or ``venv`` sandbox, so a host with the non-Python pieces installed natively runs it there and a failure
  there is a failure. An implementation that names no image gets no excuse at all, and a container runtime
  that *is* here removes the excuse for one that does — an image that cannot be pulled or is missing the
  solver is something somebody can fix. A Docker daemon running Windows containers is not one of these
  runtimes: every image PartCAD uses is a Linux image.

.. _cam:

``pc design cam``
  Produce the route files of the objects that declare one: the program a machine cuts them with. It takes the
  object's own outline, offsets it by the radius of the cutter, and cuts it at a series of depths -- a 2.5D
  route, which is what a CNC router does to sheet goods and what a mill does to a plate::

      pc design cam                    # every object of this package that says how it is made
      pc design cam :panel             # one of them
      pc design cam :nameplate         # one that is a sketch, found by its name like a part
      pc design cam -m laser :gasket   # one that could be made either way, written for the laser
      pc design cam -P ...             # this package and everything it imports
      pc design cam ...:panel          # every panel from here down
      pc design cam --materialize      # and write what each machine makes into its part's file

  Unlike ``pc cae``, this is a **package-level** command. An analysis is asked of one part; a route is what a
  package's cut list is made of, so with nothing named ``pc design cam`` produces one for every sketch and part of
  the package that says how it is made and passes over every object that does not, silently. Most
  objects are never cut, and a package where three parts of forty are is the ordinary case rather than
  thirty-seven warnings. Naming an object that declares nothing *is* an error: naming one is asking about it,
  and coming back with nothing would look exactly like a route that went somewhere the user did not notice.
  An assembly and a scene are not routed at all -- an assembly is put together rather than cut, and a scene is
  an arrangement of things that were each cut on their own.

  The object says what is cut out of it, and how, in the ``manufacturing:``
  section that already says how it is made -- beside the machine it belongs to::

      parts:
        stock:
          type: build123d
          path: sheet.py

        panel:
          type: build123d
          path: panel.py
          manufacturing:
            method: subtractive
            source: stock
            cnc:
              operation: profile  # around the outside of it
              diameter: 6 mm      # the cutter
              depth_per_pass: 3 mm
              feed: 2400 mm/min
              speed: 18000 rpm

  A key written directly under ``manufacturing:`` is shared by every machine the
  part names; one written inside a machine's own subsection is that machine's
  and outranks it. A part may name several -- ``cnc:``, ``laser:``, ``drill:``
  -- and they are **alternatives**, ways it could be made rather than stages it
  goes through, so ``--machine`` picks which to write for and the programs land
  beside each other as ``panel.laser.nc`` and ``panel.cnc.nc``. A part that
  really is machined in stages is a chain of parts, each naming the previous one
  as its ``source``.

  A *sketch* has one of these sections too, with no ``method:`` in it: a drawing
  is not made from anything, it is a path a machine follows.

  ``operation:`` says which side of the outline the tool runs on. ``profile`` goes around the outside of the
  material and around the inside of every hole, so the object survives at its nominal size -- and cuts the
  holes first, because a profile cut ends by separating the part from its stock and a hole cut after that is
  cut in something that is no longer held. ``pocket`` clears what is inside the outline, ring by ring,
  innermost first so that the wall is cut last by a tool engaged on one side rather than buried in a slot; an
  island in the middle of one is refused rather than cut through. ``engrave`` follows the outline itself,
  offset by nothing, which is what a V-bit or a drag knife wants.

  A length may be written as a number and a unit -- ``mm``, ``cm``, ``m``, ``um``, ``in``, ``inch``, ``"``,
  ``ft``, ``mil`` or ``thou`` -- matched case-insensitively, with or without a space in front of it and with
  or without a plural. A bare number is **millimetres**. A feed may name the length, the time, or both:
  ``2400``, ``2400 mm/min``, ``40 mm/s``, ``60 in/min``; a bare number is millimetres per minute. A spindle
  speed is rpm, with or without the word. What the *file* is written in is a separate question and the
  ``units:`` parameter of the file type: a part 18 mm thick is cut 18 mm deep whether the program says ``G21``
  or ``G20``.

  ``safe_z:`` is a **clearance above the top of the object** rather than an absolute height, so it means the
  same thing wherever the object sits in Z.

  ``depth:`` is the one key with a conditional default. An object that does not say is cut **through**, from
  the top of its bounding box to the bottom. A sketch has no thickness to be cut through, so a sketch that
  does not say how deep to cut is refused. ``diameter:`` has no default at all and must not get one: every
  other parameter has a defensible default, and the diameter of the cutter is the one number that cannot be
  guessed from the part -- a route produced against a diameter nobody chose is wrong by exactly the amount
  nobody noticed.

  Every key of that section is also a parameter of the ``cam:`` file type that produces the route, which is
  what makes it three layers of one namespace: ``//builtin/cam`` underneath, then the package's own ``cam:``
  section, then the object's ``manufacturing:``. So a package cutting twenty parts from one sheet sets the
  cutter once and the one part that needs a smaller one says so for itself. The conversion above happens at
  every layer -- a ``mm/min`` written by the package is understood as surely as one written on the object.

  The route is written to ``<object>.<extension>`` -- ``panel.nc`` -- beside the package, or wherever ``-O``
  says. ``--json`` prints what was produced as the array it is: the file, the implementation that wrote it,
  and whatever that implementation counted about the route. ``pc design cam`` exits non-zero if any object it was
  asked about produced no route, and reports every one of them rather than stopping at the first: a route is
  a file, and an object whose section is wrong must not cost the other nineteen theirs.

  Who produces it is ``<package>:<file type>``. Unlike an analysis, PartCAD **ships one** -- a route is
  arithmetic on the object's own outline rather than somebody else's program with a release cycle of its own,
  which is the test ``export:`` and ``render:`` already pass -- so ``camImplementation`` defaults to
  ``//builtin/cam:gcode`` and nothing has to be installed. A controller that wants a dialect of its own is a
  package declaring a file type in its own ``cam:`` section exactly as an export or a render implementation is
  declared in its own (see :ref:`output-files`), named by that option, by an ``implementation:`` in the
  object's own ``manufacturing:`` section, or by ``-i`` for one run -- in that order of precedence, narrowest
  last.

  What the built-in one writes is plain RS-274 with every curve linearized to within ``tolerance:`` of the
  true curve: an arc word is only an arc while the plane it was written in survives the post-processor, and
  one tolerance says exactly what the approximation costs where an arc and a tolerance would say less. Nothing
  in the file is a timestamp, a host name or a version, so the same object and the same parameters produce the
  same bytes on any machine.

  ``pc qual test`` runs this as its ``cam`` check, and it is the same code: the check produces the route and passes
  the object only if one came back. It applies to an object that says how it is made and to nothing
  else, so a package of bolts pays nothing for it -- the same gate the analysis checks have, and
  the same cost model. There is one way to pass: a route was written. A malformed section fails, an
  implementation that cannot be resolved fails, and an implementation that resolved and produced nothing fails
  -- a tool bigger than the hole it was asked to cut, an outline the offset consumed, a sandbox that will not
  build. A machine that cannot provision a sandbox at all is the one thing it does not hold against the object:
  nothing was ever asked there, so it skips, loudly, and does not remember the skip.

  **What the route makes.** ``--materialize`` writes, beside each route, what the machine makes by following it
  into the file of the part it makes -- the part's ``path:``, or its name with ``.brep`` (``.step`` where the
  part says ``type: step``, ``.py`` for an SDF where it says ``type: sdf``): a print's deposit, bead by bead; what
  a router, a laser or a drill leaves of the stock; what a saw leaves of it; a mold's cavity, shrunk. Over a
  package it writes every part whose geometry is what its machine makes (see :ref:`manufactured-parts`), the
  ones whose machine runs no program -- a saw, a mold -- included, and no other; naming a part whose type is a
  file of its own is refused rather than written over. From then on the file is the part, and
  ``pc qual test``'s ``materialize`` check says whether it still is what the machine makes::

      pc design cam --materialize :bracket-printed   # bracket-printed.nc and bracket-printed.brep

  A printer's route is written like a router's (see :ref:`additive`); ``-m fff`` routes a printed part that
  names no printer, with the usual settings.

  **A printed part is routed for the printer it is printed on**, where there is one: the default ``3d-printer`` of your
  shop for a part you build, and the printer of the service for one you buy (see :ref:`tools-which`). The log says
  which. The program is then that printer's own -- ``<part>.gcode``, starting and ending as the printer says, at its
  speeds and temperatures, with the print in the middle of its bed -- and ``pc cae`` and ``pc qual test`` ask what they
  ask of that same route. ``-i`` still names another implementation to write it. ``--materialize`` is the exception: the
  part's file is the same on every machine, whatever is in your shop, so the file and the route written with it are of
  the part as it is declared, and not of a printer. It warns so where there is one.

  Unlike the analyses, the check does **not** keep what it produced. An analysis writes its model beside the
  package because the model is the answer somebody asked for; a route produced by a check is a by-product, and
  one left beside the package would be indistinguishable from the one this command writes -- checked in by
  accident, or read as current long after the part moved on. So the check routes into a temporary directory and
  deletes it.

  **The check that used to be called ``cam`` is ``manufacturability`` now.** It asks whether an object *can* be
  made or bought at all -- whether the geometry suits the method it declares, whether what it is made from is
  reproducible, whether a supplier could be found -- which is a different question from whether a
  post-processor can produce a program for it. Both are computer-aided manufacturing, which is why one word
  answered for both until this command existed.

  **The outline is a section taken at the bottom of the cut**, and that is the limit worth knowing. For a
  prismatic object -- a panel, a plate, a gasket, anything cut out of stock of one thickness -- it is the same
  outline at every depth. For an object whose cross-section changes over the cut there is no single right
  answer, and the route follows the bottom and says so, as a warning naming how much the two ends differ by:
  a route produced from an outline the user did not expect is the one failure that looks like a success all
  the way to the machine. There is also no lead-in, no tab and no ramp -- the tool plunges at the start of
  each contour and the part is free at the end of the last pass.

``pc convert``
  Convert parts, sketches, assemblies or scenes to another format and update their type in the package.
  Subcommands: ``part``, ``sketch``, ``assembly`` and ``scene``. An assembly converts between ``assy`` and
  ``urdf``: to URDF it writes the ``.urdf`` file and the meshes it references; to ASSY it writes an ``stl``
  part for every URDF link, an interface pair for every joint, and an ``.assy`` that places the parts with
  ``connect:``. A scene converts between ``assy`` and any file format the package graph reads as a scene --
  ``sim-gazebo:world`` and ``sim-mujoco:mjcf`` are the two today, each from its engine's plugin package. To
  such a format it writes the file and the meshes it references; to ASSY it copies every shape the file
  places into the package as a part of its own and writes an ``.assy`` that places them. Which formats those
  are is not a fixed list -- it is whatever the graph declares under ``import:`` with ``scene`` among its
  ``kinds`` -- so a package that teaches PartCAD an arrangement format converts to and from it too.

``pc filter``
  Declare a second assembly (or scene) made of some of the links of an existing one::

    pc filter FILTER SRC DST

  ``FILTER`` names the links to keep -- a JSON or YAML file, or the same written out on the command line --
  and ``DST`` is the new object: the ASSY file of ``SRC`` with everything the filter drops taken out of it,
  written as ``DST.assy`` and declared beside ``SRC``. If ``SRC`` is an assembly then ``DST`` is an assembly,
  and if ``SRC`` is a scene then ``DST`` is a scene; ``-a``/``-S`` say which, without looking it up. An existing ``DST`` is overwritten, and ``--dry-run`` says what would be written
  without writing it.

  .. code-block:: shell

    pc filter head.yaml logo logo_head
    pc filter '{bone1: null, bone2: null}' logo logo_bones
    pc filter '[block]' -S bench bench_block

  What a filter is, and what naming a link with and without children means, is the same everywhere it is
  accepted -- see :ref:`assy-filter`, which also covers the ``--filter`` of the two commands below and the
  equivalent in the VS Code viewer. The short of it: a link the filter names is kept, a link it does not name
  is dropped, and a link named with children under it keeps those children only.

  The **file** is filtered rather than the built assembly, so every link kept keeps its ``connect:``, its
  ``how:``, its parameters and its comments, and the result is an assembly somebody can build. That needs an
  Assembly YAML file to work from: an assembly held in a foreign format has no links of its own, and
  ``pc convert assembly -t assy`` is what turns one into a file that does.

  Dropping a link that another link was connected to is the one thing filtering can break, and it is checked:
  every ``connect:`` left pointing at nothing is reported, naming the line, by this command and by ``pc lint``
  afterwards.

``pc copy``
  Declare a second object as a copy of the first::

    pc copy OBJECT_FROM OBJECT_TO

  The declaration written is ``OBJECT_FROM`` **as PartCAD read it**, not the text of the ``partcad.yaml`` it came
  from: rendered (an object a Jinja2 loop declared is what the loop made of it), normalized -- with the defaults
  the package declares, not the values the user configuration or ``--extra-param`` builds it with -- and with
  every value that is only what PartCAD would assume
  anyway left out -- the package's own ``manufacturable``, a parameter in the long form it is expanded to, a
  ``path`` that is the object's name and its type's extension. The keys are in the order they were declared in.
  A copy refers to what the original referred to and reads the file the original reads: copied into another
  package, a relative reference is written out in full and ``path`` names the original's file from where the copy
  is.

  ``OBJECT_FROM`` may be in any package, a revision of one included (see :ref:`package-revisions`), which is how an
  object is brought back from an earlier revision under a name of its own; ``-p <name>=<value>`` copies that
  instance, its parameters defaulting to those values. ``OBJECT_TO`` is declared in the package ``-P`` selects, or
  the one it names. A name the package already uses is refused, and so is a package loaded at a revision, which
  is never written to; ``--dry-run`` prints the declaration without writing it. An assembly or a scene read from
  an ASSY file is copied into another package only when that file names every object in full
  (``//package:name``): the copy reads the original's file, and a link written ``part: bolt`` would there name the
  other package's bolt. Out of a revision, it is copied only when that file names nothing of the revision's own
  package, since inside the revision ``//pkg:bolt`` is the revision's bolt and in the copy it would be today's.

  .. code-block:: shell

    pc copy bracket bracket_wide
    pc copy //pub/std/metric/m:m3-screw m3          # into this package, referring to the original's file
    pc copy //@v1.2:bracket bracket_v1              # the bracket as tagged v1.2

  The Digital Thread's Revisions tab writes both sides of a comparison the same way, which is why it shows what
  changed in what an object *means* rather than in how it was written.

``pc ops``
  The Digital Thread's Operations tabs on the command line -- Revisions, Dependencies, Used By and Impact (see
  :doc:`/digital_thread/lifecycle/operations`) -- and ``pc ops hash``, which is of an object only. Every one of the
  others is about one *subject*: an object -- ``OBJECT``
  -- or a whole package: ``-P`` selects it with no ``OBJECT``, or ``OBJECT`` is written as a package path
  (``//pub/std``, ``./sub``). Which commands apply depends on the subject's kind; one that does not says which
  does. A *state* is a revision -- a commit id, a tag, a branch, ``HEAD~1`` -- or ``STAGED``, what the git index
  holds, or ``WORKTREE``, the files on disk; it is written after ``@`` like any revision
  (``//pub/examples@STAGED:bracket``), and commands that compare take two: ``--from`` (``HEAD`` by default) and
  ``--to`` (``WORKTREE``), or ``--staged`` (``HEAD`` to ``STAGED``), ``--unstaged`` (``STAGED`` to ``WORKTREE``) or
  ``--since REV`` (``REV`` to ``WORKTREE``). Every reading command takes ``--json``. What they answer is the
  object's declaration and its files, whatever its parameter values; ``rev list``, ``rev diff``, ``deps list`` and
  ``used-by`` take ``-p <name>=<value>`` all the same, so that a command line naming an instance is not refused.

  .. code-block:: shell

    pc ops summary bracket                 # the views the bracket has, and a line from each
    pc ops rev list                        # every revision of this package, newest first
    pc ops rev list bracket                # only the revisions that changed the bracket
    pc ops rev diff --since v1.2 bracket   # what changed in it since v1.2, as a unified diff
    pc ops rev status                      # what is staged and what is not, by object
    pc ops rev stage bracket               # stage the bracket's files and its declaration
    pc ops rev new -m "Thicker flange" bracket
    pc ops deps list                       # what this package declares, uses without declaring, holds
    pc ops deps list frame                 # what the frame places and names, and how
    pc ops deps add std https://github.com/acme/std.git --track main
    pc ops used-by --load //acme/std       # the packages and objects that use it
    pc ops impact --staged --load          # what the staged change reaches, and what it risks
    pc ops hash bracket                    # what tells the bracket from what it was

``pc ops hash``
  Print the hash of an object, and nothing else on standard output with ``--no-ansi``::

    pc ops hash [--json] [-p NAME=VALUE] OBJECT

  An object has one hash, which changes when anything it is made of does and is the same on every machine: its
  declaration, less what only describes it; the files it is built from; the Python version and the packages that
  build it, as the package's ``pythonVersion:`` and ``pythonRequirements:`` and the object's own come out together;
  how it is manufactured; and the hash of everything it is made of -- the parts an assembly places, the sketch a part
  is extruded from, and the ``source:`` and ``instructions:`` of its ``manufacturing:``, which count by what they are
  and not by what they are called. It is the hash the object's cache entries are kept under, and the one the
  package's :ref:`qualification receipt <qualification-receipt>` records its verdicts at, so comparing the two says
  whether they are still about the object as it is:

  .. code-block:: shell

    test "$(pc --no-ansi ops hash bracket)" = "$(yq '.objects.bracket.hash' partcad-qual.yaml)" || pc qual test bracket

  ``--json`` adds what kind of object it is, and ``dependencies``, the hash of each object it uses, less what it is
  only drawn as (``visual:``) or simulated in (``qual:``), which its own hash does not cover. ``OBJECT`` is one
  object, of any kind, never a package, and with parameter values an instance of it. An object that is made of itself
  -- two parts cut out of each other -- has none, which is an error. Nothing is built, with one exception: a part
  whose files only its own reader can list (an OpenUSD stage, which is made of layers) is read once to find them.

``pc ops summary``
  Say which Operations views ``OBJECT`` -- or a package -- has, the commands of each that apply to it, and one
  line from each: how many revisions, what is staged and what is not, how many dependencies and users::

    pc ops summary [OBJECT]

``pc ops rev list``
  List the revisions of the subject, newest first, ``*`` marking the one checked out -- what the Revisions tab
  lists::

    pc ops rev list [OBJECT]

  A package lists every commit that changed its directory, the one that deleted it included; a commit that changed
  only sub-packages of it says which (``in``). An object lists only the commits that changed it -- its declaration
  or a file it is built from -- each with how: ``added``, ``removed``, ``declaration``, ``source``. A page is 100
  revisions (``--limit``); a page that is not the last ends with the ``--after <sha>`` that goes on from where it
  ended. A package in no git repository, or with nothing of it committed, is *not published yet*.

``pc ops rev diff``
  Show what changed in the subject between two states, as a unified diff -- what the Revisions tab draws side by
  side::

    pc ops rev diff [--from STATE] [--to STATE | --staged | --unstaged | --since REV] [OBJECT]

  Everything not committed by default (``HEAD`` to ``WORKTREE``). Both sides are ``OBJECT`` written out as
  ``pc copy`` writes one -- rendered, normalized, defaults left out -- so what differs is what the object
  *means*, and a comment or a reformatted line is no difference. For an object, the files it is built from that
  changed come first, which its declaration does not show; for a package, what changed in it object by object,
  then its ``partcad.yaml`` as rendered at each. The first commit is compared with nothing before it
  (``--from <sha>~1``). Nothing is printed when nothing changed;
  ``--exit-code`` exits with 1 when something did, as ``git diff --exit-code`` does, and ``-U``/``--context`` sets
  how many unchanged lines surround each change.

  .. code-block:: shell

    pc ops rev diff --since v1.2 bracket   # the bracket now, against the bracket as tagged v1.2
    pc ops rev diff --staged               # what is staged in this package
    pc ops rev diff --from HEAD~3 --to HEAD
    pc ops rev diff --exit-code --since main :bracket || echo "changed since main"

``pc ops rev status``
  Say what of the subject is staged -- in a new revision -- and what is not, object by object, the files of the
  package no object is built from, and what else in the repository is staged or changed. When anything of the
  subject is not staged it ends with one sentence to hand an agent::

    pc ops rev status [OBJECT]

``pc ops rev stage``
  Stage every change of the subject that is not staged yet: a package's own files, untracked ones included, and
  none of its sub-packages'; an object's files and its own declaration in ``partcad.yaml`` -- only the lines of
  it, so another object's edit in the same file stays out::

    pc ops rev stage [OBJECT]

``pc ops rev new``
  Commit what is staged as a new revision of the subject::

    pc ops rev new -m MESSAGE [--include-others] [--yes] [--skip-checks] [OBJECT]

  Only what is staged is committed, as the user git on this machine names. Before it is, PartCAD checks that
  something of the subject is staged, asks before committing anything else that is staged (``--include-others``
  agrees up front) and while changes of the subject are not staged or changed again since they were
  (``--yes``), and runs lint and the qualification tests of what is staged (``--skip-checks`` commits without
  them). A merge in progress, conflicts, or an index that changed since it was looked at -- or while it was being
  checked -- refuse it: the revision is of the tree that was checked. Asked about the package's own declaration
  staged beside an object's, in the same ``partcad.yaml``, as about anything else staged. Without both
  ``user.name`` and ``user.email`` in git here, it is refused rather than signed by whoever runs the daemon. Where
  git is installed the commit is made by it, so the repository's hooks and signing apply.

``pc ops deps list``
  List what the subject depends on -- the Dependencies tab::

    pc ops deps list [OBJECT]

  A package: the dependencies it declares, each with what its declaration says and the commit it is at; the
  packages its objects use without declaring them, through an index the workspace root imports, say; and its
  sub-packages. An object: what it names and places, each with how -- ``placed``, ``source (alias)``,
  ``sketch``, ``implements`` -- and how many times. At a revision (``//pkg@v1.2``) as at the working tree;
  asking may download a dependency.

``pc ops deps add``
  Declare a dependency of a package::

    pc ops deps add NAME LOCATION [--track BRANCH] [--rel-path DIR] [-P PACKAGE] [--replace]

  ``LOCATION`` is read as one of three things, and written as that ``type:``:

  * a URL -- ``https://``, ``http://``, ``file://`` -- whose path ends in ``.tar.gz`` or ``.tgz`` is a ``tar``
    dependency. Those are the archives the tarball import unpacks (gzip-compressed tarballs); a URL ending in
    another archive suffix -- ``.tar.xz``, ``.tar.bz2``, ``.zip``, ... -- is refused rather than handed to git;
  * any other URL (``https://``, ``ssh://``, ``git://``, ``file://``) and the scp-like spelling
    ``git@host:org/repo.git`` are a ``git`` dependency;
  * anything else is a ``local`` path, relative to the package's directory unless it is absolute -- a Windows
    path with a drive letter (``C:\pkgs\std``, ``C:/pkgs/std``) included. It has to be a PartCAD package
    already: a directory holding a ``partcad.yaml``, or such a file itself. A path that does not exist, or is not
    a package, is refused, since every later command in the package would fail on it.

  ``--rel-path`` is the ``relPath:`` of a ``git`` or ``tar`` dependency: the directory within the repository or
  archive that holds the package.

  A ``git`` dependency is added pinned: tracking the branch the repository calls its default (``--track`` names
  another), at the commit that branch is at now. Finding that
  commit needs the repository, and a dependency it cannot be found for is not added.

  A dependency the package declares under ``NAME`` already is refused, saying where it is, unless ``--replace``
  -- before the repository is asked anything (see :ref:`replacing a declaration <pc-add-replace>`). ``pc add dep`` is its old name and
  still works.

``pc ops deps remove``
  Take a dependency out of a package's declaration, naming the objects of it that still use it::

    pc ops deps remove NAME [-P PACKAGE]

``pc ops deps update``
  Move each ``git`` dependency that has ``track: <branch>`` to the newest commit of that branch, by rewriting its
  ``revision:`` in ``partcad.yaml``, then fetch the dependencies again::

    pc ops deps update [NAME...] [-P PACKAGE] [--all] [-r]

  Of the package ``-P`` selects -- only the dependencies named, when any are -- or, with ``--all``, of every
  package of the workspace. It is the one command that moves a dependency: loading a package never does (see
  :ref:`pinning-dependencies`). Only the packages of this workspace are edited -- the root and the ``local``
  packages under it -- never one that was imported. A dependency that tracks nothing but names a branch, or no
  revision at all, is fetched to that branch's newest commit, with nothing written down.

  What is fetched again is those dependencies -- the first level -- and nothing below them: what they import in
  turn stays as it was downloaded, and loads when something asks for it, at the revisions they pin. ``-r``
  (``--recursive``) fetches everything below them again as well, and what that imports, all the way down; with
  ``--all`` that is every package of the tree, which for a workspace importing ``//pub`` is the whole public
  index. ``-P <package>...`` is the same as ``-P <package> -r`` (see :ref:`recursive-names`). The remotes are asked about their branches all at once, and the dependencies fetched side by side.
  ``pc update`` is its old name, for ``--all``, and still works. To upgrade the PartCAD installation itself, use
  ``pc upgrade``.

``pc ops used-by``
  List what uses the subject -- the Used By tab::

    pc ops used-by [OBJECT]

  An object: the objects PartCAD has loaded that use it, each with how and how many times; an assembly that
  places a bolt four times uses it four times. A package: also the packages that declare it as a dependency,
  each with the revision it pins and how far behind that is. A package at a revision (``//pkg@v1.2``): what uses
  it at that revision. Only what is loaded is looked at, so ``--load`` loads every package of the workspace
  first: the packages in this checkout, sub-folders and local dependencies, and none it downloads.

``pc ops impact``
  Say what a change reaches, and what each object it reaches now risks -- the Impact tab::

    pc ops impact [--from STATE] [--to STATE | --staged | --unstaged | --since REV] [--measure] [--test] [--load] [OBJECT]

  The objects that changed between the two states -- everything not committed by default -- then everything that
  uses them, each reached as *changed* or *via* the objects in between, with findings: **breaking** (an object
  removed or a parameter removed while used, a reference that no longer resolves or names an object of another
  kind), **changed** (a shape that
  moved), **verify** (requirements and tests to run again, drawings made from it out of date), **info** (prose
  alone). For an object, also what it uses that changed. Packages that pin this one at an older revision are
  listed apart: the change does not reach them until they update. It looks where ``pc ops used-by`` looks;
  ``--measure`` measures how much each changed part moved and ``--test`` runs the qualification tests of every
  object reached, both of which build shapes. ``--exit-code`` exits with 1 when anything is breaking.

.. _pc-design:

``pc design export``
  Export parts, assemblies, scenes or sketches as **data for the next tool**: a file another tool reads back in
  and goes on working with. The object is found by its name whatever its kind (see :ref:`object-names`). Choose
  the format with ``-t``: ``step``, ``brep``, ``stl``, ``3mf``, ``threejs``, ``obj``, ``gltf``, ``iges``,
  ``urdf``, ``svg``, ``dxf``, or any file type a package declares under ``export:`` (see :ref:`output-files`). With
  no ``-t``, every type the object declares under ``export:``, and nothing else. ``svg`` and ``dxf`` are the
  drawing as data: every layer, a sketch's own as it was read, the hidden edges on a layer of their own, and what
  the object is -- ``pc design export -t dxf -s :outline`` read back as a sketch has the layers it had.
  ``pc design render -t svg`` is the picture of it instead (see below). Use ``-O`` to set the output directory, and
  ``-P <package>...`` or ``...:<name>`` to export the packages below this one too (see :ref:`recursive-names`).
  ``urdf`` writes a ``.urdf`` file plus a directory of the mesh files it references.

  ``--build-only`` builds everything the files are made from and writes none of them, which leaves it in the cache for the
  next command, or in a cache that is shared for somebody else's (see :doc:`server/clients`). ``pc design render`` has it too.

  ``pc design export`` and ``pc design render`` are the Design phase of the Digital Thread on the command line,
  with ``pc design cam`` beside them, and they are two **verbs**: an export is data for the next tool and takes
  no viewpoint, no size and no colour, because nobody is looking; a render is a view for a person. Each command
  holds to its verb. Asked for a file type of the other's, it writes it for no object, and a run nothing of which
  was its verb's is refused with the command that writes it -- before anything is built, for one named object
  and for PartCAD's own types::

      $ pc design export -t png :bracket
      'png' is a render type, not an export one: pc design render -t png

  Which verb a type is of is the section that owns it (see :ref:`output-files`): a built-in type is its
  package's wherever another package lists it, and a type of a package's own is the section it declares it in.

  ``--filter`` exports a *part* of one assembly or scene: the links it names, where the assembly put
  them, without writing anything into the package (see :ref:`assy-filter`). It applies to one named assembly
  or scene, so it is refused for a part, for a whole package and for a ``...`` subtree.
  A ``filter:`` on an ``export:`` file type asks for the same thing permanently, per file type, and this
  overrides it for one run.

  ``--compound`` exports every assembly and scene as its **compound**: one part, every item it places in it,
  in the colours and materials each states -- rather than the tree of what it places, which is what a
  STEP product structure, a glTF scene graph and a URDF's links are written from. The file has the
  object's own name and goes where the object's own would have. A part or a sketch is one shape already and
  is exported as it is. With ``--filter`` it is the compound of what the filter keeps. A file type whose
  implementation is written for one shape declares ``compound: true`` instead (see :ref:`output-files`),
  and is then handed an assembly's compound whether or not the run asks.

  ``-t`` also takes a full path, ``-t sim-gazebo:world``, which names the package the implementation lives
  in. That is how a format PartCAD ships no implementation of is reached, and an engine's own scene format is
  exactly that: a Gazebo world (SDFormat) is written by
  `partcad-sim-gazebo <https://github.com/partcad/partcad-sim-gazebo>`_ and a MuJoCo model (MJCF) by
  `partcad-sim-mujoco <https://github.com/partcad/partcad-sim-mujoco>`_, beside the reader and the simulator
  that share their knowledge of the format, so ``-t sim-gazebo:world`` is the spelling that resolves and a
  bare ``-t world`` resolves to nothing. Both write a file plus a directory of the meshes it references, the
  way ``urdf`` does. ``-e``
  names a further package whose ``export:`` options and implementations are used, which is how one package's
  exporter is applied to another package's objects -- the same answer for every file type at once, where
  ``-t <package>:<type>`` is the answer for one.

``pc design render``
  Render parts, assemblies, scenes or sketches as **a view for a person**: a 2D projection (``svg``, ``dxf``), a
  picture (``png``, ``jpeg``), a video of the object turning (see :ref:`videos`), a document (``readme``,
  ``pdf``, ``html``), or any file type a package declares under ``render:`` (see :ref:`output-files`). Every
  picture, projection and frame of a video says "Rendered by PartCAD", small: a projection in a strip added under
  the drawing, which nothing in the drawing moves for, and a picture or a frame in its bottom left corner, smaller
  in a small one; ``--no-credit`` leaves it off, which is what a measurement of the picture asks for. An ``svg`` or a ``dxf`` rendered is one layer of what is seen; ``pc design export -t svg`` is the
  drawing as data, with its layers. With no
  ``-t``, every type the object declares under ``render:``, and the documents -- the package's README and the
  books its assemblies ask for. A file type of ``export:`` is held off with the command that writes it, as
  ``pc design export`` holds off a ``render:`` one (see below for a type each object may say otherwise of).
  ``-e`` works the same way as it does for ``pc design
  export``, reading the ``render:`` options from another package. ``-P <package>...`` and ``...:<name>`` render
  a whole subtree, the same way they do for ``pc design export`` (see :ref:`recursive-names`). ``-p
  <name>=<value>`` renders the object with that value of one of its parameters, the same as naming it
  ``<name>;<parameter>=<value>`` (see :ref:`parameter-values`).

  Its options are grouped as ``--help`` lists them, and every command that draws something takes the groups that
  apply to it under the same names: **what** (the object, ``-P``, ``-r``, ``--fast-only``, ``-x``, ``-p`` and the
  kind flags), **where to** (``-t``, ``-O``, ``-e``), **subset** (``--filter``, ``--compound``), **camera**
  (``--view``, ``--viewport-origin``, ``--viewport-up``, ``--turn``), **cut** (``--section``), **look**
  (``--style``, ``--background``, ``--no-visuals``), **canvas** (``--size``, ``--quality``,
  ``--reproducible``, ``--no-credit``), **overlays** (the ports, interfaces and callouts), **video** (``--fps``, ``--duration``,
  ``--speed``, ``--append``, ``--preset``, ``--codec``) and **documents** (``--ignore-manufacturability``). Each of them is
  also a field of the file type in ``partcad.yaml``, and a file type says which of them it reads (``reads:``, see
  :ref:`output-files`). Asked for one it does not read, the run says so, rather than handing it over to be
  ignored -- ``pc design render -t dxf --style shaded`` draws the DXF and warns ``'dxf' reads no '--style'``.
  With no ``-t``, an option is said only when no type the run writes reads it. What a file type reads is what the
  declaration that chose its script says -- a package or an object that replaces PartCAD's ``dxf`` with a script of
  its own says it again, or nothing is said about it.

  Which of the two commands writes a file type is each object's to say, by the configuration it is written with:
  the object's own, then its package's, then the ``-e`` package's, under the package a ``-t <package>:<type>``
  names and PartCAD's own types, which are what they are wherever they are listed. So ``pc design export -t sheet
  -r`` writes the ``sheet`` of every object it is an export of, and says once per package which objects it passed
  over and the command that writes theirs; a run nothing of which is an export is refused, naming that command.

  ``--section AXIS=FROM:TO`` cuts the object to a box before it is drawn, in millimetres in the frame of its
  root -- ``--section z=0:10`` keeps what lies between those two planes -- and is repeated, or comma-separated
  (``z=0:10,x=-5:5``), for a box; an axis left out is not cut. It is what the Digital Thread's section sliders
  ask for, and cuts every file the run writes:

  .. code-block:: shell

    pc design render -t dxf --section z=0:10 :bracket
    pc design render -t png --style shaded --section x=-20:0 --view front :gearbox

  ``--compound`` draws every assembly and scene as its compound, as it exports one (see ``pc design export``).

  ``--filter`` renders a *part* of one assembly or scene, exactly as it does for ``pc design export`` above:

  .. code-block:: shell

    pc design render -t png --filter head.yaml -O ./ logo
    pc design render -t png --filter '{bone1: null, bone2: null}' -O ./ logo

  The file it writes is the one an unfiltered render would have written, under the object's own name, so two
  filters of one object overwrite each other -- use ``-O`` to send them to directories of their own. Unlike
  ``pc filter``, this leaves the package untouched and can select inside a link that places another package's
  assembly, because what is filtered is the assembly that was built rather than any file.

  A ``filter:`` on a ``render:`` file type says the same thing permanently and **per file type**, so one
  object can have a picture of one sub-assembly checked in beside the drawing of the whole of it. It is read
  in either place a file type is configured -- the package's ``render:`` section and the object's own -- and
  ``--filter`` overrides it for one run, the way ``--view`` overrides a configured viewport. See
  :ref:`assy-filter`.

  ``--port`` draws one named port rather than every one of them, and is repeated for several. A port is named
  the way the log names it -- its own name for a port of the object, and the path of links then the port for
  one inside an assembly, ``head/head_half_1`` becoming ``head:head_half_1:TL-m3`` -- which is also the path
  the VS Code viewer shows as rows. It says *which* ports rather than that any are drawn, so it goes with one
  of the three options below:

  .. code-block:: shell

    pc design render -t png --with-all --with-internals --port bolt:thread-m8 -O ./ logo

  ``--with-ports`` draws every port of the object on the projection: a coordinate frame at each, with the long
  arrow along ``+Z`` — the direction a part travels along when it is connected through that port — and the
  name a ``connectPorts:`` would have to use, joined to it by a line. ``--with-interfaces`` names each
  *instance* of an interface once, draws a line from that name out to each port that belongs to it, and draws
  each port's boundary sketch where the port is. ``--with-all`` draws both. Every port drawn is also listed in
  the log, with the exact name to write in an Assembly YAML file.

  The names are written around the object rather than on it: spread evenly around it, each on the side its
  port is on, and with its line made as long as it takes for no name to land on the object or on another name.

  An assembly is taken at its word: what is drawn is what it says its ports are -- the ones its ``map:``
  externalizes and the ones it declares (see :ref:`assembly-ports`) -- and not everything inside it. That is
  the same boundary ``pc info`` and a ``connect:`` see, and an assembly that externalizes three ports of the
  forty it contains means those three. ``--with-internals`` draws what is inside one anyway, each child's
  ports placed where the assembly put the child, which is how a connection that went wrong is found: two
  frames that should have met and did not. On its own it asks for nothing; it says how deep the three options
  above reach.

  ``--with-component-names`` and ``--with-component-prices`` put a callout on every *component* -- every part,
  wherever the object places it -- joined by a line to the middle of it and laid out around the object with the
  port and interface names. The name is what the assembly calls that link (the row the VS Code viewer lists it
  as), and the price is the component's share of what the object costs to buy: the cheapest quote of each thing
  to order, as ``pc supply quote`` and the viewer's Buy tab find it, divided over the components it is for -- a
  box of a hundred bolts for an assembly of eight is an eighth of a box each, and a part cut from stock costs
  its piece of the stock. An assembly sold assembled is priced as one thing to order, so it gets a callout of its
  own with its price, in the middle of everything it holds, and the parts inside it get none. Asking for both
  writes the name over the price in one callout. A price in dollars is
  written ``$12.50`` on the picture, as the VS Code viewer writes it, and any other currency by its code
  (``12.50 EUR``). A component nobody quoted has no price rather than a price of nought, and the log lists every
  price drawn, each with its currency's code. Asking for prices is asking every supplier for a quote, so it takes
  as long as ``pc supply quote`` does.

  .. code-block:: shell

    pc design render -t png --with-component-names --with-component-prices -O ./ logo

  ``--with-materials`` puts a callout on every *cluster* of a material, naming it: the faces of one material, of
  one part or of several, each of which touches another of them or is closer to it than
  ``materialClusterDistance`` in the user configuration (``PC_MATERIAL_CLUSTER_DISTANCE``, 10 millimetres unless it
  says otherwise; ``0`` gathers only what touches). One callout per cluster rather than one per face or per part,
  so a frame of twelve welded steel tubes says "steel" once, pinned to the frame where it is nearest the middle of
  it. What a face is made of is what its part's CMF says (see :doc:`/config_cmf`) - its solid's material, else its
  own (a wall is a sheet with no solid) - and a face that states none is in no cluster.

  .. code-block:: shell

    pc design render -t png --with-materials -O ./ logo

  ``--without-port-names`` and ``--without-interface-names`` draw the ports and the interfaces without their
  names, for a picture that has too many of them to read; the names are written by default. With ``--filter``,
  every callout is on what the filter keeps and nothing else.

  The options apply to whichever format is being written — the projection is the same one underneath ``svg``,
  ``png``, ``jpeg`` and ``dxf`` — and a package can ask for the same thing permanently, by declaring
  ``with_ports:``, ``with_interfaces:`` or ``with_internals:`` on a file type of its own (see
  :ref:`output-files`, and ``examples/feature_interface``, which keeps four such drawings checked in).
  ``port_marker_size`` and
  ``port_label_size`` set how big the markers and the names are, as a fraction of the projection's largest
  dimension.

  A port is a coordinate frame rather than geometry, but it is projected like everything else: the axis it is
  offset along is the one a given projection collapses, so two frames a millimetre apart along the line of
  sight are drawn one on top of the other. A port that comes out ambiguous is worth the same second and third
  ``--view`` below that an ambiguous feature is.

  ``--view`` picks the direction the object is looked at from for this one run: ``front``, ``back``, ``left``,
  ``right``, ``top``, ``bottom`` or ``iso``. Each name is shorthand for a pair of vectors, which
  ``--viewport-origin`` and ``--viewport-up`` give as ``X,Y,Z`` instead: the first is the direction the object is
  looked at from (``0,-100,0`` is the front of any object, wherever it sits), the second is which way is up in the
  resulting picture. Either one replaces the vector the name resolved to, so ``--view top --viewport-up 0,1,0.5``
  tilts the top view without spelling the rest of it out:

  .. code-block:: shell

    pc design render -t png --view front -O ./ bracket
    pc design render -t png --view top --viewport-up 0,1,0.5 -O ./ bracket
    pc design render -t png --viewport-origin 120,-40,60 -O ./ bracket

  All three are the ``viewport_origin`` and ``viewport_up`` of a render file type in ``partcad.yaml``
  (see :ref:`output-files`), passed for one command instead of written down — so they layer on top of whatever
  the package and the object configured, and a file type that does not project (``step``, ``readme``, an
  assembly instruction book) never reads them. PartCAD is Z-up with ``+Y`` pointing away from the front view,
  which is what puts ``+X`` on the right of it.

  ``--turn`` turns the object in front of that camera instead of moving the camera: by ``X,Y,Z`` degrees about
  the object's own axes, through its middle, or by one number about Z — the way the 3D view's Animate turns it.
  It goes with any of the three above, and is the ``turn`` of the file type:

  .. code-block:: shell

    pc design render -t svg --view front --turn 0,0,45 -O ./ bracket

  ``--style shaded`` draws a ``png`` or a ``jpeg`` lit and in perspective, as the Digital Thread's 3D view draws
  it, instead of as the projection's lines; ``--size`` (``512x512`` for a picture, or a name such as ``square``
  or ``reels``) and ``--background`` go with it. That is also how every frame of a video is drawn, so a frame is
  a picture of its own — see :ref:`shaded-pictures` and :ref:`videos`.

  ``--reproducible`` and ``--no-reproducible`` are the file type's ``reproducible`` passed the same way: which
  hidden-line algorithm draws the projection for this one run. The exact one works from the surfaces and draws a
  curve as itself; the polygonal one -- the default, unless the package says otherwise -- works from a
  triangulation and draws a curve as a run of short lines, in seconds on a model the exact one takes minutes over.
  Left off, the file type decides. The two draw one geometry as different shapes and different numbers of them,
  which is why a drawing that will be measured is drawn both ways and the two read against each other (the
  ``des-sketch-gen`` skill's ``measure.py compare`` does that).

  .. code-block:: shell

    pc design render -t svg --view top --reproducible -O ./exact bracket
    pc design render -t svg --view top --no-reproducible -O ./polygonal bracket

  ``--no-visuals`` draws every part as it is, never as the :ref:`visual <part-visual>` it declares: the picture
  of what an export, ``pc qual test`` and a simulation see. Without it, PartCAD's own pictures (``svg``, ``png``,
  ``jpeg`` and the videos) draw each part as its visual, and everything else -- ``dxf``, a drawing package's file
  types, every export -- draws it as it is anyway. A floor plan drawn from above with it shows its walls' thickness:

  .. code-block:: shell

    pc design render -t svg --view top --no-visuals -S living-room

  A rendered file is named after the object, so several views of one object go into directories of their own
  rather than over each other:

  .. code-block:: shell

    for view in front top iso; do
      mkdir -p ./views/$view
      pc design render -t png --view $view -O ./views/$view bracket
    done

  ``-t readme`` generates a markdown document instead of a projection: the package document (``README.md``,
  listing what the package declares, each object under a picture of it, and its sub-packages and dependencies)
  or, when the object named is an assembly, that assembly's own document
  (``<assembly>.md``, listing the bill of materials — every part and sub-assembly it is made of, recursively,
  grouped by the package they come from and counted). An assembly can also ask for its own document in the
  package configuration, by declaring ``readme`` in its ``render`` section.

  The package document lists an object only under a picture of it, rendered with the image file type its
  ``render:`` section declares (``svg``, ``png`` or ``jpeg``), or as ``svg`` where it declares none. A picture that is not there yet is rendered on
  demand, where ``pc design render`` writes it, so ``pc design render -t readme`` on a package nobody rendered before lists
  every object it would picture. One that file type excludes, one that is not finalized and one declaring
  ``timeout:`` under ``--fast-only`` stay unlisted until a picture of them is there.

  Only assemblies that a package declares are listed as sub-assemblies. An assembly embedded in an Assembly
  YAML file's nested ``links:`` section belongs to no package, so it is not listed on its own: the parts it
  holds are counted towards the assembly that embeds it.

  ``-t pdf`` and ``-t html`` generate the assembly instruction book of the assembly named: a title
  page, the same bill of materials, then a page per assembly step, in the order the Assembly YAML file lists
  the links. Whatever has to be made before a step can be done is explained just before it: a sub-assembly
  gets a page showing it as it should look once it is together, followed by its own steps, and a part that is
  manufactured rather than bought gets a page saying what it is made from, its manufacturing instructions
  written out, and — where it declares a job a route can be produced for (see ``pc design cam``) — the route drawn
  from above. Something used in several places is explained once, with how many to make, in the lowest-level
  assembly that holds every place it is used, so it is made before the first step that needs it. ``pc design render``
  writes the complete book — every sub-assembly that is built and every part that is — and ``pc instructions``
  below writes as much of it as is asked for.

  A step is what a person does at once: one item put in place, and the fasteners that hold it. A link whose
  joint is made by going into the material — a screw cutting its own thread, a pin snapped in (``selfScrew``,
  ``snapIn``) — and that is connected to the item of the step before it, or driven through it
  (``interferes``), is driven in at that step rather than at a step of its own. A step page shows:

  * the parts to pick out, in a box with how many of each: every fastener, and the item itself when it is
    under a quarter of the size of the finished assembly. A board or a panel is what the pictures are of; a
    screw is too small to find in them, and is counted here;
  * the item going on: everything placed before the step in grey — the assembly so far, which is what the
    reader has in front of them — and the item in blue, held off the joint, with a line drawn across the gap
    it opens. That gap is half of the largest dimension of the item and what it is joined to, unless the step
    sets ``exploded:`` in its ``connect:`` or ``connectPorts:`` section (see :doc:`/assy`);
  * when it is fastened, beside it, the fasteners going in: only the parts they join, in place, and the
    fasteners pulled out of their holes along the line they go in by;
  * the words of the ASSY file — the node's ``description`` — and below them, smaller, the model's account of
    the joint: which ports of what meet, how it goes on, the further joints the item makes
    (``alsoConnectPorts``), and how many fasteners go into what, through what.

  Every step of an assembly is drawn from the one iso view that most of what moves in it comes out towards,
  so that one picture follows on from the one before; the fastening of a step is drawn from the side its
  fasteners are driven from. The last page collects
  links: to this assembly and its package, to every other package that supplies at least three of its parts,
  and to PartCAD. The HTML is one self-contained file that shows a single page at a time, with arrows on
  either side (and the arrow keys) to flip through it. As with ``readme``, an assembly can ask for either
  document in the package configuration, by declaring ``pdf`` or ``html`` in its ``render`` section.

  Declaring one with a ``path`` says the opposite: that this ``pdf`` is a file of the package's own — a
  drawing, a datasheet — written by that implementation like any other file type, and no instruction book is
  generated over it (see :ref:`output-files`).

  Both formats are only defined for an assembly declared as ``type: assy``: the steps come from the Assembly
  YAML file, and an assembly that has none is refused rather than reduced to a title page and a parts list. An
  assembly that is not meant to be built at all (``manufacturable: false``, on the assembly or inherited from
  its package) is refused too; pass ``--ignore-manufacturability`` to generate the document anyway.

``pc render``, ``pc export`` and ``pc cam``
  What ``pc design render``, ``pc design export`` and ``pc design cam`` were called before there was a
  ``pc design``. All three still run, as they did, and are left out of ``pc --help``. They say nothing about
  it -- unlike ``pc open`` and ``pc inspect``, which print what to type instead -- because they are in CI jobs, in
  the ``launch.json`` of every package ``pc init`` created, and in the READMEs of the index, where a note on
  every run would be a note nobody asked for. ``pc cam`` is ``pc design cam`` under its old name. ``pc render``
  and ``pc export`` keep the options they had and are held to no verb: each writes whatever file type it is
  asked for, of either section -- ``pc export -t png`` writes a PNG -- and with no ``-t``, everything an object
  declares under ``render:`` and ``export:`` alike, and the documents. Besides which options they offer and what
  the log line calls the run, the two differ in one thing: ``pc export`` writes exports. An ``svg`` or a ``dxf`` it
  writes is what ``pc design export`` writes -- every layer, the edges a picture hides on a ``Hidden`` layer of their
  own, what the object is -- so ``pc export -t dxf`` of a part carries its hidden edges, where it once had the
  visible ones alone; and nothing it writes says "Rendered by PartCAD", a PNG included. ``pc render`` draws the
  picture, and the line, as it always did - unless it is told not to: it takes ``--no-credit``, the one option it
  has gained, since only it draws the line and only where nothing forbids it. Where each file goes -- a package's ``prefix`` and ``output_dir`` under
  ``export:`` or ``render:`` -- and which objects each writes are as they always were. ``pc init`` writes ``pc design render`` into
  a new ``launch.json``, and finds a ``pc render`` it wrote before rather than adding a second "Render".

``pc instructions``
  Write the assembly instructions of the assembly named, as ``-t pdf`` (the default) or ``-t html``, into the
  current directory or the one ``-O`` names. It is the book ``pc design render -t pdf`` writes, and the one the IDE's
  **Assembly** tab shows and saves; what differs is that it asks how much of it to write:

  * on its own, this assembly's own steps, in the order of its links, with a sub-assembly added as the finished
    thing it is;
  * ``-r``/``--recursive`` puts in the steps of every sub-assembly that is built, each just before the step that
    adds it;
  * ``-b``/``--build-parts`` puts in how to make every part that is built, each just before the step that first
    needs it. Primitive for now: the manufacturing instructions written out, and the route drawn where a part
    declares one.

  What is built and what is bought is what was chosen for this assembly with ``pc manuf bvb``, or in the IDE's **Build vs
  Buy** tab. The choices are kept on the machine they were made on, in
  ``~/.partcad/shops/<shop>/bvb/<assembly, escaped>.json``. Where nothing was chosen, a line item that can be
  either is bought, as ``pc bom`` assumes too. The book's own bill of materials follows the same choices: its
  stock is what the parts it says how to make are made from, and nothing inside a sub-assembly that is bought
  whole is made. The steps and pages come in the very order the IDE's
  **Build** tab lists them in, so a step selected there and a page of the file are the same step.

  The file is written by ``pc`` itself, on the machine it runs on, whichever machine the daemon is on.

  .. code-block:: shell

    pc instructions robot                         # robot.pdf: this assembly's own steps
    pc instructions -t html -r -b -O docs/ robot  # every step and every part made, as HTML

********************
Interacting with IDE
********************

Putting an object in front of a person, in one of two windows -- the IDE's own **Digital Thread**
(``pc ide view``), or **another application** on this machine (``pc ide open``, and ``pc adhoc ide open`` for a
file, which is what the editor extension's "Edit in..." menu runs) -- and asking the IDE what it is showing
(``pc ide state``). Two more set the IDE up: ``pc ide install`` puts the PartCAD extension into an editor, and
``pc ide workspace <directory>`` opens a package as an editor's workspace, in the PartCAD workbench. None of them
leaves anything new in the package: that is what ``pc design export`` and ``pc design render`` are for. ``pc ide view`` used to
be ``pc inspect``, and ``pc adhoc ide open`` used to be ``pc open``; those names still work, are left out of
``pc --help``, and print a note on stderr saying what to type instead.

``pc ide view``
  View a part, assembly, or scene in the Digital Thread. Use ``-V`` for a verbal (text) description instead of a visual
  one, and ``-p <name>=<value>`` to set parameters.

  One flag per tab of the viewer opens it on that tab, named ``--<group>-<tab>`` the way the viewer's two strips
  read: ``--design-3d``, ``--design-2d``, ``--design-draft``, ``--design-cmf``, ``--design-cam``; ``--analysis-fea``,
  ``--analysis-cfd``, ``--analysis-multibody``, ``--analysis-warpage``; ``--manufacturing-bvb``,
  ``--manufacturing-build``, ``--manufacturing-buy``, ``--manufacturing-bom``, ``--manufacturing-assembly``;
  ``--qualification-basic``, ``--qualification-topology``, ``--qualification-multibody``,
  ``--qualification-other``; ``--operations-revisions``, ``--operations-dependencies``, ``--operations-used-by``,
  ``--operations-impact``. With none, the viewer stays on whichever tab it is on.

  FEA and CFD each hold a strip of studies of their own, and a flag names one after the tab:
  ``--analysis-fea-static`` (``pc cae fea``), ``--analysis-fea-dynamic`` (``pc cae dynamic``) and
  ``--analysis-fea-thermal`` (``pc cae thermal``); ``--analysis-cfd-internal`` for the flows through the object or in a
  cavity of it (``domain: self`` or ``inside``) and ``--analysis-cfd-external`` for those around it (``domain:
  around``). ``--analysis-fea`` and ``--analysis-cfd`` open the first study the object declares scenarios of.

  The analysis tabs and Qualification's
  Multibody list the scenarios the object declares and select
  the first; ``--scenario <name>`` selects the one of that name instead, and is refused with any other tab; with
  ``--analysis-fea`` or ``--analysis-cfd`` it opens the first study that lists one of that name. The tab travels with the
  shape, so it is the window that draws the object that switches; a tab that does not apply to the object (FEA
  of an assembly) is not opened, and one that is not known yet (Build, until the viewer has worked out what is
  built; Multibody, until it has read which scenarios the object declares) is opened as soon as it
  is. Opening an analysis tab, or Qualification's Multibody, runs the scenario it selects, as clicking it does. Warpage is the exception: it shows the last answer, and is run by **Analyse**.

  .. code-block:: shell

    pc ide view --design-2d :logo                                 # the logo assembly, rendered to a picture
    pc ide view --analysis-fea :cantilever                        # the cantilever, with its first FEA scenario run
    pc ide view --analysis-fea-static --scenario tip-load :cantilever    # that one by name
    pc ide view --analysis-cfd-external :chair                    # a chair, in the wind it declares

``pc ide install``
  Install the PartCAD extension into an editor on this machine -- the PartCAD IDE, VSCodium or Visual Studio
  Code, whichever of ``partcad-ide``, ``codium`` and ``code`` is found first on the ``PATH``, or the one
  ``--with`` names (by name or path). The package is the ``partcad-<version>.vsix`` published on PartCAD's
  GitHub release -- the latest one, or the one ``--version`` names -- or a ``.vsix`` on disk given with
  ``--vsix``. Anything after ``--`` goes on the editor's command line, which is how a profile of its own is
  used:

  .. code-block:: shell

    pc ide install                                        # the latest release, into the first editor found
    pc ide install --with codium --version 0.8.159        # a particular release, into VSCodium
    pc ide install --vsix partcad.vsix -- --extensions-dir /tmp/ext

  ``PARTCAD_BASE_URL`` replaces the release's download directory, as it does for ``pc upgrade``. Like
  ``pc upgrade``, it changes this machine and asks no daemon anything.

``pc ide workspace``
  Open a directory -- by default the current one -- as the workspace of an editor on this machine, in the
  **PartCAD workbench**: the window comes up on the PartCAD Explorer rather than on the files. The editor is
  found the way ``pc ide install`` finds one, or named with ``--with``, and anything after ``--`` goes on its
  command line.

  .. code-block:: shell

    pc ide workspace                                # this package, in the first editor found
    pc ide workspace --with codium examples         # ./examples, in VSCodium
    pc ide workspace examples -- --new-window

  An editor's command line can open a folder but not run a command in the window it opens, so
  ``pc ide workspace`` leaves a request under ``~/.partcad/ide/requests/`` first, and the PartCAD extension takes
  it as it starts in that folder's window, or as an existing window of that folder comes to the front. A request
  nobody takes is ignored after five minutes. The extension starts in a folder that holds PartCAD files (a
  ``partcad.yaml``, an ASSY file, a script); any other folder is opened without the workbench. It is not
  ``pc ide open``, which puts one object in front of a person in a design application and waits for it to come
  back edited; this returns as soon as the editor has the folder.

``pc ide state``
  Print what the PartCAD IDE on this machine is showing, as YAML (the default) or ``--json``::

    pc ide state                 # YAML
    pc ide state --json          # the same document, for a program to read

  One document, one entry per view:

  * ``explorer`` -- what is selected in the PartCAD Explorer: each row's ``kind`` (``part``, ``assembly``,
    ``package``, ...), its full ``path`` (``//pub/examples:cube``, or a package's own path), what it is declared
    as and the file it is read from.
  * ``inspector`` -- the object on screen, as the Digital Thread's header and its two drawers say it: its
    ``properties`` (the rows of the **Details** drawer), every parameter it declares with what its field in the
    **Parameters** drawer holds **now** (``value``), and what the object was last shown with (``applied``). The
    two differ when a value has been typed and **Apply** not pressed. ``live: false`` says the panel could not be
    asked -- it is closed, or behind another editor -- and the values are the applied ones. The entry is named
    after the PartCAD Inspector, the view that used to say this and is now the header; the name and the fields
    are kept, since scripts read them.
  * ``viewer`` -- the Digital Thread: the ``tab`` and ``subTab`` on screen (``design``/``2d``) and, where the sub-tab
    holds a strip of its own, the ``study`` (``analysis``/``analysis-fea``/``analysis-fea-static``), what every tab
    strip offers and which tabs are disabled, and for **each sub-tab** its ``filters`` -- what it would send
    ``pc design render --filter``, or ``null`` for the whole object -- and its ``selections``: the boxes ticked in its
    tree, the port overlays on the 2D tab, the value of every control in its pane (format, drawing package,
    switches), and what each video in it says of itself (``videos``: whether it has loaded and how long it says
    it is -- ``null`` while it says nothing, ``live`` while it is a run growing as it is watched -- how far of it
    can be sought in, what it is fed from, ``mse`` or ``blob``, and in what codec, why it failed, and which WebM
    codecs the editor's player takes). They differ by sub-tab, which is why each has its own entry. ``screenshot`` is the path of a PNG of
    the sub-tab on screen, written by the IDE into its temporary directory (``/tmp/partcad-viewer-design-2d-<time>.png``
    on Linux); when one cannot be taken -- the panel is closed, or hidden behind another editor --
    ``screenshotError`` says why.

  The IDE is asked over the socket ``pc ide view`` shows things on, so this needs no daemon and no workspace,
  and runs where the IDE does. The 3D view's text callouts are drawn over the canvas rather than in it, so they
  are not in its screenshot. With two VS Code windows open on Linux, the kernel hands the question to one of
  them; ``window.workspaceFolders`` says which one answered.

``pc ide open`` and ``pc adhoc ide open``
  Open an object of a package -- or, with ``pc adhoc ide open``, a file -- in a third-party application, on this
  machine::

    pc ide open :cube                                     # a part, in a locally installed FreeCAD
    pc ide open -P //pub/std/metric/m bolt -p length=10   # an object of another package, with values
    pc ide open --use-docker :cube                        # or in a container, when there is none
    pc ide open --with blender :bracket                   # a solid, as STL for Blender
    pc ide open --with mujoco -S :stack                   # a scene, as the MJCF its engine's package writes
    pc ide open --list-supported                          # the applications that can be named here

    pc adhoc ide open cube.step                           # a file, in FreeCAD
    pc adhoc ide open --with blender "my parts/cube.step" # a solid, converted to STL for Blender first
    pc adhoc ide open --with gazebo warehouse.world       # a scene, in Gazebo (from partcad-sim-gazebo)
    pc adhoc ide open --with mujoco stack.xml             # a scene, in MuJoCo (from partcad-sim-mujoco)
    pc adhoc ide open --with kicad Arduino_Nano.step      # a board, in KiCad

  ``pc ide open`` names its object as every command does -- ``bolt``, ``-P <package> bolt``,
  ``//pub/std/metric/m:bolt`` -- with ``-p <name>=<value>`` for the values of its parameters, and ``-s``,
  ``-a`` or ``-S`` to skip looking up whether it is a sketch, an assembly or a scene. The daemon says which
  object the name is, its type and the file it is read from (``object.source``), and then one of two things
  happens:

  * **Its own file** is opened -- exactly as ``pc adhoc ide open`` opens a file, edits brought back included --
    when it is a file of this workspace's own packages, on this machine, with no values given, and the
    application opens it or it is a file PartCAD converts into one it opens and back again (a STEP part for
    Blender).
  * **A copy, written by the package**, is opened otherwise: a script, an alias, an assembly, a scene not already
    in the format its application reads (one that is -- an MJCF scene for MuJoCo -- is its own file), an object
    of an imported package (whose files are a copy PartCAD keeps, which the next update writes over), or one
    with values. The daemon writes it in the first format on the application's list PartCAD can write such an
    object into -- STEP for FreeCAD, STL for Blender, and a scene in the format its application reads, by the
    package that declares the application (``<package>:mjcf``) -- and sends the file itself, and every file
    beside it that it refers to (a model's meshes), so a daemon on another machine works too. The copy is kept
    in a directory of its own, one per object, under this workspace's own directory. When any file in it has
    changed by the time the application closes -- the model, or only one of its meshes -- the whole directory is
    moved aside, as the copy's directory with ``-edited-<time>`` added, so that the next open of the object,
    which writes a fresh copy, writes over nothing; the path of the edited file is printed, since the object has
    no file it could be written back into.

  A file that is there is still opened as a file by ``pc ide open``, for an editor older than
  ``pc adhoc ide open``, with a note on standard error saying what to run instead. A name spelled like a file
  that is not there -- a path, or an extension an application opens -- may be an object all the same (an
  object's name can hold a ``/``), so in a workspace, or with ``-P``, ``-s``, ``-a``, ``-S`` or ``-p``, it is
  looked up as one, and a miss says it is neither; outside a workspace, or with ``--type`` or ``--kind``, it is
  a missing file.

  ``--list-supported`` lists the applications that can be named here, PartCAD's own and those the workspace's
  packages declare: what each opens, which package declares it, and whether it is installed on this machine or
  which image ``--use-docker`` would run it from. With ``--json`` it is one object, ``{"applications": [...]}``.
  It opens nothing.

  ``--with`` names the application: ``freecad`` (the default), ``blender`` and ``kicad`` for a board are the
  ones PartCAD itself ships. ``gazebo`` and ``mujoco`` come from the plugin package for that engine
  (`partcad-sim-gazebo <https://github.com/partcad/partcad-sim-gazebo>`_,
  `partcad-sim-mujoco <https://github.com/partcad/partcad-sim-mujoco>`_), beside the reader, the exporter and
  the simulator for its scene format, so they are offered in a workspace that imports one and are an unknown
  application anywhere else. A locally installed one is always
  used when there is one: the command looks on the ``PATH``, in ``/Applications`` on macOS, under
  ``Program Files`` on Windows, and for a flatpak on Linux. Gazebo is looked for under all three of the names
  it has had (``gz sim``, ``ign gazebo``, ``gazebo``), and whichever the machine has is the one used.

  **Both wait for the application to close**, and then bring back what was done in it. Each application
  declares what it opens, best first (``formats:`` in its ``open:`` entry -- FreeCAD's is ``fcstd``, ``step``,
  ``brep``, ``iges``, ``stl``, ``obj``; Blender's is ``blend`` and the meshes it imports). A file already in one of
  them is opened as it is. Any other is converted to the first one PartCAD can write, and the application is
  given that: a STEP file, a CadQuery script or a 3MF mesh reaches Blender as STL, and a build123d script
  reaches FreeCAD as STEP. Converting is the one thing ``pc adhoc ide open`` asks the PartCAD daemon for, because
  turning a solid into a mesh is CAD work; the window still opens on the machine the command was run on. The converted
  copy is written under this workspace's own directory (never beside your file), named after the object it
  came from, and reused until that object changes. ``--type`` says what the file holds when its name does not
  -- a ``.py`` is a CadQuery script, a build123d one or an SDF one -- and the VS Code extension passes the
  declared type of the object you clicked.

  ``--kind sketch`` says the file holds a sketch, which is converted between sketch formats rather than part
  formats: an application that opens drawings -- CADCraft, from the ``partcad-cadcraft`` plugin, lists DWG and
  DXF -- is handed a DXF sketch as it is, and an SVG sketch or a CadQuery or build123d one as the DXF PartCAD
  draws of it::

    pc adhoc ide open --with cadcraft --kind sketch --type svg outline.svg

  The type alone does not say which: a ``cadquery`` file declared under ``sketches:`` is a drawing, the same
  file under ``parts:`` a solid. The VS Code extension passes the kind of the object you clicked. ``pc ide open``
  needs neither: the package says what its object is.

  FreeCAD is started with ``--disable-addon Start``: its Start page -- the welcome screen, with the first-run
  wizard in it -- is a module of its own, which comes up over the file it was handed, and leaving it unloaded
  keeps it out of the way for that one session without touching your preferences. FreeCAD 1.0 does not know the
  option and exits at once without opening a window, so an application that exits with an error at once,
  having changed nothing, is started again without the arguments its ``open:`` entry marks as ``optionalArgs``.
  A file name with spaces in it is one argument from the command line to the application, in a container too:
  nothing on the way splits it.

  ``--origin page|drawing``, to ``pc adhoc ide open``, says where an SVG sketch's (0, 0) is, as its declaration's
  ``origin:`` does (see :doc:`/config_sketches`), so that the application is handed the sketch at the coordinates
  it has in PartCAD. The edit is converted back over the source as PartCAD's export, which says it is drawn at
  the sketch's own coordinates and is read there: unedited, the round trip leaves the sketch where it was. The
  VS Code extension passes the sketch's ``origin:`` when it declares one, and ``pc ide open`` reads it from the
  declaration itself (``object.source`` says it).

  When the application closes, the file it was given is compared with what it was before:

  * **Unchanged** -- nothing happens, and ``No changes.`` says so.
  * **Changed, and opened as it is** -- the edit is already in your file.
  * **Changed, and converted first** -- the edited copy is converted back into the object's own format and
    written over its source, when that source is a file PartCAD can write (``step``, ``brep``, ``stl``, ``3mf``,
    ``obj``, ``iges``, ``gltf``; for a sketch, ``dxf`` and ``svg``). A script is not: its edit is kept where it
    was made and the path is printed, because overwriting the program that generates a part with its output would
    destroy the program.

  An application that saves beside what it opened -- KiCad -- has its whole directory compared rather than
  the one file. Interrupting either (``Ctrl+C``) stops the wait and leaves the application open; what is
  saved in it from then on is not brought back.

  MuJoCo reads MJCF and no other model format, and a scene that is not already one is **not** converted here.
  That is not an omission: MJCF is written by ``partcad-sim-mujoco``'s exporter and a Gazebo world is read by
  ``partcad-sim-gazebo``'s reader, and a file handed to ``pc adhoc ide open`` has no package around it to reach
  either through. So such a file is refused with the export that does work rather than converted wrongly -- and
  ``pc ide open <scene>`` asks the package for one. An
  application's ``open:`` entry names the extensions its own format is stored in (``sceneExtensions``), which
  is how a file that already is one goes straight over without any conversion at all.

  An object that only means something inside a package -- an ASSY file, a URDF -- has nothing to convert
  ad-hoc, and ``pc adhoc ide open`` refuses it for the same reason: open the object with ``pc ide open``, which
  has its package write a copy, or export it to a mesh first (``pc design export -t stl``), or a scene to its engine's
  format (``pc design export -t sim-mujoco:mjcf``), and open that.

  KiCad is handed the board rather than the file named, when the two are not the same: a ``kicad`` part *is*
  the STEP file KiCad's command line writes out of the board, so ``pc adhoc ide open --with kicad`` on it opens the
  ``.kicad_pro`` (or ``.kicad_pcb``, or ``.kicad_sch``) beside it. Nothing is created here and nothing is
  rendered -- a file with no board beside it is handed over as it is. Every application but Blender is given
  the file it was pointed at, whatever it holds.

  With ``--use-docker``, a machine that has no local installation runs the application in a container instead,
  started the way PartCAD starts every container (see :ref:`useDockerRemote <use-docker-remote>`): named
  ``partcad-open-<application>-<tag>-<identity>``, labelled so that ``pc system prune`` removes it, replaced
  rather than reused when what it was created from has changed, and running PartCAD's own container service,
  through which the application is launched. The image is the one the application's ``open:`` entry declares
  under ``container:`` (``--docker-image`` overrides it): FreeCAD's is ``linuxserver/freecad:latest``, since the
  FreeCAD project publishes no image of its own, Blender's is ``linuxserver/blender:latest`` for the same
  reason, KiCad's is the ``ghcr.io/partcad/partcad-container-kicad`` image PartCAD already builds for
  ``kicad`` parts, and an engine's is whatever its plugin package declares. The application's own settings
  live in a volume of their own (``partcad-open-<application>-home``), so they outlast the container. Without
  ``--use-docker``, a machine with neither the application nor Docker is told so rather than being left with a
  command that quietly did nothing.

  The file reaches the container one of two ways, and ``useDockerRemote`` chooses:

  * **mount** (the default) -- the directory holding the file is mounted at the path it has on the host, so one
    path means the same thing on both sides, and the application saves straight into it. In a dev container
    holding the host's Docker socket, each directory is bound from where the host's daemon keeps it -- the
    workspace's bind, ``/tmp``'s volume -- at the path it has in the dev container, which is how the ``docker``
    Python sandbox binds them too. A file on none of the dev container's mounts is refused with the ways out
    (mount it, ``PC_DOCKER_MOUNT_SOURCES``, or ``useDockerRemote``). Outside any workspace, only the file's own
    directory is mounted -- not the directory the command was run from.
  * **upload** (``useDockerRemote: true``, or ``PC_USE_DOCKER_REMOTE=true``) -- nothing is mounted. The file (or,
    for KiCad, its directory) is sent with the request that launches the application, and what it is when the
    application closes is sent back and written here. This is what a Docker daemon on another machine needs.
    A ``fileArgs`` template that quotes the path inside a script (``{path_repr}``) cannot be sent this way and is
    refused; ``{path}``, the path as an argument of its own, can.

  A containerised application draws on the host's X display. On Linux that display is usually a socket, which
  is shared with the container along with its authority cookie, and nothing needs configuring; a display
  reached over TCP — a forwarded one, or an X server on macOS or Windows (XQuartz, VcXsrv) — has to be
  installed and allowed to accept the connection. When there is none, the command says which one to install
  and what to run rather than starting a container whose window never appears.

  The window always opens here, from the command, and never from the daemon: a daemon can be remote, where the
  window would open on somebody else's screen. What the daemon is asked is what only it can answer -- which
  applications the workspace's packages declare, which object a name is, a conversion, a copy -- and none of it
  is an opening. ``pc adhoc ide open`` outside a workspace asks it nothing unless there is something to convert.
  ``--json`` prints what happened (or the reason it did not) as one object, which is what the VS Code
  extension's "Edit in..." context menu reads; a copy's object is in it as ``object``.

  Each thing it does on the way -- a conversion, which of the two routes it took (the application installed
  here, and where, or a container, and from which image), the command -- is a progress line. Without ``--json``
  those are logged as they happen (``INFO`` lines); with it, each is written to standard error as it happens, as
  a JSON object of its own (``{"step": "..."}``), so that standard output stays one object. The rest of the log is plain lines on standard
  error under ``--json`` too, ``--no-ansi`` or not. The object repeats them as
  ``steps``, and on a failure it also says what was being tried when the failure came: ``method`` (``native``,
  ``docker``, or ``null`` when it stopped before choosing either), ``attempted`` (the same as a sentence),
  ``command`` and ``container``. That is the difference between "the container would not start" and "FreeCAD
  would not start", which the error alone does not always make.

  The application's image is fetched before anything is started from it, as a step of its own: the first open
  of a containerised application downloads it, which can take minutes. In a terminal the command is an ``Open``
  process for as long as it runs -- until the application has closed -- and the download is its ``Download``
  action, with how far it has got on its line::

    [ 1 / 4 ] Open cube.step:freecad; 2s
            [Download] [26%] linuxserver/freecad:latest [0s]

  With ``--no-ansi`` that is a ``PROGRESS: Download: <image>: <percent>%`` line every tenth of the way, and the
  steps are ``INFO`` lines; with ``--json``, a ``{"download": {...}}`` object on standard error on every report
  (the image, bytes and layers so far, a ``fraction`` from 0 to 1 that never goes back, and ``finished``). An
  image that is already here is not mentioned, and one the registry refuses is reported with the registry's own
  reason. A failure PartCAD did not anticipate is
  reported the same way, with ``"unexpected": true`` and its traceback on standard error. ``exitCode`` is what
  the application exited with; an application that exits unhappily is not a failure to open (it may have been
  used and then crashed on the way out), but one that does so at once, having changed nothing, most likely
  never started, and ``detail`` says so with the command to run in a terminal to see why.

**************************
Interacting with AI agents
**************************

``pc mcp``
  Serve the `Model Context Protocol <https://modelcontextprotocol.io>`_ on stdio, so that an AI agent can drive
  PartCAD: list a package's objects, read their declarations, look at them (a render comes back as an image),
  test them, export them, and run any other daemon method. An MCP client starts it as a subprocess; it is a
  client of the workspace's daemon like every other ``pc`` command, and serves the package ``-p`` names, or the
  current directory.

  .. code-block:: shell

    claude mcp add partcad -- pc mcp                 # Claude Code, with PartCAD installed
    pc -p packages/robot mcp --allow-path ../shared  # a package below the root, and one more folder

  The agent may name files only inside the workspace unless ``--allow-path DIR`` (repeatable) or
  ``--allow-any-path`` says otherwise. :doc:`/ai_agents/mcp` lists the tools and how each MCP client is set up.

  ``--root PATH --from FILE`` is what ``pc init`` writes into an agent's configuration: the PartCAD root to serve,
  relative to the folder holding the configuration that names it, and that configuration (``.mcp.json``,
  ``.codex/config.toml``, ...), which ``pc mcp`` looks for from the current directory upwards. Claude Code reads the
  ``.mcp.json`` of every folder above the one it was started in, and starts the server in that one, so a path
  relative to the current directory would be a different path in each.

*****************
Workflow commands
*****************

``pc supply``
  Manage the supply chain of the current project:

  - ``pc supply caps`` — Show the capabilities of a provider.
  - ``pc supply find`` — Find suppliers: ask each one whether it has the item, and name the ones that do.
    ``--list`` names the ones that would be asked instead, and asks none of them (see below).
  - ``pc supply quote`` — Get a quote from suppliers. Each supplier is quoted the part the way it sells it --
    its own SKU, or an alias's (see :ref:`bought-through-alias`). ``--cheapest`` prices every way each
    supplier has each part, packs included, and orders the cheapest. A line that a supplier has only some of can be
    split between it and the next (see :ref:`supply-split`). Your shop keeps every quote (see :ref:`supply-quotes`).
  - ``pc supply order`` — Order a quote, once you have seen what it comes to and agreed (see :ref:`supply-order`).
  - ``pc supply open`` — Open a supplier's inventory in your browser, on one item if you name one (see
    :ref:`supply-open`).

  ``find`` and ``quote`` take parts and assemblies alike. A requested assembly that is sold assembled (one with
  ``vendor`` and ``sku`` set, see :ref:`procurement`) is ordered as one item. Any other assembly is procured as
  the objects it is made of, and the walk stops at every sub-assembly that is sold assembled: such a
  sub-assembly is ordered as one item instead of being taken apart. Pass ``--recursive`` (``-r``) to walk all
  the way down to the parts regardless, and order those.

  Neither looks for or quotes what the user chose to build for the object asked about, with ``pc manuf bvb`` or in the
  IDE's **Build vs Buy** tab (kept on this machine and sent with the request, as ``pc bom`` and ``pc instructions`` send it): a part
  chosen to be built is procured as the stock it is made from, and an assembly chosen to be built as what it is
  made of, even when it is sold assembled. Both run on the daemon, like ``pc bom``: a provider is a plugin, and
  asking one runs its code in a sandbox or a container the daemon owns.

  ``pc supply find --list`` answers who there is to ask, before anybody is asked: every provider each item would be
  looked for at, in the order they would be asked, whether or not they have it. No provider's code is run, so it needs
  no account and no key of theirs; only the packages the providers are in are fetched when they are not here yet. Ask
  one of them alone with ``--provider``:

  .. code-block:: shell

    pc supply find --list :bolt                       # who :bolt would be looked for at
    pc supply find --provider //vendor/store:shop :bolt   # whether that one has it

  A part that is made to order (see :ref:`procurement`) is listed as itself, with every manufacturer that would be
  asked: whether any of them makes it is what was not asked, so its stock is not listed in its place. An item with
  nobody to ask is listed with no supplier, which is not an error here. ``--json`` prints ``{item: [provider, ...]}``,
  the shape ``find`` prints.

  A scene is never ordered as one item -- nobody sells an arrangement -- and what nobody supplies in it, its
  walls and its floor among them, is left out of the quote and listed under "Left out, as nobody supplies them"
  rather than failing it: a room is priced by what can be bought for it. Anything else is quoted whole or reported
  as unsupplied, unless ``--ignore-missing`` is given, which treats the parts and assemblies asked for, and what
  they are made of, the way a scene's contents are treated. An item that a scene and an assembly both need is the
  assembly's to fail over.

  Each supplier is asked once, for one cart with everything of the request it supplies: an assembly with forty parts
  that one service prints is one quote with forty lines, and one cart id to order. The same goes for the IDE's **Buy**
  tab, the prices on a render's components and a ``price:`` requirement, where the supplier says what each part of its
  quote comes to; one that does not is asked once more for each part there.

  Some suppliers need a while, or answer so many requests an hour. ``quote`` does not wait for them unless ``--wait``
  is given: it says how far each quote is, and goes on from there the next time (see :ref:`supply-quotes`).

  Every price is printed in the currency it is in. A provider that does not say which is taken to quote in its
  ``currency`` parameter, and one that does not declare that either in US dollars, with a warning (see
  :ref:`providers`).

.. _supply-quotes:
.. _supply-wait:

***************************
The quotes your shop keeps
***************************

A quote can take a while: a service slices a model before it prices it, and one that gives thirty prices an hour needs
two hours for an assembly of forty. ``pc supply quote`` does not wait for that. It says what each supplier said, and
keeps it in the shop you use (see :ref:`tools-shop`), so that the same command goes on from there:

.. code-block:: text

  $ pc supply quote -p x3d:x3d :frame
  The following quotes are received:
      //x3d:x3d: 30 of 40 priced, and X3D gives 30 prices an hour: ask again in 24 min
          request 522e6e762c9b2e49
          //:frame_corner#8
          ...
  1 of 1 quotes is still to come. Go on from 15:00:03 with the same command, or with
  'pc supply quote --request-id 522e6e762c9b2e49'; '--wait' waits for all of them

A quote is one of four things:

- **completed**: there is a price, and usually a cart id to order it by;
- **pending**: the supplier is at work on it, or gives no more prices for now;
- **connecting**: the supplier has not been reached yet, or has not let you in yet;
- **failed**: there will be none, and it says why. Asking for the same again tries again.

.. code-block:: shell

  pc supply quote :frame                       # ask, or go on from what the shop keeps
  pc supply quote --wait :frame                # wait until every supplier has quoted or refused
  pc supply quote --refresh :frame             # ask anew, whatever there is
  pc supply quote --list                       # what the shop keeps, asking nobody; '--json' for all of it
  pc supply quote --request-id 522e            # go on with that one, or try it again
  pc supply quote --request-id 522e --refresh  # ask for that one anew
  pc supply quote --forget 522e                # remove it

- **What is quoted already is not asked for again.** That is a quote's *request id*: it is worked out from what is
  quoted -- the parts, their models, how they are made and how many -- and from where it is delivered. Change any of
  them and it is another request, asked for as such. The start of an id is enough wherever one is asked for.
- **A quote is kept until its supplier says it ends**, and for a week where the supplier does not say. Then it is gone
  from the shop.
- ``--wait`` waits as long as the supplier says, and not less, and longer each time that asking brought nothing new,
  up to fifteen minutes. What there is by then is kept, so Ctrl-C loses nothing.
- A command that did not get every quote yet has not failed. With ``--json``, such a supplier's entry has a ``status``, a
  ``requestId`` and, usually, a ``message`` and ``retryAfter`` in seconds, in place of a ``result``.
- Each quote is a file of its own, ``~/.partcad/shops/<shop>/quotes/<request id>.json``, on this machine and never on
  a PartCAD server. It says what you make, where it goes, and what the supplier needs to know you again, so nobody but you
  can read it.
- The IDE keeps them in the same place, and shows them: see :ref:`vscode-quotes`. So does the MCP server, for the AI
  agents it serves.
- ``pc supply order`` does not wait either, unless ``--wait`` is given. An order of many parts can be stopped with some of
  them ordered: it says so. PartCAD keeps nothing of an order from one run to the next, so whether ordering the same cart
  again orders only the rest is up to the provider. Check with it before you do.
- What keeps no quotes, a ``price:`` requirement and the prices on a render's components, gives a supplier as long as a
  provider's script may run, and then reports what it said.

.. _supply-split:

**********************************
A line from more than one supplier
**********************************

Suppliers are asked in the order the package names them, and the first that has all of a line supplies it. One that has
some of it can say how many: then those are taken from it, and only the rest is asked of the suppliers after it. Ten
screws are needed, and four are on the shelf:

.. code-block:: text

  $ pc supply find :screw#10
  The requested parts are available through the following suppliers:
  //robot:screw#10:
      //robot:shelf (4 of 10)
      //vendor/store:shop

  $ pc supply quote :screw#10
  The following quotes are received:
      //vendor/store:shop: 8841203: $2.00
          //robot:screw#6 (of 10)
      //robot:shelf: shelf-stock.eNqrVk...: $0.00
          //robot:screw#4 (of 10)

What to buy is worked out from the rest: the six screws are two bags of five, where five would have been one. A supplier
that has not all ten, and does not say how many it has, is asked again for the six.

- It is the supplier's to offer. One that does not say how many it has supplies a line whole, or what is left of one. The
  :doc:`inventory systems </plugins/inventory>` say it; how a provider of your own does is in :ref:`providers`.
- Two lines supplied from the same stock share it: what one takes is gone for the next, in the **Buy** tab as well.
- With ``--cheapest``, a line is split only where that costs less than all of it from one supplier, in one
  currency.
- With ``--provider``, that one is quoted for what it has, and the rest is reported as supplied by nobody.
- Where even together they do not have all of it, the quote says how many are missing, and fails, unless
  ``--ignore-missing`` is given.
- Each supplier's quote has a cart id of its own, and is ordered on its own.

``pc supply find --json`` names the suppliers that have all of a line, or, where none has, the ones that have it together.
The IDE's **Buy** tab lists a split as one offer, at what the suppliers ask together, among the others. That price is also
what a ``price:`` requirement and the prices on a render's components are of, where it is the lowest.

See `examples/feature_inventory <https://github.com/partcad/partcad/tree/main/examples/feature_inventory>`_.

.. _supply-open:

********************
Opening an inventory
********************

``pc supply open -p <provider> [<object>]`` opens the inventory of a supplier, or the item of it that a part or an
assembly is ordered from it by:

.. code-block:: shell

  pc supply open -p //vendor/store:shop                      # the inventory itself
  pc supply open -p //vendor/store:shop :bolt                # on :bolt
  pc supply open -p //vendor/store:shop --vendor acme --sku 12   # on what acme calls 12
  pc supply open -p //vendor/store:shop --no-browser :bolt   # only print the address

The supplier says which page it is (see :ref:`provider-open`), and one with no page may say where the inventory is
instead. This machine opens it, in the browser ``pc login`` signs in with and in the same profile, so that a supplier
you signed in to there is still signed in to. ``--browser`` (``PC_LOGIN_BROWSER``) picks another, as it does for ``pc
login``. The window is yours to close. A later ``pc login`` needs it closed, and asks for that.

It fails, saying why, when the supplier has no inventory to open, when it wants a ``pc login`` first, and when there is
no browser or no display here; the address is printed in the last case. ``--json`` prints one object in every case:
``ok``, with ``url``, ``message``, ``opened`` and ``browser``, or with the ``error`` and, where it is one of those two,
``login`` or ``unsupported``. An object that several aliases sell is opened as the first of them the supplier has, so
the supplier may be asked for that too.

.. _supply-order:

********
Ordering
********

``pc supply order -p <provider> <cart id>`` orders a quote ``pc supply quote`` made, from the provider that made it:

.. code-block:: shell

  pc supply quote -p sendcutsend:sendcutsend bracket,10
  pc supply order -p sendcutsend:sendcutsend scs1.eJyrVs...

Nothing is paid for without you. The provider is asked first what ordering the quote comes to *now* -- delivered
and taxed, all that would be charged -- and orders nothing; that total is printed, with what the provider says of
it (the address, the card), and you are asked whether to order. Only a yes orders it, and then for at most that
total, in its currency: a provider whose total has gone up in between orders nothing (see the ``order`` api in
:ref:`providers`).

What the provider answers is checked before it is reported as an order: it has to name the order (``orderId``),
and say it was taken for no more than you agreed to, in that currency. If ordering fails, or the answer does not
hold up, you are told that it *may* have been ordered and to check with the provider before ordering again --
not that nothing was ordered, which ``pc supply order`` cannot know.

- ``--dry-run`` only prints the total.
- ``--wait`` (``-w``) waits where the provider says to ask again later, instead of failing (see :ref:`supply-quotes`).
- ``--yes`` (``-y``) orders without asking, for the total it prints. With no terminal to ask in -- a script, an
  agent -- nothing is ordered without it.
- ``--json`` prints the provider's answer.

It exits non-zero when something failed -- whether or not anything was ordered -- and zero when you said no. It runs in the
process you started, never on a daemon: there is no JSON-RPC method that orders, so neither the editor nor an
agent's ``execute`` can spend anybody's money.

**************
Other commands
**************

``pc adhoc``
  Ad-hoc operations that run on the fly, on a file that belongs to no package: PartCAD declares the file in a
  throwaway package of its own, produces one output file, and deletes the package again. Nothing is created and
  nothing is configured. Subcommands, each taking ``part`` or ``sketch``:

  - ``pc adhoc convert`` — write the file back out as another format
    (``pc adhoc convert part bracket.step bracket.stl``).
  - ``pc adhoc render`` — write a 2D projection of it: ``svg``, ``png``, ``jpeg`` or ``dxf``
    (``pc adhoc render part --view top bracket.step bracket.png``), or a file type a package implements.

  ``pc adhoc ide open`` opens such a file in a third-party application on this machine, as ``pc ide open`` does
  an object; it is described with it, under "Interacting with IDE".

  Both infer the types from the file names, and take ``--input``/``--output`` to say them outright. A ``.py`` is
  read as ``sdf`` unless told otherwise: a build123d or CadQuery script takes ``--input build123d`` or
  ``--input cadquery``.

  ``pc adhoc render`` takes what ``pc design render`` takes wherever that means something for a file in no package —
  and with no ``partcad.yaml`` to configure anything in, these are the only way to say any of it:

  - ``--view``, ``--viewport-origin``, ``--viewport-up`` and ``--turn`` aim the projection, and
    ``--reproducible`` / ``--no-reproducible`` pick the algorithm, exactly as for ``pc design render``;
  - ``--no-credit`` leaves off the "Rendered by PartCAD" the picture carries, as for ``pc design render``:
    what a measurement of the picture asks for;
  - ``--style``, ``--size``, ``--background`` and ``--quality`` say how a ``png`` or a ``jpeg`` is drawn, also as
    for ``pc design render``: ``--style shaded`` is the 3D view's picture of the file;
  - ``-t``/``--format`` is another spelling of ``--output``, and ``-O``/``--output-dir`` writes into a directory
    when no output file is named: the file is then named after the input;
  - ``-p``/``--param <name>=<value>`` sets a parameter of a script (a build123d or CadQuery script's parameters
    are its top-level assignments). The value is declared with the type it is written in -- ``true``/``false``,
    a whole number, a number, or text -- and goes into the name of a file named after the input, as ``pc
    render`` writes an instance's (``bracket_depth_12.svg``);
  - ``-e``/``--options-package`` reads the file type from a package: one in the public index (``//pub/...``),
    which the throwaway package then imports, or the directory of a package on this machine. The output may then
    be any type that package declares. A name starting with ``//`` is always a package, and is never looked for on
    disk or on the network, so a directory is named by its path without it: ``/srv/drawing`` rather than
    ``//srv/drawing``, and a network share on Windows with backslashes, ``\\server\share\drawing``.

  .. code-block:: shell

    pc adhoc render part --input build123d -t svg -O ./out -p depth=12 bracket.py   # ./out/bracket_depth_12.svg
    pc adhoc render part --reproducible --view top bracket.step bracket.svg
    pc adhoc render part --style shaded --turn 30 --size square bracket.step bracket.png
    pc adhoc render part -e ./drawing-style -t svg-thin -O ./out bracket.step

  The rest of ``pc design render``'s options have nothing to act on here: there is no package to walk (``-P``, ``-r``,
  ``--fast-only``, ``--exclude``), the subcommand says what the file holds (``-s``, ``-i``, ``-a``, ``-S``), a
  file in no package has no ports or interfaces (``--with-*``, ``--port``) and a part or a sketch no links
  (``--filter``), no instruction book is rendered ad hoc (``--ignore-manufacturability``), and no video either
  (``--fps``, ``--duration``, ``--speed``, ``--append``, ``--preset``, ``--codec``).

  Which of the two to use is which kind of file is wanted, and it is the same distinction as between
  ``pc design export`` and ``pc design render``: geometry another CAD tool can go on working with, or a picture. ``pc adhoc
  convert`` writes only the formats PartCAD itself does; a file type a package implements is ``pc adhoc render
  -e``'s, or ``pc design export``'s on a package that imports it.

  The assembly formats ``assy`` and ``urdf`` are refused by both: an ASSY file is a set of references to the
  parts of a package and a URDF becomes a part per link, so neither means anything without one. Declare it in a
  package and use ``pc convert assembly``, ``pc design export`` or ``pc design render`` instead.

  ``pc adhoc convert part --compound`` reads the input as the **assembly** it holds -- a STEP or glTF assembly,
  or a URDF, which is accepted this way only -- and writes its compound, one part (see :ref:`part-compound`):
  ``pc adhoc convert part --compound robot.urdf robot.step``.

``pc healthcheck``
  Check the host system for known issues. Use ``--dry-run`` to list the available checks, ``--filters`` to run
  only checks with the given tags, and ``--fix`` to attempt automatic fixes.

  One of them is about this repository rather than the host: ``AgentSkills`` compares the AI agent skills
  installed here against the PartCAD running, and reports the ones an older release wrote. ``pc upgrade``
  replaces PartCAD and leaves them where they are, so without this an agent goes on reading instructions for a
  CLI that has moved -- silently, since a stale skill looks exactly like a current one. ``--fix`` reinstalls
  them, for the agents that had them and no others.

  ``CacheBucket`` asks the bucket of ``cacheBucket`` for something nobody stored, as this user. A cache that cannot be
  read is otherwise silent, since everything in it is built instead.

``pc search``
  Search for objects by keyword. Subcommands: ``all``, ``parts``, ``sketches``, ``assemblies``,
  ``scenes``, ``interfaces``, and ``packages``. ``-P`` names the package to search, the root package by
  default. A search is **recursive by default**: it reaches every package below the one it starts in,
  imported ones included, because what is looked for is usually somewhere below. ``-R``/``--no-recursive``
  keeps it to the one package; ``-r`` and ``-P <package>...`` still say what they always did (see
  :ref:`recursive-names`).

  ``pc search parts`` and ``pc search assemblies`` also take ``-i``/``--interface``, which searches by what
  an object *connects by* rather than by what its declaration says: ``pc search parts -i m4-thru`` finds
  every part with a 4mm through hole, and finds the ones that implement ``m4-thru-3`` or any other interface
  derived from it, because a part with a 3mm-thick 4mm through hole is a part with a 4mm through hole. An
  abstract interface is therefore the most useful thing to search by -- it is the name a whole family is
  known by. A bare name is the interface this package declares, and ``//package:name`` is any other.

  The answer comes from the declarations -- ``implements:``, and an assembly's ``map:`` -- so nothing is
  built and nothing is instantiated to produce it; the interfaces named in those declarations are resolved
  once per package and kept for the rest of the run. ``--keyword`` and ``--interface`` may be given together,
  and then both have to hold.

  A package served by a repository plugin that searches its own catalog -- a model site's, which nobody can
  list -- is asked for the keyword instead of being matched locally (see :ref:`repositories`). What it finds
  is printed as names to instantiate, parameters and all, with the page each came from under it::

    $ pc search parts -P //pub/universe/thingiverse/models -k "cable clip" --limit 2
    PartCAD parts with 'cable clip' keyword:
        //pub/universe/thingiverse/models 763622;file=1234567       Cable clip: cable_clip.stl
                                                                    https://www.thingiverse.com/thing:763622
        ...

  ``pc search parts`` takes ``-n``/``--limit``, the most to ask each such package for. A package matched
  locally reports every match, as before.

  A catalog that searches its whole tree in one request -- a distributor's, whose categories are packages
  below it -- says so (``searchScope: tree``, see :ref:`repositories`) and is asked once, at the top, rather
  than once for each of its categories. ``--each-package`` asks every package its own search all the same: a
  request per category, and each hit listed under the category it is in. Search finds parts, not categories:
  to walk a catalog's categories, use ``pc list packages``.
