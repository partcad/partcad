################
PartCAD server
################

``pc`` does its work in a daemon on your own machine: it keeps the packages loaded, and has the sandboxes that CAD
scripts run in. A **PartCAD server** is that, for more than one person or machine. The packages, the sandboxes and the
caches are on it, and ``pc``, the editor extension, the FreeCAD addon and AI agents on your machine have it do the work.

It is worth having when

- a team should build once, and not once on each laptop;
- the machines people sit at are small, or run nothing that can render;
- the same workspace should be there for people, for CI and for agents, each with what they may do in it.

It is not needed for one person on one machine: that is what the daemon is, and it needs no setting up.

.. warning::

  **Whoever may change a workspace runs programs on the server**, since a workspace holds CAD scripts. Read
  :doc:`security` before anybody but you can reach one. Two teams that must not see each other's work are two servers.

The shortest way to each
========================

**No server at all.** With PartCAD on a machine you reach by SSH, a command can run there:

.. code-block:: bash

  pc remote add farm ssh://ana@farm/srv/cad/robot
  pc --remote farm list parts

**A service of a machine you have**, Linux or macOS: ``pc server install``. See :doc:`machine`.

**A machine with Docker**: the Compose files of ``server/compose``, in PartCAD's repository. See :doc:`machine`.

**A Kubernetes cluster**: the chart ``partcad-server``. See :doc:`kubernetes`.

**Google Cloud, AWS or Azure**: a Terraform module for a machine, a cluster or a managed service. See :doc:`clouds`.

**A whole organization**: a group of machines that grows with the work, and a cache everybody reads. See
:doc:`tutorial_aws_cluster`.

Then on each person's machine:

.. code-block:: bash

  pc remote add farm https://partcad.example.com --workspace robot
  pc remote login farm
  pc remote use farm        # in your copy of the workspace: every command there goes to the server
  pc remote use farm --save # in the repository: the same for everybody who checks it out

.. toctree::
   :maxdepth: 2
   :caption: In this section

   clients.rst
   machine.rst
   kubernetes.rst
   clouds.rst
   tutorial_aws_cluster.rst
   authentication.rst
   security.rst
   configuration.rst
