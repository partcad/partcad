# PartCAD server

One PartCAD for more than one person or machine: `pc`, the editor extension, the FreeCAD addon and AI agents on your
machine, with the packages, the sandboxes and the caches on another. It is the same service `pc` runs for you locally,
with a gateway in front that asks who is calling.

What is here installs and deploys it. The program is `partcad-server`, in every installation of PartCAD and in the image
`ghcr.io/partcad/partcad`; [`docs/design/server.md`](../docs/design/server.md) is its design.

> **Whoever may change a workspace runs programs on the server**, since a workspace holds CAD scripts. Two teams that must
> not see each other's work are two servers.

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

Its `config:` is the configuration below; [`ci/`](./helm/partcad-server/ci) has values for GKE, EKS and AKS.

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

`partcad-server --check --config <file>` says whether a server starts with one, and why not. It refuses to serve a
network without asking who is calling.

## Then, on your own machine

```bash
pc remote add farm https://partcad.example.com --workspace robot
pc remote login farm
pc remote use farm                    # in your copy of the workspace: every command there goes to the server
```
