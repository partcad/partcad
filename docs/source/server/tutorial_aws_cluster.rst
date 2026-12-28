###################################################
Tutorial: a CAD acceleration cluster on AWS
###################################################

This tutorial sets up PartCAD for an organization: a group of identical machines on EC2 that grows and shrinks with the
work, a load balancer in front of them that keeps each person on the machine that is warm for them, and a cache in S3
that every machine and every engineer's own PartCAD reads. At the end

- nobody waits for a part somebody else has already built: it is downloaded, on the cluster and on a laptop alike;
- a design review, a CI job or an AI agent can render a whole product without a CAD stack of its own;
- an engineer chooses per workspace: this checkout is served by the cluster, that one by this machine.

.. warning::

  The modules are checked against a simulated AWS, as :doc:`clouds` says of all of them. ``server/README.md`` in the
  repository says whether ``aws-fleet`` has been applied to a real account, and when. Read the plan before you apply it,
  and expect to pay for what it makes: the machines, their disks, the load balancer and the bucket.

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
  read-only there: the cluster renders, exports and analyses it, and hands the results back; it writes nothing into it.
  What you have edited and not pushed is built on your own machine -- and everything you did not touch comes out of the
  bucket.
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
- The Git repositories of the designs. For a private one, put a credential that may read it into a file ``config.yaml``, and
  that file into a secret, whose name you give the module as ``config_secret`` below. Terraform names the secret and never
  reads it:

  .. code-block:: yaml

    git:
      auth:
        github.com:
          username: x-access-token
          password: <a token that may read the repositories>

  .. code-block:: bash

    aws secretsmanager create-secret --name cad-config --secret-string file://config.yaml

- PartCAD on your own machine, with the ``aws`` extra if it was installed with ``pip`` (``pip install 'partcad[aws]'``).
  The standalone bundles and the PartCAD IDE have it.

Step 1: describe the cluster
============================

Make a directory with one file, ``main.tf``. This is ``server/terraform/examples/aws-fleet`` of PartCAD's repository; in yours,
``source`` is ``git::https://github.com/partcad/partcad.git//server/terraform/modules/aws-fleet?ref=<release>``:

