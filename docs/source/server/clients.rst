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

``pc remote use farm``, in your copy of the workspace, has every command in it go to the server from then on, and
``pc remote use --local`` takes that back. It is a setting of that copy of the workspace alone: two editor windows can be
open side by side, one on a workspace the server has and one on a workspace of this machine. With ``--workspace arm``
the same remote serves this copy as another of its workspaces. ``pc --remote local ...`` is this machine, once. All the options are in
:doc:`/cli`, under ``pc remote``.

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

A server that keeps what it builds in a bucket says so once you are logged in, and ``pc remote use farm`` has this copy of
the workspace read that bucket as well: whatever your machine builds for it is looked for there first, and never written there.

A checkout that this machine goes on serving can use the bucket as well. Say so in the settings of that workspace, the file
``pc config`` names, and then this machine builds, your edits and all, and downloads what is there already:

.. code-block:: yaml

  cacheBucket: s3://acme-cad-cache/partcad/
  cacheBucketRegion: eu-central-1
  cacheBucketWrite: false        # for somebody who may only read it

Without the last line what this machine builds is written there too, as into any bucket you configure yourself.

Reading it takes a login of your own to that cloud, with the right to read the bucket: ``aws sso login``, ``gcloud auth
application-default login`` or ``az login``. On AWS that right is usually a role (the output ``cache_reader_role``), which a
profile of yours assumes; name it with ``--cache-profile``, since an editor starts PartCAD without your shell's
``AWS_PROFILE``. An installation by ``pip`` needs ``partcad[aws]`` for a bucket in S3.

A cache that cannot be read is silent, being no more than builds that are not faster: ``pc healthcheck --filters cache`` in the
checkout says whether it can, and why not. ``pc remote status`` says which bucket the server has and whether this workspace
reads it.

The editor, FreeCAD and AI agents
=================================

They ask ``pc`` for the daemon of the workspace, and in one that was given to a remote they are given a way to the server.
Nothing is set in them. What needs your machine stays on it: ``pc ide open`` fetches the file and starts the application
here, and ``pc adhoc`` works on your own files here.

The 3D view shows what the server built: the geometry comes over the connection and is drawn by the editor on your machine,
so a large assembly takes as long to appear as it takes to download.

What you log in with
====================

``pc remote login`` asks for a token, or reads one from its standard input, and keeps it for you alone. For a server with an
identity provider, add the remote with ``--auth oidc``, and the same command opens your browser instead;
``--device-code`` is for a machine without one. A script or a CI job has a token in ``PC_REMOTE_TOKEN`` beside
``PC_REMOTE``, or a command that prints one (``--credential-command``). See :doc:`authentication`.
