##############
Using a server
##############

A *remote* is a server, and one of its workspaces, with a name of yours. It is kept in your own configuration, and any
command can be run against it.

.. code-block:: bash

  pc remote add farm https://partcad.example.com --workspace robot
  pc remote login farm
  pc remote status farm             # who you are to it, its release, your workspaces and your role in each
  pc --remote farm list parts       # this one command, there

How a workspace uses a server
=============================

Say it once, in your checkout of it:

============================================ =====================================================================
``pc remote use farm``                       The server serves it: every command there goes to it from then on. What
                                             this machine does for it all the same reads the server's cache.
``pc remote use farm --cache-only``          This machine goes on serving it, your edits and all, and downloads what
                                             the server has built already.
``pc remote use farm --no-cache``            The server serves it, and its cache is left alone here.
``pc remote use --local``                    No server and no cache of one, whatever the repository says.
============================================ =====================================================================

It is a setting of that checkout alone: two editor windows can be open side by side, one on a workspace the server serves and
one on a workspace of this machine. ``pc --remote local ...`` is this machine, once. ``pc remote status`` says which it is.
All the options are in :doc:`/cli`, under ``pc remote``.

A repository that says it for everybody
=======================================

With ``--save``, the same is written into the repository, into ``.partcad/config.yaml`` beside its ``partcad.yaml``. Commit
that, and whoever checks the repository out has only to log in:

.. code-block:: bash

  pc remote use farm --save
  git add .partcad/config.yaml

A checkout can still say otherwise for itself, with any of the commands above without ``--save``.
``pc remote use --local --save`` takes it out of the repository again.

**What such a file may say is little**, because it comes with a clone and is read before anybody has looked at it: which
server, at an ``https://`` address, by which name it knows the workspace, whether one logs in to it with ``oidc`` or a
``token``, and where a cache is. A command to run, a file to read, a sandbox, or any other option of yours is passed over there,
with a warning that names it, and ``--save`` refuses a remote that needs one. And:

- A login is sent to the address it was obtained for and to no other. A repository that says another address for ``farm``
  is one you are not logged in to. A token in ``PC_REMOTE_TOKEN`` is not sent where only the repository says to go: a CI job
  names the address itself, with ``pc remote add``.
- The first command in a checkout that its repository sends to a server says so, once, and which server.

A repository you do not trust can still name a server or a cache of its author's, whose parts you would then be shown; its
CAD scripts can do as much. ``pc remote use --local`` in that checkout uses neither.

Two copies of a workspace
=========================

The server reads and writes **its own** copy: a part you edited here is not there until it is pushed and the server has
fetched it. That is why a server that cannot be reached is an error and never this machine's daemon instead, which would
answer from other files.

A workspace the server cloned follows a branch, a tag or a commit. ``pc --remote farm server workspace sync robot`` moves
it to what is there now, and ``refresh`` in the server's configuration does so by itself while nobody is connected.

Paths in what the server says are named as they are on your machine, so that a message names a file you can open.

Where the files of a render go
==============================

``pc design render`` and ``pc design export`` write into the workspace, which is the server's copy of it. Where you may not write
there -- you are a viewer, or the workspace is read-only, as every one of a group of servers is -- the same files come back
and are written **on your machine**, into the directory ``-O`` names. The command says which of the two it did.

.. code-block:: bash

  pc design render -t png :bracket            # one file: without -O it is written where you are
  mkdir -p out && pc design export -r -O out    # more than one: say where
  pc design export -r --build-only            # none at all: what was built is in the server's cache

- All the files of one command together may be as large as ``exportMaxSize`` allows, on the server and on your machine.
- A ``README`` is written into its package and links to what is beside it, so it does not come back.
- ``pc render`` and ``pc export``, the older names, bring one file type of one object.

The server's cache, on your machine
===================================

A server that keeps what it builds in a bucket says so once you are logged in, and ``pc remote use farm`` notes it beside
the remote: whatever your machine builds for the workspace is looked for there first, and never written there. A server's
cache is written by the server. (A bucket that is no server's, ``cacheBucket``, is read and written unless you say otherwise:
:doc:`/maintenance/caching`.)

Reading it takes a login of your own to that cloud, with the right to read the bucket: ``aws sso login``, ``gcloud auth
application-default login`` or ``az login``. On AWS that right is usually a role (the output ``cache_reader_role``), which a
profile of yours assumes: name it in ``AWS_PROFILE``, where your whole session has it and not one shell alone, since an editor
starts PartCAD as well. A daemon that runs already has the one it was started with. An installation by ``pip`` needs ``partcad[aws]`` for a bucket in S3.

A cache that cannot be read is silent, being no more than builds that are not faster: ``pc healthcheck --filters cache`` in the
checkout says whether it can, and why not. ``pc remote status`` says which bucket the server has and whether this workspace
reads it.

The editor, FreeCAD and AI agents
=================================

They ask ``pc`` for the daemon of the workspace and for what the workspace is configured with, and in one that was given to a
remote they are given a way to the server. Nothing is set in them, and an open window follows ``pc remote use``. What needs your machine stays on it: ``pc ide open`` fetches the file and starts the application
here, and ``pc adhoc`` works on your own files here.

The 3D view shows what the server built: the geometry comes over the connection and is drawn by the editor on your machine,
so a large assembly takes as long to appear as it takes to download.

What you log in with
====================

``pc remote login`` asks for a token, or reads one from its standard input, and keeps it for you alone. For a server with an
identity provider, add the remote with ``--auth oidc``, and the same command opens your browser instead;
``--device-code`` is for a machine without one. A script or a CI job has a token in ``PC_REMOTE_TOKEN`` beside
``PC_REMOTE``, or a command that prints one (``--credential-command``). See :doc:`authentication`.
