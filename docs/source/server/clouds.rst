####################################
On Google Cloud, AWS and Azure
####################################

PartCAD's repository has a Terraform module for each way of running a server in a cloud, for Terraform 1.7 or OpenTofu 1.8, or
newer. The
machine is the one to begin with: it has a Docker daemon and a real disk, so everything PartCAD can do works on it.

.. list-table::
   :widths: 22 26 26 26
   :header-rows: 1

   * -
     - Google Cloud
     - AWS
     - Azure
   * - A machine
     - ``gcp-vm``
     - ``aws-vm``
     - ``azure-vm``
   * - Several machines, and a load balancer
     - ``gcp-fleet``
     - ``aws-fleet``
     - ``azure-fleet``
   * - A cluster you have
     - ``gcp-gke``
     - ``aws-eks``
     - ``azure-aks``
   * - A managed service
     -
     - ``aws-ecs`` (no Docker, state on EFS)
     -

.. warning::

  These modules are checked against clouds that are simulated. ``server/README.md`` in the repository says of each whether
  it has been applied to a real account, and when. Read the plan before you apply it.

.. code-block:: terraform

  module "partcad" {
    source     = "git::https://github.com/partcad/partcad.git//server/terraform/modules/gcp-vm?ref=<release>"
    project    = "my-project"
    zone       = "europe-west4-a"
    workspaces = [{ name = "robot", git = { url = "https://github.com/example/robot.git" } }]
  }

  output "tunnel" { value = module.partcad.tunnel }
  output "token_secret" { value = module.partcad.token_secret }

**As it is, nobody reaches it from a network.** The output ``tunnel`` is the command that leads ``http://localhost:8017`` to
the server, by who you are to the cloud, and ``token_secret`` is where the machine put the token to log in with:

.. code-block:: bash

  pc remote add farm http://localhost:8017 --workspace robot
  gcloud secrets versions access latest --secret partcad-token | pc remote login farm

Who can reach it
================

``exposure`` is ``none``, ``private`` (the network it is in) or ``public``, and ``allowed_cidrs`` says for whom. The last two
need ``domain``, the name people know the server by, and a certificate:

- on Google Cloud ``public`` is a load balancer with a certificate Google makes; lead the name to the output ``address``;
- on AWS both are a load balancer, with ``certificate_arn``;
- on Azure both are the machine's own, with a certificate from Let's Encrypt for ``public``, which is proven on port 80;
- where the certificate is the machine's own authority's (``private`` on Google Cloud and Azure), the output
  ``certificate_authority`` names the file for ``pc remote add --ca-file``.

Who is calling
==============

``auth`` is a list: ``token``; ``oidc``, with your issuers in ``oidc``; and the cloud's own.

- **Google Cloud**: ``["iap"]``, with ``exposure = "public"``. Identity-Aware Proxy asks who somebody is before the server
  does. People log in from the command line with a desktop OAuth client of your project's, which goes into
  ``iap.programmatic_clients``, and the remote names it, since the server cannot be asked:
  ``pc remote add farm https://partcad.example.com --workspace robot --auth oidc --issuer https://accounts.google.com
  --client-id <the client> --login-token id``. On a cluster this takes two applies; the example says how.
- **Azure**: ``["entra"]`` makes an application registration, and ``entra_roles`` gives the server's roles to users and
  groups. A client needs ``--auth oidc`` and nothing else.
- **AWS** has nothing of the kind for programs: use ``oidc`` with your provider. ``load_balancer_jwt`` has the load balancer
  verify the token as well.

A cache everybody reads
=======================

With ``cache`` the server keeps what it builds in a bucket, where the next server finds it, and so do people's own machines:

.. code-block:: terraform

  cache         = { create = true, expire_days = 90 }               # a bucket of its own
  # cache       = { bucket = "acme-cad-cache", prefix = "partcad/" }  # or one you have
  cache_readers = ["group:cad@example.com"]                         # who may read it

