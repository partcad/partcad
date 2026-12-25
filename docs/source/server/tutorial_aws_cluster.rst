###################################################
Tutorial: a CAD acceleration cluster on AWS
###################################################

This tutorial sets up PartCAD for an organization: a group of identical machines on EC2 that grows and shrinks with the
work, a load balancer in front of them that keeps each person on the machine that is warm for them, and a cache in S3
that every machine and every engineer's own PartCAD reads. At the end

- nobody waits for a part somebody else has already built: it is downloaded, on the cluster and on a laptop alike;
- a design review, a CI job or an AI agent can render a whole product without a CAD stack of its own;
- an engineer chooses per workspace: this checkout is served by the cluster, that one by this machine.

.. note::

  **Not in a release of PartCAD yet.** What this tutorial uses -- the ``aws-fleet`` module, a cache in a bucket the
  server names, and settings of a workspace's own -- is decided and being built; ``docs/design/server.md`` in the
  repository says how far it has got.

.. warning::

  The modules are checked against a simulated AWS, as :doc:`clouds` says of all of them. ``server/README.md`` in the
  repository says whether ``aws-fleet`` has been applied to a real account, and when. Read the plan before you apply it,
  and expect to pay for what it makes: the machines, the load balancer, the NAT gateways and the bucket.

What you are building
=====================

.. code-block:: text

   engineers, CI, agents
          |  https://cad.example.com          (your identity provider says who they are)
          v
   Application Load Balancer                   sticky: a cookie keeps a user on their machine
          |
   Auto Scaling group, 2 to 8 machines         each one runs one PartCAD daemon, which uses all of its cores
          |                    \
   your Git repositories        S3 bucket      what any machine built, every machine downloads
   (cloned by each machine)        ^
                                   |  read-only
                         every engineer's own PartCAD

Three things about it decide how it is used, so read them before the first command:

- **Every machine is the same, and none of them is precious.** A machine holds a clone of each repository, the sandboxes
  it has built and what it has cached. All of that can be made again, so machines come and go. What has to last is in
  the bucket.
- **The cluster serves what is in Git.** A workspace on it is a repository at a branch, a tag or a commit, and it is
  read-only there: the cluster renders, exports, checks and analyses it, and hands the results back; it writes nothing
  into it. What you have edited and not pushed is built on your own machine -- and everything you did not touch comes
  out of the bucket.
- **Whoever can read the bucket can read every design the cluster has built.** One cluster and one bucket are for
  people who may see all of its workspaces. Two groups that must not see each other's work are two clusters.

Before you start
================

- An AWS account, and Terraform 1.7 or OpenTofu 1.8, or newer, with credentials that can create what the plan lists.
- A name for the cluster (``cad.example.com`` below), its ACM certificate in the region you deploy to, and -- if AWS
  serves the zone -- the Route 53 zone's id.
- An identity provider that speaks OpenID Connect (Okta, Entra ID, Google Workspace, Keycloak): an application in it for
  PartCAD, with an audience, and a public client that ``pc remote login`` logs in as. :doc:`authentication` says what
  each of those is.
- The Git repositories of the designs. A private one needs a credential the machines can read; see ``git`` under
  :doc:`configuration`.
- PartCAD on your own machine, with the ``aws`` extra if it was installed with ``pip`` (``pip install 'partcad[aws]'``).
  The standalone bundles and the PartCAD IDE have it.

Step 1: describe the cluster
============================

Make a directory with one file, ``main.tf``:

.. code-block:: terraform

  terraform {
    required_version = ">= 1.7.0"
  }

  provider "aws" {
    region = "eu-central-1"
  }

  module "cad" {
    source = "git::https://github.com/partcad/partcad.git//server/terraform/modules/aws-fleet?ref=<release>"

    name            = "cad"
    domain          = "cad.example.com"
    certificate_arn = "arn:aws:acm:eu-central-1:111122223333:certificate/..."
    zone_id         = "Z0123456789ABCDEFGHIJ"

    # Who can reach it: "private" is the networks you name, "public" is everybody who can prove who they are.
    exposure      = "private"
    allowed_cidrs = ["10.0.0.0/8"]

    # The machines. A daemon uses every core it has, so one machine serves several people at once and a
    # bigger one builds an assembly faster.
    instance_type = "c7i.4xlarge"
    instances     = { min = 2, max = 8 }

    # What it serves: your repositories, each at the branch people review.
    workspaces = [
      { name = "robot",   git = { url = "https://github.com/example/robot.git",   ref = "main", refresh = "5m" } },
      { name = "gripper", git = { url = "https://github.com/example/gripper.git", ref = "main", refresh = "5m" } },
    ]
    # Opened on a new machine before it takes anybody: cloned, and its sandboxes built.
    warmup = ["robot", "gripper"]

    # Who is calling, and what they may do.
    auth = ["oidc"]
    oidc = [{
      alias     = "corp"
      issuer    = "https://id.example.com"
      audiences = ["partcad"]
      clientId  = "<what pc remote login logs in as>"
      claims    = { groups = "groups" }
    }]
    server_config = { roles = { viewer = ["group:engineering"], administrator = ["group:cad-admins"] } }

    # The cache: a new bucket, emptied of what is older than ninety days. To use a bucket you have:
    #   cache = { bucket = "acme-cad-cache", prefix = "partcad/" }
    cache = { create = true, expire_days = 90 }
    # Who may read it from their own machines: the roles your people have in AWS.
    cache_readers = ["arn:aws:iam::111122223333:role/Engineering"]
  }

  output "url"               { value = module.cad.url }
  output "cache_url"         { value = module.cad.cache_url }
  output "cache_reader_role" { value = module.cad.cache_reader_role }

