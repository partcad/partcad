#############
On Kubernetes
#############

The chart ``partcad-server`` is one pod with its state on a volume, or :ref:`several <server-kubernetes-several>`, each on
a node of its own.

.. code-block:: bash

  # A token, made by you: the server gets the file, which has its hash.
  pc server token add default --file tokens         # prints the token, once
  kubectl create namespace partcad
  kubectl create secret generic partcad --namespace partcad --from-file=tokens

  helm install farm oci://ghcr.io/partcad/charts/partcad-server --namespace partcad --values values.yaml

with these values:

.. code-block:: yaml

  hostnames: [partcad.example.com]
  auth: [token]
  existingSecret: { name: partcad, tokensKey: tokens }
  config:                      # the server's configuration, whatever is in it
    roles:
      administrator: ["token:default"]
    workspaces:
      list:
        - name: robot
          git: { url: "https://github.com/example/robot.git", ref: main }

``kubectl port-forward --namespace partcad service/farm-partcad-server 8017:8017`` and a remote of
``http://localhost:8017`` are enough to try it. ``helm show values oci://ghcr.io/partcad/charts/partcad-server`` has all of
them, and says of each what it is for.

What to know of it
==================

- **There is one pod**, unless you ask for more: the state is on a disk and the loaded packages are in a process. While it
  is replaced, clients are disconnected, and connect again.
- **Give it a limit of CPU, or a node.** PartCAD starts as much at once as there are cores, and counts those of the node.
  With ``resources.limits.cpu`` the server is told that number instead.
- **There is no Docker in it.** CAD scripts run in a ``conda`` sandbox beside the server; KiCad and the plugins with a
  container of their own do not work. ``remoteSandbox.url`` sends the sandboxes to a ``partcad-service-remote-docker``
  elsewhere, and ``runtimeClassName`` puts something between the pod and the node (gVisor, Kata).
- **The volume has to be a block device.** Git and conda both misbehave on NFS.
- **A tunnel is one request**, for as long as it is open. What is in front of the server has to allow for that: the chart
  has examples for the common ones beside ``ingress`` and ``httpRoute``.
- **No credential goes into the values**, which the cluster keeps for every release. The chart makes no Secret, and takes the
  names of those that are there: the token file, the certificate, and the server's own PartCAD configuration with the
  credentials of private repositories (``existingSecret.partcadConfigKey``).

A server that takes tokens and is given none makes one as it first starts and says it once in its log. A cluster keeps its
logs, for more people than should have a token, so the chart is not installed that way: it says how to make the
Secret instead. To try the chart on a cluster of your own, ``firstToken.acceptInLog: true`` has it the other way.

.. _server-kubernetes-several:

More than one pod
=================

``replicas: 3`` is three pods that are one server to whoever uses them. The chart refuses it until nothing is on one of them
that the others do not have:

.. code-block:: yaml

  replicas: 3
  existingSecret: { name: partcad, tokensKey: tokens }   # one file of tokens for all
  config:
    workspaces:
      fixed: true              # the list is this one, and nobody adds to it
      list:
        - name: robot
          readOnly: true       # nobody writes into it
          git: { url: "https://github.com/example/robot.git", ref: main, refresh: 300 }
    warmup:
      workspaces: [robot]      # a new pod is sent nobody until this is loaded
  env:
    PC_CACHE_BUCKET: s3://example-partcad-cache/partcad/    # what one builds, the others find
    PC_CACHE_BUCKET_REGION: eu-central-1
  resources:
    requests: { cpu: "15", memory: 48Gi }
    limits: { cpu: "15", memory: 56Gi }

- **Each is on a node of its own.** A daemon uses every core it is given, so two of them on one node are in each other's way.
  A pod that finds no node waits, and that is what has the cluster's autoscaler add one. ``nodeSelector`` and
  ``tolerations`` keep them on a pool of nodes that is theirs. ``onePerNode: false`` lets them share.
- **A client comes back to its pod**, where its packages are loaded, by a cookie. The chart tells the Ingress classes
  ``nginx``, ``alb`` and ``azure-application-gateway`` to set one. Of another class, and of a gateway of Gateway API, it does
  not know how they are told: it refuses until ``ingress.annotations`` or ``extraObjects`` says it. A client sent elsewhere all the
  same is answered as well, after its packages are loaded there.
- **Have the load balancer ask** ``/readyz``, not ``/healthz``: the first says no until the pod is warm.
- **The cache is not checked by the chart**, only by the Terraform modules. Without a bucket this works, and each pod builds
  everything for itself.

Terraform modules for GKE, EKS and AKS install this chart with what their cloud has to have for it: see :doc:`clouds`.
