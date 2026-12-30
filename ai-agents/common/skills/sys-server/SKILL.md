---
name: sys-server
description: Set up, deploy, secure or use a PartCAD server, which does the work of `pc`, the editor and agents on another machine - `pc server install`, its `server.yaml`, tokens and roles, Docker Compose, the Helm chart, the Terraform modules for Google Cloud, AWS and Azure, and `pc remote` on the client's side. Use for /pc:sys-server or when the user asks to run PartCAD on a server, in a cloud or on Kubernetes, to share one PartCAD in a team, to connect to a server, or why a remote refuses them.
---

# pc:sys-server
A PartCAD server is the daemon of a workspace, for other machines: it has the
packages, the sandboxes and the caches, and clients have it do the work.
`$ARGUMENTS` says what the user wants of one.

## What to ask before, and never to do by yourself

- **Whoever may change a workspace runs programs on the server**, since a
  workspace holds CAD scripts. Say so before anybody but the user can reach one.
  Two teams that must not see each other's work are two servers.
- Everything that makes, changes or removes something outside this checkout --
  `pc server install`, `docker compose up`, `helm install`, `terraform apply` or
  `destroy` -- is run **only after the user has said yes to that very command**.
  Say what it makes and, in a cloud, that it is paid for; show the `terraform
  plan` first.
- **A token is said once, and not to you.** Have the user run what prints one, in
  a terminal of their own, and pipe it: never into this conversation, an
  argument, a file of the repository, a chart's values or a Terraform variable.
- Do not weaken a refusal to get past it. A server that says why it does not
  start, or a chart that is not rendered, is telling the user what would be open.

## 1. Which case it is

- **To use a server there is**: §5, and nothing else here.
- **For one person with another, faster machine**: no server. `pc remote add farm
  ssh://user@host/path/of/workspace`, with PartCAD installed there, and `pc
  --remote farm <command>`.
- **For a team, or for CI**: §2 to §4. A machine with Docker first: everything
  PartCAD can do works there. A cluster only where they run one already: it has
  no Docker, so no KiCad and no plugin with a container of its own.

## 2. The configuration

One file, `server.yaml`, whatever the server runs on: the chart takes it under
`config:`, a Terraform module as `server_config`. The least of it for a network:

```yaml
listen:
  - address: 0.0.0.0:8443
    tls: { certFile: /etc/partcad/tls.crt, keyFile: /etc/partcad/tls.key }
    auth: [oidc]
serverNames: [partcad.example.com]
auth:
  oidc:
    - alias: corp
      issuer: https://id.example.com
      audiences: [partcad]
      clientId: "<a public client, with PKCE>"
      claims: { name: email, groups: groups }
roles:
  administrator: ["group:cad-admins"]
  editor: ["group:engineering"]
  viewer: ["*"]
workspaces:
  list:
    - name: robot
      git: { url: "https://github.com/example/robot.git", ref: main, refresh: 300 }
```

`auth` is what counts as proof: `token`, `oidc`, `proxy.jwt` (a proxy that signs,
such as Google's IAP), `proxy.headers` (one that does not: only with
`trustedProxies`), `mtls`, `peer` (a unix socket). Prefer the identity provider
they have; a token is shared by nature. An issuer that serves everybody -- GitHub
Actions' -- needs `requiredClaims`. Then:

```sh
pc --no-ansi server check --config server.yaml 2>&1
```

which says whether a server starts with it, and why not. A client cannot log in as
a group nobody named in `claims.groups`.

## 3. Where it runs

**This machine or another, as a service** (Linux with systemd, macOS):

```sh
pc server install                 # the user's own
sudo pc server install --system   # the machine's: then /etc/partcad/server.yaml
pc --no-ansi server status 2>&1
```

**Docker Compose**: `server/compose` of PartCAD's repository; `docker compose up
-d`, or with `-f compose.yaml -f compose.caddy.yaml` for a name and a certificate.
It has the machine's Docker socket.

**Kubernetes**: `helm install farm
oci://ghcr.io/partcad/charts/partcad-server --values values.yaml`, with
`hostnames`, `auth`, `config`, and `existingSecret` for the token file. Look at `helm
template` before. The volume is a block device, never NFS.