Everybody in ``engineering`` is a *viewer*: on a cluster every workspace is read-only, and a viewer may ask for
everything that hands a result back. :doc:`security` has what each role may do.

Step 2: create it
=================

.. code-block:: bash

  terraform init
  terraform plan      # read it: an Auto Scaling group, a load balancer, a bucket, two IAM roles, and no secret
  terraform apply

The first machines take several minutes to say they are ready, because they do what ``warmup`` says first. Then:

.. code-block:: bash

  curl https://cad.example.com/healthz        # ok
  curl https://cad.example.com/v1/info        # the release, and how to log in

Step 3: check it from your own machine
======================================

.. code-block:: bash

  pc remote add cad https://cad.example.com --auth oidc --workspace robot
  pc remote login cad                          # opens your browser
  pc remote status cad                         # who you are to it, its workspaces, its cache
  pc --remote cad list parts
  pc --remote cad render -t png -a //:robot

The first render of an assembly builds it. Run it again, and it is an answer from that machine's memory. Ask from another
machine, or after the group has replaced this one, and it is a download from the bucket.

Step 4: what each engineer does
===============================

Once, on their machine: name the cluster, log in, and have a way to read the bucket.

.. code-block:: bash

  pc remote add cad https://cad.example.com --auth oidc
  pc remote login cad

One remote is the whole cluster: which of its workspaces a checkout is, the checkout says.

.. code-block:: ini

  # ~/.aws/config -- 'corp' is the profile they already log in to AWS with
  [profile cad-cache]
  role_arn       = arn:aws:iam::111122223333:role/cad-cache-reader
  source_profile = corp

Then, **in each checkout**, one of two commands.

To have the cluster serve this checkout -- for reviewing, for a small laptop, for an agent:

.. code-block:: bash

  cd ~/src/robot
  pc remote use cad --workspace robot --cache-profile cad-cache

Every ``pc`` command there, the editor's PartCAD views, and ``pc mcp`` now go to the cluster, and show ``robot`` as it
is on ``main``.

To keep building on this machine, with the cluster's cache -- for designing:

.. code-block:: bash

  cd ~/src/gripper
  pc remote use cad --cache-only --cache-profile cad-cache

This machine's own daemon serves the checkout, edits and all, and takes whatever it can from the bucket instead of
building it. It never writes there: what a laptop built stays on the laptop.

Either command changes the settings **of that checkout alone**, in a file PartCAD keeps for it outside the repository,
which the command names. Nothing is written into the checkout and nothing changes for any other one, so two editor
windows can be open side by side, one served by the cluster and one by this machine. ``pc remote use --local`` takes it
back, and ``pc config`` in a checkout says which settings come from that file.

Step 5: let CI fill the cache
=============================

The cache is as useful as what has been built into it. Have the job that runs when a branch is merged ask the cluster
for everything, so that it is there before anybody fetches:

.. code-block:: bash

  export PC_REMOTE=cad PC_REMOTE_TOKEN="$CAD_TOKEN"
  pc --no-ansi remote add cad https://cad.example.com --workspace robot
  pc --no-ansi server workspace sync robot       # move this machine's copy to what was merged
  pc --no-ansi render -r

``sync`` moves the copy of the machine the job reached, and the cookie the load balancer gave the job keeps its next
command on that machine. The other machines follow the branch by themselves, each within ``refresh`` of its last look;
what they then build of it is already in the bucket.

The job logs in with a token, which a cluster takes beside your identity provider once ``auth`` has ``"token"`` too.
An administrator makes the file of tokens and keeps it in a secret the module is told of:

.. code-block:: bash

  pc server token add ci --file tokens --expires 365d      # prints the token once: it is the job's CAD_TOKEN
  aws secretsmanager create-secret --name cad-tokens --secret-string file://tokens

and in ``main.tf``: ``auth = ["oidc", "token"]``, ``tokens_secret = "cad-tokens"``, and ``editor = ["token:ci"]`` among
the roles, which is what ``sync`` asks for. :doc:`authentication` has the rest.

Running it
==========

**Sizing.** The group adds a machine when its processors are busy on average and removes one when they are not;
``instances`` bounds it. One machine serves several people at once, a request per workspace at a time, so start with two
machines -- for the day one of them is replaced -- and let the maximum follow how many people build at the same hour.

**A machine that is leaving** finishes what it is serving, for up to ``drain_seconds`` (fifteen minutes by default, an
hour at most). The people on it are sent to another machine, which is cold for them once.

**Upgrading.** Change ``<release>`` in ``source`` and apply: the machines are replaced one at a time, each new one warm
before an old one leaves.

**Adding a repository.** Add it to ``workspaces`` and apply. The list is the same on every machine because it comes from
here; no command adds one to a running cluster.

**Logs.** Each machine writes what it did, and for whom, to CloudWatch: one JSON line per request, with the machine's
name, and with no parameter and no credential in it.

**Emptying the cache.** Delete the prefix. Do it when something in it is wrong, or after someone who should not have
been able to change a workspace did: an entry is trusted by its name. Everything is then built once more.

**The bill** is mostly the machines; the bucket holds what ninety days of work produced, and ``expire_days`` is the
knob.

Taking it down
==============

.. code-block:: bash

  terraform destroy

A bucket the module made is destroyed with what is in it. A bucket you gave it is left as it was. On each engineer's
machine ``pc remote use --local`` in a checkout, and ``pc remote remove cad``, undo the rest.

See also
========

- :doc:`clouds` for the same on Google Cloud (``gcp-fleet``, Cloud Storage) and Azure (``azure-fleet``, Blob Storage),
  and for one machine instead of a group.
- :doc:`security` before anybody but you can reach it.
- :doc:`clients` for everything ``pc remote`` does.
