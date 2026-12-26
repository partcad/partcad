# PartCAD server

One PartCAD for more than one person or machine: `pc`, the editor extension, the FreeCAD addon and AI agents on your
machine, with the packages, the sandboxes and the caches on another. It is the same service `pc` runs for you locally,
and it asks who is calling.

What is here installs and deploys it. The program is `partcad-json-rpc --http`, in every installation of PartCAD and in the image
`ghcr.io/partcad/partcad`; [`docs/design/server.md`](../docs/design/server.md) is its design.

> **Whoever may change a workspace runs programs on the server**, since a workspace holds CAD scripts. Two teams that must
> not see each other's work are two servers.

> **What has been tried.** All of this is checked by the tests in [`tests/`](./tests), each file by the program that reads it.
> No service manager has started a unit from `service/`, and launchd was not tried at all. The Compose files were merged by
> `docker compose config` and never started. The chart was installed in no cluster, and no Terraform module was applied to an
> account.

## The shortest way to each

**No server at all**, over SSH, with PartCAD installed on the other machine:

```bash
pc remote add farm ssh://ana@farm/srv/cad/robot
pc --remote farm list parts
```

**A service of a machine you have** (Linux, macOS):

```bash
sudo pc server install --system       # and then: /etc/partcad/server.yaml
```

**One machine with Docker**, [`compose/`](./compose):

```bash
cd server/compose && docker compose up -d && docker compose logs server
```

`compose.caddy.yaml` beside it adds a certificate, and `compose.oauth2-proxy.yaml` an identity-aware proxy.

**A Kubernetes cluster**, [`helm/partcad-server`](./helm/partcad-server):

```bash
helm install farm server/helm/partcad-server --set 'hostnames={partcad.example.com}' --values my-values.yaml
```

Its `config:` is the configuration below; [`ci/`](./helm/partcad-server/ci) has values for GKE, EKS and AKS, and for three
pods that are one server (`fleet-values.yaml`).

**A machine in a cloud**, [`terraform/`](./terraform), for Terraform 1.7 or OpenTofu 1.8, or newer:

```hcl
module "partcad" {
  source     = "git::https://github.com/partcad/partcad.git//server/terraform/modules/gcp-vm?ref=<release>"
  project    = "my-project"
  zone       = "europe-west4-a"
  workspaces = [{ name = "robot", git = { url = "https://github.com/example/robot.git" } }]
}
```

As it is, nobody reaches the server but through the cloud's own tunnel, by who they are to the cloud: the output `tunnel`
is the command for that, and `token_secret` is where the machine put the token to log in with. `exposure`, `domain` and
`auth` say otherwise; [`examples/`](./terraform/examples) has one of each cloud, with both. The disk with the state
outlives the machine, and Terraform's state has no credential in it.

A cluster that is there takes the chart by a module as well, with what the cloud has to have for it: the storage class,
the address, the certificate, the identity. `token_secret` names a Secret with the token file, which whoever made the token
puts there: the examples say how.

| module | | applied to an account |
| --- | --- | --- |
| [`gcp-vm`](./terraform/modules/gcp-vm) | Compute Engine; `private` by Caddy on the machine, `public` by a load balancer, with IAP where `auth = ["iap"]` | *unverified* |
| [`aws-vm`](./terraform/modules/aws-vm) | EC2; `private` and `public` by a load balancer | *unverified* |
| [`azure-vm`](./terraform/modules/azure-vm) | `private` and `public` by Caddy on the machine; `auth = ["entra"]` makes the application to log in to | *unverified* |
| [`gcp-fleet`](./terraform/modules/gcp-fleet) | several machines and a load balancer, external with `public` and the network's own with `private`; IAP where `auth = ["iap"]` | *unverified* |
| [`aws-fleet`](./terraform/modules/aws-fleet) | several machines and a load balancer: [the tutorial](https://partcad.readthedocs.io/en/latest/server/tutorial_aws_cluster.html) | *unverified* |
| [`azure-fleet`](./terraform/modules/azure-fleet) | several machines and an Application Gateway; `auth = ["entra"]` | *unverified* |
| [`gcp-gke`](./terraform/modules/gcp-gke) | a GKE cluster; `public` by a Gateway, with IAP where `auth = ["iap"]`, which takes two applies | *unverified* |
| [`aws-eks`](./terraform/modules/aws-eks) | an EKS cluster; `private` and `public` by the AWS Load Balancer Controller | *unverified* |
| [`azure-aks`](./terraform/modules/azure-aks) | an AKS cluster; `public` by a Gateway there is, or a load balancer; `auth = ["entra"]` | *unverified* |
| [`aws-ecs`](./terraform/modules/aws-ecs) | a Fargate task with its state on EFS: **no Docker**, so no KiCad and no plugin's own container, and slow with sandboxes. `aws-vm` first | *unverified* |

Every one of them takes `cache`: a bucket for what the server builds, made or one that is there, which `cache_readers` read
from their own machines and the server alone writes. `pc remote use` sets a checkout up for it.

*Unverified*: planned against clouds that are mocked, by the tests here, and never applied. `tests/live/<module>.sh` makes
the example in your own account, uses it and destroys it again; whoever has run one writes the date into this table.

A **fleet** is several machines that are one to whoever uses them: a group that grows and shrinks with the work, a load
balancer that keeps each user on the machine that is warm for them, and a cache in a bucket for what any of them built.
Its workspaces are repositories, read-only on the machines, and the list of them is the module's alone.

The volume of a cluster's server is kept when the module is destroyed (`reclaimPolicy: Retain`), and is yours to delete.

On a machine, with `exposure = "private"`, the certificate is signed by an authority Caddy makes on the machine: `pc remote add --ca-file`
takes that authority's, from the file the output `certificate_authority` names. (On AWS it is ACM's, and there is nothing
to add.)

## What it is configured with

One file, the same for every way above. [`config/`](./config) has one for each way of saying who is calling:

| file | who is calling is said by |
| --- | --- |
| [`socket.yaml`](./config/socket.yaml) | this machine's kernel, for its own users |
| [`token.yaml`](./config/token.yaml) | tokens the server made |
| [`oidc.yaml`](./config/oidc.yaml) | your identity provider, and your CI system's |
| [`iap.yaml`](./config/iap.yaml) | a proxy that signs it: Google's, and Cloudflare Access, Pomerium and Teleport alike |
| [`proxy-headers.yaml`](./config/proxy-headers.yaml) | a proxy that does not: oauth2-proxy, Azure's, Tailscale |
| [`mtls.yaml`](./config/mtls.yaml) | client certificates |

`pc server check --config <file>` says whether a server starts with one, and why not. It refuses to serve a
network without asking who is calling.

## Then, on your own machine

```bash
pc remote add farm https://partcad.example.com --workspace robot
pc remote login farm
pc remote use farm                    # in your copy of the workspace: every command there goes to the server
pc remote use farm --cache-only       # or: this machine builds, and downloads what the server has built
```