``cache_readers`` are named the way their cloud names them: ``user:``, ``group:`` or ``domain:`` and an address on Google
Cloud, ARNs of roles and users on AWS, object ids of users and groups on Azure, where a bucket you have is
``<storage account>/<container>``. They read and cannot write; the server alone does. In a checkout, ``pc remote use farm``
then has your machine read it as well, and ``--save`` says both in the repository: see :doc:`clients`.

- **Whoever reads the cache can read every design the server has built**, whatever its workspaces let them see.
- A bucket made here is reached by nobody from outside, and goes with the module. What is in it goes ``expire_days`` after it
  was written, and is built again if it is still wanted.
- A bucket you have is changed in nothing but who may use it, and with ``manage_access = false`` not in that either. In
  one that holds other things, the cache's readers can see what those are called. A key of your own that encrypts it is
  yours to grant.
- On a machine a CAD script is kept from it, unless the script runs in the server's own container: a part in JavaScript, or
  ``PC_PYTHON_SANDBOX=conda``. On a cluster and on ``aws-ecs`` a script can write to it.
- The cluster has to say who a pod is: the EKS Pod Identity Agent, Workload Identity on GKE (``autopilot = true`` on an
  Autopilot cluster), workload identity and ``oidc_issuer_url`` on AKS.

Several machines
================

A *fleet* is a group of identical machines that is one server to whoever uses it. It grows while the machines are busy and
shrinks when they are not (``instances``), and its load balancer keeps each person on the machine that has their
workspace loaded. :doc:`tutorial_aws_cluster` sets one up on AWS from beginning to end; the modules of the other clouds take
the same variables.

- ``cache`` is needed: what one machine builds, the others download.
- ``workspaces`` are repositories, each followed at its branch (``refresh``, in seconds). On the machines they are
  read-only, and the list is the module's alone.
- ``tokens_secret`` names the secret with the file of tokens, which you make: ``pc server token add --file tokens``. A token
  you take out of it is one no machine takes, five minutes later.
- ``config_secret`` names a secret with a ``config.yaml`` for the machines' own PartCAD. That is where the credential of a
  private repository goes:

  .. code-block:: yaml

    git:
      auth:
        github.com:
          username: x-access-token
          password: <a token that may read the repositories>

- ``warmup`` names the workspaces a new machine makes ready before it takes anybody, and ``drain_seconds`` is how long one
  that leaves has to finish: an hour at most, and a quarter of one on Azure. On Azure ``key_vault`` says where the secrets
  and the certificate are.

``pc daemon restart`` restarts the one machine it reaches, which it names. One that is not ready again within a minute or two,
because of a long request or a long ``warmup``, is replaced by the group. To replace them all, change something and apply.

**In a cluster, and on ECS**, the same is ``replicas``, in the modules ``gcp-gke``, ``aws-eks``, ``azure-aks`` and ``aws-ecs``.
The workspaces are then read-only and their list the module's, and ``cache`` is needed. In a cluster each server is on a node
of its own, and ``resources`` says how much of it is the server's: see :ref:`server-kubernetes-several`. On GKE a change of
``replicas`` sends some people to another server than theirs, which loads their packages again. On ECS the state goes with the
task, so a new one starts from the cache alone. The number is yours to change: only the fleets of machines grow by
themselves.

What else to know
=================

- ``server_config`` is merged over what the module decides, and is whatever :doc:`configuration` has. ``partcad_env`` is
  ``PC_*`` for the server's own PartCAD. Neither is for a credential: Terraform's state keeps both.
- **The state outlives the server.** The disk of a machine stays when the machine is replaced, and the volume of a cluster's
  server stays when the module is destroyed, for you to delete.
- **A CAD script is not the server to the cloud.** The machine's identity is kept from the containers unless
  ``instance_identity`` is on.
- For a cluster and for ``aws-ecs``, you make the token and put its file into a secret the module is told of; the examples
  begin with how. A pod has one identity for everything in it, a CAD script included, so it is not given the right to write
  to a secret store.
- ``aws-ecs`` has no Docker: no KiCad, no plugin with a container of its own, and sandboxes on a network file system, which
  are slow. Prefer ``aws-vm``.
