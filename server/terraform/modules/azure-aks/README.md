# A PartCAD server on an AKS cluster

The chart, in a cluster that is there, with a storage class.

[`examples/azure-aks`](../../examples/azure-aks) is the least of it. Its variables are in [`variables.tf`](./variables.tf) and
[`common.tf`](./common.tf), and those of every cluster in [`cluster.tf`](./cluster.tf); [`server/README.md`](../../../README.md) says whether it was ever applied to an account.

## Who reaches it

- `none`: whoever may `kubectl port-forward`. The output `tunnel` is the command.
- `private`: `allowed_cidrs`, by an internal load balancer that passes connections on; the server serves `tls_secret`.
- `public`: behind a Gateway of the cluster's (`gateway`), or by a load balancer of its own and `tls_secret`.

`auth = ["entra"]` is as in [`azure-vm`](../azure-vm).

## Several

With `replicas` over one, each server is on a node of its own and has a volume of its own, and one that finds no node
waits for the cluster's autoscaler to add it. `chart_values.nodeSelector` and `tolerations` keep them to a pool of
nodes that is theirs, and `resources` says how much of a node each has. `cache` is needed. With a `gateway` that is
not Application Gateway for Containers', what keeps a client on its server is said in `chart_values.extraObjects`.

## The cache

`cache` has what the server builds kept in a bucket. A bucket that is there is `<storage account>/<container>`. The
pod is who writes it, by the cluster's workload identity (`oidc_issuer_url`); every CAD script in the pod can write it
too.
