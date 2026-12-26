Installation
############


.. _claude-plugin:

======================
Plugin for Claude Code
======================

If you use `Claude Code <https://claude.com/claude-code>`_, start here: the ``pc`` plugin adds skills
that generate parts, assemblies and 2D sketches, describe and search what a package already has, and
install the command line tools below for you.

.. code-block:: text

  /plugin marketplace add partcad/partcad@plugin-dist
  /plugin install pc@partcad

Then ``/pc:sys-setup`` puts ``pc`` on this machine -- and, when it is run from a Visual Studio Code or
VSCodium terminal, :ref:`the extension <vscode-extension>` into that editor -- ``/pc:sys-init`` starts a
package, and ``/pc:des-gen a mounting bracket with four M4 holes`` writes the CAD script, renders four views
of what came out and checks them against what was asked. The skills run the same commands documented in
:doc:`/cli`, so nothing they produce depends on the agent that produced it.

.. note::

  This repository is the marketplace -- there is no hosted catalog to search for PartCAD in. The
  ``plugin-dist`` branch is republished by every release and contains no symlinks, which is what makes it
  install identically on Windows.

Two other ways to install the same plugin:

* ``/plugin marketplace add partcad/partcad`` reads the catalog out of the source tree. That copy shares
  its skills with the vendor-neutral library through a symlink, so it needs a checkout where git created
  one -- on Windows, ``git config core.symlinks true`` before cloning.
* Every `release <https://github.com/partcad/partcad/releases>`_ carries a ``pc-<version>.zip``, and
  ``claude --plugin-url <url>`` loads one for a single session. That is how to try a version without
  installing it.

The plugin is versioned with everything else in the release that publishes it, so the plugin and the
``pc`` command line tool state the same version when they came from the same release.

.. note::

  The skills are plain `Agent Skills <https://code.claude.com/docs/en/skills>`_ -- a directory of
  ``SKILL.md`` files -- and the plugin is a thin wrapper that ships them to Claude Code. Any other agent
  that reads ``SKILL.md`` can use the same library, from ``ai-agents/common/skills`` in the repository.
  It also ships inside the ``partcad`` wheel, and ``pc init`` installs it into the repository it
  creates a package in -- so there is nothing to install here if you have PartCAD already.

.. _partcad-ide:

===================
Desktop Application
===================

The **PartCAD IDE** is one application that holds all of it: the editor, the PartCAD extension, the
extensions that go with it, and the same command line tools as the :ref:`command line bundles
<standalone-cli>` below. Nothing to configure, no Python to install, no list of extensions to work
through. It opens in the PartCAD workbench.

Use it if PartCAD is what you want to do rather than something you want to add to an editor you already
have. If you already work in Visual Studio Code, install :ref:`the extension <vscode-extension>` there
instead.

It unpacks to around 500MB: an editor, a Python interpreter, the command line tools and the extensions, all
in one archive. Like the command line bundle inside it, it carries no CAD kernel -- shapes are built in a
sandbox PartCAD provisions on the machine. The conda that provisions it comes from the same place: the IDE
ships the standalone bundle, and the bundle carries a conda, so there is nothing to install alongside the IDE
either (see :ref:`python-sandbox`).

Installing the IDE installs the command line tools with it: ``pc`` and ``partcad`` come from the copy
inside it, so there is no second download.

Windows
=======

Download ``partcad-ide-<version>-windows-x86_64-setup.exe`` from the
`GitHub release <https://github.com/partcad/partcad/releases>`_ and run it. It installs for the current
user without asking for administrator rights, into ``%LOCALAPPDATA%\PartCAD IDE``, and offers
"for all users" as a choice. It adds a Start menu entry, and -- unless you turn the option off -- puts
``partcad-ide`` and ``pc`` on your ``PATH``. Uninstall it from "Apps & features" like any other
application.

It also asks for the **PartCAD data folder**: where PartCAD keeps its sandboxes, caches, git clones and
your Build vs Buy choices, which can grow to tens of gigabytes (see :ref:`state-directory`). It offers the
folder already configured, or ``%USERPROFILE%\.partcad``, and shows how much room the drive has; an upgrade
does not ask again. A silent install names it on the command line, as a full path:

.. code-block:: doscon

  > partcad-ide-<version>-windows-x86_64-setup.exe /VERYSILENT /INTERNALSTATEDIR=D:\PartCAD

Uninstalling leaves that folder, and the setting naming it, where they are.

The installer is not signed, so SmartScreen shows a warning: choose "More info", then "Run anyway".

``partcad-ide-<version>-windows-x86_64.zip`` is published next to it, for unpacking somewhere and running
``partcad-ide.exe`` without installing anything.

Linux
=====

.. code-block:: shell

  $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/main/install.sh | sh -s -- --ide

It unpacks into ``~/.local/share/partcad/<version>-ide``, adds an entry to the applications menu, and links
``partcad-ide`` into ``~/.local/bin`` along with ``pc`` and ``partcad``. No ``sudo`` is asked for. The
installer takes the same options as the :ref:`command line bundles <standalone-cli>`.

macOS
=====

.. code-block:: shell

  $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/main/install.sh | sh -s -- --ide

It puts ``PartCAD IDE.app`` into ``/Applications``, or into ``~/Applications`` when the first is not
writable; ``--app-dir`` chooses. ``partcad-ide``, ``pc`` and ``partcad`` are linked into ``~/.local/bin``.

``partcad-ide-<version>-macos-arm64.dmg`` is published on the
`GitHub release <https://github.com/partcad/partcad/releases>`_ as well: open it and drag the application to
Applications, the usual way.

.. note::

  The macOS application is signed ad-hoc rather than notarized. ``install.sh`` clears the quarantine flag on
  the copy it installs; if you unpack the archive by hand instead, macOS refuses to open it until you do the
  same: ``xattr -dr com.apple.quarantine "/Applications/PartCAD IDE.app"``.

The first start
===============

There is nothing to set up after installing. The first time the IDE starts, it runs ``pc init`` in
``~/.partcad/projects/start`` -- ``%USERPROFILE%\.partcad\projects\start`` on Windows -- and opens that
folder as the workspace, so the window you get has a package in it rather than an empty editor. A welcome
window opens beside it with the things worth doing first: open an example that already works, add a part of
your own, look at it in 3D, render the package, use ``pc`` in the terminal -- each with a link to the page
here that explains it.

