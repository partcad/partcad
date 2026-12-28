################
On one machine
################

A server is one process with a directory: its sandboxes, its caches, and the workspaces it cloned. It wants a real disk,
50 GB of it to begin with, and as much processor and memory as the CAD does. With Docker on the machine, CAD scripts run in
containers, and KiCad and the plugins that bring a container of their own work; without it they run in ``conda`` or
``venv``, as the server's own user (see :doc:`security`). It runs on Linux and macOS.

As a service
============

.. code-block:: bash

  pc server install                 # yours, while you are logged in
  sudo pc server install --system   # the machine's, as a user of its own
  pc server status

Yours is given ``~/.partcad/server/server.yaml`` to begin with, if you had none, and the machine's
``/etc/partcad/server.yaml``: a socket for you, or for the users you name, and the workspaces are yours to add.
``systemctl reload partcad-server`` has a running server read it again: workspaces, roles and limits change without
anybody being disconnected, and it says what needs a restart. ``pc server uninstall`` takes the service away and leaves the configuration and the state.

A configuration is worth trying before it is relied on:

.. code-block:: bash

  pc server check --config /etc/partcad/server.yaml

says whether a server starts with it, and why not.

A first configuration, for people on other machines:

.. code-block:: yaml

  listen:
    - address: 0.0.0.0:8443
      tls: { certFile: /etc/partcad/tls.crt, keyFile: /etc/partcad/tls.key }
      auth: [token]
  serverNames: [partcad.example.com]
  roles:
    administrator: ["token:default"]
    editor: ["token:ana"]
  workspaces:
    list:
      - name: robot
        git: { url: "https://github.com/example/robot.git", ref: main, refresh: 300 }

``pc server token add ana --config /etc/partcad/server.yaml`` prints a token for Ana, once, and writes its hash into the
token file. A listener on a network without TLS, or without a way to say who is calling, is refused.

With Docker Compose
===================

.. code-block:: bash

  cd server/compose                 # in PartCAD's repository
  docker compose up -d
  docker compose logs server        # the token of the first start, said once

It listens on this machine alone. ``compose.caddy.yaml`` over it adds a certificate for a name of yours, and
``compose.oauth2-proxy.yaml`` an identity-aware proxy. The server is given the machine's Docker socket, to start its
sandboxes with: whoever controls the server then controls the machine.

Keeping it
==========

- **The state directory** is all there is to back up, and only the workspaces that are not in Git and the token file are
  worth it: the rest is built again.
- **Upgrading** is replacing PartCAD on the server and restarting it. A server never upgrades itself, and no client can ask
  it to. A client that is newer than its server says so in ``pc remote status``.
- **Stopping** lets what is being served finish, for ``shutdown.grace`` seconds. Everybody connected is told, and whatever only
  reads and did not finish is asked again by itself, of another server of the group or of this one once it is back; what writes is
  not repeated, and its command says to run it again. So an upgrade, or a machine that leaves its group, is a wait for whoever
  was in the middle of something and not an error. Where nothing answers there within the grace and a minute, the command says so.
- **Restarting** can be asked for from any machine, by an administrator of the server: ``pc daemon restart`` in a checkout it
  serves, or ``pc --remote farm daemon restart``. It is a stop like any other to whoever is connected. The server ends with the status 75, and is
  started again by whatever keeps it running: the service ``pc server install`` made, a container's restart policy, a
  cluster. **One that somebody started in a terminal stays down.** Nobody can stop a server from another machine.
- ``/healthz`` and ``/readyz`` say that it runs and that it takes work, to anybody -- the second once what ``warmup`` names is
  made ready; ``/metrics`` is on an address of its
  own (``diagnostics.listen``). Every connection, call and refusal is a line of JSON in the audit log, with who and never
  with what.
