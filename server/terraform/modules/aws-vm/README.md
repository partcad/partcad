# A PartCAD server on EC2

One instance with Docker and the PartCAD image, and a volume that outlives it.

[`examples/aws-vm`](../../examples/aws-vm) is the least of it. Its variables are in [`variables.tf`](./variables.tf) and
[`common.tf`](./common.tf); [`server/README.md`](../../../README.md) says whether it was ever applied to an account.

## Who reaches it

- `none`: by Session Manager, with no inbound rule at all. The output `tunnel` is the command.
- `private` and `public`: an Application Load Balancer, internal or facing the internet, with `certificate_arn`. Without
  `zone_id`, lead `domain` to the output `address`.

The load balancer verifies one issuer's tokens as well with `load_balancer_jwt`. The server verifies them either way.

## The cache

`cache` has what the server builds kept in a bucket. `cache_readers` assume the role of the output
`cache_reader_role`. The machine is who writes it, and the server's container alone can be the machine: a CAD script
in a sandbox's container cannot. One in JavaScript, or under `PC_PYTHON_SANDBOX=conda`, runs in the server's own
container and can.
