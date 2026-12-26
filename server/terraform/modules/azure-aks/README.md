# A PartCAD server on an AKS cluster

The chart, in a cluster that is there, with a storage class.

[`examples/azure-aks`](../../examples/azure-aks) is the least of it. Its variables are in [`variables.tf`](./variables.tf) and
[`common.tf`](./common.tf), and those of every cluster in [`cluster.tf`](./cluster.tf); [`server/README.md`](../../../README.md) says whether it was ever applied to an account.

## Who reaches it

- `none`: whoever may `kubectl port-forward`. The output `tunnel` is the command.
- `private`: `allowed_cidrs`, by an internal load balancer that passes connections on; the server serves `tls_secret`.
- `public`: behind a Gateway of the cluster's (`gateway`), or by a load balancer of its own and `tls_secret`.

`auth = ["entra"]` is as in [`azure-vm`](../azure-vm).

## The cache

`cache` has what the server builds kept in a bucket. A bucket that is there is `<storage account>/<container>`. The
pod is who writes it, by the cluster's workload identity (`oidc_issuer_url`); every CAD script in the pod can write it
too.
