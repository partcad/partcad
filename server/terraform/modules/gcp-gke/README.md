# A PartCAD server on a GKE cluster

The chart, in a cluster that is there, with a storage class, and with a Gateway where it is `public`.

[`examples/gcp-gke`](../../examples/gcp-gke) is the least of it. Its variables are in [`variables.tf`](./variables.tf) and
[`common.tf`](./common.tf), and those of every cluster in [`cluster.tf`](./cluster.tf); [`server/README.md`](../../../README.md) says whether it was ever applied to an account.

## IAP

**It takes two applies, and nobody gets in before the second.** GKE makes the backend service under a name of its own once the
server is there, and the server takes an assertion of IAP's for that very backend alone. So, with `auth = ["iap"]`:

```bash
terraform apply                                   # the server lets nobody in; the output says how to find the name:
terraform apply -var backend_service=gkegw1-...   # the name, which your configuration gives to 'iap.backend_service'
```

where the first one's output `backend_service` is the `kubectl` command that prints the names, and the server's is the one with
the namespace and the name of the server in it.

## Who reaches it

- `none`: whoever may `kubectl port-forward`. The output `tunnel` is the command.
- `private`: `allowed_cidrs`, by an internal load balancer that passes connections on; the server serves `tls_secret`.
- `public`: a Gateway with a certificate Google makes. Lead `domain` to the output `address`.

## Several

With `replicas` over one, each server is on a node of its own and has a volume of its own, and one that finds no node
waits for the cluster's autoscaler to add it. `chart_values.nodeSelector` and `tolerations` keep them to a pool of
nodes that is theirs, and `resources` says how much of a node each has. `cache` is needed. The cookie is one GKE
makes, which a change of their number moves some users by: `gcp-fleet`'s does not.

## The cache

`cache` has what the server builds kept in a bucket. The pod is who writes it, by the cluster's Workload Identity, and
is kept to nodes that have that (`autopilot = true` where the cluster is one); every CAD script in the pod can write
it too. `cache.location` says where one is made.
