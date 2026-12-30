# Several PartCAD servers on Compute Engine

A managed instance group over the zones of a region, behind an Application Load Balancer that keeps each user on the
machine that is warm for them, and a cache in Cloud Storage for what any of them built.

[`examples/gcp-fleet`](../../examples/gcp-fleet) is the least of it. Its variables are in [`variables.tf`](./variables.tf)
and [`common.tf`](./common.tf), and those of every fleet in [`fleet.tf`](./fleet.tf);
[`server/README.md`](../../../README.md) says whether it was ever applied to an account.

## What a machine does

- It starts, reads its tokens (`tokens_secret`) and its PartCAD's own configuration (`config_secret`, for private
  repositories) out of Secret Manager, makes ready what `warmup` names, and is then sent people.
- Nobody tells one that it is to go. The load balancer sends it nobody new, waits `drain_seconds` for the connections it
  has, which are served as ever, and then the machine is shut down.
- Its log is in Cloud Logging, a line for each request.

## Who reaches it

- `private`: the network, by an internal load balancer with your `certificate`. In a network of yours, name the range of its
  proxy-only subnet as `network.proxy_cidr`.
- `public`: an external one with a certificate Google makes, and IAP in front with `auth = ["iap"]`, in one apply.

Lead `domain` to the output `address`.
