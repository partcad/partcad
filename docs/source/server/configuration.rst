##########################
The server's configuration
##########################

One file, ``server.yaml``, whatever the server runs on: the chart takes it under ``config``, and the Terraform modules as
``server_config``. It is the one ``--config`` or ``PC_SERVER_CONFIG`` names, else ``/etc/partcad/server.yaml``, else
``server/server.yaml`` in the state directory. Without any, the server serves the package it was started in, as
``default``, on ``127.0.0.1:8017``, and prints the token it takes the first time.

``pc server check`` says whether a server starts with it. A key it does not know is an error, by its name.

Every key can be set from the environment as well, as ``PC_SERVER_<KEY>`` with ``__`` between levels:
``PC_SERVER_LIMITS__CONTEXTS=4``. What the environment says wins.

The server's own *PartCAD* configuration -- sandboxes, caches, ``git.auth`` for private repositories -- is not in this file.
It is the ``~/.partcad/config.yaml`` and the ``PC_*`` variables of the user it runs as, as on any machine.

One of several
==============

Several servers behind one load balancer have to be the same server to whoever is sent to any of them. Three keys see to it:

.. code-block:: yaml

  workspaces:
    fixed: true                  # the list is this file's: nothing is added to one server that the others have not
    list:
      - name: robot
        readOnly: true           # nobody writes into it: what one server wrote is on no other
        git: { url: https://github.com/example/robot.git, ref: main, refresh: 300 }
  warmup:
    workspaces: [robot]          # made ready before /readyz says yes: cloned, loaded, its sandboxes built

In a workspace that is ``readOnly`` everybody is a viewer to PartCAD's commands, administrators included. What hands its
result back works, such as showing, inspecting and analysing, and the files of ``pc design render`` and ``pc design export``
are written on the machine that asked (see :doc:`clients`); what writes into the workspace, such as ``pc add`` and ``pc qual
test``, is refused and says so. Such a workspace follows its branch every ``refresh`` seconds between two requests,
and not only while nobody is connected.

A client keeps the load balancer's cookies, so that it comes back to the server that has its workspace loaded. Losing that
server costs time and nothing else: ``pc remote status`` says which one answered, and at which commit its clone is.
``audit.node`` names each in the log.

Keys
====

``[]`` is an entry of a list.

.. include:: configuration_keys.txt
