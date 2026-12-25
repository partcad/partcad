# A PartCAD server on an EKS cluster

The chart, in a cluster that is there, with a storage class.

[`examples/aws-eks`](../../examples/aws-eks) is the least of it. Its variables are in [`variables.tf`](./variables.tf) and
[`common.tf`](./common.tf), and those of every cluster in [`cluster.tf`](./cluster.tf); [`server/README.md`](../../../README.md) says whether it was ever applied to an account.

## Who reaches it

- `none`: whoever may `kubectl port-forward`. The output `tunnel` is the command.
- `private` and `public`: the AWS Load Balancer Controller's Ingress, which the cluster has to have, with `certificate_arn` and
  two `load_balancer_subnet_ids`.

In EKS Auto Mode, `storage_provisioner = "ebs.csi.eks.amazonaws.com"`.
