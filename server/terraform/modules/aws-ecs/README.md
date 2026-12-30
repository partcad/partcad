# A PartCAD server on Fargate

One task, with its state on EFS. **There is no Docker in it**: no KiCad, no plugin with a container of its own, and
sandboxes on a network file system, which are slow. [`aws-vm`](../aws-vm) has none of these limits.

[`examples/aws-ecs`](../../examples/aws-ecs) is the least of it. Its variables are in [`variables.tf`](./variables.tf) and
[`common.tf`](./common.tf); [`server/README.md`](../../../README.md) says whether it was ever applied to an account.

## Who reaches it

`private` or `public`: an Application Load Balancer, internal or facing the internet, with `certificate_arn`. There is no `none`:
the way to a task without one is a role that every CAD script in it would have as well.

`shutdown.grace` is 90 at most, since Fargate stops a task 120 s after it is told to.

## Several

With `replicas` over one, each task has its state on its own ephemeral storage and EFS is not made; the load balancer keeps
a client on its task. `cache` is needed.

## The cache

`cache` has what the server builds kept in a bucket. `cache_readers` assume the role of the output
`cache_reader_role`. The task is who writes it; every CAD script in it can too.
