##################
Who is calling
##################

Each listener of a server says what it takes as proof of who is calling, in ``auth``, and a listener on a network without
any does not start. Who somebody is, and what they may do, are two things: the second is ``roles``, at the end of this page.
A complete file for each of these is in ``server/config`` of PartCAD's repository.

.. list-table::
   :widths: 18 42 40
   :header-rows: 1

   * - ``auth``
     - Proof
     - They are called
   * - ``peer``
     - this machine's kernel, on a unix socket
     - ``user:ana``
   * - ``token``
     - a token the server made
     - ``token:ana``
   * - ``oidc``
     - a token of your identity provider's, or your CI system's
     - ``<alias>:<claim>``
   * - ``proxy.jwt``
     - a proxy in front of the server signs who it is
     - ``<alias>:<claim>``
   * - ``proxy.headers``
     - a proxy in front of the server says who it is, unsigned
     - ``<alias>:<header>``
   * - ``mtls``
     - a client certificate
     - ``cert:<common name>``

Tokens
======

.. code-block:: bash

  pc server token add ana --expires 90d     # printed once; the file has its hash
  pc server token list
  pc server token remove ana

These are the tokens of the server on this machine; ``--file`` names a token file for one somewhere else. On her machine:
``pc remote login farm``. This is the simplest, and it is a shared secret: whoever has it is Ana.

An identity provider
====================

.. code-block:: yaml

  auth:
    oidc:
      - alias: corp
        issuer: https://id.example.com
        audiences: [partcad]                     # a token for something else is none for this
        clientId: 0oa0000000000000000            # what 'pc remote login' logs in as
        scopes: [openid, offline_access]
        claims: { name: email, groups: groups }

Register PartCAD with the provider as a *native* or *public* application, with PKCE and no secret, that is come back to at
``http://127.0.0.1`` on any port (Microsoft's takes ``http://localhost``). A provider that has to know the port is told one, and the remote as well: ``redirectUri: http://127.0.0.1:8400/`` under
``auth`` of the remote, in ``~/.partcad/config.yaml``. Then:

.. code-block:: bash

  pc remote add farm https://partcad.example.com --workspace robot --auth oidc
  pc remote login farm

The server says who its provider is. The login is renewed by itself until the provider ends it.

A CI system
===========

A job that is given a token by its own system needs no secret of yours. For GitHub Actions:

.. code-block:: yaml

  auth:
    oidc:
      - alias: github
        issuer: https://token.actions.githubusercontent.com
        audiences: ["https://partcad.example.com"]
        requiredClaims: { repository_id: "123456789" }
  roles:
    viewer: ["github:repo:example/robot:ref:refs/heads/main"]

``requiredClaims`` matters: without it the issuer is everybody's on GitHub. The job asks for a token with that audience and
passes it on, with ``PC_REMOTE`` and ``PC_REMOTE_TOKEN``.

An identity-aware proxy
=======================

One that signs is the one to have: ``proxy.jwt``, with a ``preset`` for Google's (``iap``), ``cloudflare``, ``pomerium`` and
``teleport``.

.. code-block:: yaml

  listen:
    - address: 0.0.0.0:8017
      tlsTerminatedUpstream: true
      auth: [proxy.jwt]
      trustedProxies: [35.191.0.0/16, 130.211.0.0/22]
  auth:
    proxy:
      jwt:
        preset: iap
        audiences: ["/projects/123456789012/global/backendServices/1234567890123456789"]

``audiences`` has to be this server's own: the signature by itself is good for every other customer of the proxy.

One that only adds headers (``proxy.headers``: ``oauth2-proxy``, ``easy-auth``, ``tailscale``) is worth the network between
it and the server, so ``trustedProxies`` says where it is, and those headers from anywhere else are refused. Make sure that
nothing but the proxy reaches the server's port.

These proxies are made for browsers, and PartCAD's client is not one: it needs a token the proxy takes as well, from
``--auth oidc`` or ``--credential-command``.

Client certificates
===================

``mtls``, with ``tls.clientCaFile`` naming who signs them. Nobody without one is answered at all. On the client:
``pc remote add ... --cert-file ana.crt --key-file ana.key``.

Who may do what
===============

.. code-block:: yaml

  roles:
    administrator: ["group:cad-admins"]
    editor: ["group:engineering", "token:ci"]
    viewer: ["*"]                              # anybody the listener let in

A **viewer** lists, renders and reads. An **editor** changes the workspace. An **administrator** also adds and removes
workspaces, resets the server's caches and stops its workers. What somebody is not named for is refused, and a
``workspaces.list`` entry can narrow this for one workspace with ``access``, never widen it. Groups are what the claim
``claims.groups`` names has, and no claim is until one is named.

Without ``roles``, the user the server runs as and the token ``default`` administer it, and nobody else may do anything.