The package is an ordinary one in an ordinary folder. It is under ``~/.partcad`` rather than inside the
application, so ``pc`` in any terminal works with the same package, and uninstalling the IDE does not take
it with it. Move it, put it in git, or leave it and make your own with ``pc init`` somewhere else.

The PartCAD IDE does not ask whether you trust a folder before PartCAD opens it. PartCAD runs the code in
the packages you open -- that is what building a part from a script means -- and the IDE exists for that, so
workspace trust is turned off in it, for every folder and for the whole editor (tasks and debugging included,
which is what lets the package's "Render" command run). Open only packages you would run. In Visual Studio
Code, which does ask, :ref:`the extension <vscode-extension>` waits for the answer.

Start from an example
---------------------

The welcome window's second step, and ``PartCAD IDE: Open an example`` in the Command Palette, offer
packages that already work:

* **A part in CadQuery** -- a cube and a cylinder as scripts, and the same cube declared again at other
  dimensions, which is how a package reuses a shape instead of copying it.
* **A part in build123d** -- the smallest package there is: one script, one entry under ``parts:``.
* **A part in OpenSCAD** -- a ``.scad`` file used as it is, and a parameterized module PartCAD instantiates
  with arguments from ``partcad.yaml``.
* **An assembly** -- parts placed relative to each other in an ``.assy`` file, taken from *other* packages,
  which come with it.

They are the examples this project publishes -- the packages under
`examples/ <https://github.com/partcad/partcad/tree/main/examples>`_ -- copied into
``~/.partcad/projects/start`` next to your own package, where they show up in the PartCAD Explorer and are
yours to change. A copy you have already edited is never overwritten.

Every step of the welcome window also links to the page of this documentation that explains it, and the last
one lists them all.

This happens once. Afterwards the IDE opens where you left it, like any editor:

* ``PartCAD IDE: Open the starter package`` in the Command Palette opens the package again, and creates it
  if it is not there.
* ``PartCAD IDE: Open an example`` copies another example in beside it.
* ``PartCAD IDE: Welcome`` opens the welcome window again.
* ``partcadIde.createStarterPackage``, in the settings, turns the whole thing off for a fresh installation:
  the IDE then starts in an empty window.

Opening the IDE on a folder of your own -- from "Open with PartCAD IDE", or by starting it with a path --
skips it too. It never takes over a window that already has something in it.

What is inside
==============

* The editor: `VSCodium <https://vscodium.com/>`_, the freely licensed build of the same source Visual
  Studio Code is built from, with its extensions coming from `Open VSX <https://open-vsx.org/>`_.
* The PartCAD extension -- which carries the Digital Thread itself -- and the extensions PartCAD works
  with: Python, YAML and the rest of the list in ``.vscode/extensions.json``.
* The PartCAD command line tools, the same ones the standalone bundle installs, including the OpenSCAD they
  bundle -- on every platform the IDE ships for, since the one build that carries none is Linux arm64 and
  there is no Linux arm64 IDE.

Pylance is not among them: it is proprietary and licensed for use only with Microsoft's products.
Open-source type checking for Python is included in its place.

The IDE keeps its settings, its state and any extension you install in ``~/.partcad-ide``, so it shares
nothing with a Visual Studio Code or VSCodium on the same machine. PartCAD's own configuration stays in
``~/.partcad``, and its caches in its :ref:`state directory <state-directory>` -- ``~/.partcad`` too,
unless you chose another -- both shared with the command line tools, so a package installed in a terminal
is there in the IDE.

On macOS, a ``.dmg`` is published as well -- ``partcad-ide-<version>-macos-arm64.dmg`` for Apple silicon
and ``partcad-ide-<version>-macos-x86_64.dmg`` for Intel: open it and drag the application to
Applications, the usual way.

.. note::

  The macOS application is signed ad-hoc rather than notarized. ``install.sh`` clears the quarantine
  flag on the copy it installs; if you unpack the archive by hand instead, macOS refuses to open it
  until you do the same:
  ``xattr -dr com.apple.quarantine "/Applications/PartCAD IDE.app"``.

Upgrade and uninstall
=====================

Upgrading is installing again. Uninstalling is the same command as for the command line tools, and
removes the application, the links and the menu entry:

.. code-block:: shell

  $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/main/install.sh | sh -s -- --uninstall

The IDE does not update itself. It is built from a VSCodium release rather than being one, and its
update server is deliberately absent -- a self-update would replace the PartCAD extension and tools
inside it with a plain editor.


.. _standalone-cli:

==================
Command Line Tools
==================

The standalone build is the same ``pc`` and ``partcad`` commands, packaged with their own Python
interpreter and every dependency they need. Nothing is installed into a Python environment, because
no Python environment is involved: there is nothing to activate, nothing to keep on the right version,
and nothing to break the next time some other tool upgrades Python.

Use it if Python is not installed, if the Python that is installed belongs to the operating system and
should be left alone, or if PartCAD is simply a tool to run rather than a library to program against.
Use the :ref:`Python module <python-module>` instead if you want to ``import partcad`` from your own
scripts. The :ref:`Desktop Application <partcad-ide>` above carries these same tools, so installing it
installs them too.

Most of the bundle is the OpenSCAD it carries, so that is what its size follows: the Linux arm64 build, which
carries none, is roughly half the size of the others. It carries no CAD kernel: PartCAD builds every shape in a
sandbox it provisions itself -- and it carries the conda that provisions it, so nothing has to be installed
first, and the ``conda`` sandbox is what you get rather than the ``venv`` fallback the wheels use when there
is no conda (see :ref:`python-sandbox`). ``pc healthcheck`` reports what this machine is missing.

Windows
=======

There is no shell script installer for Windows. Download
``partcad-<version>-windows-2022-x86_64.zip`` from the
`GitHub release <https://github.com/partcad/partcad/releases>`_, unpack it, and add the resulting
``partcad/`` directory to ``PATH``.

One build serves every Windows version, because there is nothing to choose between: the per-OS-version split
below exists so that a machine can be compared against a build, and Windows offers no such comparison -- nor
the glibc-style floor that would make one matter. It runs on Windows 10 and later.

Linux
=====

.. code-block:: shell

  $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/main/install.sh | sh

That downloads the bundle for this machine's architecture from the latest
`GitHub release <https://github.com/partcad/partcad/releases>`_, verifies its checksum, unpacks it into
``~/.local/share/partcad/<version>``, and links ``pc`` and ``partcad`` into ``~/.local/bin``. Nothing else
on the system is touched, and no ``sudo`` is asked for. If ``~/.local/bin`` is not on your ``PATH``, the
installer says so and prints the line to add.

x86_64 and arm64 are both built, on Ubuntu 22.04 and on Ubuntu 24.04 each. The Ubuntu names are not a
requirement to run Ubuntu: any distribution can run these bundles, and what differs between the two is the
minimum glibc. A machine the installer cannot identify as Ubuntu is offered the 22.04 build, which has the
lower floor. Pass ``--platform`` to install a specific one.

.. _snap-package:

Linux (snap)
============

On Linux, the standalone tools are also packaged as a `snap <https://snapcraft.io/docs>`_, for x86_64 and
arm64. It is the same bundle as the ``ubuntu-24.04`` archives above, so everything said about those applies
here too -- what it carries, what it still expects from the machine, the bundled OpenSCAD. What the snap adds
is the packaging: snapd installs it, keeps it up to date, and removes it cleanly.

.. code-block:: shell

  $ sudo snap install --classic partcad
  $ pc version

.. note::

  Every release uploads the snap to the Snap Store, which publishes a classic snap only once a person there
  has reviewed it. If ``snap install partcad`` finds nothing yet, download the ``partcad-snap-amd64`` (or
  ``partcad-snap-arm64``) artifact from a run of the ``Standalone`` workflow on GitHub, unzip it, and install
  the ``.snap`` inside:

  .. code-block:: shell

    $ sudo snap install --dangerous --classic partcad_<version>_amd64.snap
    $ sudo snap alias partcad.pc pc

Two flags need explaining:

* ``--classic`` is the confinement. PartCAD works on your own files -- it reads and writes CAD projects
  anywhere on disk, clones git repositories, builds sandboxes and runs CAD scripts in them, and serves
  a daemon over a socket that the Visual Studio Code extension connects to. A strictly confined snap could do
  none of that.
* ``--dangerous``, for a file you downloaded, says the package is not signed by the Snap Store.

``snap alias`` is there because a snap only gives the bare command name to the app named after the snap
itself. Without it, the commands are ``partcad``, ``partcad.pc`` and ``partcad.json-rpc``. The Snap Store
gives the snap that alias itself once it has granted it.

Where it keeps its state
------------------------

Where every other installation of PartCAD keeps it: in its :ref:`state directory <state-directory>`,
``~/.partcad`` unless you chose another. The snap, the standalone bundle and a wheel on one machine share
it, with its sandboxes, caches and daemons, and ``pc system set internal-state-dir <dir>`` moves it for all
of them.

Earlier snaps kept it in ``~/snap/partcad/common`` instead. Nothing there is used any more; delete that
directory to get the space back.

conda and git
-------------

A snap does not carry your shell environment, so a conda installed under your home directory -- the usual
place -- is not visible to it, and neither is a git outside the standard system prefixes.

conda no longer matters, and that is the one thing to know here that changed. The snap wraps the standalone
bundle, the bundle carries its own conda, and a payload inside the snap is visible to it whatever your shell
says -- so the snap gets the ``conda`` sandbox (see :ref:`python-sandbox`) rather than falling back to a
virtual environment. What it will not pick up is *your* conda, and with it your package cache: the snap
builds its sandbox from scratch the first time.

git is still expected and accepted rather than worked around. Packages imported from git repositories are
still cloned, through ``libgit2`` as everywhere else; what the snap cannot see is your git *configuration*
(see :ref:`git-configuration`).

.. code-block:: shell

  $ pc healthcheck

If you need your own git configuration, or want the snap to share the conda package cache you already have,
use the :ref:`standalone bundle <standalone-cli>` or the wheels, which run with your own environment.

To remove the snap:

.. code-block:: shell

  $ sudo snap remove --purge partcad

That leaves PartCAD's state directory and ``~/.partcad/config.yaml``, as uninstalling any other PartCAD
does: delete them too to leave nothing behind, unless another PartCAD on the machine uses them.


macOS
=====

.. code-block:: shell

  $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/main/install.sh | sh

Apple silicon and Intel are both built. There is one build per architecture rather than one per macOS
version, because a bundle built on macOS 15 runs on macOS 15 and on macOS 26 alike -- both are built and
installation-tested on both releases before every publish. On Apple silicon that is the ``arm64`` archive;
on an Intel Mac, the ``x86_64`` one.

Which build, and why there is more than one
===========================================

.. _standalone-os-versions:

There is one build per supported *operating system version*, not one per operating system. A frozen bundle
links against the C library and the system frameworks of the machine that built it, so it runs there and on
anything newer, and on nothing older -- a single "Linux" build would quietly mean "whichever Linux the
builder happened to be". Every release publishes a manifest, ``platforms.json``, saying which builds it
carries; the installer reads it, works out which of them this machine can run, and downloads that:

.. code-block:: text

  Linux, x86_64 and arm64     built on Ubuntu 22.04 and on Ubuntu 24.04
  macOS, Apple silicon        built on macOS 15
  macOS, Intel                built on macOS 15
  Windows, x86_64             built on Windows Server 2022

Releases made before ``platforms.json`` existed cannot be resolved this way: there is no way to know from
this machine which builds such a release carries. Install the latest release, or name the build with
``--platform``.

Options
=======

Options go after ``sh -s --``:

.. code-block:: shell

  # A specific version rather than the latest release
  $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/main/install.sh | sh -s -- --version 0.7.146

  # Somewhere else entirely
  $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/main/install.sh | \
      sh -s -- --install-dir /opt/partcad --bin-dir /usr/local/bin

  # Sandboxes and caches on a bigger disk than the home directory's
  $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/main/install.sh | \
      sh -s -- --internal-state-dir /data/partcad

  # What else is there
  $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/main/install.sh | sh -s -- --help

============================== ================================ ==========================================
Option                         Environment variable             Default
============================== ================================ ==========================================
``--version <version>``        ``PARTCAD_VERSION``              the latest release
``--install-dir <dir>``        ``PARTCAD_INSTALL_DIR``          ``${XDG_DATA_HOME:-~/.local/share}/partcad``
``--bin-dir <dir>``            ``PARTCAD_BIN_DIR``              ``~/.local/bin``
``--base-url <url>``           ``PARTCAD_BASE_URL``             the GitHub release for the version
``--repository <owner/name>``  ``PARTCAD_REPOSITORY``           ``partcad/partcad``
``--platform <id>``            ``PARTCAD_PLATFORM``             detected from this machine
``--ide``                      ``PARTCAD_IDE``                  off, the command line tools alone
``--app-dir <dir>``            ``PARTCAD_APP_DIR``              macOS, with ``--ide``: ``/Applications``
                                                                when it is writable, ``~/Applications``
                                                                otherwise
``--internal-state-dir <dir>`` ``PARTCAD_INTERNAL_STATE_DIR``   left as configured: ``~/.partcad``, unless
                                                                you chose another
============================== ================================ ==========================================

Installing several versions side by side is fine: each one unpacks into its own directory, and the
last install wins the ``pc`` and ``partcad`` links. Installing an already installed version replaces it.

``--internal-state-dir`` chooses where PartCAD keeps its sandboxes, caches, git clones and Build vs Buy
choices -- tens of gigabytes, given time -- for every PartCAD of yours, not only the one being installed
(see :ref:`state-directory`). A relative path or one starting with ``~`` is taken from where you ran the
installer. The ``pc`` just installed saves it, with ``pc system set internal-state-dir``, and the install
fails, saying why, if it cannot be used. Without the option nothing is changed, and the installer ends by
saying which directory PartCAD will use and how much room is left there -- with a warning when that is less
than 5 GB.

Upgrade and uninstall
=====================

Upgrading is installing again: re-run the same command.

.. code-block:: shell

  $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/main/install.sh | sh -s -- --uninstall

Uninstalling removes the bundle and the two links, and only the links that point at the bundle, so a
``pc`` installed from a wheel is left alone. First it stops your PartCAD daemons running from it, in the
state directory PartCAD is configured with; pass ``--internal-state-dir <dir>`` as well for daemons started
with another. PartCAD's caches in its :ref:`state directory <state-directory>` and its configuration in
``~/.partcad`` are kept, and the uninstaller says where they are: delete them as well to leave nothing behind.

Installing a development build
==============================

The installer is a file in the repository, so any branch, tag, or pull request has its own copy of it, and
the URL selects which one runs. To install using the script as it exists on the ``devel`` branch:

.. code-block:: shell

  $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/devel/install.sh | sh

For a pull request, use the branch it comes from, or its head commit:

.. code-block:: shell

  $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/<branch-or-commit>/install.sh | sh

.. note::

  The URL only decides which *installer* runs. By default that installer still downloads the bundle of the
  latest release, because bundles are published per release, not per commit. To install the bundle a branch
  or pull request actually built, take it from the ``Standalone`` workflow run of that branch or pull
  request: open the run on GitHub, download the ``partcad-standalone-<platform>`` artifact, unzip it, and
  point the installer at the directory holding the archive. Name that build with ``--platform``: an
  artifact holds the one build it is named after and no ``platforms.json``, so there is no manifest there
  for the installer to resolve this machine against.

  .. code-block:: shell

    $ unzip partcad-standalone-ubuntu-24.04-x86_64.zip -d /tmp/partcad-build
    $ curl -fsSL https://raw.githubusercontent.com/partcad/partcad/devel/install.sh | \
        sh -s -- --version <version> --platform ubuntu-24.04-x86_64 \
                 --base-url "file:///tmp/partcad-build"

  ``--base-url`` accepts any URL, so a bundle published anywhere else (an internal mirror, a file server)
  installs the same way.

.. _standalone-manual:

Manual installation
===================

The archives are attached to every `GitHub release <https://github.com/partcad/partcad/releases>`_ next to
the wheels, together with a ``.sha256`` file each:

* ``partcad-<version>-ubuntu-22.04-x86_64.tar.xz``, ``partcad-<version>-ubuntu-22.04-arm64.tar.xz``
* ``partcad-<version>-ubuntu-24.04-x86_64.tar.xz``, ``partcad-<version>-ubuntu-24.04-arm64.tar.xz``
* ``partcad-<version>-macos-15-arm64.tar.xz``, ``partcad-<version>-macos-15-x86_64.tar.xz``
* ``partcad-<version>-windows-2022-x86_64.zip``

Pick the newest one your machine is not older than -- see :ref:`the note above <standalone-os-versions>` on
why there is more than one. When in doubt, the oldest build of your operating system runs everywhere the
newer one does.

Each one unpacks into a single ``partcad/`` directory holding ``pc``, ``partcad``, and everything they
need. Put that directory anywhere and run the commands from it, or add it to ``PATH``. On Windows, unpack
the ``.zip`` and add the resulting directory to ``PATH`` -- there is no shell script installer for Windows.

The ``tar`` on macOS and on every Linux distribution reads xz without being told to, which is why the command
below passes no compression flag. A very small Linux system may need the ``xz`` utility installed for it
(``xz-utils`` on Debian and Ubuntu, ``xz`` on Fedora and Alpine); ``install.sh`` says so by name if it is
missing.

.. code-block:: shell

  $ tar -xf partcad-<version>-ubuntu-22.04-x86_64.tar.xz -C ~/.local/share
  $ ~/.local/share/partcad/pc version

.. note::

  On macOS, downloading the archive with a browser marks it as quarantined, and Gatekeeper then refuses to
  run the unpacked commands. Installing with ``install.sh``, or downloading with ``curl``, avoids that.
  To clear it after the fact: ``xattr -dr com.apple.quarantine <directory>``.

What is included, and what is not
=================================

The bundle carries the optional extras that the wheels leave to the user, because a frozen bundle cannot be
extended afterwards: the Python linter (``lint``) is in it, ready to run.

What it does **not** carry is a CAD kernel. The bundle is three console programs, not a library to import, and
every shape those programs build, render, export or tessellate is produced in the sandbox PartCAD provisions
and comes back as geometry the commands never open themselves. Leaving OpenCASCADE out of the bundle is most
of why it is around 200MB rather than around 1GB.

It does carry the **conda** that builds that sandbox. Elsewhere conda is optional -- without it PartCAD builds
a plain virtual environment instead (see :ref:`python-sandbox`) -- but a virtual environment is built *from*
an interpreter, and the machine this bundle exists for is the machine with no Python to build one from. So
every bundle, on every platform, ships `micromamba <https://mamba.readthedocs.io/>`_, a single self-contained
executable of about 12-22MB, and PartCAD uses it when the machine has no conda of its own.

If you already have ``conda`` or ``mamba``, yours is used and the bundled copy is ignored. That is deliberate:
your conda has the channels you configured and a package cache holding the gigabytes a CAD sandbox is built
from, and taking ours instead would strand that cache and download all of it again. Nothing needs to be
configured either way; ``pc healthcheck`` says which conda was found.

By default the bundled conda keeps its package cache in ``conda`` in PartCAD's :ref:`state directory
<state-directory>` (``~/.partcad/conda``, unless you chose another), beside the sandboxes it creates in
``sandbox``. Deleting the state directory removes both, ``pc system status`` reports their size and
``pc system reset`` clears them, and the next command rebuilds them.

The exception is ``MAMBA_ROOT_PREFIX``: if you already have that set -- because you run micromamba yourself --
the bundled copy uses your prefix rather than making a second cache of its own, and then none of the sentence
above applies to it. It is your cache, in your location, and PartCAD neither reports nor deletes it.

Every bundle but Linux arm64 also carries **OpenSCAD**, which PartCAD runs as an external program to
build ``.scad`` parts. The bundled copy is used in preference to any OpenSCAD installed on the machine, so that the
bundle behaves the same everywhere rather than depending on which version a given host happens to have. Three
consequences worth knowing:

* A newer OpenSCAD installed on the machine is *not* used by default. To use the host's OpenSCAD instead of
  the bundled one, pass ``--ignore-bundled-openscad`` or set ``IGNORE_BUNDLED_OPENSCAD=1`` in the
  environment. (Outside the standalone build there is no bundled OpenSCAD, so the option does nothing.)
* On Linux the bundled OpenSCAD is the upstream AppImage, which resolves a few libraries from the host
  (``libGL``, ``libX11``, ``libxcb``, ``fontconfig``, ``freetype``, ``glib``, ``harfbuzz``). Desktop
  installations have these; a stripped-down container or a minimal server may not, and there the bundled
  OpenSCAD will not start -- pass ``--ignore-bundled-openscad`` to fall back to a host OpenSCAD if you have
  one.
* The bundled OpenSCAD is a development snapshot rather than the last release, and it is the *same*
  snapshot on every platform, so a ``.scad`` part renders the same wherever you run ``pc``. The last
  release, 2021.01, could not be that shared version: it predates Apple silicon and ships an Intel-only
  build that would quietly require Rosetta 2, and Homebrew disabled it in September 2026 for failing the
  macOS Gatekeeper check. It is a considerably newer OpenSCAD than 2021.01, so a part may render
  differently than it did with a 2021.01 you had installed.

The Linux arm64 bundles carry no OpenSCAD: upstream builds no current arm64 snapshot. Install OpenSCAD
yourself there and PartCAD will use it.

One thing is deliberately not in the bundle, because PartCAD runs it as an external program rather than
importing it, exactly as the wheels do: **git**, used for your git configuration when packages are fetched
from git repositories. Packages are cloned either way, through ``libgit2``.

Run ``pc healthcheck`` to see what is missing on the current machine.

The bundle provides the command line tools only. The ``partcad`` Python module for CAD-as-code scripts is
a wheel: ``python -m pip install -U partcad``.


.. _python-module:

=============
Python Module
=============

PartCAD command line tools are implemented in Python and, in theory,
available on all platforms where Python is available. However, it is only
getting tested on Linux, macOS and Windows.

.. code-block:: shell

  $ python -m pip install -U partcad

.. note::

  One package is everything: the ``pc`` command line tool, the Python module, and
  the ``partcad-json-rpc`` service the editor extensions talk to. ``partcad-cli``
  used to be a separate package and is now a thin one that just pulls ``partcad``
  in, so ``pip install partcad-cli`` still works if you have it written down
  somewhere.

.. note::

  No Python on the machine, or no interest in maintaining a Python environment?
  Install the :ref:`standalone command line tools <standalone-cli>` instead. They are
  the same tools, shipped with their own interpreter. There is also a
  :ref:`snap package <snap-package>` for Linux.

.. note::

  PartCAD keeps its sandboxes and caches in ``~/.partcad``, and they grow to tens of gigabytes. To put them
  on another drive, run ``pc system set internal-state-dir <dir>`` once; every PartCAD of yours uses that
  directory from then on (see :ref:`state-directory`).

.. note::

  PartCAD works best when `conda <https://docs.conda.io/>`_ is installed.
  If that doesn't help (e.g. macOS+arm64) then try ``mamba``.
  On Windows, PartCAD must be used inside a ``conda`` environment.

  This applies to the wheels. The :ref:`standalone command line tools <standalone-cli>`, the
  :ref:`snap <snap-package>` and the :ref:`PartCAD IDE <partcad-ide>` carry a conda of their own and need
  none installed.

.. note::

  On **Windows**, install `Miniforge3 <https://github.com/conda-forge/miniforge>`_ with
  ``Register Miniforge3 as my default Python X.XX`` and use that Python environment for PartCAD. Also set
  ``LongPathsEnabled`` to ``1`` at ``HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\FileSystem``
  using the Registry Editor.

  On **Ubuntu**, try ``apt install libcairo2-dev python3-dev`` if ``pip install`` fails to install ``cairo``.

  On **macOS**, make sure Xcode and its command line tools are installed.

.. note::

  Git does not need to be installed. PartCAD talks to git servers itself, through the
  ``libgit2`` library that comes with its dependencies, so packages imported from git
  repositories are cloned and updated without the ``git`` command line tool. Where git is
  installed, PartCAD still reads its configuration: see :ref:`git-configuration`.


PartCAD provides Python modules that can be used in CAD as code scripts
(such as ``CadQuery``, ``build123d`` and ``sdf``). They come with the same package
as the command line tools, so there is nothing extra to install.

.. code-block:: shell

    $ python -m pip install -U partcad
    $ python
    ...
    >>> import partcad as pc
    >>> ctx = pc.init()


Linting
=======

The linter used by ``pc lint`` to check Python files is optional. Install the
``lint`` extra to enable it:

.. code-block:: shell

    $ python -m pip install -U 'partcad[lint]'

Without the extra, linting Python files reports an error naming the package to
install. Everything else in PartCAD, including linting of YAML files, works
without it.

Shared caching tiers
====================

Beyond memory and the local filesystem, PartCAD can keep its cache of built
geometry on a memcached server shared by a team or a CI fleet
(``cacheRemote``), and in a bucket that outlives both (``cacheBucket``). Their
clients are imported only when their tier is switched on.

``cacheRemote`` needs nothing installed: its client (``aiomcache``) is an
ordinary dependency, so switching the tier on is all there is to it.

A bucket of Google Cloud Storage or Azure Blob Storage needs nothing installed
either. One in S3 needs an extra, because its client pulls in ``botocore``, which
is larger than the rest of PartCAD put together:

.. code-block:: shell

    $ python -m pip install -U 'partcad[aws]'        # cacheBucket: s3://...

Naming one without it reports an error naming the package to install
and leaves the remaining tiers working.

======
Server
======

Every installation of PartCAD has the program of a **PartCAD server**, which does the work of ``pc``, the editor and AI agents
for other machines. See :doc:`/server/index` for running one and for connecting to one.

.. _docker-image:

======
Docker
======

PartCAD is also an image, ``ghcr.io/partcad/partcad``: the ``pc`` command line, the MCP server and the daemon,
with conda and OpenSCAD in it, for a machine where you would rather run a container than install anything. It
suits two things in particular -- the MCP server of an AI agent, whose CAD scripts then run inside a container
rather than on your machine, and a CI job. It does not suit designing parts by hand, which wants the editor and
the 3D view of the :ref:`PartCAD IDE <partcad-ide>` or the :ref:`extension <vscode-extension>`.

.. code-block:: shell

  $ docker run --rm -it \
      -v partcad-home:/home/pc/.partcad -v "$PWD:$PWD" -w "$PWD" \
      ghcr.io/partcad/partcad render my_part

What follows the image is ``pc``'s command line: ``... ghcr.io/partcad/partcad render my_part`` is
``pc design render my_part``, and ``... ghcr.io/partcad/partcad --help`` lists the commands. Anything that is not one
of ``pc``'s commands runs as it is, so ``... ghcr.io/partcad/partcad bash`` is a shell in the image.

Your files, and PartCAD's
=========================

``-v "$PWD:$PWD" -w "$PWD"`` mounts the directory you are in at the same path inside the container and works
there. The same path is deliberate: every path PartCAD prints -- in its log, in the result of an MCP tool, in a
file it writes -- is then a path on your machine as well. PartCAD runs as the user who owns that directory, so
what it writes there is yours -- or, given ``-p <directory>`` outside the working directory, as the user who owns
that package. ``-e PC_UID=<uid> -e PC_GID=<gid>`` says otherwise, and ``--user`` is honoured.

``-v partcad-home:/home/pc/.partcad`` keeps what PartCAD keeps between runs -- its sandboxes, its conda
package cache, its caches -- in a named volume. Without it every run builds a CAD sandbox from nothing, which
takes minutes. ``docker volume rm partcad-home`` starts over.

CAD scripts run in a conda sandbox inside the container, so a package asking for a particular Python version
gets that version, as it does on a machine with conda.

With the host's Docker
======================

Mounted like that, the container cannot start containers of its own, and three things need one: a KiCad PCB, a
plugin that declares a ``container:``, and a package that names a ``dockerImage``. Give it the host's Docker and
they work:

.. code-block:: shell

  $ docker run --rm -it \
      -v /var/run/docker.sock:/var/run/docker.sock \
      -v partcad-home:/home/pc/.partcad -v "$PWD:$PWD" -w "$PWD" \
      ghcr.io/partcad/partcad render my_part

PartCAD then runs its sandboxes, KiCad and plugins in containers beside this one, on the host's Docker, and
sends them the files they need instead of mounting them. Nothing else needs configuring: the image finds the
socket, joins the group that may use it, and sets ``useDockerRemote`` (see :ref:`python-sandbox`).

.. warning::

  The Docker socket is control of the host's Docker, which is as good as root on the host. Give it only to a
  container you would trust with that -- and think twice before giving it to an AI agent's MCP server, whose
  scripts otherwise run inside the container and can reach nothing but your workspace and the volume.

Where the socket is somewhere else, mount it at ``/var/run/docker.sock`` all the same:

* **Docker Desktop** on macOS and Windows: as above. From PowerShell or ``cmd``, write the source as
  ``//var/run/docker.sock``.
* **Rootless Docker**: ``-v "$XDG_RUNTIME_DIR/docker.sock:/var/run/docker.sock"``.
* **Podman**: ``-v "$XDG_RUNTIME_DIR/podman/podman.sock:/var/run/docker.sock"``, after
  ``systemctl --user start podman.socket``.

``pc healthcheck --filters docker`` in the container says whether it has a Docker to use, and what to add if not.

As an MCP server
================

``pc mcp`` serves the Model Context Protocol on stdio in the image as it does anywhere else (see
:doc:`/ai_agents/mcp`), so the client starts ``docker run -i`` where it would have started ``pc``. Cursor and
Visual Studio Code fill the workspace in themselves:

.. code-block:: json

  {
    "mcpServers": {
      "partcad": {
        "command": "docker",
        "args": ["run", "-i", "--rm", "-v", "partcad-home:/home/pc/.partcad",
                 "-v", "${workspaceFolder}:${workspaceFolder}", "-w", "${workspaceFolder}",
                 "ghcr.io/partcad/partcad", "mcp"]
      }
    }
  }

(Visual Studio Code's ``.vscode/mcp.json`` calls the object ``servers`` rather than ``mcpServers``.) In Claude
Code, from the package's directory, which the shell then writes into the configuration:

.. code-block:: shell

  $ claude mcp add partcad -- docker run -i --rm -v partcad-home:/home/pc/.partcad \
      -v "$PWD:$PWD" -w "$PWD" ghcr.io/partcad/partcad mcp

Claude Desktop starts servers from no particular directory, so write the package's absolute path in place of
``${workspaceFolder}``.

``pc init`` run in the image writes such an entry into the ``.mcp.json`` and ``.cursor/mcp.json`` of the
folder it sets up, because there is no ``pc`` outside the container to name; ``pc init --mcp-via docker``
does the same anywhere, and ``--mcp-via pc`` the opposite. It mounts that whole folder, which holds the
repository the revision tools read, and names the PartCAD root inside it. Cursor's ``${workspaceFolder}`` is
that folder wherever Cursor is started; ``.mcp.json`` has no variable for it, so its entry mounts ``${PWD}``, the
directory Claude Code was started in -- start Claude Code in that folder, and the server says so when it was
started somewhere else. None of these passes the Docker socket: add it to the
arguments yourself, knowing what it gives away. The other agents ``pc init`` configures (Codex, Gemini CLI, Zed,
Kiro, Devin Desktop, OpenCode) have no way to name the project's directory in their configuration, which Docker has
to mount, so for them ``pc init`` says so rather than writing an entry that cannot start; add the server by hand
with the project's absolute path in place of ``${workspaceFolder}``.

The first tool call that builds something builds the sandbox too, which is minutes on a new volume and may be
longer than your client waits. Running any ``render`` once, with the same volume, gets that out of the way.

In CI
=====

In GitHub Actions, run the job in the image:

.. code-block:: yaml

  jobs:
    render:
      runs-on: ubuntu-latest
      container: ghcr.io/partcad/partcad:0.10
      steps:
        - uses: actions/checkout@v4
        - run: pc --no-ansi design render -r

In GitLab CI:

.. code-block:: yaml

  render:
    image: ghcr.io/partcad/partcad:0.10
    script:
      - pc --no-ansi qual test

Both run their steps in the image as root and without its entrypoint, which in a throwaway CI container is
what you want. Cache ``/home/pc/.partcad`` between jobs to keep the sandbox. KiCad and containerized plugins
need a Docker daemon here too: a runner that hands its socket to jobs gives them one, and so does a
``docker:dind`` service with ``DOCKER_HOST`` pointed at it -- PartCAD sends containers their files either way.

Versions and upgrading
======================

Every release is published for ``linux/amd64`` and ``linux/arm64`` under three tags: ``<version>``, which never
changes and is the one to pin; ``<major>.<minor>``, the newest release of that series; and ``latest``.
Upgrading is pulling:

.. code-block:: shell

  $ docker pull ghcr.io/partcad/partcad

``pc upgrade`` inside the container refuses and says so, because it would change that one container and the
next ``docker run`` would start the old PartCAD again.

What it does not do
===================

There is no editor and no 3D view in a container. ``pc ide view`` shows a part in the IDE or the extension on
the machine that runs it, and ``pc ide open`` opens a CAD application there; use the :ref:`PartCAD IDE
<partcad-ide>`, the :ref:`extension <vscode-extension>`, or the :ref:`command line tools <standalone-cli>` for
those.

.. _vscode-extension:

============================
Visual Studio Code extension
============================

For an editor you already have. To get the extension, the tools and an editor in one download instead,
see :ref:`the PartCAD IDE <partcad-ide>`.

Running ``/pc:sys-setup`` from a terminal inside Visual Studio Code or VSCodium installs this extension along
with the command line tools. The rest of this section is how to do it by hand.

This extension is available through the VS Code marketplace.
The corresponding marketplace page is `here <https://marketplace.visualstudio.com/items?itemName=PartCAD.partcad-official>`_.
Install it from the Extensions view, or by id from a terminal:

.. code-block:: shell

  $ code --install-extension PartCAD.partcad-official

Every `GitHub release <https://github.com/partcad/partcad/releases>`_ also carries the packaged extension as
``partcad-<version>.vsix``, next to the wheels and the bundles. Install it from the command line, or with
"Install from VSIX..." in the Extensions view:

.. code-block:: shell

  $ code --install-extension partcad-<version>.vsix

Use it to pin a particular version, to install where the marketplace is not reachable, or to try a release
before the marketplace has it. One package serves every platform: the extension is a JSON-RPC client with no
Python and nothing compiled in it.

.. note::

  **VSCodium** installs it from `Open VSX <https://open-vsx.org/>`_, the gallery VSCodium comes configured
  with and where PartCAD publishes the extension for it. It is not pointed at the Visual Studio Marketplace,
  whose terms restrict its use to Microsoft's own products. Search for ``PartCAD`` in the Extensions view, or
  run ``codium --install-extension PartCAD.partcad-official``; the ``.vsix`` above works there too. The
  :ref:`PartCAD IDE <partcad-ide>` needs neither gallery -- it ships the extension inside the application.

.. _cad-addons:

============
CAD add-ons
============

PartCAD can also live *inside* a CAD application, as an add-on to it. Like the
:ref:`Desktop Application <partcad-ide>` and the
:ref:`Visual Studio Code extension <vscode-extension>`, an add-on carries no
PartCAD of its own: it is a client of the ``partcad-json-rpc`` service, so it
sees the same packages and the same cache as ``pc`` does on the same machine.

There is one today.

.. _freecad-addon:

FreeCAD
=======

The ``PartCAD`` workbench browses packages, parts and assemblies inside FreeCAD and imports them into the
open document. It lives in the ``cad/freecad`` directory of the repository; copy or link that
directory into FreeCAD's ``Mod`` folder as ``PartCAD`` and restart FreeCAD:

.. code-block:: shell

  $ git clone https://github.com/partcad/partcad.git
  $ ln -s "$PWD/partcad/cad/freecad" ~/.local/share/FreeCAD/Mod/PartCAD

The ``Mod`` folder is ``~/Library/Preferences/FreeCAD/Mod/`` on macOS and ``%APPDATA%\FreeCAD\Mod\`` on
Windows. No Python setup is needed: the add-on drives the standalone ``partcad-json-rpc`` service, using an
existing standalone installation if there is one and offering to download a bundle if there is not. See
``cad/freecad/README.md`` for what it does and which environment variables it reads.

It uses PartCAD's :ref:`state directory <state-directory>` like everything else. To give it one of its own,
set **Data folder** in **Edit > Preferences > PartCAD** to an absolute path; leave it empty for the default.


.. _state-directory:

============================
Where PartCAD keeps its data
============================

PartCAD keeps what it builds and downloads in one directory, its *internal state directory*: the CAD
sandboxes and the conda package cache they are built from, its caches, the git and tar clones of the
packages it imports, the sockets of its daemons, and your Build vs Buy choices. Given time that is tens of
gigabytes, so it belongs on a drive with room. It is ``~/.partcad`` (``%USERPROFILE%\.partcad`` on Windows)
unless you choose another, and every PartCAD of yours -- the IDE, the command line tools, the snap, a wheel,
the FreeCAD add-on -- uses the same one, so they share their sandboxes and daemons.

Choose it as you install:

* ``install.sh --internal-state-dir <dir>``, or ``PARTCAD_INTERNAL_STATE_DIR`` (see :ref:`standalone-cli`);
* the Windows installer's "PartCAD data folder" page, or ``/INTERNALSTATEDIR=<dir>`` for a silent install
  (see :ref:`partcad-ide`);

or at any time after, whichever way PartCAD was installed:

.. code-block:: shell

  $ pc system set internal-state-dir /data/partcad
  $ pc system get internal-state-dir
  /data/partcad
  $ pc system set internal-state-dir --default        # back to ~/.partcad

``pc system set internal-state-dir`` creates the directory, checks it can write there, warns when the drive
has less than 5 GB free, stops your PartCAD daemons running in the old directory, and saves the new one as
``internalStateDir`` in ``~/.partcad/config.yaml``. It copies your Build vs Buy choices over, unless the new
directory has choices of its own, and moves nothing else: sandboxes are built again and dependencies fetched
again as they are next used, and the old directory is left for you to delete
(``pc --internal-state-dir <old> system reset``).

Which directory a command uses is decided in this order:

#. ``pc --internal-state-dir <dir>``, which is also how an editor or add-on passes a setting of its own on --
   the IDE's and Visual Studio Code's ``partcad.internalStateDir``, the FreeCAD add-on's "Data folder";
#. the ``PC_INTERNAL_STATE_DIR`` environment variable;
#. ``internalStateDir`` in ``~/.partcad/config.yaml``;
#. ``~/.partcad``.

``pc system get internal-state-dir --json`` says which of those it was.

Two things stay in ``~/.partcad`` whichever directory is chosen: ``config.yaml``, because it is what names the
directory, and the telemetry id, because it identifies you, and an id that moved with the directory would
count you as several people. What you set for one workspace alone (``pc remote use``) is in the state directory, and so
in the one that was chosen as it was set.

A daemon serves one workspace, for one user, out of one state directory. So two editors given two
directories for the same folder run a daemon each, with caches of their own -- which is how different kinds of
work on one machine can be kept on different drives, or under different quotas. ``pc daemon stop --all`` stops
your daemons in the directory it resolves; name another with ``--internal-state-dir``. Uninstalling PartCAD,
whichever way it was installed, leaves the state directory and ``~/.partcad/config.yaml`` where they are.

A daemon's socket is in ``<dir>/workspaces/<user id>/``, and a socket's path has a length limit: 107 bytes on
Linux and 103 on macOS. That leaves a state directory about 65 characters on Linux and 60 on macOS. In one that
is longer, where that ``<user id>`` directory is not yours alone, or in one other users can write to that is not
sticky (see below), no daemon is started -- commands still run, each in a process of its own and without the
warm caches a daemon keeps, and each says why; ``pc system get internal-state-dir --json`` reports it as
``daemonProblem``. A command also refuses a daemon that turns out to run as another user, whatever its path.

Sharing a state directory
=========================

Several users can share one state directory, so that a sandbox or a clone one of them built is not built again
for the next. Each user's daemons stay their own -- in a directory of theirs inside it, which nobody else can
enter -- so what is shared is the caches. Three things to know first:

* **Everything in it is readable by everyone sharing it**, including clones of private repositories one of them
  fetched with their own credentials. Share a state directory only among people who may see each other's
  dependencies.
* **PartCAD does not change the permissions of what it writes.** The directory has to be set up so that what
  anyone creates in it stays writable for the others -- with an inherited ACL. On Linux, for a group ``cad``:

  .. code-block:: shell

    $ sudo mkdir /srv/partcad && sudo chgrp cad /srv/partcad && sudo chmod 3770 /srv/partcad
    $ sudo setfacl -d -m g:cad:rwX /srv/partcad
    $ pc system set internal-state-dir /srv/partcad     # each user, once

  On macOS, the same with an inherited access control entry:
  ``sudo chmod +a "group:cad allow list,add_file,search,add_subdirectory,delete_child,readattr,writeattr,readextattr,writeextattr,readsecurity,file_inherit,directory_inherit" /srv/partcad``.
  The ``chmod 3770`` is the same there, and is run with ``sudo`` for a reason: the ``2`` (set-group-ID) is kept
  only for root or a member of the directory's group, and dropped without a word for anyone else. On macOS the
  ``2`` changes nothing anyway, since a new file or directory there always takes its parent's group; the ``1``
  is what matters.
  On Windows, a folder whose permissions grant the group modify rights is inherited by what is created in it.
* **It has to be sticky** -- the ``1`` of ``3770``, ``chmod +t`` on its own. Without it anyone who can write to
  the directory can rename what is in it, and put a directory of their own where another user's daemon is looked
  for. No daemon is started in a directory others can write to that is not sticky; one you own is made sticky
  the first time a daemon starts in it. What sticky stops is renaming and removing what somebody else created
  directly in it: ``pc system reset`` empties ``git/`` or ``tar/`` rather than removing it when another user made
  it, and what is *inside* them stays writable for everyone.

``pc healthcheck --filters shared`` checks a shared state directory for what this user cannot write to.
``pc system reset`` and ``pc daemon reset`` empty it for everybody, so in a shared directory they ask first,
and refuse in a script unless given ``--yes``.
