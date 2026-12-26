# Several PartCAD servers on EC2

An Auto Scaling group behind an Application Load Balancer that keeps each user on the machine that is warm for them, and
a cache in S3 for what any of them built.

[`examples/aws-fleet`](../../examples/aws-fleet) is the cluster of the tutorial in the documentation. Its variables are in
[`variables.tf`](./variables.tf) and [`common.tf`](./common.tf), and those of every fleet in [`fleet.tf`](./fleet.tf);
[`server/README.md`](../../../README.md) says whether it was ever applied to an account.

## What a machine does

- It starts, reads its tokens (`tokens_secret`) and its PartCAD's own configuration (`config_secret`, for private
  repositories) out of Secrets Manager, makes ready what `warmup` names, and tells the group. Until then it is not one of
  them, and in an upgrade no old one leaves.
- It is told that it is to go, stops its server, which finishes what it is serving within `drain_seconds`, and tells the
  group. A disk goes with its machine: there is nothing on it that cannot be made again.
- When all are replaced, a new one is launched before an old one goes, in a group of two as well; whether AWS does that in a
  group that already has as many as `instances.max` is *unverified*.
- It writes a line for each request to the CloudWatch log group of the output `log_group`, with its name in it.

## Who reaches it

`private` (the VPC, and what is connected to it) or `public`, by the load balancer alone. Session Manager is for whoever
looks after the machines.
