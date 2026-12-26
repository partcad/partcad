# A PartCAD server on Compute Engine

One machine with Docker and the PartCAD image, a disk that outlives it, and a group of one that makes the machine again
where it is gone.

[`examples/gcp-vm`](../../examples/gcp-vm) is the least of it. Its variables are in [`variables.tf`](./variables.tf) and
[`common.tf`](./common.tf); [`server/README.md`](../../../README.md) says whether it was ever applied to an account.

## Who reaches it

- `none`: by SSH through IAP's tunnel. The output `tunnel` is the command.
- `private`: `allowed_cidrs` of the network, on 443, by Caddy on the machine with an authority of its own (`certificate_authority`).
- `public`: an external load balancer with a certificate Google makes. Lead `domain` to the output `address`.

## IAP

`auth = ["iap"]`, with `exposure = "public"` and `iap.members`. A client is a program and not a browser: make a *desktop* OAuth
client in the project, name it in `iap.programmatic_clients`, and

```bash
pc remote add farm https://partcad.example.com --workspace robot --auth oidc \
  --issuer https://accounts.google.com --client-id <the client> --client-secret <its secret> --login-token id
```

## The cache

`cache` has what the server builds kept in a bucket. The machine is who writes it, and the server's container alone
can be the machine: a CAD script in a sandbox's container cannot. One in JavaScript, or under
`PC_PYTHON_SANDBOX=conda`, runs in the server's own container and can.
