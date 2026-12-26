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

Keys
====

``[]`` is an entry of a list.

.. include:: configuration_keys.txt
