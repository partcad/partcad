# A PartCAD server on an EKS cluster

The chart, in a cluster that is there, with a storage class.

[`examples/aws-eks`](../../examples/aws-eks) is the least of it. Its variables are in [`variables.tf`](./variables.tf) and
[`common.tf`](./common.tf), and those of every cluster in [`cluster.tf`](./cluster.tf); [`server/README.md`](../../../README.md) says whether it was ever applied to an account.

## Who reaches it

- `none`: whoever may `kubectl port-forward`. The output `tunnel` is the command.
- `private` and `public`: the AWS Load Balancer Controller's Ingress, which the cluster has to have, with `certificate_arn` and
  two `load_balancer_subnet_ids`.

In EKS Auto Mode, `storage_provisioner = "ebs.csi.eks.amazonaws.com"`.

## Several

With `replicas` over one, each server is on a node of its own and has a volume of its own, and one that finds no node
waits for the cluster's autoscaler to add it. `chart_values.nodeSelector` and `tolerations` keep them to a pool of
nodes that is theirs, and `resources` says how much of a node each has. `cache` is needed.

## The cache

`cache` has what the server builds kept in a bucket. `cache_readers` assume the role of the output
`cache_reader_role`. The pod is who writes it, by the EKS Pod Identity Agent, which the cluster has to have; every CAD
script in the pod can write it too.