**A cloud**, by Terraform: `gcp-vm`, `aws-vm`, `azure-vm` (begin with these),
`gcp-gke`, `aws-eks`, `azure-aks` (a cluster they have), `aws-ecs`. Start from
`server/terraform/examples/<module>/main.tf` of the repository:

```hcl
module "partcad" {
  source     = "git::https://github.com/partcad/partcad.git//server/terraform/modules/gcp-vm?ref=<release>"
  project    = "my-project"
  zone       = "europe-west4-a"
  workspaces = [{ name = "robot", git = { url = "https://github.com/example/robot.git" } }]
}
```

`exposure` is `none` unless it is said: the output `tunnel` is the way in, by who the
user is to the cloud. `server/README.md` says of each module whether it was ever
applied to a real account: tell the user when it says *unverified*.

## 4. Tokens, where they are used

The user runs these, not you:

```sh
pc server token add ana --expires 90d         # of a server on this machine; printed once
pc server token add default --file tokens     # a file for a server elsewhere, with a hash in it
```

A cluster or `aws-ecs` is given the file as a secret (`kubectl create secret generic
partcad --from-file=tokens`). A machine of the Terraform modules makes its own, and
the output `token_secret` says where it put it. Every name but `default` needs a
role: `editor: ["token:ana"]`.

## 5. Using one

```sh
pc remote add farm https://partcad.example.com --workspace robot   # --auth oidc for a login in a browser
pc remote login farm                  # the user's to do: it asks for the token, or opens the browser
pc --no-ansi remote status farm 2>&1  # who they are to it, its release, their workspaces and roles
pc remote use farm                    # this copy of the workspace is served by it from now on
```

`pc remote use` is about the checkout it is run in and no other. Where the server
has a cache in a bucket, what this machine does for that checkout reads it too, and
never writes it. That takes the user's own login to that cloud, which is theirs to
do; `pc --no-ansi healthcheck --filters cache` says whether it works.

- `--cache-only`: this machine goes on serving the workspace, edits and all, and
  reads the server's cache. What a checkout somebody designs in should say.
- `--no-cache`: the server serves it, and its cache is left alone.
- `pc remote use --local`: neither, whatever the repository says.
- `--save` with any of them: written into the repository, in `.partcad/config.yaml`,
  for everybody who checks it out. Ask first, and leave the commit to the user. It
  is what somebody setting a repository up for a team wants; the others then need
  only `pc remote login farm`. It holds no credential.

If `pc` says that the repository has a server serve the workspace, tell the user which:
a clone can name one, and they may not know it. `pc remote status` says which file does.

`PC_REMOTE_TOKEN` with `PC_REMOTE` is for CI. In a workspace given to a remote:

- **It reads and writes the server's copy, not this one.** An edit here is there
  only once it is pushed and the server has fetched it: `pc --remote farm server
  workspace sync robot`. `pc --remote local <command>` is this machine, once.
- `pc ide view` and the editor draw here what the server built. A PartCAD older than
  the server on either end says in the log that it cannot: upgrade it, or render.
- A server that cannot be reached is an error, never this machine instead.

| It says | It is |
| --- | --- |
| not logged in, or `401` | no token, an ended one, or one for another audience: `pc remote login` |
| `403`, a role is needed | `roles` does not name them; `pc remote status` says who they are to it |
| `403`, not known by that name | the name in the URL is not in `serverNames` |
| `429` | ten wrong credentials in a minute, from that address: wait, and look at `trustedProxies` behind a load balancer |
| `426` | client and server speak different versions: upgrade the older |
| a method is not found | the server is the older: it is upgraded on its machine, by whoever runs it, and by no client |

## 6. Report

Say what runs where, how it is reached and by whom, who holds which role, what is
left for the user -- the DNS name, a certificate, a login -- and what a cloud will
charge for until it is destroyed.
