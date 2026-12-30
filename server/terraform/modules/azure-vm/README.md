# A PartCAD server on an Azure machine

One machine with Docker and the PartCAD image, and a disk that outlives it.

[`examples/azure-vm`](../../examples/azure-vm) is the least of it. Its variables are in [`variables.tf`](./variables.tf) and
[`common.tf`](./common.tf); [`server/README.md`](../../../README.md) says whether it was ever applied to an account.

## Who reaches it

- `none`: by SSH through a Bastion, which is made with the network (`bastion`) and is billed by the hour. `tunnel` is the command.
- `private`: `allowed_cidrs` of the virtual network, on 443, by Caddy on the machine with an authority of its own.
- `public`: the machine has an address, and Caddy a public certificate. **`public` opens port 80 to the internet for the
  certificate's proof; `allowed_cidrs` governs 443.** What answers on 80 is that proof and the way to 443, and never the server.

## Entra

`auth = ["entra"]` makes an application registration, and `entra_roles` gives the server's roles to users and groups. Making one
needs a right in the tenant that not everybody has. A client needs `pc remote add ... --auth oidc` and nothing else.

## The cache

`cache` has what the server builds kept in a bucket. A bucket that is there is `<storage account>/<container>`. The
machine is who writes it, and the server's container alone can be the machine: a CAD script in a sandbox's container
cannot. One in JavaScript, or under `PC_PYTHON_SANDBOX=conda`, runs in the server's own container and can.