.. literalinclude:: ../../../server/terraform/examples/aws-fleet/main.tf
   :language: terraform
   :start-at: terraform {

What is yours alone goes beside it, into ``terraform.tfvars``:

.. code-block:: ini

  domain          = "cad.example.com"
  certificate_arn = "arn:aws:acm:eu-central-1:111122223333:certificate/..."
  zone_id         = "Z0123456789ABCDEFGHIJ"
  repository      = "https://github.com/example/robot.git"
  config_secret   = "cad-config"      # for a private repository

Change ``oidc``, ``roles`` and ``cache_readers`` in ``main.tf`` to say who your people are. A repository more is a line more
in ``workspaces``, and one in ``warmup``.

Everybody in ``engineering`` is a *viewer*: on a cluster every workspace is read-only, and a viewer may ask for
everything that hands a result back. :doc:`security` has what each role may do.

Step 2: create it
=================

.. code-block:: bash

  terraform init
  terraform plan      # read it: an Auto Scaling group, a load balancer, a bucket, two IAM roles, and no credential
  terraform apply

The first machines take several minutes to say they are ready, because they do what ``warmup`` says first. ``apply`` does
not wait for that, and until one of them is ready the load balancer answers 503. Then, from a network that may reach it:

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
  mkdir -p out
  pc --remote cad design render -t svg -O out //:robot

The picture is written on your machine, since nothing is written on the cluster: see :doc:`clients`.

The first render of an assembly builds it. Run it again, and it is an answer from that machine's memory. Ask from another
machine, or after the group has replaced this one, and it is a download from the bucket.

Step 4: set a repository up, and what each engineer does
========================================================

**Once for each repository**, somebody who has done step 3 says in it which cluster serves it:

.. code-block:: bash

  cd ~/src/robot
  pc remote use cad --save
  git add .partcad/config.yaml
  git commit -m "PartCAD is served by the cluster"

That asks the cluster where its cache is and writes ``.partcad/config.yaml`` into the repository:

.. code-block:: yaml

  remote: cad
  remotes:
    cad:
      url: https://cad.example.com
      workspace: robot
      auth:
        type: oidc
      cache:
        url: s3://<bucket>/partcad/
        region: eu-central-1

It holds no credential and cannot: such a file may say which server, how one logs in to it and where its cache is, and
PartCAD takes nothing else from it. In another repository do the same, and make ``workspace`` there that repository's name on
the cluster. A repository whose rules ignore ``.partcad`` has to let this one file through, and the command says how.

**Each engineer**, in a checkout of it, logs in:

.. code-block:: bash

  pc remote login cad

and that is all. Every ``pc`` command there, the editor's PartCAD views, and ``pc mcp`` now go to the cluster, and show
``robot`` as it is on ``main``. The first command in a checkout says once that it is the repository that sends it there.

**To read the bucket as well** takes a login to AWS that may, which is the role ``cache_reader_role`` of the outputs:

.. code-block:: ini

  # ~/.aws/config -- 'corp' is the profile they already log in to AWS with
  [profile cad-cache]
  role_arn       = arn:aws:iam::111122223333:role/cad-cache-reader
  source_profile = corp

.. code-block:: bash

  export AWS_PROFILE=cad-cache

``AWS_PROFILE`` belongs where your whole session reads it, ``~/.profile`` say, so that an editor started from the desktop has
it too. PartCAD's daemon has the one it was started with: ``pc daemon stop`` after a change.
``pc healthcheck --filters cache`` says whether the bucket can be read.

**A checkout you design in** is one your own machine should serve, edits and all, and it still downloads what the cluster has
built:

.. code-block:: bash

  pc remote use cad --cache-only

This is a setting of that checkout alone, in a file PartCAD keeps for it outside the repository, and it is over whatever the
repository says. So two editor windows can be open side by side, one served by the cluster and one by this machine.
``pc remote use cad`` has the cluster serve this one too, ``pc remote use cad --no-cache`` leaves the bucket alone, and
``pc remote use --local`` uses nothing of the cluster. ``pc remote status`` says which it is, and which file says so. Where
designing is what most people do in a repository, save that for all of them: ``pc remote use cad --cache-only --save``.

Nothing your machine builds is written into the bucket: a cache of a server is written by that server.

For a repository that does not say it, ``pc remote add``, ``pc remote login`` and ``pc remote use cad`` in a checkout do the
same for one person.

Step 5: let CI fill the cache
=============================

The cache is as useful as what has been built into it. Have the job that runs when a branch is merged ask the cluster
for everything, so that it is there before anybody fetches:

.. code-block:: bash

  export PC_REMOTE_TOKEN="$CAD_TOKEN"
  pc --no-ansi remote add cad https://cad.example.com --workspace robot
  export PC_REMOTE=cad
  pc --no-ansi server workspace sync robot       # move this machine's copy to what was merged
  pc --no-ansi design export -r -t step --build-only

``sync`` moves the copy of the machine the job reached, and the cookie the load balancer gave the job keeps its next
command on that machine. The other machines follow the branch by themselves, each within ``refresh`` of its last look;
what they then build of it is already in the bucket. ``--build-only`` has the cluster build every object and send back none of
the files; a job that wants them says ``-O`` and a directory instead.

The job names the address itself: a token in the environment is sent to no server that only a file of the repository names,
since whoever may open a pull request may change that file.

The job logs in with a token, which a cluster takes beside your identity provider once ``auth`` has ``"token"`` too.
An administrator makes the file of tokens and keeps it in a secret the module is told of:

.. code-block:: bash

  pc server token add ci --file tokens --expires 365d      # prints the token once: it is the job's CAD_TOKEN
  aws secretsmanager create-secret --name cad-tokens --secret-string file://tokens

and say it to the module, in ``terraform.tfvars``: ``tokens_secret = "cad-tokens"``. The example then adds ``"token"`` to
``auth``, and ``editor = ["token:ci"]`` to the roles, which is what ``sync`` asks for. The machines look at that secret every
five minutes, so a token you take out of the file is worth nothing soon after. :doc:`authentication` has the rest.

Running it
==========

**Sizing.** The group adds a machine when its processors are busy on average and removes one when they are not;
``instances`` bounds it. One machine serves several people at once, a request per workspace at a time, so start with two
machines -- for the day one of them is replaced -- and let the maximum follow how many people build at the same hour.

**A machine that is leaving** finishes what it is serving, for up to ``drain_seconds`` (fifteen minutes by default, an
hour at most). The people on it are told as it begins to, and sent to another machine, which is cold for them once; what it
had no time for is asked of that one, by itself where it only reads.

**Upgrading.** Change ``<release>`` in ``source``, run ``terraform init -upgrade`` and apply: the machines are replaced,
each once a new one is warm in its place.

**Adding a repository.** Add it to ``workspaces`` and apply. The list is the same on every machine because it comes from
here; no command adds one to a running cluster.

**Logs.** Each machine writes what it did, and for whom, to CloudWatch: one JSON line per request, with the machine's
name, and with no parameter and no credential in it.

**Emptying the cache.** Delete the prefix. Do it when something in it is wrong, or after someone who should not have
been able to change a workspace did: an entry is trusted by its name. Everything is then built once more. A CAD script does
not reach the bucket by itself, since it runs in a container that is kept from the machine's identity -- but a part in
JavaScript, and everything with ``PC_PYTHON_SANDBOX=conda``, runs in the server's own, and could write there.

**The bill** is mostly the machines; the bucket holds what ninety days of work produced, and ``expire_days`` is the
knob.

Taking it down
==============

.. code-block:: bash

  terraform destroy

A bucket the module made is destroyed with what is in it. A bucket you gave it is left as it was. On each engineer's
machine ``pc remote use --local`` in a checkout, and ``pc remote remove cad``, undo the rest. In a repository
``pc remote use --local --save`` takes the cluster out of its file, for you to commit.

See also
========

- :doc:`clouds` for the same on Google Cloud (``gcp-fleet``, Cloud Storage) and Azure (``azure-fleet``, Blob Storage),
  and for one machine instead of a group.
- :doc:`security` before anybody but you can reach it.
- :doc:`clients` for everything ``pc remote`` does.
