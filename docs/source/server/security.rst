#############################
What a server is trusted with
#############################

A server has the code in its workspaces, the credentials in its own configuration -- of Git, of plugins and stores, of the
caches -- and, where it is given one, the machine's Docker daemon.

One server, one trust domain
============================

- **An editor runs code.** Whoever can change a workspace can change a CAD script the server then runs. In the ``venv`` and
  ``conda`` sandboxes that script is the server's own user, and reads what that user can: the other workspaces, and
  the credentials of the server's own configuration. There an editor of any workspace is, in effect, an administrator of the
  server.
- **The** ``docker`` **sandbox narrows that**: the script runs in a container with the files it reads. It is what a machine
  with Docker has. It is not a boundary to put an enemy behind.
- **A viewer runs nobody's code but an editor's**, and reads what the server answers. That boundary is real.
- **A viewer's questions are asked with the server's credentials.** What something costs is asked of a supplier in the
  server's name: a viewer can spend its quota there and, with some suppliers, leave a cart or a quote. A server whose viewers
  are not trusted with that has no supplier's credentials.

So: two teams that must not reach each other's work are two servers. So are one for people and one for whatever comes from
outside the organisation.

What is refused
===============

- A listener on a network that does not say how a caller is authenticated, or has neither TLS nor
  ``tlsTerminatedUpstream``. The server does not start.
- A request for a name that is not in ``serverNames``, or from a web page.
- A credential in a URL. It is read from the ``Authorization`` header, and never logged.
- A method nobody gave a role, a path outside the workspace, and an option of the server's own configuration that a client
  tried to set, such as which sandbox to use.
- More than ten wrong credentials a minute from one address.

There is no method that upgrades the server, and none that opens a file or a window on it.

What the audit log says
=======================

A line of JSON for each connection, call and refusal: when, who, from where, which workspace, which method, how it went and
how long it took. Never a parameter and never a credential, so that it can be given to whoever keeps logs.

What an administrator has to do
===============================

- Keep what is in front of the server the only way to it, where that says who is calling.
- Give the server a machine or a pod with nothing else on it, and an identity in the cloud only if it needs one.
- Keep the credentials in its PartCAD configuration to what its workspaces need, and read-only where they can be.
- Leave ``token`` out of ``auth`` where there is an identity provider: a token is shared by nature.
- Upgrade it. A newer PartCAD is installed on the server like anywhere else, and restarts it.
