# Several PartCAD servers on Azure

A scale set behind an Application Gateway that keeps each user on the machine that is warm for them, and a cache in Blob
Storage for what any of them built.

[`examples/azure-fleet`](../../examples/azure-fleet) is the least of it. Its variables are in
[`variables.tf`](./variables.tf) and [`common.tf`](./common.tf), and those of every fleet in [`fleet.tf`](./fleet.tf);
[`server/README.md`](../../../README.md) says whether it was ever applied to an account.

`key_vault` is there already: the gateway's `certificate` is in it, the file of tokens (`tokens_secret`), and the
machines' own PartCAD configuration (`config_secret`, for private repositories). Each is read by whom it is for, and by
nobody else.

## What a machine does

- It starts, reads its secrets, makes ready what `warmup` names, and is then sent people.
- Azure gives it notice, a quarter of an hour at the most, which is why `drain_seconds` is 900 at most here. Its server
  finishes what it is serving, and the machine then tells Azure to go on.
- Its log is in its journal; collecting it is Azure Monitor's agent's, which is not installed here.

## Who reaches it

`allowed_cidrs`, by the gateway: at an address of its network with `private`, and of the internet with `public`. A gateway
has one of the latter either way, at which nothing listens with `private`. Lead `domain` to the output `address`.

`auth = ["entra"]` is as in [`azure-vm`](../azure-vm).
