# PartCAD Server: design

This is the design record for running PartCAD's JSON-RPC service for more than one process on one machine: as a system
service, on a virtual machine in a cloud, and in a container orchestrator, with or without an identity layer in front
of it. It starts from what the service does today, read and run, and from how comparable products solve the same
problem, and ends in a new top-level directory, `./server`, the daemon's own `--http`, and a
plan. How to *use* any of it is the user documentation's job; this file is for whoever changes it.

Status words, as in [`export-and-render.md`](export-and-render.md): **built** is in the tree this file is in; **decided** is settled
here and not built; **proposed** is written here and not agreed yet; **open** is not decided at all. *Unverified* marks
a claim that could not be confirmed from a primary source. Every limit of a cloud product quoted below was read from
the vendor's documentation on 2026-12-25 and is linked in [section 22](#22-sources); limits move, so read the page
again before relying on one.

Where it stands: **stages 1 to 11b of the roadmap ([section 20](#20-roadmap)) are built**, and with them everything in
sections 4 to 17 that is not marked otherwise; so are **stages 13 to 23**: a daemon that serves a request for each
context at the same time and is the server itself, one process on each machine
([section 5](#5-the-server-one-process)), settings of a workspace's own, the checkout's and its repository's, which is where `pc remote use` writes
([section 10.7](#107-a-workspaces-own-settings)), and a cache in the bucket of any of the three clouds, which every module makes
or takes and a workspace that uses the remote reads ([section 13.2](#132-a-shared-cache)), and a fleet: several
identical machines behind a load balancer that keeps a user on theirs, with a module for each cloud, and more than one
replica of the chart and of the modules that install it ([section 13.1](#131-a-fleet)), and a tutorial for the whole
of it on AWS; and, from the owner's two reviews of that, `daemon.restart`, a stop that tells clients what a restart does, a
warm context for each core, `pc remote use --save`, and a remote used for its cache alone or for all but it. What is written here
and not agreed is marked **proposed** where it is described, and listed as stage 12: `mirror` workspaces, `gcp-cloud-run`, `azure-container-apps`, an Application
Gateway and a certificate that closes port 80 on Azure, a Docker sidecar in the chart, an ALB's browser login, the job
that installs the chart on a kind cluster, and signatures. [Section 21](#21-open-questions) is what is open, for the
owner, with what was assumed.

**What nobody has run**, all of it checked by tests in its place:

- No cloud: no Terraform module was applied to an account, and the scripts that would (`server/tests/live/`) were not run
  ([section 14.4](#144-what-has-not-been-run)). No bucket and no load balancer of a cloud answered either: the cache was read
  and written in stand-ins for the three stores, and a client was kept on its server by a balancer of the tests' own.
- No cluster: the chart was rendered and held to Kubernetes' schemas, and installed nowhere.
- No service manager: the systemd units were held to `systemd-analyze verify`, and launchd was not tried at all.
- No Compose stack: the files were merged by `docker compose config` and never started.
- No identity provider and no identity-aware proxy but the tests' own.
- No editor against a server: the 3D view was shown through one to a stand-in for the editor's port, and the extension's
  own suite was not run against a forwarder. Nor was a window watched as it began a session with what `pc` answered: the
  extension's suite reads that answer and follows its files, and the daemon was spoken to by a stand-in for the window.
- No Windows: the forwarder's named pipe was not served there, and a Ctrl-C, which has to cancel the read of a pipe to be
  seen there, was tried over a stand-in for one.
- No release: the CI job "Server (deployment tooling)" and the chart's publication have not run on GitHub.

## Contents

1. [Goal](#1-goal)
2. [What PartCAD does today](#2-what-partcad-does-today)
3. [How comparable products do it](#3-how-comparable-products-do-it)
4. [The model: one protocol, four tiers](#4-the-model-one-protocol-four-tiers)
5. [The server: one process](#5-the-server-one-process)
6. [Workspaces](#6-workspaces)
7. [Configuration](#7-configuration)
8. [Authentication](#8-authentication)
9. [Authorization and audit](#9-authorization-and-audit)
10. [The client side](#10-the-client-side)
11. [A system service](#11-a-system-service)
12. [The `./server` directory](#12-the-server-directory)
13. [Deployment tooling: what all of it shares](#13-deployment-tooling-what-all-of-it-shares)
14. [GCP, AWS and Azure](#14-gcp-aws-and-azure)
15. [Security](#15-security)
16. [Packaging, CI and release](#16-packaging-ci-and-release)
17. [Documentation](#17-documentation)
18. [Compatibility](#18-compatibility)
19. [Specifications](#19-specifications)
20. [Roadmap](#20-roadmap)
21. [Open questions](#21-open-questions)
22. [Sources](#22-sources)

## 1. Goal

PartCAD's clients -- `pc`, the editor extension, the FreeCAD addon, the MCP server -- are thin: the daemon holds the
warm package graph and the sandboxes CAD scripts run in, and a client need not have a CAD environment at all. The
code says "a daemon can be remote" in a dozen places and is written so that it could be: files cross as bytes, no
newer method takes or returns a path of the daemon's machine, the client signs its own comments. What does not exist
is the remote daemon. A client finds a daemon through a socket in its own state directory and nowhere else; the one
network transport, `--http`, has no authentication, tells every subscriber every event, and is used by nothing.

So in PartCAD:

- **One protocol, wherever the service runs.** A client speaks to a server on another machine exactly what it speaks
  to the daemon on its own: the framed JSON-RPC the socket carries, method for method, attachment for attachment. A
  new daemon method is reachable through a server the day it is added: the server forwards what it does not
  interpret, and one table says which role may call it.
- **Four ways to run it, chosen by where and for whom** -- not four products: the per-workspace daemon a client
  starts (today's), a service the operating system keeps running, a virtual machine, a container in an orchestrator.
- **No network listener without authentication.** Reaching the service is running code in its sandbox. What
  authenticates is chosen by the deployment -- a token, an identity provider's tokens, an identity-aware proxy in
  front, client certificates, or SSH and no listener at all -- and the server refuses to start in a state where
  nothing does.
- **Identity is the deployment's, not PartCAD's.** PartCAD keeps no user database, issues no passwords and is no
  authorization server. It verifies what an identity provider or a proxy asserts, maps it to one of three roles, and
  writes down who called what.
- **Deployment is tooling in this repository**, under `./server`: service units, a Compose file, a Helm chart and
  Terraform modules for GCP, AWS and Azure, each rendering the same server configuration and each taking the same
  variables for the things every deployment decides -- size, storage, network exposure, authentication.
- **A client keeps working the way it did.** The editor extension and the FreeCAD addon connect to the endpoint
  `pc daemon start` prints, as they do now; when the workspace is served remotely that endpoint is a local forwarder,
  and nothing about servers is reimplemented in TypeScript or in FreeCAD's Python.

What this is not: a multi-tenant hosting platform. One server is one trust domain
([section 9.3](#93-one-server-one-trust-domain)), and the answer to "two teams that must not see each other's work"
is two deployments, which is what the tooling makes cheap.

## 2. What PartCAD does today

Read from the sources at 0.10.142.

**The daemon.** `partcad-json-rpc` with no channel option ensures a daemon for the workspace it was run in and prints
its endpoint: an AF_UNIX socket at `<state dir>/workspaces/<uid>/<hash>/socket`, a named pipe on Windows. A daemon
belongs to one user, one internal state directory and one workspace (`partcad_utils.workspace`). It serves one
request at a time from one thread, connections taking turns (`transport/dispatch.py`); each connection has a reader
and a writer of its own; `$/cancelRequest` is honoured; a newer section cut supersedes an older one of the same
connection (`core/lanes.py`); a connection states its own log level and how its log is drawn (`log.mode`), and
which editor window's Digital Thread its shows go to (`viewer.port`, #1150). A client
asks the kernel who answered on the socket before it sends anything (`peer_problem`). The daemon restarts when
`~/.partcad/config.yaml` changes.

**The other channels.** `--stdio` serves one connection on standard input and output, with the same framing.
`--http [ADDR]` serves `POST /rpc` and a Server-Sent Events stream at `GET /events` with aiohttp
(`transport/http.py`). It differs from the socket in four ways that matter here:

| | socket, pipe, stdio | `--http` |
| --- | --- | --- |
| who may connect | this user (`peer_problem`), or the parent process | anyone who can reach the address; `--http 0.0.0.0:9000` is accepted |
| requests | one at a time | dispatched concurrently, against a session that is not safe to use from two threads |
| events | to the connection whose request made them | every event to every subscriber of `GET /events` |
| files | attachments (raw bytes after the message) | base64 |

No client uses it: `partcad_client.client.connect()` knows the socket, the pipe and stdio.

**What a client sends.** `context.create` carries the workspace as a `file://` URL and a copy of the client's whole
configuration under `userConfig` (`OPTION_KEYS` and `SECTION_PATHS` in `partcad_utils/user_config.py`): among it
`internalStateDir`, `pythonSandbox`, `useDocker*`, `cacheS3*`, `remoteSandboxToken` and `git.auth`. The daemon builds
the context from that copy rather than from its own configuration, and replaces only the state directory with its own
(`_own_state_dir`), warning that it "was reached some other way". Between a client and a daemon of the same user on
the same machine that is right. Between a client and a server it is the client choosing the server's sandbox and
handing it credentials.

**Paths.** Newer methods take and return no path of the daemon's machine (specification 20 of
`export-and-render.md`): `render.inline`, `cae.export`, `qual.sim.export` and `cam.route` with `inline` answer with
bytes. Older ones take absolute paths the client resolved -- `add`, `import`, `convert` -- which
`Project._validate_path` holds to the package. `adhoc.*` and `inspect.file` take paths outside any package. Commands
that write into the package -- `design.render`, `add.*`, `copy.object`, `ops.rev.new` -- write on the daemon's
machine.

**A second service.** `partcad-service-remote-docker` runs containers for clients elsewhere
(`remote_docker_service.py`). It binds loopback by default and **refuses to start** on any other address without a
token, which every request must then carry as `Authorization: Bearer`, compared with `hmac.compare_digest`. That
rule -- refused at start-up rather than warned about -- is the precedent section 8 generalises.

**The image.** `ghcr.io/partcad/partcad` is PartCAD itself: the wheel, micromamba, OpenSCAD, `tini`, and an
entrypoint that runs PartCAD as the owner of the working directory. Without a Docker socket every CAD script runs in
a conda sandbox inside the container; with one, in sibling containers in `upload` mode. It is what a server in a
container runs from ([section 12](#12-the-server-directory)).

**What is missing**, then: a network transport with the socket's semantics; authentication; a rule for what a remote
client's configuration may set; a way for one process to serve several workspaces to several people at once; a way
for a workspace to exist on a machine nobody is logged in to; a client that can be pointed at any of it; and anything
at all that installs or deploys it.

## 3. How comparable products do it

Fourteen products were read for how one program goes from a daemon on a developer's machine to a server a team
shares, twenty for what deployment tooling an open-source server ships, and the three clouds' own documentation for
what a long-running, stateful, streaming service can and cannot do on each. The sources are in
[section 22](#22-sources); what follows is what bears on a decision.

### 3.1 Local daemon to remote server

| product | local default | going remote | built-in authentication | client chooses a server by |
| --- | --- | --- | --- | --- |
| Docker Engine | `unix:///var/run/docker.sock`, root or the `docker` group | `-H tcp://`, repeatable | mutual TLS; authorization by plugin | `docker context`, `DOCKER_HOST`, and `ssh://` contexts that need no listener |
| BuildKit | `/run/buildkit/buildkitd.sock` | `--addr tcp://` | mutual TLS | `buildctl --addr`, `BUILDKIT_HOST`; `kube-pod://` reuses Kubernetes RBAC |
| Ollama | `127.0.0.1:11434` | `OLLAMA_HOST=0.0.0.0` | none; "use a proxy" | `OLLAMA_HOST` |
| code-server | `127.0.0.1:8080`, generated password | config file | password; SSO delegated to oauth2-proxy, Pomerium, Cloudflare Access | a URL; SSH port forwarding is "highly recommended" |
| Coder | `127.0.0.1:3000` | `--http-address` | password, GitHub, OIDC; trusted proxy headers | `coder login <url>`, token in the keyring or a file |
| Jupyter Server | `localhost:8888`, generated token | `ServerApp.ip` | token, password; pluggable identity provider | a URL and `Authorization: token` |
| JupyterHub | hub + proxy + a server per user | -- | PAM, OAuth, OIDC through authenticators | a URL |
| bazel-remote | `--http_address`, also `unix://` | the same flag | htpasswd, mutual TLS; reads may be left open | Bazel's `--remote_cache` |
| BuildBuddy | -- | -- | API keys with roles; OIDC in the enterprise edition | a header in `.bazelrc` |
| Buildbarn | per listener | per listener | a policy per listener: peer credentials on a socket, TLS certificates or JWT on TCP | -- |
| VS Code Remote | a server on the host | SSH, or an outbound tunnel | SSH's; a GitHub or Microsoft account for tunnels | a host name |
| Model Context Protocol | stdio | Streamable HTTP | OAuth 2.1 resource server (RFC 9728, RFC 8707) | a URL |
| Zoo, Onshape, Autodesk APS | -- | hosted only | bearer tokens; signed requests; OAuth | an API token |

Eight things recur in the ones that have aged well:

1. **One program, and the listen address says the mode** -- `unix://`, `tcp://`, `fd://` (Docker, BuildKit,
   bazel-remote). Not a second program for "server mode".
2. **Loopback or a socket by default; a credential generated on first run** and stored `0600` or printed once
   (Jupyter's token, code-server's password, Coder's setup token).
3. **Named remotes on the client**, with a flag and an environment variable over them (Docker contexts,
   `coder login`).
4. **Tunnelling the local protocol instead of building authentication**: Docker's `ssh://` runs
   `docker system dial-stdio` on the host; BuildKit's `kube-pod://` is `kubectl exec`; VS Code Remote is SSH. PartCAD
   has `--stdio` already.
5. **A policy per listener** (Buildbarn): peer credentials on the socket, something stronger on TCP, in one
   configuration. `peer_problem` is already the socket half.
6. **The team product verifies identity itself; the single-user one delegates it to a proxy** (Coder and JupyterHub
   against code-server and Ollama). A server that wants both has to do both.
7. **A process per user or per project behind one front door** when the server runs code people wrote (JupyterHub's
   hub and spawners, code-server's "one VM per user").
8. **A version in every exchange, and an error that lists what is supported** (Docker's versioned paths with a
   minimum and a maximum; MCP's `supported` list).

And five that went wrong, each more than once:

1. **A plain TCP port with no authentication is found and used within hours.** Docker's 2375 is mined on
   continuously; Ollama had over a thousand exposed instances when CVE-2024-37032 was published; open Jupyter servers
   were hit by ransomware. None of the three refuses to start that way. `partcad-service-remote-docker` does.
2. **A loopback HTTP port is reachable from a web page** by DNS rebinding: Ollama (CVE-2024-28224), the MCP Python SDK
   before 1.23.0 (CVE-2025-66416), MCP Inspector (CVE-2025-49596, remote code execution). The defence is to check
   `Origin` and `Host` on loopback too. PartCAD's `--http` does neither.
3. **A token in a URL leaks** into logs, history and shared links. JupyterHub turned `?token=` off by default in 5.0;
   MCP forbids it.
4. **A shared process is not isolation.** JupyterHub calls itself "not suitable for untrusted users in its default
   configuration"; its local spawner enforces no limits.
5. **A sandbox that can reach the control port** (BuildKit's warning about executor containers). A CAD script in a
   sandbox must not be able to call the server that started it as somebody else.

One thing was a surprise. The current MCP revision (2026-07-28) removed its session id, its handshake and its
long-lived `GET` stream: each request is one `POST` answered by JSON or by a stream scoped to that request. PartCAD's
`POST /rpc` with `GET /events` is the shape MCP deprecated. [Section 5.3](#53-the-wire) says why the server here uses
neither.

### 3.2 Deployment tooling

Twelve projects' repositories and CI were read for what they ship and how they keep it working.

| project | what it ships | where | checked in CI by | published as |
| --- | --- | --- | --- | --- |
| Langfuse | Compose; a Helm chart; Terraform per cloud that makes a cluster and installs the chart | separate repositories | `fmt`, `validate` on the oldest and newest Terraform, weekly; `terraform test` with mocked providers (Azure); `helm lint`, helm-unittest | chart on GHCR as OCI; Terraform by git ref |
| Atlantis | Compose, Kustomize; a chart; a Fargate module; a Compute Engine module | separate repositories | `ct lint` and `ct install` on kind; tflint, checkov, terraform-docs | chart repository and OCI; Terraform Registry |
| Vault | a chart; VM modules for AWS and GCP | separate repositories | bats, kind | own chart repository. The VM modules were last changed in January 2023 and are deprecated |
| Coder | `install.sh`, Compose, three charts, marketplace images | the main repository | `helm lint --strict`, template tests | Artifact Hub, marketplaces |
| n8n | a chart, CloudFormation for Fargate, three Compose variants, raw manifests | one hosting repository | `ct lint`, helm-unittest, kubeconform, kind, trivy | chart on GHCR as OCI |
| MLflow | a chart, Compose | the main repository | `helm lint`, `helm template`, kind | chart on GHCR as OCI |
| JupyterHub | a chart (Zero to JupyterHub); a script pasted into a VM's user data (The Littlest JupyterHub) | separate repositories | `helm lint --strict`, a values schema, k3s | own chart repository; PyPI |
| Windmill, Temporal, Prefect, BuildBuddy, Dagster | a chart; Windmill also Compose and an Azure Marketplace template | mixed | `ct lint`, kind | chart repositories |
| Sourcegraph | Kustomize, Compose, Terraform for AWS | three repositories | -- | git tags; the AWS one was last changed in April 2024 |

What the ones still maintained have in common:

- **Three tiers, in the order people adopt them**: a Compose file for one machine, one Helm chart, and thin
  Terraform per cloud that creates the cloud's resources and then runs that same image or chart. Nobody keeps
  Bicep, CDK, Pulumi and Terraform side by side.
- **The chart is the product.** Hand-written modules that build whole clusters of VMs are what rotted (Vault's,
  Sourcegraph's).
- **The same variables everywhere**: a name, a domain and its certificate, a network to use or to create, a size, the
  version, a map of extra environment, how it is exposed and to which addresses, and switches.
- **A schema for the chart's values**, and example values CI renders.
- **CI without cloud credentials**: `fmt` and `validate` across Terraform versions, tflint, a configuration scanner,
  `helm lint --strict`, kubeconform, the chart installed on kind. Applying to a real cloud is rare.
- **`terraform test` with `mock_provider`** (Terraform 1.7, OpenTofu 1.8) is replacing Terratest for assertions about
  a plan, and one `*.tftest.hcl` suite runs under both tools.
- **Charts go to GHCR as OCI artifacts.** The Terraform Registry needs a repository of its own per module, named
  `terraform-<provider>-<name>`, which is why modules kept beside the product are used by git ref.
- **The VM path is a script, not an image**: cloud-init that installs Docker and runs the container.

Terraform has been under the Business Source License since 1.6 and OpenTofu is under MPL 2.0 (*unverified* from the
licence files; read from secondary sources). A module is its author's own code under its author's licence either way,
and the projects read ship one set of modules for both.

### 3.3 What each cloud can and cannot do

PartCAD's server is a long-running process with a large directory of its own -- git checkouts, sandbox
environments of two to three gigabytes, caches -- that holds connections open for as long as a build takes and runs
code other people wrote. That rules out more than it leaves.

| | fits | why, or why not |
| --- | --- | --- |
| **GCP** Compute Engine VM | yes | a real disk and a Docker daemon. The container startup agent (`create-with-container`) was shut down on 2026-07-31; a startup script runs Docker instead. |
| GKE | yes | a StatefulSet and a persistent disk. Autopilot refuses privileged containers; GKE Sandbox (gVisor) is a runtime class. IAP attaches to a Gateway with a `GCPBackendPolicy`. |
| Cloud Run | with caveats | a request -- a WebSocket included -- lasts 60 minutes at most. The writable file system is memory. A Cloud Storage mount is not POSIX; an NFS mount has no locks and needs root to write. No Docker. |
| External Application Load Balancer | yes, configured | the backend service timeout is 30 s by default and bounds a streamed response for its *whole* life, however much it sends; it has to be raised. |
| **AWS** EC2 instance | yes | user data is limited to 16 KB, so it stays small. |
| ECS on Fargate | with caveats | no privileged containers, so no Docker sandbox; 20 GiB of ephemeral storage, 200 at most; EFS for what has to last; a stop timeout of 120 s at most. |
| EKS | yes | a StatefulSet and EBS. Auto Mode replaces every node within 21 days, so the one pod moves at least that often. |
| Application Load Balancer | yes, configured | the idle timeout is 60 s by default and 4,000 s at most. `authenticate-oidc` is a browser redirect with a cookie; `jwt-validation` checks a bearer token and forwards it. |
| App Runner, API Gateway | no | a request ends after 120 s and 30 s; App Runner takes no new customers. |
| **Azure** VM | yes | -- |
| AKS | yes | a StatefulSet and Azure Disk. Pod Sandboxing (Kata) is a runtime class on Azure Linux nodes. The managed NGINX ingress is patched only until November 2026; Gateway API or Application Gateway for Containers after that. |
| Container Apps | with caveats | "Request time out is 240 seconds"; whether a connection that keeps sending outlives that is *unverified*. One to eight gibibytes of ephemeral storage, so the state is on Azure Files. No privileged containers. |
| Application Gateway v2 | yes | a request may last up to 24 hours to a private backend. |
| App Service, Container Instances, Front Door | no | 230 to 240 s per request; no privileged operations; a 240 s limit on any pause. |

Running a sandbox in a container of its own needs a Docker daemon, and a managed platform that refuses privileged
containers has none: Fargate, Cloud Run, Container Apps and GKE Autopilot run CAD scripts in a conda sandbox inside
the server's own container, and only a VM, or a cluster whose nodes allow it, gives the `docker` sandbox. What
isolates one pod from the node on a managed cluster is a runtime class -- gVisor on GKE, Kata on AKS, Nitro Sandboxes
on EKS -- which the chart takes as a value.

### 3.4 Authentication layers

**A layer in front.** What each puts on the request, and what the server behind it has to check:

| layer | the server receives | signed | to trust it, verify |
| --- | --- | --- | --- |
| GCP Identity-Aware Proxy | `x-goog-iap-jwt-assertion` | ES256, keys at `https://www.gstatic.com/iap/verify/public_key-jwk` | issuer `https://cloud.google.com/iap`, and the audience of this backend exactly |
| AWS ALB `authenticate-oidc` | `x-amzn-oidc-data` | ES256, a key per `kid` at `public-keys.auth.elb.<region>.amazonaws.com` | the signature, and that `signer` is this load balancer's ARN |
| AWS ALB `jwt-validation` | the caller's own `Authorization: Bearer`, forwarded as it came | by the identity provider (RS256 only) | as any OIDC token |
| Azure built-in authentication | `X-MS-CLIENT-PRINCIPAL` and the caller's bearer | **the header is not signed** | that nothing but the platform's ingress can reach the app; or the bearer itself |
| oauth2-proxy | `X-Forwarded-User`, `X-Forwarded-Email`, `X-Forwarded-Groups` | **not signed** | the network path |
| Pomerium, Cloudflare Access, Teleport | a JWT in a header of their own | yes, keys at a URL of theirs | issuer and audience |
| Tailscale Serve | `Tailscale-User-Login` | **not signed** | that the service listens on loopback only |

Two things follow. An unsigned header is worth exactly the network path it arrived by, so a mode that trusts one has
to be told which peers may send it and has to refuse to start otherwise. And a signed one still needs its audience
or signer checked: the signature alone is valid for every other customer of the same proxy.

**The browser problem.** IAP, ALB `authenticate-oidc`, Azure's built-in authentication and oauth2-proxy are built to
send a browser to a login page. None of PartCAD's clients is a browser. Each of them has a second door for a caller
with a token -- IAP accepts an identity token as `Authorization: Bearer` (or `Proxy-Authorization`), the ALB has
`jwt-validation`, Azure validates an Entra access token in the standard header, oauth2-proxy has
`--skip-jwt-bearer-tokens` -- and that door is the only one PartCAD uses. What a deployment configures is that an
unauthenticated request gets `401`, not a redirect.

**In the server itself.** The Kubernetes API server, Vault, Envoy, Grafana and MinIO all verify a JWT the same way:
keys discovered from the issuer and cached, an explicit list of algorithms, the audience required, a minute of
clock skew, and claims mapped to a name and groups. Kubernetes' structured configuration takes a *list* of issuers,
which is how a CI system's tokens -- GitHub Actions' `https://token.actions.githubusercontent.com`, GitLab's
`id_tokens` -- are trusted beside people's.

**How a command line logs in.** `gh`, `gcloud`, `az`, `aws sso` and `argocd` converge on the authorization code flow
with PKCE and a redirect to a loopback port (RFC 8252), with the device grant (RFC 8628) as the fallback for a
machine with no browser -- and Microsoft recommends blocking the device grant by policy, so it cannot be the default.
`kubectl` adds the pattern that keeps a client out of every cloud's SDK: an **exec credential plugin**, a command
the client runs that prints a token and when it expires.

**In Python.** PyJWT with `cryptography` (which the wheel already carries, through the MCP SDK): `PyJWKClient`
caches a key set and refetches on an unknown `kid`. python-jose is to be avoided (CVE-2024-33663, CVE-2024-33664),
and `authlib.jose` is deprecated in favour of joserfc. Client certificates need nothing but the standard library's
`ssl`.

### 3.5 More than one server, and a cache they share

Read for [sections 13.1](#131-a-fleet) and [13.2](#132-a-shared-cache).

**Scaling out with state on a node.**

| product | how a user reaches their state |
| --- | --- |
| Coder | replicas behind a plain load balancer, which relay to each other; no stickiness |
| JupyterHub | a proxy of its own, which the hub programs to send each user to their own server |
| CloudBees CI, active/active | a load balancer that "must support sticky sessions", and a home directory every replica shares |
| GitLab Runner | machines that are thrown away, and a cache in an object store they all read |
| BuildKit | a Deployment for "random load balancing with registry-side cache", or a StatefulSet where the client picks the pod by a consistent hash |

**Who writes a shared cache.** Every build tool with one says the same thing in its own words. Bazel: "Take care in
who has the ability to write to the remote cache. You may want only your CI system to be able to write". Gradle's
remote cache has pushing off by default, and "the recommended use case ... is that your continuous integration server
populates it from clean builds while developers only load from it". sccache on Cloud Storage "will be read-only" by
default. Nx names the risk -- "the main risk is cache poisoning" -- and cites CVE-2025-36852, an untrusted pull
request writing an artifact that a trusted build then restores. Turborepo offers the other answer: artifacts signed
with a key the readers hold.

## 4. The model: one protocol, four tiers

| tier | who starts it | listens on | who can reach it | built from |
| --- | --- | --- | --- | --- |
| 0. **Daemon** | a client, on demand | a socket in the user's state directory | that user, on that machine | today's code, unchanged |
| 1. **Service** | the operating system: systemd, launchd, Task Scheduler | a socket, loopback, or the network | whoever the configuration admits | `partcad-json-rpc --http`, installed by `pc server install` |
| 2. **Virtual machine** | the cloud, from a Terraform module | the network, or nothing at all (SSH) | the same, usually through the cloud's identity layer | tier 1 plus a disk, an identity and a firewall |
| 3. **Orchestrated container** | Kubernetes, Cloud Run, ECS, Container Apps | the pod's or the task's port | the same | the PartCAD image running the same, plus a volume |

Tier 0 is what `pc` does when nobody configured anything, and stays that way: no server is ever required. Tiers 1 to 3
are one program, the daemon's own `--http`, under one configuration file; they differ in who keeps it running and what
stands in front of it. It is one process on each machine ([section 5.1](#51-one-process)). Tiers 2 and 3 are to be more than one machine or one pod: a **fleet** of
identical ones behind a load balancer that sends each user back to the one that served them last
([section 13.1](#131-a-fleet)).

There is a fifth way that is none of these and costs nothing to build but a URL scheme: **SSH**. A client pointed at
`ssh://host/path` runs `partcad-json-rpc --stdio` on the host through `ssh`, in that directory, and speaks to it over
the pipe -- Docker's `ssh://` contexts exactly. No listener, no token, no certificate; whoever may log in may use it,
and every cloud has a way to make that an identity decision (IAP TCP forwarding, Session Manager, Bastion with Entra
login). It is what tier 2 offers when asked for no public address.

## 5. The server: one process

### 5.1 One process

`partcad-json-rpc --http` is the server: it listens, authenticates, decides which workspace a connection is for and
whether its caller may have it, and serves the workspace itself, on a context of its own that stays warm between
connections. It serves every workspace of the machine, and several requests at once -- one for each context, and never
two on one ([section 5.6](#56-side-by-side)).

```
            https / wss            ┌───────────── partcad-json-rpc --http ─────────────┐
 client ───────────────────▶       │  authenticates,       context of workspace A ──▶  │ sandboxes,
 client ───────────────────▶       │  authorizes, audits   context of workspace B ──▶  │ one budget of them
                                   └───────────────────────────────────────────────────┘
```

It was first built as two programs and many processes: a gateway, `partcad-server`, that imported no `partcad`, and
behind it a daemon for each workspace, JupyterHub's shape with the unit being the workspace. **PartCAD's owner decided
otherwise**, and stages 13 and 14 changed it, for this reason: a daemon takes the whole machine. It gives itself a
sandbox process for each core (`sandbox_lock.process_slots`) and a thread pool to match
(`sync_threads.threadpool_manager`), each once for the process. A daemon per workspace is that many claims on the same
cores, and a machine with five workspaces in use could run five times the sandboxes it has cores for. The budget is the
process's, so there is one process. And a deployment of more than one machine ([section 13.1](#131-a-fleet)) is then as
plain as it can be: every machine runs one command, and a daemon on a laptop is the same program in its smallest
configuration.

| | what it is | verdict |
| --- | --- | --- |
| two programs, a process per workspace | as it was first built | every worker sized itself to all the cores; two names, two packages |
| one program, a process per workspace | the front starts a worker of itself for each workspace | one name, and the same cores claimed many times over |
| **one process** | the daemon authenticates, and serves every workspace on threads of its own | **chosen** |

**What came with it.**

- **A connection carries what a worker process was started with.** Who is calling, their role, the workspace, and the
  policy that confines them ([section 7.2](#72-what-a-remote-client-may-set)) are the connection's, set when it is
  opened and read at every request. A frame is read once, by the process that serves it.
- **A workspace has one turn.** On a user's own machine requests take turns by context, and a workspace's nested packages
  can each be one. On a server whoever may use a workspace shares its files, so everything asked of a workspace waits in
  the one turn, and so does moving a clone to its ref. A context's id is worked out from its root, which anybody can do;
  one that is another workspace's is `Unknown context`, as one that does not exist is.
- **The listeners have a thread of their own**, and no request is served on it: `/healthz` and `/readyz` are
  answered, and a new connection is authenticated, while every other thread is building.
- **`limits.contexts` stay warm**: with nothing said, one for each core of the machine and never fewer than 16, by
  PartCAD's owner's decision -- a core as PartCAD counts them (`user_config.cpu_cores`: a hardware thread, where a
  processor has two to a core). The one used longest ago is dropped first, once nothing is
  being asked of it, and is made again when somebody asks. This is what became of `workers.max` and
  `workers.idleTimeout`, which are gone from the configuration with the processes they were about.
- **Nobody stops it from afar.** `daemon.stop` and `daemon.settings` are an administrator's methods and were a worker's to
  answer; of the one process of a machine they would stop everybody, so a connection from elsewhere is told that a
  server is stopped where it runs.
- **An administrator restarts it from afar** (`daemon.restart`, [section 5.5](#55-stopping)): it ends as it does for
  `SIGTERM`, tells everybody connected why, and is started again by whatever keeps it running.
- **Nothing of a client's is imported**: `partcad_service_json_rpc` does not import `partcad_client`.

A daemon on a user's own machine is still one for each workspace, found where it always was. One daemon for all of a
user's workspaces is in [section 21](#21-open-questions). A server has a state directory to itself
(`<state dir>/server/lock`): two of them on one machine would each size themselves to all of it. It runs on Linux and
macOS, being told who is calling by a unix socket, and on Windows it says so and exits.

**What it gives up**, so that nobody finds out later:

- **A crash is everybody's.** A worker that died took one workspace's requests with it; this process takes the
  machine's. The service manager starts it again and clients reconnect. What can crash it is less than it sounds: CAD
  kernels run in sandbox processes.
- **The process that reads credentials loads packages.** A gateway that imported no `partcad` was a small thing to
  audit. Now a package's templates are rendered in the process that holds the tokens' hashes and the server's own git
  credentials. It was never a boundary between people -- a worker ran as the same user, with the same files
  ([section 9.3](#93-one-server-one-trust-domain)) -- and it was one less thing to reason about.
- **One process's memory.** Every warm context is in it, and Python gives little of it back when one is dropped.
- **A change of the user's own configuration takes a restart.** A daemon starts itself again when
  `~/.partcad/config.yaml` changes; a server does not, since that would cut everybody's connections for a file somebody
  is still editing, and says in its log that one is needed.

### 5.2 Listeners and endpoints

`listen` is a list. Each entry is an address -- `unix:/run/partcad/server.sock`, `127.0.0.1:8017`, `0.0.0.0:8443` --
with the authentication it accepts ([section 8](#8-authentication)); 8017 stays the default port. A second,
separate listener serves diagnostics (`diagnostics.listen`, `127.0.0.1:8018` by default where the server has a TCP
listener at all and nowhere otherwise, never the network unless said, `null` for none): `/metrics` in Prometheus's text
format, which counts and names nobody. Health is on the main listener, because that is where a load balancer
looks.

| endpoint | authenticated | what it is |
| --- | --- | --- |
| `GET /healthz` | no | the process is up. Says nothing else. |
| `GET /readyz` | no | the configuration loaded, the state directory is writable, and it is not stopping: `503` while draining. |
| `GET /v1/info` | no | the server's version, the protocol versions it speaks, and what a client needs in order to log in: each authentication type it accepts and, for OIDC, the issuer, the client id and the scopes. Nothing about workspaces. |
| `GET /.well-known/oauth-protected-resource` | no | RFC 9728 metadata, when OIDC is configured. |
| `GET /v1/connect/<workspace>` | yes | a WebSocket carrying the framed protocol, for that workspace. |
| `GET /v1/connect` | yes | the same with no workspace: the server's own methods only. |
| `POST /v1/rpc/<workspace>` | yes | one JSON-RPC request, one JSON answer, files as base64. For `curl` and a CI step; no events. |

A `401` carries `WWW-Authenticate: Bearer resource_metadata="..."` when OIDC is configured, as RFC 9728 and MCP ask.
A credential is read from the `Authorization` header or from a proxy's header and **never from the query string**. A
request that carries an `Origin` header is refused with `403` unless the origin is listed under `allowedOrigins`,
which is empty by default: no client of PartCAD is a web page, and this is what closes DNS rebinding. `Host` is held
to the names the server is known by (`serverNames`, plus loopback names on a loopback listener), except for the two
health endpoints, which a load balancer asks for by an address, and on a unix socket, which no name leads to. So a
listener on a network needs `serverNames`, and without them the server does not start: nothing could be served.

A caller is told as little as it can be. A `401` does not say what was wrong with the credential, which is in the
server's log, and a workspace that is not there and one the caller may not use are the same `404`.

### 5.3 The wire

A connection to `/v1/connect/<workspace>` is upgraded to a WebSocket, and from then on it is a **byte stream carrying
exactly what the socket carries**: `Content-Length` frames, `Attachment-Lengths`, `Accept-Attachments`, `log.mode`,
`$/cancelRequest`, events before answers. Binary messages, of any size; where one frame ends and the next begins is
the framing's business, not the WebSocket's. The upgrade's response says what the client has to know before the
first frame, in headers: `PartCAD-Workspace-Root` (the workspace's root on the server, percent-encoded, for
[section 10.3](#103-paths)), `PartCAD-Server-Version` and `PartCAD-Protocol`.

Why a tunnel, and not the request-scoped streams MCP moved to, or `POST /rpc` with `GET /events`:

- **The protocol is connection-shaped.** A level, a drawing mode, a lane and a set of cancellable requests all belong
  to a connection, and the daemon cancels a connection's requests when it goes. Mapped onto independent `POST`s each
  of those needs a session id invented for it -- which is what MCP just removed, for the reason that a session id
  becomes a credential.
- **Every client already has a reader and a writer for this stream**: `partcad_utils.framing` in Python,
  `ide/vscode/src/common/framing.ts`, the FreeCAD addon's copy. Over a tunnel they are used as they are.
- **Nothing in between needs to understand it.** WebSockets pass every load balancer and identity-aware proxy in
  section 14, with the bearer on the upgrade request.

What it costs is that a connection is as long-lived as the work, and an idle timeout in between cuts it
([section 14](#14-gcp-aws-and-azure) has each product's). The server sends a WebSocket ping every 20 seconds, which
counts as traffic for every one of them, and does not wait for the answer: a client behind a slow line answers late
whenever a file is on its way to it, and is not to be dropped for that. A limit on a connection's *total* lifetime -- Cloud Run's request timeout --
is a limit on the longest request that deployment can serve, and is said in its module's documentation.

`POST /v1/rpc/<workspace>` exists for the caller with nothing but an HTTP client. It is a connection for the one
request: its events are discarded, and its response is the answer, as JSON.

### 5.4 What is done with a frame

Each frame a client sends is held to one spelling: the socket's own reader is lenient -- blank lines before a header, a
bare newline, the last of two lengths -- and what stands in front of a server may read any of those otherwise, so what
is not written the way every client writes it ends the tunnel (`1002`). A batch, and anything that is not a request, is
answered `-32600`. Its method is looked up in the access table ([section 9.2](#92-what-a-role-may-call)) with the role
the caller has at that moment; a call the role does not include is answered `-32005` (`FORBIDDEN`; `-32004` is
`partcad_utils.staging`'s "build these first", which a client answers by asking again), and is never handed to anything
that would serve it. A method in the `server.` namespace is the server's own
([section 6.4](#64-the-servers-own-methods)), and is answered beside whatever is being served. Anything else is
submitted, as a socket's request is, and what a remote client may configure is enforced where the configuration is read
([section 7.2](#72-what-a-remote-client-may-set)).

A client's frame is bounded by `limits.maxRequestSize` (16 MiB; no request carries a file today). An answer is written
in pieces, an attachment that is a file read as it goes, and the audit record of its request is made from it
as it is sent. A client that stops reading is dropped by the connection's writer, as it is on the socket.

### 5.5 Stopping

`SIGTERM` drains: `/readyz` turns `503`, no new connection is taken, open ones are given `shutdown.grace` (30 s by
default, and what a deployment's stop timeout is set from) to finish their requests, and are then closed. What is still
running is cancelled, its sandboxes stopped with it; and then the process goes, whatever some thread of it is waiting for.

**Nothing takes longer than the grace and 15 s** (`server.STOP_SECONDS`). Those are one bound for all that is left to do,
at once: what was cancelled ends, whoever is still being sent something is, the listeners and the clones are let go of.
A server with nothing left running goes at once. One that has something it cannot stop takes all of it: PartCAD stops a
cut, a file being written, a simulation (`interruption.interruptible`), and has no way yet to stop a part's own script,
whose sandbox goes when the process has, with the unit or the container. Whoever keeps a server running gives it more
than that before it is killed -- 30 s beyond the grace from the units, Compose, the machines' container, a pod and Fargate, and a
minute or more from the groups of machines -- and a client of one that restarts looks for another for the grace and a
minute, which has room for the 15 s, the ten at most until it is started again, and the time it takes to listen. A test
holds each of them to it. On Google Cloud nobody is told how long a group's server needs: its load balancer has given what
runs `drain_seconds` before the machine is shut down.

**A stop says what a restart says.** **Decided** by PartCAD's owner, and built as stage 23. `SIGTERM` is how a
machine leaves a fleet and how every upgrade replaces one. So
a server that is stopped tells every connection what one that is restarted tells it, answers what it did not finish
the same way, and a client does the same with it: forgets that remote's cookies, connects again, and asks once more
what writes nothing. There is one way a server ends (`Gateway.drain`), and all that tells the two apart is the exit
status, by which whatever keeps it running starts it again or does not. A server that was the only one and is not coming back is found out by waiting -- the grace it
said and a minute -- and then the command says that nothing answers there.

**`daemon.restart`.** Decided by PartCAD's owner, and built as stage 22. A server is one process for everybody, so stopping
it from afar stays refused; what an administrator can ask from afar is that it end *well* and come back.
`daemon.restart` is a method of the server's administrator -- the role on the server, not on a workspace -- and is
answered at once, in nobody's turn, on a connection to any workspace or to none. Then, in this order:

1. The caller is answered with the machine it reached (`node`) and how long the others are given (`seconds`), and the
   audit log has the line.
2. `/readyz` is `503`, so a balancer sends nobody new, and a request that arrives from now on is answered with the
   error `RESTARTING` (`-32006`, `partcad_utils.server_protocol`).
3. **Every connection is told, whoever's it is**: the event `server.restarting`, with the machine, the seconds that
   are left and `retry: true`.
4. What waits for its turn is answered `RESTARTING` **at once**: its turn comes only when what runs has ended, there is
   another server to ask, and a fleet gives what runs up to an hour. What is running has `shutdown.grace` to finish and
   is answered as usual, and `RESTARTING` where it has not.
5. Each tunnel is closed with the WebSocket code `1012`, "service restart", once nothing is owed on it -- one nobody is
   waiting on, at once -- and all of them when the time is up; and the process ends, **with the status 75**
   (`command.RESTART_EXIT_STATUS`).
6. Whatever keeps the server running starts it again. The status is not nought because the units `pc server install`
   writes, and launchd's, restart on a failure alone and would leave down a server that ended well; systemd's say the
   status besides (`RestartForceExitStatus`). The Terraform machines' unit, Compose, the chart and ECS start it again
   whatever it ends with. A test goes through all of them. A server somebody started in a terminal is not started
   again, which the documentation says where it describes the command.

A client that is told so **asks another server** (`partcad_client.remote.line`). Nothing more is asked of the one that is
leaving, and what it finishes in its time is read; the first request it does not take has the client connect again. It
forgets the cookies of that remote, which would lead it back, connects as somebody new -- a balancer answers with another
machine, or for a minute or two with the same one, which refuses and is asked again; a single server answers once it is
back -- for as long as the grace it was told and a minute, and asks again what was not answered: once, and only what
writes nothing (a viewer's request, as `server_policy` has it for its parameters). Before that it says again what the
connection was: how it logs, and which packages it loaded, whose contexts the other server may call by other names. A
request that writes is not repeated: its command ends with a sentence saying that the server was stopped, that it may
have been done in part, and to run it again. The user sees one line, naming the machine, and only where something had to
be asked again. The forwarder does the same under an editor, which sees a request that took longer.

A client that comes meanwhile, with a cookie that leads to the machine that is leaving, is a stranger to the balancer after
the first refusal, rather than told that the server cannot serve it.

On a fleet it restarts the machine it reached, which the command names; replacing every machine is the module's rolling
replacement, not this. **A group replaces a machine that is not ready for long**: two minutes of `/readyz` saying no on AWS
and Google Cloud, one on Azure. So where a request runs on, or `warmup` takes its time, the machine is told to go while it
restarts, finishes the same way, and another takes its place.

A daemon of a user's own machine takes `daemon.restart` too, from its own user. There it is what a changed configuration
already does (`config_restart`): it listens no more, lets whoever it is serving finish, however long that takes, and goes.
There is no other machine to ask and nobody to be cut short for, so none of the above is needed. `pc daemon restart` asks for
it and starts another beside it; a daemon of a release that does not know the method is stopped instead.

### 5.6 Side by side

Every daemon serves requests side by side, one for each context, whether or not it is a server.

**One request for each context.** A context is a workspace's root as PartCAD has it loaded
(`context.create`: its id is a hash of the root, and of a root used with several configurations there is one for each, all in
the root's one turn). Requests on one context are served one at a time, in the order
the daemon always had -- connections in turn, each one's own in the order it sent them.
Requests on different contexts run at the same time, each on a thread of its own, as many as `limits.requests` allows
(one for each core by default, and never fewer than four: a request mostly waits for its sandboxes, of which a machine
runs never fewer than that either; the rest wait). Every method of the registry is one of three kinds, and a test
fails until a new one is classified, as `server_policy` already has it for roles:

| kind | what | how it is served |
| --- | --- | --- |
| a context's | nearly all of them: what reads or writes a workspace | in that context's turn |
| nobody's | `version`, `healthcheck`, `daemon.status`, `server.*`, `adhoc.*` | at once, beside anything but what is everybody's |
| everybody's | `daemon.reset`, a reload of PartCAD | alone: it waits for what its own connection sent before it, then for what is running to end, and nothing starts until it has |

Stopping is none of the three. `daemon.stop` is answered by whoever reads it and waits for nobody, being how a daemon that
is stuck is put away; a restart for a changed configuration waits for what is running, as it did.

The table is `rpc/turns.py`. Which context a request is about is settled when it is read, not when it is served: one
that names none is about the last its connection asked for *before* it, so that a package loaded behind it does not
change what it meant.

Moving a `git` workspace to its ref is done in that workspace's own turn, so no request finds the tree changing under
it and no other workspace waits.

What the work itself costs is unchanged, and is where a machine's cores go: geometry is built in sandbox processes,
which the one budget hands out to whichever request asks. What a daemon does between them is Python, and takes turns
under the interpreter's lock: several contexts loading packages at once are slower each than one alone. *Unverified*:
how much, on a machine serving ten people.

**What the daemon stopped sharing.** It served one request at a time because of what was the process's and
not the request's. Each of these was found in the code, and each is changed:

| what was one for the process | where | what it became |
| --- | --- | --- |
| the emitter's sink, set to the connection being served and cleared after | `core/events.py`, `Dispatch._serve` | the request's: a context variable names the request a thread is working for, and an event or a log record goes to that request's connection. A record made for nobody goes to the daemon's own log |
| the request a pool thread works for | `sync_threads.SlotPool` carried the telemetry context alone; `run_in_executor` carried nothing | every thread PartCAD starts or borrows for a request is given the asker's context variables: `asyncio.to_thread` in place of every `run_in_executor`, which a test keeps so. Most log lines are made on those threads - and what cancels a request, or stops its sandbox, reaches them now, which it did not |
| `logging.process_lock`: one process at a time, taken around nearly every operation | `partcad_utils/logging.py` | one process at a time *for a request*. As it was, two requests would wait for each other here and nothing would say so |
| the current context, which every `context.create` moves | `Session.partcad_ctx`, `package_path` | the connection's. The editor extension names no context after `package.load`, and has to mean its own |
| the registry of warm contexts, and making, rebuilding or dropping one | `Session.contexts`, `context_create`, `_invalidate_context` | under a lock; a context is replaced only in its own turn |
| sizes set from whichever caller came last | `sandbox_lock.follow`, `cache_hash.follow`, `MAX_CONCURRENT_TESTS`, `MAX_CONCURRENT_CHECKS` | the daemon's own, from its own configuration, once. `threadsMax` was never a client's to set on a server. A caller that asks for *less* is still held to it (`sandbox_lock.limit`), within the daemon's: `pc --threads-max 4` is documented to leave a machine usable, and does |
| the reload of `partcad` | `Session.load_partcad`, on `activate` | everybody's, and afterwards no warm context is left on the modules it replaced. On a server `activate` reloads nothing: a server runs a release |
| tests and lint checks, found on first use | `qual/registry.py`, `lint/all.py` | found under a lock |
| the default context, whose lock was held while the first package loaded | `partcad.init()`, which `package.load` calls | made outside the lock: another path waits for nothing, and the same path for that one |
| which command is running, for a plugin that blew its deadline | `plugin.begin_command`, one counter | the request's: one that began used to have every other ask a runaway script again, and wait out its deadline again |
| PartCAD itself, there for others before it was configured | `Session.ensure_partcad` | published once it is |

The last three were not in the survey this section was written from, and neither was this: **a context dropped under a
client that names it is made again.** `pc add` drops the context it changed, and a reload drops them all; a client
between its `context.create` and its command then got `Unknown context`. It could happen before, between two
connections' turns, and side by side it would have been common. What a context was made from is kept, and a request
that names it is answered from the workspace as it is now.

An event also says which request it is for: `request`, the id, a member of the notification beside `params`, since the
parameters of some events are a string. A client with one request at a time needs nothing of
it, and one that asks two contexts over one connection can then tell their logs apart.

What needs no change, because it is already by path, by context or by a context variable: conda's lock,
the git cache's, a `partcad.yaml`'s edit lock, the file cache, cancellation, interruption, shows, records, section cuts.

The sandboxes' locks were on that list and did not belong there. Scripts read an environment together and an install has
it alone, by path, which is right; but a runtime is a context's, and one that had not run anything yet took the
environment *for writing* to find that nothing was missing in it. In a process of its own that waited for nobody. Beside
others it waited for the longest script running in any workspace, and since a writer that waits keeps new readers out,
so did everybody's next. The first build of every context did this, and of every one made again. Now a runtime asks
whether another of its process has provisioned the environment and whether the guards say it is still whole
(`PythonRuntime.found_provisioned`), and takes the lock only to install. What is left waits for a reason: a package that
really is missing from a sandbox's own environment is installed with the environment to itself. And a JavaScript sandbox
runs one script at a time, whoever asks (`NodeEnvLock`, a file lock), which it did among daemons too.

Where `activate` reloads nothing, `package.load` hands out a context that is already warm, so it now looks for edited
files first, as every other request does.

**Whoever waits is told of what it waits for**, since its bound is on silence and what a request says goes to its own
client: the windows that request has open, a sign that it lives once a second at most, and after three seconds a line
that says it waits. Several requests run at once, so a client is told of the ones it really waits for: the one that has
its workspace's turn, or everything that runs where there is no room for one more or one is to be served alone. It is
told in its own request's name, and nothing of the other one but how long it may be silent.

## 6. Workspaces

### 6.1 What a workspace is, on a server

A name, a directory on the server, and who may use it. The directory is an ordinary PartCAD workspace -- a
`partcad.yaml` at its root -- and its daemon is an ordinary daemon. What is new is that the directory is the
*server's*, and has to get there somehow. Three **sources**:

| source | where the files come from | who changes them | status |
| --- | --- | --- | --- |
| `directory` | they are there: a path on the machine, a mounted share, a volume | whoever can write there, and PartCAD's own commands | built |
| `git` | the server clones a repository at a ref | a push to the repository, then `server.workspace.sync`; PartCAD's own commands, into the working tree | built |
| `mirror` | a client sends its working tree, by content | the client, before each command; what a command wrote comes back | proposed |

These are the three ways comparable products put code where the compute is: Coder and JupyterHub keep the files on
the server; Atlantis clones; Docker and Bazel send what the client has, by digest.

### 6.2 `directory` and `git`

```yaml
workspaces:
  root: /var/lib/partcad/workspaces     # where `git` and `mirror` workspaces are kept
  list:
    - name: robot
      git: { url: https://github.com/example/robot.git, ref: main, refresh: 300 }
    - name: fixtures
      directory: /srv/cad/fixtures
```

A `git` workspace is cloned into `<root>/<name>` the first time it is asked for, with the `git` program -- which the
image has, with LFS -- and the server's own `git.auth`, never a client's. `ref` is a branch, a tag or a commit.
Left out, it is the repository's default branch, and where one name is several of these it is looked for in that order.
`server.workspace.sync` fetches and moves the working tree to the ref; `refresh`, in seconds, does that on a timer
while nobody is connected. A working tree with local changes is **not** moved: PartCAD's own commands write into it
(`design.render`, `add.*`), and discarding a team's renders because somebody pushed is not a default. The workspace
then reports `dirty` and how far behind it is, and `sync` with `discard: true`, an administrator's call, resets it.

**`readOnly: true`**, on a workspace of either source, has nobody write into it: to the daemon's methods every caller is
its viewer, whatever `roles` says, and what is refused says that rather than who the caller is. It is then moved to its
ref between two requests however many are connected, each such workspace by itself. What a script that ran left in the
tree is thrown away as it is moved -- a `__pycache__` nobody ignored would otherwise keep it at one commit for ever --
and a commit of its own, which only somebody on the machine can have made, still keeps it where it is.

A local change is a file changed or added, ignored ones apart, **or a commit the repository does not have**:
`ops.rev.new` makes those, and moving a branch past one loses it as surely as a file. A branch that was rewritten is
followed all the same, since the clone remembers which commit it was last moved to. The move itself is a `git checkout`,
which refuses to write over a file written since the tree was looked at, and is gone through with though whoever asked
for it has gone: a checkout given up half way is a tree nobody meant.

The clone is made beside its place and moved there whole. Whoever asks first waits for it, 45 s at most -- a proxy in
front of the server waits about a minute for an answer -- and is then answered `503` with `Retry-After` while it goes
on. A directory that is no clone, or is one of another repository, is left alone and is an error; a ref the
configuration changed is moved to as the server starts, on the same terms as a `sync`. A workspace whose repository
cannot be reached is served as it is, and says `stale`.

**What git is run with.** No prompt, no hook, no submodule and no `ext::`: what is in the clone is a team's to write, and
none of it is run by the server. A URL is `https`, `ssh`, `<user>@<host>:<path>`, or a path of the server's own: not
`http` or `git://`, since a CAD script is a program and what is fetched is run, and not one with a credential in it, which
every report would show. The credential `git.auth` has for the repository's host goes to git through its environment and a
helper configured for that one host, so that a repository that keeps its LFS files elsewhere, or a redirect, is not a way
to collect it; with no entry there, git's own configuration on the machine decides. LFS filters are written into the
clone's configuration, for whoever runs git in it later to agree about what has changed.

`ops.rev.new` already commits with the author the client sends; pushing is not a method of the daemon's and does not
become one here. A server-side workspace whose changes have to reach a repository is given a deploy key and pushed
by whatever the team already uses, or is a `mirror`.

### 6.3 `mirror`

**Proposed**, and the last stage of the roadmap. The client's working tree is the truth; the server holds a copy,
per caller and per local root, under `<root>/.mirror/<principal>/<hash>`.

Before a command, the client sends a manifest of the tree -- each file's name, mode and SHA-256, which is
`partcad_utils.container_files.tree()` as it stands, honouring `.gitignore` and `.pcignore` -- to
`server.mirror.push`; the server answers with the digests it lacks; the client sends those as attachments; the
server writes the tree. After the command, `server.mirror.changes` answers with what differs from the manifest, and
the client writes it back. A second command costs a manifest. This is the protocol the `docker` sandbox in `upload`
mode speaks to its container, one level up, and is specified in full when its stage is reached.

### 6.4 The server's own methods

In the `server.` namespace, answered on any connection to a server by the server, and by no daemon -- a test holds the
registry to having none:

| method | role | what it does |
| --- | --- | --- |
| `server.info` | any | what `GET /v1/info` says, plus the caller's principal and roles, the server's cache ([section 13.2](#132-a-shared-cache)), and its `node` |
| `server.workspace.list` | any | the workspaces the caller may use: name, source, state (`absent` until it is cloned, `cloning`, `ready`, `dirty`, `failed`), whether its context is warm and how many are connected to it, the caller's role; of a clone, its ref and commit, how many commits it is ahead and behind, how many files are changed, and `stale`; and whether it is `readOnly` |
| `server.workspace.sync` | editor | fetch a `git` workspace and move it to its ref; `discard` is an administrator's |
| `server.workspace.add`, `.remove` | administrator | change the list at run time; written to `<state dir>/server/workspaces.yaml`, beside the configured ones. Refused where `workspaces.fixed` says that the list is the configuration's alone |
| `server.status` | administrator | how many connections, warm contexts and running and waiting requests there are, the limits of each, and whether it is stopping |

`add` takes what an entry of `workspaces.list` says and is held to all that one is held to. Only what was added can be
removed: a configured workspace would be back at the next start. Removing takes a workspace off the list and touches no
file, and whoever is on it finishes what they asked for and is let go. No method answers with a repository's URL, which
can say what a viewer is not to know; it is in the server's configuration and its log. The audit log's `workspace` is, for
these methods, the one they are about. They are answered beside whatever else the connection asks, since a sync takes as
long as the repository's host does.

`pc server workspace list|add|sync|remove` asks a **running** server, this machine's through its unix socket, or with the
global `--remote <name>` the one that remote is. The remote a directory was given to is not used without being named:
these commands change a server, and which one is not to be guessed.

There is no method that upgrades the server, and none that opens anything: the two rules of the daemon's surface hold
for the server's own.

## 7. Configuration

### 7.1 One file

`partcad-json-rpc --http --config <file>`, else `PC_SERVER_CONFIG`, else `/etc/partcad/server.yaml`, else
`<state dir>/server/server.yaml`. Every key can be set from the environment as `PC_SERVER_<KEY>` with `__` between
levels and the words of a key apart (`PC_SERVER_LIMITS__MAX_CONNECTIONS=64`), which is how a container is configured
without a file: a string is the text itself, anything else is YAML or JSON. A variable that names no key is refused, since
a misspelt security setting is one that is not set, and all of them are taken out of the environment once read, so that
no sandbox inherits one. A secret may be in a file of its own (`auth.token.valueFile`), so that it is mounted
rather than written down. The
file has a JSON schema, `src/partcad_utils/schema/server.schema.json`, which `pc server check` holds it to and the
deployment tooling's tests hold every example to.

**With none of these** it serves the workspace it was started in, as `default`, on `127.0.0.1:8017`, to whoever has the
token it makes on its first run ([section 8.2](#82-the-authenticators)); `--http <address>` says where instead, held to
the same rule ([section 8.1](#81-the-rule)). Where there is no `partcad.yaml` either, it does not start: it would serve
nothing.

```yaml
listen:
  - address: unix:/run/partcad/server.sock
    auth: [peer]
  - address: 0.0.0.0:8443
    tls: { certFile: /etc/partcad/tls.crt, keyFile: /etc/partcad/tls.key }
    auth: [oidc, token]
serverNames: [partcad.example.com]

auth:
  token: { file: /etc/partcad/tokens }
  oidc:
    - alias: entra
      issuer: https://login.microsoftonline.com/<tenant>/v2.0
      audiences: [api://partcad]
      clientId: 6f0c...          # what `pc remote login` uses; public
      claims: { principal: sub, name: preferred_username, groups: groups }

roles:
  administrator: ["group:cad-admins"]
  editor: ["group:engineering", "token:ci"]
  viewer: ["*"]

workspaces: { root: /var/lib/partcad/workspaces, fixed: false, list: [...] }
warmup: { workspaces: [...], timeout: 900 }     # section 13.1
clientConfig: { allow: [...] }      # section 7.2
limits: { requests: 8, contexts: 16, maxConnections: 256, maxRequestSize: 16777216 }
audit: { to: stdout, node: cad-1 }
diagnostics: { listen: 127.0.0.1:8018 }
```

The server's *PartCAD* configuration -- sandboxes, caches, `git.auth`, the object-store cache -- is not in this file.
It is the `~/.partcad/config.yaml` and the `PC_*` environment of the user the server runs as, as for any daemon.

### 7.2 What a remote client may set

A daemon builds each context from the configuration its client sends. For a connection of a server's it does
not: it builds it from **its own**, with only these of the client's laid over it:

- **what the request is about**: `parameters`, `look`, `user`, `tags`, `country`, `language`, `currency`, `location`,
  `logLevel`, `forceUpdate`, `develIndex`, `materialClusterDistance`, `simulation.videoResolution`, and
  the five `cae*Implementation` and `camImplementation`;
- **bounds, which a client may lower and never raise**: `exportMaxSize`, `resultMaxSize`, the `drawMax*` family,
  `simulation.timeout`, `simulation.maxFrames`, `plugin.query.timeout`;
- **switches that only restrict, which a client may turn on and never off**: `offline`.

So the rule is one of three. An option is **the client's outright**; or it is **a bound the client may only tighten** --
a number lowered, a restricting switch turned on; or it is **the server's**.

Everything else is the machine's and stays the server's: the state directory, both sandboxes, `threadsMax`, every
cache tier and its credentials, `useDocker*`, `remoteSandbox` and its token, `git.config` and `git.auth`. The lists are
`partcad_utils.server_policy.CLIENT_OPTIONS`, `CLIENT_BOUNDS`, `CLIENT_RESTRICTIONS` and `SERVER_OPTIONS`, and a test holds the four to
`OPTION_KEYS` and `SECTION_PATHS`, so that a new option is classified when it is added rather than sent to a server by
default. `clientConfig.allow` in the server's configuration can only narrow it. What is not taken is passed over in
silence, since a client sends its whole configuration with every context, and the warm context is keyed by the result:
two clients who differ only in their own sandboxes share one.

Two of these need more than "laid over":

- **A bound is compared with what is in effect**, not with what the server's configuration says: a
  `plugin.query.timeout` nobody set is 180 seconds. Nought, a negative number, infinity and what is no number are each a
  way of saying "no limit", and lower nothing.
- **`parameters` replace the server's a package at a time**, never a parameter at a time. The server's overrides are
  where its plugins' credentials are (`pc login`); merged key by key, a client that sets a plugin's address would have
  the server's key sent there. A client that says anything of a package (or of any object of it) says all of it, and
  the server's for the other packages stand.

The policy is `partcad_utils.server_policy.ServerPolicy`, the workspace's root and what `clientConfig.allow` leaves, and
is the connection's: a request finds the one it came under through a context variable, on whichever thread serves it. A
connection without one is a daemon's on its own socket, which does whatever it is asked; every connection of a server is
given one as it is made. A `context.create` is refused whose URL is not that root or beneath it once every link is followed, as is one whose *workspace* is not -- PartCAD climbs to the outermost
package, so a workspace kept inside another one would otherwise be served as that one. It holds every other path a
method takes to the root as well (`CONFINED_PATHS`: the `output_dir` of a render or an analysis, the `path` of an
export, the `source` of an import), save an administrator's methods, which are an administrator's for reaching outside;
a test reads the operations and fails on a parameter naming a path that nobody classified. And a client under a policy is
sent no traceback with an internal error.

## 8. Authentication

### 8.1 The rule

**No TCP listener serves without authenticating, and the server does not start in a configuration where one
would.** It is refused at start-up, with a sentence, rather than warned about: somebody who wrote `0.0.0.0` is not
going to read the log of a service that came up and appeared to work. Refused:

1. a TCP listener whose `auth` is empty, or names only `peer`;
2. a TCP listener on an address that is not loopback with neither `tls` nor `tlsTerminatedUpstream: true` -- a token
   sent in the clear is a token published;
3. `proxy.headers` on a listener that is neither a socket nor loopback and names no `trustedProxies`;
4. an OIDC issuer or key URL that is not `https`;
5. a role that nothing can ever hold, and a workspace nobody is admitted to (a mistake, not a risk, and said the same
   way): a role with no subjects, or one naming a kind of principal, or a group, that no listener's authenticators can
   give;
6. a listener on a network of a server with no `serverNames` ([section 5.2](#52-listeners-and-endpoints)).

`trustedProxies` is a property of the listener, since it is the network path that is trusted: `proxy.headers` needs it,
and so does taking a proxy's word for the address a request came from ([section 9.4](#94-the-audit-log)).

`--http` with nothing configured is held to the same rule: it is a listener on loopback that asks for a token. An address
on a network is refused there, since there is no configuration to say what stands in front of it.

### 8.2 The authenticators

A listener names the authenticators it accepts, in order. Each either does not recognise the request (the next is
asked), admits it as a **principal**, or refuses it -- and a credential that is recognised and wrong is `401` at
once, never passed on to a weaker authenticator. A principal is an identifier, a display name and a set of groups.

| name | the credential | the principal | for |
| --- | --- | --- | --- |
| `peer` | the uid at the other end of a unix socket, asked of the kernel | `user:<name>` | the machine's own users; tier 1 |
| `token` | `Authorization: Bearer pc_<id>_<secret>` | `token:<name>` | a small team, CI, the first five minutes of any deployment |
| `oidc` | `Authorization: Bearer <JWT>` from a configured issuer | `<issuer alias>:<sub>`, with a name and groups from claims | an organisation with an identity provider; CI with workload identity |
| `proxy.jwt` | a signed assertion in a header a proxy adds | the same, from the assertion | IAP, Cloudflare Access, Pomerium, Teleport |
| `proxy.headers` | unsigned headers from a trusted peer | from the headers | oauth2-proxy, Azure's built-in authentication, Tailscale Serve |
| `mtls` | a client certificate signed by `tls.clientCaFile` | `cert:<common name>` | machines; a network with its own CA |

**`peer`.** Unix sockets only. The server's own uid is admitted; `auth.peer.users` lists others. Anybody else is not
recognised rather than refused, so that a listener accepting `token` as well can look at theirs. The socket is
created `0660` in a directory of the server's.

**`token`.** `pc server token add <name> [--expires 90d]` prints a token once and appends a line to the token file
(`0600`): the token's id, the SHA-256 of its secret, its name, its expiry. The file holds no secret, so it can be
read back, backed up and mounted from a secret store as it is. A request's token is looked up by its id and its
secret's hash compared with `hmac.compare_digest`. **When a TCP listener asks for `token` and the file does not
exist, the server makes one token, named `default`, and prints it once** to its standard error -- the journal, the
container's log -- which is Jupyter's first-run behaviour, and what makes the smallest deployment secure without a
step anyone can skip. `PC_SERVER_AUTH__TOKEN__VALUE` sets a token from the environment instead, for an orchestrator
that injects secrets that way; it is `token:default` too, and has to be 32 characters at least. `pc server token list`
and `remove` are beside `add`, and a server reads the file again as it changes: a token taken back is refused on the
next request, on a tunnel already open too. A file that cannot be read admits nobody.

**`oidc`.** A list of issuers, each with `issuer` (compared exactly), `audiences` (required: a token for something
else is not a token for this), `algorithms` (`RS256` and `ES256` by default; never `none`, never a symmetric one),
`jwksUri` (discovered from the issuer when absent), `clockSkew` (60 s), `claims` (which claim is the principal --
`sub` by default, never an e-mail address, which an identity provider lets a user change -- which is the display
name, which holds the groups), and `requiredClaims`, a map every token must match. Keys are cached for five minutes
and refetched on an unknown `kid` at most once in ten seconds, keeping the last good set when a fetch fails. PyJWT
does the verifying; the token's own header chooses nothing but which of the configured keys signed it.

No claim is the groups until `claims.groups` says one is: an issuer trusted to say who somebody is -- a CI system that
signs whatever its jobs are called -- is not thereby trusted to say they are an administrator. Two entries may name one
issuer, for the people and for the jobs it signs tokens of, each with audiences and an `alias` of its own; an alias is
used once on a listener, and is none of `user`, `token`, `cert` and `group`. `caFile` is the authority of an issuer whose
certificate the machine does not know. The issuer and the key address are `https`, on loopback as well, and a redirect is
not followed. A key set's symmetric keys, and those not for signing, are passed over; a token with a `crit` extension is
refused. A JWT of an issuer that is not configured is not recognised rather than refused. What `pc remote login` needs is
here too, and told to whoever asks `/v1/info`: `clientId` (without one, people cannot log in with that issuer), `scopes`,
and `loginToken`, `access` or `id` -- the identity token where an issuer's access tokens are not its audience's to verify,
as Google's are not.

A second issuer is how CI gets in without a stored secret:

```yaml
auth:
  oidc:
    - alias: entra
      issuer: https://login.microsoftonline.com/<tenant>/v2.0
      audiences: [api://partcad]
      claims: { principal: sub, name: preferred_username, groups: groups }
    - alias: github
      issuer: https://token.actions.githubusercontent.com
      audiences: [https://partcad.example.com]
      requiredClaims: { repository_id: "123456789" }
```

**`proxy.jwt`** (`auth.proxy.jwt`). `header`, `issuer`, `audiences`, `jwksUri`, `algorithms`, `claims` -- the same verifier
as `oidc`, reading another header, of which there has to be one. Presets fill in what is fixed, and anything can be said
over them: `iap` (the header, the issuer, the key URL and `ES256`; `audiences`
is the deployment's and required), `cloudflare` (from `team`), `pomerium` and `teleport` (the header, and the keys from the
proxy's own `address`; what they put in `iss` their documentation does not settle, so `issuer` is asked for). A service
token of Cloudflare's has an empty `sub`, and so is nobody here until `claims.principal` names `common_name`. An ALB's `authenticate-oidc` header is **not** among them: it exists for browsers, PartCAD has no browser
client, and the ALB's door for everything else, `jwt-validation`, forwards a token that `oidc` verifies. A preset
for it is **proposed**, for the day there is a web client.

**`proxy.headers`** (`auth.proxy.headers`). `userHeader`, `nameHeader`, `groupsHeader` (separated by commas, which
oauth2-proxy's documentation does not say: *unverified*), with presets `oauth2-proxy`, `easy-auth` (which
decodes `X-MS-CLIENT-PRINCIPAL`) and `tailscale`. `trustedProxies` is a list of networks; a request from any other
peer that carries one of these headers is refused, not served anonymously. The peer is the connection's, whatever
`X-Forwarded-For` says; on a loopback listener it is this machine, and on a unix socket whoever may open it.

**`mtls`.** The listener's `tls.clientCaFile` makes the handshake require a certificate (`ssl.CERT_REQUIRED`, TLS 1.2
at least); the principal is its common name, and its DNS names are its groups. Nobody without one is answered at all, a
probe of `/healthz` included.

**SSH** is not an authenticator, because nothing listens: see [section 10.2](#102-reaching-a-server).

### 8.3 A credential's life

A tunnel is authenticated when it is opened. A credential with an expiry -- an OIDC token, a dated PartCAD token --
is looked at again **between requests**: once it has expired, the next request is refused and the tunnel closed with
WebSocket code `4401` (what is refused is every request but a `$/cancelRequest`, which is of one already running), and
the client, which knows the expiry too, reconnects with a fresh one before that happens. A
request already running is finished: cutting a two-hour simulation because an hour-long token ran out protects
nothing the token's holder could not already do. `limits.maxConnectionAge` (24 h) bounds it.

Ten wrong credentials from one address in a minute answer `429` for the rest of it. Only a credential that was presented
counts, whether it was refused or nobody's: a request with none guesses at nothing. Behind a load balancer every client has
one address, and one of them turns the rest away, unless the listener's `trustedProxies` names it; then the limit is each
client's, by the address the balancer adds.

The forwarder of an editor that is connected all day opens another tunnel in the place of one whose token is within a
minute of its end, between two requests and unseen by the editor, and says to it what the client had said of its log.

## 9. Authorization and audit

### 9.1 Three roles

| role | may |
| --- | --- |
| **viewer** | read: list, inspect, render to bytes, analyse, export what a run kept |
| **editor** | everything a viewer may, and change the workspace: declare, import, copy, write renders into the package, stage and commit, synchronise it |
| **administrator** | everything, and what is about the server rather than a workspace |

`roles` in the configuration maps each to a list of subjects: `group:<name>`, a principal by its identifier
(`token:ci`, `entra:6f0c...`, `cert:build-7`, `user:alice`), or `*` for anyone authenticated. A workspace may narrow
it with an `access:` of its own, in the same form; it cannot widen it, since what holds is the lesser of the two --
for an administrator as well, who is named there to keep one. A principal holding no role on a workspace
does not see it listed.

With no `roles` at all, the user the server runs as and the token `default` are administrators and nobody else holds any
role: the smallest deployment works, and whoever else is let in can do nothing until somebody says so.

### 9.2 What a role may call

`partcad_utils.server_policy.METHOD_ACCESS` names every method of the daemon's registry and the least role that may
call it -- the registry's, and the handful the daemon's reader answers beside it (`log.mode`, `viewer.port`, `$/cancelRequest`,
`daemon.stop`, `daemon.settings`). A test fails when the registry has a method the table does not, so a method is
classified in the change that adds it; and the server treats a name it does not know as an administrator's, so the
mistake a missing entry can make is refusing. The rule for each class, with examples rather than the whole table:

- **viewer** -- a method that answers from the context and writes nothing into the workspace, whatever it computes or
  caches on the way: `list.*`, `info*`, `inspect.*` other than `inspect.file`, `render.inline`, `render.formats`,
  `output.formats`, `bom`, `cae.export`, `cae.render`, `qual.sim.*`, `ops.rev.list|diff|status`,
  `ops.used_by`, `ops.impact`, `ops.hash`, `search.objects`, `comment.list`, `context.create`, `rpc.discover`,
  `version`, `log.mode`, `viewer.port`, `$/cancelRequest`, and what the editor extension opens with (`activate`, `package.load`,
  `package.refresh`).
- **editor** -- a method that writes a declaration or a file into the workspace, or records a result in it:
  `add.*`, `import.object`, `copy.object`, `filter.object`, `convert.object`, `init`, `install`, `update`,
  `render.objects`, `design.export`, `design.render`, `export.*`, `cam.route` without `inline`, `cam.save`,
  `requirements.add|remove`, `qual.add`, `qual.run`, `test`, `comment.add`, `ops.rev.stage|new`,
  `ops.deps.add|remove|update`.
- **administrator** -- a method about the process, or one that reads or writes outside the workspace:
  `daemon.*` (among them `daemon.stop` and `daemon.status.env`), `healthcheck`, `adhoc.*`, `inspect.file`,
  `plugin.login`, which stores a credential in the server's own configuration.

A method whose class depends on a parameter is in the table under its stricter case, and a small function of its
parameters says when it is a viewer's (`required_role`). Six are, from the first stage, because the operations turned
out to write where their names suggest reading:

- `cae.analyze`, `cam.route`, `design.export` and `design.render` are a viewer's with `inline: true` and nothing that
  writes (`output_dir`, `materialize`), and an editor's otherwise. `cae.analyze` writes each scenario's model beside the
  package even when asked for it `inline`, so a server runs an inline one in a directory of its own and answers with no
  `filepath`, of the scenario or of a point of its sweep, and names no picture of a `multibody` run. A viewer's analysis tab works; `pc cae fea`, which leaves the model in the package, is an editor's.
- `requirements.check` and `qual.report` are a viewer's without `verify`, which is how a tab asks on every show, and an
  editor's with it: that writes the package's qualification receipt. `qual.simulate` always does, and is an editor's.

Each reads its parameter as strictly as it can be read: `inline` has to be `true` itself, and any `verify` but `false`
verifies.

`supply.find`, `supply.find.list`, `supply.quote`, `supply.quote.cart`, `supply.prices` and `supply.inventory` are a
viewer's: they ask a provider what something costs or where its page is, which the client opens, and buying is no method
of the daemon's. The providers kept in this repository only read prices when they are asked
for a quote. The plugin's contract would let one make a cart at the supplier to order later, and the rule for that is that
**a method that leaves something with a third party under the server's credentials is at least an editor's**; a provider
that does it moves all of these, and `render.inline` with its component prices, since each asks the same quote.

### 9.3 One server, one trust domain

This has to be said plainly, because roles invite reading more into them.

- **An editor runs code.** A workspace holds CAD scripts, and whoever can change a workspace can change a script the
  server then runs. In the `venv` and `conda` sandboxes that script runs as the server's own user, and can read
  whatever that user can: other workspaces on the same server, the token file, the server's socket -- on which it
  is the server's own uid. So with those sandboxes **an editor of any workspace is in effect an administrator of the
  server**, and roles separate viewers from editors and nothing finer.
- **The `docker` sandbox narrows it**: a script then runs in a container that is sent the files it reads and sees
  neither the socket nor the token file. That is the sandbox a VM gets, and the reason the VM modules mount the
  Docker socket.
- **A viewer runs nobody's code but an editor's**, and reads only what a viewer method answers with. That boundary is
  the method table and the confinement to the workspace's root, and is real.
- **A viewer's reads are made with the server's own credentials.** Asking what something costs asks a supplier in the
  server's name, so a viewer can spend the server's quota there and, where a provider makes one, leave a cart or a quote
  under the server's account. A server whose viewers are not trusted with that holds no supplier's credentials.

Two teams that must not reach each other's work are two servers. So are a server for people and a server for
anything arriving from outside the organisation. JupyterHub says the same of itself; the difference here is that a
second deployment is one more instance of a module.

### 9.4 The audit log

One JSON object per line, to standard output or a file (`audit.to`), for whatever collects the deployment's logs:

```json
{"time":"2026-12-25T14:31:01.816Z","event":"call","node":"cad-1","principal":"entra:6f0c...","name":"ana@example.com",
 "auth":"oidc","source":"10.2.0.14","workspace":"robot","method":"design.render","id":7,"outcome":"ok","ms":8421}
```

`event` is `connect`, `disconnect`, `call`, `deny` (the role did not include the method) or `auth_failure`. `outcome`
is `ok`, `error` with the JSON-RPC `code`, `cancelled` (what a connection left unanswered as it went, too), or `sent` for
a notification, which nothing answers. A method or an id is cut to 128 characters: a client can make up either. **Never a parameter and never a credential**: a parameter
can be a design. `node` is which server this is, for where the logs of several are collected: `audit.node`, or the
name of its machine. `source` is the peer's address, or the last address a *trusted* proxy vouches for in
`X-Forwarded-For`.

## 10. The client side

### 10.1 Remotes

A **remote** is a named server and how to log in to it, in the user's configuration, as a Docker context is:

```yaml
remotes:
  farm:
    url: https://partcad.example.com
    workspace: robot                 # the server's name for it
    cache: { url: "s3://acme-cad-cache/partcad/", region: eu-central-1 }   # written by `pc remote use`, as the server says it
    auth: { type: oidc }             # or token, command, mtls; `ssh://` needs none
    caFile: /home/ana/farm-ca.pem    # who signed the server's certificate, where this machine does not know them
```

An `ssh://` remote may also say `service`, how `partcad-json-rpc` is run on the host where its `PATH` has none, and
`auth: { type: none }` is what a `unix://` one has without saying it. An unknown key is refused: `token:` written into
an entry is a credential in a file people paste. An entry that is wrong is an error of the command that wants that
remote and of no other.

`pc remote add <name> <url> [--workspace W]`, `list`, `remove`, `login`, `logout`, `status`, and `pc remote use
<name>` / `pc remote use --local`, which says in the settings of the current checkout, or with `--save` of its repository,
which remote the workspace uses and how ([section 10.7](#107-a-workspaces-own-settings)), or that it uses none. A
command runs against a remote when `--remote <name>` or `PC_REMOTE` says so, or when the workspace it runs in
does; otherwise against the local daemon, as always. Nothing is ever sent to a server because one
happens to be configured. `--remote local` is the local daemon, whatever the workspace says, so no remote may be called
`local`; a workspace that names a remote there is no more is an error saying how to take it back. The workspace a command
is about is the one `-p` names, where it names one. `pc remote use` refuses a directory that is no workspace, where every later command would go to
the server by a mistake nobody sees.

`pc remote` is its own group and not part of `pc server` on purpose: `pc server` manages a server **on this
machine**; `pc remote` points this machine's clients at one somewhere else.

### 10.2 Reaching a server

`partcad_client.remote` holds the **link**: given a remote, a connection that reads and writes framed messages, which
is all `DaemonClient` needs.

| the URL | the link |
| --- | --- |
| `https://host[:port]` | a WebSocket to `/v1/connect/<workspace>`, the credential on the upgrade |
| `http://127.0.0.1[:port]`, `http://localhost` | the same without TLS; refused for any other host |
| `unix:///path` | the same over a server's socket; `peer` |
| `ssh://[user@]host[:port]/path` | `ssh host partcad-json-rpc --stdio`, run in `/path`; nothing listens |

A URL is refused for a user or a password in it, for anything after its path, and, over HTTP, for a path: the workspace
is said apart. A proxy of the environment is used for `https://` alone. What `ssh` is given is a list of arguments with
`--` before the host, and a host or a user beginning with a dash is refused, since `ssh` would read it as an option; the
directory is quoted for the host's shell.

`connect()` asks first whether the workspace is served by a remote and, if so, opens the link in-process -- no
daemon, no forwarder, nothing left running, which is what a CI job wants. A remote that cannot be reached is an
error naming it. It is **never** a fall-back to the local daemon: a command that quietly ran here instead of there
answered from other files.

A signal ends whatever the link waits for, at any instant: an answer, a connection, and the other server it looks for
when one stops, which can take minutes. The tunnel is a thread's of its own, and what the client waits for besides it is a
descriptor the signal itself writes to (`partcad_client.wakeup`, which a client of a daemon here waits with too). What the
signal then does is what it does there: `$/cancelRequest`, and the end of the process by it.

**The forwarder.** The editor extension and the FreeCAD addon do not call `connect()`; they connect to the endpoint
`pc daemon start` prints. In a workspace served by a remote, `pc daemon start` starts a **forwarder** -- a small
local process holding the link -- and prints *its* endpoint, a socket beside the daemon's own
(`<state dir>/workspaces/<uid>/<hash>/remote-<name>.socket`; a named pipe on Windows). Each local connection gets a
tunnel of its own, so a connection's level, lane and cancellations stay its own at the far end. `pc daemon stop`
stops the forwarder; it never stops anything on the server. So the extension and any client that follows
the same convention work against a server unchanged, and the only thing they learn is a line saying which remote they are
on, read off the endpoint's name (the extension writes it to its terminal view). `pc mcp` is a client like `pc`, and goes
through `connect()`.

A forwarder reaches the server once before `pc daemon start` prints where it is, so a server that cannot be used is that
command's error, with exit status 1: status 3, which tells a client to run a service of its own over stdio, is never
answered for a remote workspace. After that each tunnel is opened by the first message that is for the server, so that
`daemon.stop`, and a client that only looks whether anything listens, reach it not at all. The remote is read from the
configuration again for every connection, so logging in again needs no restart. A forwarder nobody has used for an hour
ends, and `pc daemon stop --all` and `pc upgrade` stop them with the daemons. `ssh` is told not to ask anything there
(`BatchMode`), nobody being there to answer.

**The addon** is not such a client, which this record first said it was: it starts its daemon with the launcher,
`partcad-json-rpc --socket`, and runs a service over stdio when that fails for any reason. So it asks first, with `pc
daemon start --only-remote` (hidden; it says there is no endpoint where no remote serves), on every platform, and an error
there is the user's to see and not worked around. With `--json`, which both ask with, the answer has the configuration of
the workspace beside the endpoint ([section 10.7](#107-a-workspaces-own-settings)). It names a path of its own for an import, which a server refuses, and so asks a
server for the file's bytes instead (`render.inline`).

### 10.3 Paths

A client sends the workspace as an absolute `file://` URL of its own machine, and a few methods take absolute
paths. The server's copy of the workspace is somewhere else. The link maps one to the other:

- **client to server**, every string value of a request that *is* the local root or begins with it and a separator --
  as a path or as a `file://` URL -- has that prefix replaced with the server's root, which the upgrade's
  `PartCAD-Workspace-Root` header (or the `ssh://` URL's path) said, and its separators made the server's;
- **server to client**, the reverse, for values and inside the text of log events, so that a message naming
  `/var/lib/partcad/workspaces/robot/arm/base.py` names the user's own file.

No schema of which parameter is a path is needed, and none is kept: a string that begins with the absolute path of
this workspace's root is a path into it. The same rule reads every string the server sends, and not the log's alone: an
error's message names files as well. A Windows root is compared without regard to case or to which slash was typed. A path
outside the workspace maps to nothing and is refused by the server's
confinement, with a message saying a server reads only its workspace. Attachments are never looked into, and a message
with nothing to map passes byte for byte.

**What a server would not use is not sent to it.** A request carries the client's whole user configuration, which for the
local daemon is the point and for a server is its `git.auth` passwords and its sandbox tokens on somebody else's machine.
A server takes `CLIENT_OPTIONS` and the bounds and nothing else ([section 7.2](#72-what-a-remote-client-may-set)), so the
link sends those and nothing else, over `ssh://` as well; the summary of the client's telemetry settings, which compares
them with the daemon's, stays too.

`adhoc.*` commands are about files the user names on this machine, so they run in the local daemon wherever the workspace
is served, unless `--remote` or `PC_REMOTE` names a server for them. `pc ide open <object>` takes its copy from
`render.inline` rather than opening the workspace's own file, which for a remote workspace is the server's.

### 10.4 Credentials

`auth.type` of a remote says how its credential is had:

- **`token`** -- `pc remote login <name>` reads one from standard input or `--token-file`; `PC_REMOTE_TOKEN` in the
  environment overrides, for CI, **where the command was told of the remote** -- by `--remote`, `PC_REMOTE` or its name --
  and not where the workspace does: a token exported for one server is not to be sent to another because of
  the directory somebody changed to. A token is tried before it is kept.
- **`oidc`** -- `pc remote login` asks the server's `/v1/info` for the issuer, the client id and the scopes, and runs
  the authorization code flow with PKCE and a loopback redirect (RFC 8252), opening the user's browser;
  `--device-code` uses the device grant (RFC 8628) on a machine without one. Tokens are refreshed when they are
  within a minute of expiring. An identity provider that wants a client secret from a desktop application (Google's
  does) is given one from the remote's configuration; RFC 8252 is explicit that such a secret is not one.
- **`command`** -- an argument list the client runs, which prints a token, or JSON with `token` and `expiry`: the
  exec credential plugin of `kubectl`. `gcloud auth print-identity-token`, `az account get-access-token`, a
  company's own single sign-on helper and a CI system's workload identity all fit, and PartCAD imports no cloud's
  SDK.
- **`mtls`** -- `certFile` and `keyFile`, over `https://`.

A login is `pc remote add --auth oidc` and then `pc remote login`. Behind a proxy that lets nobody past without a login --
IAP -- the server cannot be asked who its provider is, so the remote may name it whole (`issuer`, `clientId`,
`clientSecret`, `scopes`, `loginToken`), and then nobody is asked. The browser comes back to `127.0.0.1` on a port of the
system's choosing (Microsoft's takes any port of the name `localhost` alone, which is what it is told; the listener is
the same), or to the remote's `redirectUri` for a provider that has to be told the port: this machine's own over `http`,
and refused as the remote is read where it is anything else. The listener answers the first
request that knows the login's `state`, a login or a refusal, and closes, and closes when the login's five minutes are over
whatever came; any other page of the browser's that asks the port something is told no
and does not end the login. No token, no code, no verifier and no refresh token is said or logged at any level. Renewals of
one login are made one at a time, since a provider may end the login of whoever shows a refresh token twice, and a token
that is still good is used when the provider is out of reach.

Tokens are kept in `<state dir>/remotes/<name>/`, in a file for each *address* one was obtained for, and so for a remote
of that name at another there is none: `0600`, written through a temporary file -- not in
`config.yaml`, which `pc config` reads back. `partcad_utils.config_report` treats the `remotes` section's `auth` as
it treats `git.auth`: which server serves which workspace is reported, and of `auth` its `type` alone. A remote's name is
checked wherever its directory is made or removed, a name being all that says which directory that is.

### 10.5 Versions

The upgrade request and its response both carry `PartCAD-Protocol`, an integer that counts incompatible changes to
the *tunnel* -- the upgrade, the headers, the server's own methods -- and starts at 1. A server answers a number it
does not speak with `426` and the range it does, and `/v1/info` says the range beforehand. The method surface under
it stays what it is today: additive, with clients written to ask an older daemon the older way.

Client and server are released together and need not be installed together. `pc remote status` prints both versions
and warns when the server's is the older, since a newer client's method may then be answered `-32601`.

### 10.6 The 3D view

**A server cannot draw in the 3D view of an editor on another machine.** A show is not an answer: the daemon tessellates
the object and connects to the editor itself, on 127.0.0.1, at a port the editor listens on (`partcad.viewer`). Behind a
server that is the server's own 127.0.0.1. So a show goes back to the client's machine, and is drawn from there; the editor
and `pc` know nothing of it (`partcad_utils.shows`).

- **Whoever wants it asks.** This machine's end of the connection -- the link or the forwarder, never the editor -- adds
  `returnShows` to a request that can show something, with the request's own id for a value.
- **The server sends it as an event** of that request, `show`: the id, the tree with its glTF as attachments, and what the
  show says beside it. As an event and not in the answer, because an answer has a meaning of its own (the CAM tab's is what
  a route comes to), and a client that reads answers does not learn a second form of each. A server connects nowhere, and
  neither does a daemon that `ssh` runs on a host, which has no policy.
- **It is held to `exportMaxSize`**, all the shows of a request together, as every file a method hands out is: the server's,
  or less where the client asks for less. Over it nothing is sent, and the request says so and why.
- **It goes to the connection that asked**, and there to 127.0.0.1 and the port of the editor's protocol. Nothing in a show
  says where it is drawn. Asking for it needs the role that showing it always did, a viewer's.
- **This machine draws it** with `partcad_ide_client`, as a local daemon does: the editor is offered the digests and sent
  what it lacks. The geometry itself crosses from the server whole each time. Whether the camera stays is decided here, by
  what this editor showed last, since a server shows things to several people. The event is not passed on.
- **The answer waits until it is drawn**, which is what an answered show means of a local daemon, and nothing else on the
  connection does: an editor that asks about the object while it takes it is answered. What the editor could not do is a
  warning in the request's log, in the words a local daemon has for it.

A client that does not ask -- one from before this, or one that speaks to a server by itself -- is told so in the log
(`operations.NOWHERE_TO_SHOW`), and nothing is tessellated. Under a policy no show reaches a port of the server's, whatever
operation makes it: that is held where operations are registered (`rpc.methods`), and not in each of them.

### 10.7 A workspace's own settings

**Decided** by PartCAD's owner. Built as stage 15 with one file for each checkout, and revised by the owner twice
since; what is here is the last of it, built as **stage 23**. What that changed of what was built is at the end of the
section.

A workspace has settings of its own in **two files**, read over the user's:

```
defaults
  <  the user's        ~/.partcad/config.yaml
  <  the repository's  <root>/.partcad/config.yaml                       committed, for everybody who checks it out
  <  the checkout's    <state dir>/workspaces/<uid>/<hash>/config.yaml   this user's, for this one checkout
  <  PC_* in the environment
  <  the command line
```

So a repository can come with its remote and its cache already said, and whoever checks it out can still say
otherwise for their own checkout, which nobody else sees. `<root>` is the workspace's root, where its `partcad.yaml`
is: a directory with no `partcad.yaml` has no repository's file, and neither has the home directory, where that path is the
user's own configuration. A section is laid over the one below a key at a time, and anything else whole. **But a remote whose
address is another is another remote**: an entry of `remotes` that says a `url` other than the one below it takes that one's
place whole, on purpose. Laid over it a key at a time, a repository's `url` would come together with the user's own
`auth.command` or certificate, and what those yield would be sent to that address -- which keeping each credential for the
address it was got for does not prevent, since these are got anew each time.

**The repository's file is somebody else's, so it says less.** A clone brings it, and PartCAD reads it on the first
command, before anybody has looked at it. So only what the owner wanted it for is taken from it -- which server, and
which cache -- and everything else in it is passed over with a warning that names the key:

| taken from the repository's file | |
| --- | --- |
| `remote`, `remoteCacheOnly`, `remoteNoCache` | which remote this workspace uses, and how |
| `remotes.<name>`: `url`, `workspace`, `auth.type` (`oidc` or `token`), `auth.issuer`, `auth.clientId`, `auth.loginToken`, `cache` | where that server is, and how one logs in to it. `https://` alone |
| `cacheBucket`, `cacheBucketRegion`, `cacheBucketEndpointUrl`, `cacheBucketWrite` | a cache that is no remote's |

Not taken: a command to run for a credential, a file to read (`caFile`, a certificate, a key), `service`, an `ssh://`
or `unix://` remote -- each is a program run, a file read or a host reached as the user, by a file they did not write
-- and every option that is about this machine: sandboxes, the state directory, telemetry, `git.auth`. Three more
things keep a clone from doing harm quietly:

- **A credential goes where it was got.** A token or a login kept for a remote is sent to the `url` it was obtained
  for and to no other, so a repository that says another address under a name the user already has is sent nothing,
  and the command says to log in. Nor is what the user *said* of logging in there: an entry with another address takes the
  place of the user's whole, so that their command which prints a token is not run for it. At the same address the user's
  own `auth` stands, and the repository's is for whoever has said none. `pc remote login farm` is typed by somebody with a
  server in mind, so where the user has a `farm` of their own and the repository says another address for it, it refuses and
  sends nothing; and where only the repository has one, it says the address first.
- **Nothing of this machine's is for an address only the repository says.** `PC_REMOTE_TOKEN` is not sent there, though
  `PC_REMOTE` or `--remote` names the remote: a CI job names its remote and holds its token, and builds a pull request that
  may have changed the file. The job says the address itself (`pc remote add`). And an entry whose address nobody else says
  may hold no more than the table, whichever file the rest is written in.
- **What it says of a cache is held to what a server may say** (`cache_place.told_by_a_server`): a place and nothing
  else, an address of its own for S3 alone, over TLS. The keys beside `cacheBucket` are taken only with it: alone, they would
  be said of whichever bucket the user has, and send their token to an address of the repository's.
- **The user is told, once for a checkout**, when it is the repository's file that has it use a remote: which
  server, whether it serves the workspace or its cache is read, and that `pc remote use --local` has this machine serve it.
  Another address, and another use of it, is news again. The window of an editor shows it too.
- **It is read as what a stranger wrote**: an ordinary file and no more than 64 KiB of it, whatever a link there leads to,
  with what is quoted of it in a message made printable. One that is no configuration is passed over with a warning and
  stops no command.

That is narrower than "an overlay" reads, and is this record's reading of what the owner asked it for. Widening it is
one table.

**Who reads them: clients, and nobody else.** `pc`, `pc mcp` and the forwarder resolve the configuration of the
workspace they act on, through one function (`partcad_utils.workspace_config`), and **say it to the daemon as each
session begins**, as `pc` always has with `context.create`. The daemon keeps nothing of a checkout: it reads neither
file, does not watch them, and serves each session by the configuration that session brought. For that a root has a
context for each configuration it is used with, kept for as long as a connection names it; it had one, which two sessions
that differed took turns replacing, and each could be answered from the other's. They are one workspace all the same, whose
requests take turns.

The editor extension and the FreeCAD addon are clients too, and are handed theirs by `pc daemon start --json`, which they
already ask for the daemon: `endpoint`; `userConfig`, which they send with the `package.load` their session begins with,
and which holds for the rest of it; `files`, the two paths; and `notice`, what the user is to be told. Nothing of the
layering is written in TypeScript. No daemon says any more that a checkout's file changed, so the extension looks at those
two paths, and asks again as one is written: `pc remote use` in a terminal still moves the window beside it. `userConfig` can
hold a credential, as what `pc` sends does; it goes over a pipe to the process that asked, and is logged by nobody. With an
older `pc`, which has no `--json`, a client does as it did. A server reads neither file, and neither does a script
that imports `partcad`.

The checkout's file is opened as everything else in that folder is (`workspace.open_daemon_dir`): without following a
link, and only if it is this user's and nobody else can write it. The repository's is read as the text it is.

**How a workspace uses a remote** is three settings, and they are all there is:

| setting | means |
| --- | --- |
| `remote: farm` | this workspace uses the remote `farm`: the server serves it, and what this machine does for it reads the server's cache |
| `remoteCacheOnly: true` | this machine's daemon serves it, edits and all, and reads the remote's cache |
| `remoteNoCache: true` | the remote serves it, and its cache is left alone here |
| `remote: local` | no remote, whatever a file below says |

In the environment they are `PC_REMOTE`, `PC_REMOTE_CACHE_ONLY` and `PC_REMOTE_NO_CACHE`. A remote that a command names
itself, with `--remote` or `PC_REMOTE`, serves it, whatever a file says of using it for its cache alone; and `--remote local`
is this machine doing the work of the same workspace once, which reads the cache its files say.

The remote's cache is part of what the remote is, `remotes.<name>.cache` ([section 13.2](#132-a-shared-cache)), so
"the remote's cache" is never a guess. Which of the server's workspaces a checkout is, is the remote's own
`workspace`, which a repository's file says for itself. Whoever sets up several repositories of one server has one remote,
which names one of its workspaces, and writes the others' names into their files by hand: there is no option for it.

**`pc remote use`** writes them, once for a checkout:

| | writes | where |
| --- | --- | --- |
| `pc remote use farm` | `remote: farm`, and `remotes.farm.cache` as the server says it; `false` for either setting below, or for a cache the server has no more, where a file beneath says otherwise | the checkout's file |
| `... --cache-only` | `remoteCacheOnly: true` besides | |
| `... --no-cache` | `remoteNoCache: true` besides | |
| `... --save` | the same, and what `remotes.farm` says that a repository's file may | `<root>/.partcad/config.yaml`, made with its directory where there is none; and taken out of the checkout's file, so that what was saved is what applies |
| `pc remote use --local` | `remote: local` | the checkout's file |
| `pc remote use --local --save` | takes `remote` and the two settings out | the repository's file |

It names the file, says what it wrote, and after `--save` says to commit it -- and if the repository's own rules
ignore `.partcad/`, that too. `--save` refuses a remote that a repository's file may not carry, and says why. A token
in `PC_REMOTE_TOKEN` is not sent to a remote a file names ([section 10.4](#104-credentials)). `--remote` and
`PC_REMOTE` outrank both files, so `pc --remote local` is still this machine once. `pc remote status` says which
remote the workspace uses, how, and which file says so; `pc config` says of each value whose it is. Nothing that
cleans up after a daemon removes the checkout's file.

**What stage 23 changed of what was built.** The repository's file is new: stage 15 read no file of the tree, for the
reasons the limits above now answer. The daemon of a workspace read the checkout's file and restarted when it
changed; it does neither. `--cache-only` and `--no-cache`, which stage 22 took away, are back as settings. `--workspace`
and `--cache-profile` are gone, with `remoteWorkspace` and `cacheBucketProfile`: the first is the remote's own
`workspace`, and for the second every cloud's client has variables of its own (`AWS_PROFILE`), which a daemon has from
whatever started it. The remote's cache moved from the workspace's `cacheBucket` into the remote's entry.

## 11. A system service

`pc server install` makes the operating system keep a server running, as the service `partcad-server`. It writes a unit
from a template in the wheel, with the absolute path of the `partcad-json-rpc` this `pc` came with and `--http`, enables it and starts it; `pc server uninstall`
reverses it; `pc server status` asks the service manager and then the server's `/readyz`, where it listens, and exits 0
where the server is ready and 3 where it is not.

| | `--user` (the default) | `--system` |
| --- | --- | --- |
| Linux | a systemd user unit, `~/.config/systemd/user/partcad-server.service`; `loginctl enable-linger` is suggested, not run | `/etc/systemd/system/partcad-server.service`, running as a `partcad` system user made by `sysusers.d`, state in `/var/lib/partcad` (`StateDirectory=`), configuration in `/etc/partcad` |
| macOS | a LaunchAgent, `~/Library/LaunchAgents/org.partcad.server.plist` | a LaunchDaemon, `/Library/LaunchDaemons/`, running as the user `--run-as` names: macOS has nothing like `sysusers.d` to make one |
| Windows | none: a server does not run there ([section 21](#21-open-questions)) | none |

What is written says it is ours and which directories were made for it, in a comment of its own. So taking it back leaves
the machine as it was; and a unit that does not say so is somebody else's, and is neither written over nor removed. What
`--system` leaves is what may be somebody's by then: the user, the state directory with its workspaces and tokens, and a
configuration somebody wrote a word into. A program in a home directory is refused for `--system`, since the unit keeps
the server from reading one (`ProtectHome=`). A user's service is given the `PATH` of whoever installed it: a service
manager's own has neither conda nor Docker on it.

The system unit is hardened the way a service that runs other people's code should be: `NoNewPrivileges=`, no capability,
`ProtectSystem=strict` with the state directory writable, `ProtectHome=`, `PrivateTmp=`, a `RuntimeDirectory=` for
the socket, `Restart=on-failure` but not for a configuration it refuses to start with, `KillMode=mixed` with
`TimeoutStopSec=` set from `shutdown.grace` and 30 s for what still runs to be let go of. The `docker` sandbox works in `upload` mode there and
not in `mount` mode: the service's `/tmp` is not the one the Docker daemon sees.

**Reading the configuration again.** `systemctl reload` is `SIGHUP`: the configuration is read again, certificates and the
token file included, and connections stay. One that is wrong, or that changes what takes a restart -- where the server
listens and whether over TLS, the diagnostics listener, `workspaces.root` -- changes nothing at all, and is said in the
log. A connection's role is looked up for each request, so somebody who lost one is refused from the next request on, on a
tunnel already open too; whoever came in a way the listener no longer accepts, or is on a workspace that is gone, finishes
what they asked for and is let go. A change of `clientConfig` is another policy, which the
connections made from then on have; the ones that are open keep theirs. The `PC_SERVER_*` variables
are those the process was started with, a value they name a file for apart.

The templates are Python's (`src/partcad_service_json_rpc/server/service/templates.py`); `server/service/` holds each rendered with the
defaults, as files a packager or an administrator can read and copy, and a test holds the two together -- the arrangement
`tools/containers/_common` has with `container_service.py`.

A service is started in no workspace, so one with no configuration would have nothing to serve and refuse to start
([section 7.1](#71-one-file)): installing one writes a configuration to begin with, and taking the service back removes it
if nobody wrote a word into it. A user's is `<state dir>/server/server.yaml`, a unix socket beside it with `peer` and
nothing else. That is useful on its own -- a daemon that is there before the first command and survives a log-out -- and it
is the state every other tier is a configuration away from. A `--system` one is written `/etc/partcad/server.yaml` to begin with,
which listens on `/run/partcad/server.sock` (on macOS, which has no `/run`, in the state directory) for those named in it: a socket in its own state directory is one nobody else
could reach.

## 12. The `./server` directory

`./server` is the server **as something to run and deploy**: a top-level component beside `ide/`, `cad/` and
`tools/`. The Python that runs is not in it. PartCAD ships one wheel, and a wheel's packages live under `src/`; the
server is `src/partcad_service_json_rpc/server`, part of the service it is. The alternative -- the package itself under `./server`, found by a second root in `pyproject.toml` -- was
weighed and is in [section 21](#21-open-questions).

```
server/
  README.md             what the server is; the shortest way to each tier; where everything else is
  AGENTS.md             for whoever changes it
  config/               server.yaml examples, one per way of saying who is calling, each accepted by the server
  service/              the rendered systemd units, the sysusers snippet, the launchd plists
  compose/              one machine with Docker: the server, and variants with Caddy and with oauth2-proxy
  helm/partcad-server/  the chart
  terraform/
    modules/            gcp-vm  aws-vm  azure-vm  gcp-gke  aws-eks  azure-aks  aws-ecs, and what those share
    examples/           a root per module, the smallest one that works
  tests/                pytest: every example against the schema; the chart rendered; the modules validated
    live/               for an account of your own: apply an example, use it, destroy it. No test runs these
```

Where each piece of logic lives:

| | where | why there |
| --- | --- | --- |
| the server: listeners, authenticators, tunnel, audit, `server.*` | `src/partcad_service_json_rpc/server` | it runs; it is in the wheel, the bundles and the image |
| what both ends read: the method table, the client-option policy, protocol constants, the configuration's schema | `src/partcad_utils` (`server_policy`, `server_protocol`, `schema/server.schema.json`) | the reason everything in `partcad_utils` is there: two copies disagree |
| what a policy does to an operation: configuration, confinement | `src/partcad_service_json_rpc/core` | it is the daemon's behaviour |
| remotes, the link, the forwarder, logging in | `src/partcad_client/remote` | it acts on the client's machine |
| `pc server ...`, `pc remote ...` | `src/partcad_cli` | commands |
| everything that installs or deploys | `./server` | it is read by Docker, Helm and Terraform, not imported |

**Imports.** `partcad_service_json_rpc.server` imports `partcad_utils` and the service it is part of. What decides who is
calling and what they may do imports no `partcad` and does not start until it is asked to be a server; and no part of the
service imports `partcad_client`. A test holds both.

**The image.** There is no server image. `ghcr.io/partcad/partcad` already is PartCAD with conda, OpenSCAD, `git`
with LFS and `tini`, and already runs `partcad-service-remote-docker` and `partcad-json-rpc` as the owner of
the working directory. One image fewer to build, publish, sign and keep in step with
a release -- and the version of the server is the version of the image, which is the version of PartCAD.

## 13. Deployment tooling: what all of it shares

**One configuration.** Every tool renders the same `server.yaml` ([section 7.1](#71-one-file)) and passes it the
same way: the Compose file mounts it, the chart puts it in a ConfigMap, a Terraform module writes it through
cloud-init or a secret. Each takes it as a structure of its own language -- a `config:` value, a `server_config`
variable -- that is merged over what the tool itself decides (the listener, the paths), so anything the server can
be told, a deployment can tell it, without the tool knowing the key.

**The same variables**, by the same names, wherever they mean anything:

| variable | means |
| --- | --- |
| `name` | what the resources are called |
| `partcad_version` | the release; the image tag. Defaults to the release the tooling came with |
| `server_config` | merged into `server.yaml` |
| `partcad_env` | `PC_*` for the server's own PartCAD configuration: sandboxes, caches, the index |
| `workspaces` | the `workspaces.list` of the configuration |
| `auth` | a list, as a listener's: `token`, `oidc`, and the cloud's identity layer (`iap`, `entra`) -- and what that one needs. SSH is not among them: with `exposure = "none"` it is how the listener is reached |
| `exposure` | `none` (no listener reachable: SSH), `private` (the network it is in), `public` |
| `allowed_cidrs` | who may reach it, when anyone may |
| `domain`, and a certificate | the name it is known by |
| `network` | one to use, or nothing, to have one made |
| a size, and `state_disk_gb` | the machine, and the disk the state directory and the workspaces are on |
| `instance_identity` | whether the server, and so every CAD script it runs, may act as the machine: off. A cache does not need it ([section 13.2](#132-a-shared-cache)) |
| `cache`, `cache_readers` | a bucket for the cache, made or adopted, and who may read it from their own machines ([section 13.2](#132-a-shared-cache)) |
| `tokens_secret`, `warmup` | in a fleet's module: the secret the file of tokens is read from, which whoever deploys made, and the workspaces a new member opens before it takes anybody |
| `config_secret` | in a fleet's module: the secret with a `config.yaml` for the PartCAD of every member. A private repository's credential goes there, which on one machine is written by hand and on several cannot be. The module names it and reads nothing of it; a member fetches it as it starts and looks again every five minutes, and its server takes a new one as it next starts, since that is when it reads its configuration |
| `instances`, `drain_seconds` | in a fleet's module: the least and the most members, and how long one that is leaving has ([section 13.1](#131-a-fleet)) |
| `labels` / `tags` | on everything |

A module for a cluster has these as well, by the same names in each: `namespace`, `token_secret`, `tls_secret`,
`storage_class`, `runtime_class_name`, and `chart_values`, which is laid over all of it.

**What every tool decides for itself, the same way:**

- **One replica**, unless more are asked for. The state is on a disk and the context is in a process; two replicas
  are two servers that share a name -- until what they hold apart is nothing a client depends on, which is what
  [section 13.1](#131-a-fleet) arranges and what the chart and the modules hold a second one to. A StatefulSet of one, a
  group of one, a service with a desired count of one and a deployment strategy that stops the old task before starting
  the new.
- **State on a volume that outlives the machine**: the state directory and `workspaces.root` under it, so that a
  replacement finds its sandboxes built and its repositories cloned.
- **The generated token goes to the cloud's secret store, by the server's own identity**, and never through
  Terraform's state: the module creates an empty secret and the permission to write it, and the output is the
  secret's name. That is a VM's, which makes the token before there is a server and as nobody a CAD script can be. A pod or
  a task has one identity for all that is in it, so there the token is made by whoever deploys (`pc server token add`), the
  token file, which has hashes, is a secret that is there already, and the module is told its name. Without one it does not
  install a server that takes tokens: the chart refuses as well, below.
- **Health checks on `/healthz` and `/readyz`**, a stop timeout from `shutdown.grace`, and every idle and request
  timeout in front of it raised to the product's maximum ([section 3.3](#33-what-each-cloud-can-and-cannot-do)).
- **Not root.** uid 1000 in the image's container, on a VM as well, where the image is what runs.
- **A CAD script is not the machine.** On a VM a container is kept from the metadata service, which hands whoever asks the
  machine's own credentials: by a firewall rule for containers alone, and on AWS by the hop limit as well.

**Compose** (`server/compose/`): `compose.yaml` is the server with a named volume and the host's Docker socket,
published on loopback with a token. The volume is where the image keeps its state, `/home/pc/.partcad`, whose owner in the
image a new volume takes: so the server runs as that user, uid 1000, with nothing said of it. `compose.caddy.yaml` adds
Caddy for a certificate; `compose.oauth2-proxy.yaml`
adds oauth2-proxy in front, with `proxy.headers` and `trustedProxies` set to the network Compose makes for the two, as the
worked example of that mode. There a client comes with a token of the identity provider's (`--credential-command`), which
oauth2-proxy verifies, and is answered `401` without one: `/v1/info` of such a server names no provider to log in with,
since it is the proxy that has one. The server's own port is published by `compose.override.yaml`, which
Compose reads by itself with `compose.yaml` and leaves out where files are named: so with a variant (`-f compose.yaml -f
compose.caddy.yaml`) nothing goes round the proxy.

**Helm** (`server/helm/partcad-server/`): a StatefulSet of one -- there is no value for a second -- a volume claim, a
ConfigMap, a Service, a
ServiceAccount with annotations, and -- each off by default -- an Ingress, a Gateway API `HTTPRoute`, and a
NetworkPolicy. `values.schema.json` is written by `server/helm/values_schema.py`, from the server's own schema for
`config:` and by hand for the rest, so that a misspelt key is refused by `helm install` and not by a pod that never
starts. The server's schema is therefore kept to what Helm's validator reads: no look-ahead in a pattern, which Go has
not. Values worth naming: `persistence.size` and `.storageClass`; `runtimeClassName` (gVisor, Kata);
`serviceAccount.annotations` (workload identity, for the object-store cache and private repositories);
`existingSecret`, a Secret that is there already, with the token file and the server's own PartCAD configuration
(`git.auth`), and `tls.existingSecret` for a certificate -- the chart makes no Secret and has no value to put a credential
in; `remoteSandbox.url`, to send sandboxes to a
`partcad-service-remote-docker` elsewhere. A sidecar running a Docker daemon is **proposed**, not built: it needs a
privileged container, which is the thing a managed cluster is chosen to avoid. `ci/` holds values files for GKE, EKS
and AKS that the tests render.

**The chart refuses a server that would say its first token in a log.** With `token` in a listener's `auth` and no Secret
that has the token file, nothing is rendered, and what is said is the two commands that make one: `pc server token add
default --file tokens`, which needs no server and no configuration of one, and `kubectl create secret`. A cluster's logs are
collected, and read by more people than its Secrets. `firstToken.acceptInLog: true` is for somebody trying the chart on a
cluster of their own, and nothing of PartCAD's sets it.

The state directory is one the server makes itself inside the volume, and `fsGroupChangePolicy` is `OnRootMismatch`: the
volume's own root is open to the pod's group, and `Always` would open everything on it at each start, which the server
refuses of its own directory. The root file system is read-only, the cluster's API token is not mounted, and what the pod
may reach is not limited unless `networkPolicy.egress` says so, since PartCAD fetches packages, sandboxes and repositories.

**Terraform** (`server/terraform/modules/`): Terraform 1.7 or OpenTofu 1.8 at least, providers bounded above. Of OpenTofu,
1.13.13 validates every module and passes its tests, and 1.8.0 validates them, whose mocks are too few for the tests. A
module is used by git ref -- `source = "git::https://github.com/partcad/partcad.git//server/terraform/modules/gcp-vm?ref=<release>"`.
The VM modules create what a VM needs and nothing a team already has: an instance, its disk, a service identity, a
firewall, optionally a network and a load balancer. What the machines have in common is a module of their own, `vm-boot`,
which makes no resource: the script a machine runs as it starts, each time, which makes what is not there yet -- Docker,
a file system on a disk with nothing on it, the first token -- and never changes what is. Docker keeps its images on that
disk too. The variables every module has are one file, `common.tf`, the same in each and held to it by a test.
`exposure = "none"` still runs the listener, on the machine's loopback alone: it is reached through the cloud's SSH, by
`http://localhost`, with a token. `ssh://` works there as well, for whoever may use the machine's Docker. The Kubernetes modules **take a cluster** -- they do not make
one -- and add what the chart needs from the cloud: the identity binding, the storage class, the address and the
certificate, the identity layer's policy; then they install the chart, from the repository they are
used with. `examples/` shows each with a cluster `kubectl` knows, and reaches it as `kubectl` does: a cluster looked up by its
cloud's provider comes with a key to it, or a token for it, and both would be in Terraform's state. Making a cluster is what
the community's own modules are for.

What a cloud needs beside the chart in the cluster -- a Gateway, a policy, a storage class -- goes into the chart's
`extraObjects`, so that there is one release and no second provider that has to reach the cluster to plan. The storage class
keeps its volumes (`Retain`). The network policy is always there: it lets in the load balancer, or who was named, and lets
out to everything but the address where a cloud says who the caller is. It holds where the cluster enforces policies, which
is the cluster's to say.

### 13.1 A fleet

**Built**, as stages 18 to 20: what the server and the client need, `aws-fleet`, `gcp-fleet` and `azure-fleet`, and more
than one replica in a cluster and on ECS. Everything above is one server. A **fleet** is several identical ones
-- machines in an Auto Scaling group, a managed instance group or a scale set -- behind one load balancer that sends
each user back to the machine that served them last, and that adds machines under load and takes them away after it.
It is what [section 5.1](#51-one-process) is for: every member is one process, started by the same command from the
same image under the same configuration, with the whole of its machine to itself.

**What it is for, and what it is not.** A machine that has served a workspace has two things a new one lacks: the
warm context, which is seconds, and the sandbox environments built on its disk, which are minutes and gigabytes. So
which machine a request lands on is a matter of speed, and stickiness is how a user keeps theirs. It is never a
matter of correctness: any member answers any request the same, because nothing a member holds alone is anything a
client depends on. That is the rule the rest follows from.

Three things recur among products that keep a user's state on a node
([section 3.5](#35-more-than-one-server-and-a-cache-they-share)): a routing layer of the product's own, a balancer
told to be sticky, and disposable workers over a cache they share. A fleet here is the second for speed and the
third for everything that has to survive.

**Where each thing lives.** One replica was the rule ([above](#13-deployment-tooling-what-all-of-it-shares)) because
the state was on a disk. In a fleet each piece of that state is either the same on every member because it comes
from outside, or a cache a member may lose:

| | in a fleet |
| --- | --- |
| the configuration, and who may call | the same on every member: written by the module, and re-read when it changes |
| tokens | made by whoever deploys (`pc server token add --file`) and kept in the cloud's secret store, as for a cluster; every member reads the file from there at boot and again every few minutes, and the server takes a changed file as it always has. A member never makes a token: three members would make three |
| the list of workspaces | the configuration's alone. `server.workspace.add` and `.remove` are refused (`workspaces.fixed: true`): a list changed on one member is a list the others do not have |
| a `git` workspace | cloned by each member when it is first asked for there, and moved to its ref by each on its own clock (below). **Read-only** (`readOnly: true`): what a command would write into the tree would be on one member, seen by whoever is sent there and gone with it |
| a `directory` workspace | only one every member mounts (EFS, Filestore, Azure Files), and read-only for the same reason unless whoever deploys says the writers are theirs to coordinate. *Unverified*: `git`, conda and the daemon's unix sockets on such a share |
| what a build made | the object-store cache ([section 13.2](#132-a-shared-cache)), which every member reads and writes: a part built on one is a download on the next |
| sandbox environments, clones, the file cache | each member's own disk, made with the member and gone with it |
| warm contexts, connections, failed-login counts | each member's own |
| the audit log | each member's standard output, with a `node` field, to wherever the cloud collects logs |

`readOnly` is a property of a workspace ([section 6.2](#62-directory-and-git)): for the daemon's methods every caller's
role on it is a viewer's, whatever `roles` says, so the methods that return bytes -- a render, an export, an analysis
with `inline` -- work and the ones that write into the tree are refused with a sentence naming the reason.

`pc design render` and `pc design export` write where the package is, so they are among the refused; and a file a person
asked for is of use to them wherever it was made. **So the command asks again for the files themselves**, and writes them
on the machine it was run on, into `-O`. The rule is one, and not of fleets alone: where the caller may write into the
remote's workspace nothing changes, where they may not the files come back, and the command says once which of the two
it was. The server's refusal is what decides, rather than a role looked up before: it is the same answer, had without a
request more, and it cannot be out of date. For this `inline` takes a run of any size: `design.render` and `design.export`
write it into a directory of the request's own and hand back every file, all of them together within `exportMaxSize`. A run
of more than one file needs `-O`; a README is not among them, since it is of its package's directory, and asked for by name
it is refused with a sentence. `--build-only` (`discard`) hands back names and no bytes, which is what a job that fills the
cache needs. `pc render` and `pc export` bring one file type of one object.

**A branch is followed by each member on its own clock.** Nothing writes into a read-only tree, so it can be moved
between two requests: `refresh` no longer waits for nobody to be connected, which with an editor open all day never
came, but takes the workspace alone for the moment it needs ([section 5.1](#51-one-process)). For up to `refresh`
seconds two members can still answer from two commits of one branch. Each answer is right for the commit it was built
from, and the cache is by content, so nothing is mixed; `pc remote status` says which member it reached and which commit
that is at.
`server.workspace.sync` moves the member it reaches, at once, and the caller's cookie keeps what they ask next on it:
that is how a job builds what was just merged. It asks for the role the configuration gives, an editor's, since it
writes nothing of the caller's. *Proposed*: a request that names the commit it wants, served from a tree of that
commit, which is what would make a checkout's own `HEAD` the thing a fleet shows. An editor's work on a fleet is what
`mirror` workspaces ([section 6.3](#63-mirror)) are for, where the client's tree is the truth and any member can be
sent it; a fleet is the reason to build them next. They stay proposed.

**Stickiness is a cookie, and the client keeps it.** Each cloud's balancer does it its own way, and they agree on what
matters:

| | the balancer | how a user is kept | what loses it | a leaving member is given |
| --- | --- | --- | --- | --- |
| AWS | Application Load Balancer; the target group's `stickiness.type = lb_cookie` | the cookie `AWSALB`, for 1 second to 7 days, renewed by every request | the target deregistered or unhealthy: another is chosen and the cookie rewritten | `deregistration_delay`, 3,600 s at most, and a lifecycle hook after it |
| GCP | global external Application Load Balancer; the backend service's `STRONG_COOKIE_AFFINITY` | a cookie that names the backend, for two weeks at most | that backend going, and nothing else | connection draining, 3,600 s at most |
| Azure | Application Gateway v2; cookie-based affinity | the cookie `ApplicationGatewayAffinity` | the backend going | draining, 3,600 s at most; the scale set's own notice is 5 to 15 minutes |

On GCP the choice matters. Its other modes -- `GENERATED_COOKIE`, `HTTP_COOKIE`, and `HEADER_FIELD`, which needs no
cookie at all -- pick the backend by a hash over the backends there are, so they lose every user's place whenever
the group grows or shrinks, which in an autoscaled group is the moment it is wanted. The strong cookie is "not
affected when autoscaling adds a new instance".

All three say the same of the client -- AWS in so many words, "the client must support cookies" -- and all three read
the cookie at the request that opens a connection and not after: "WebSocket connections are inherently sticky".

So the link ([section 10.2](#102-reaching-a-server)) keeps the cookies a remote's load balancer sets, in
`<state dir>/remotes/<name>/cookies.json` beside the credential and as private, and sends them with the next
connection (`partcad_client.remote.cookies`; what is kept names the URL it is of, and is nothing to a remote given
another): `pc` is a new process every time, and without that every command would be a stranger. A cookie is where
a request is sent and nothing else. The server never reads one, and it is no credential: a connection with somebody
else's cookie and no token is `401` on whichever member it reaches. A tunnel stays on its member for as long as it
is open whatever the cookie says, so the forwarder's connections are stable by themselves; when a member has gone
the balancer picks another and sets a new cookie, and the user pays for a cold one once.

Stickiness is per user because that is what the three balancers offer and what was asked for. Per workspace would
keep more warm -- two people on one workspace would share a context -- and needs a balancer that hashes on the path
or a member that redirects to the workspace's owner, which is a routing layer of PartCAD's own. *Proposed*, not
built: a header the client sets (`PartCAD-Affinity`), for the one balancer that can hash on a header.

**Growing and shrinking.**

- **The signal is CPU.** A build is processor-bound and a connection is long-lived and mostly idle, so requests per
  target says nothing; the default policy tracks average CPU at 60%, between `instances.min` and `instances.max`.
- **A new member is not ready until it is warm.** `warmup:` in the configuration names workspaces to open before
  `/readyz` says yes -- clone, load the context, build the sandboxes its own packages ask for
  (`partcad.sandbox_warmup`: every environment, layers and images included, with an interpreter started in it, and no
  script of the workspace run) -- bounded by `warmup.timeout`, after which the member is ready and goes on making them;
  one that cannot be made is said and holds up nobody. What the workspace imports is not fetched: that is whoever asks
  for it's to wait for. The group's health-check grace is set from the timeout. Without it the first user sent to a new member
  waits for `pip`.
- **A member that is leaving drains.** Where the group tells the instance that it is going -- the target state in AWS's
  metadata, Azure's scheduled event -- a unit on the machine hears that and
  stops the server, which finishes what it is serving within `shutdown.grace` ([section 5.5](#55-stopping)) and
  closes its tunnels with `1001`, so clients reconnect elsewhere; the unit then tells the group, so that nobody waits for
  longer than the server did. Google tells an instance nothing: its load balancer sends the member nobody new and holds
  what is open for the draining time, during which it is served as ever, and what is open after that is cut. In a fleet the grace is minutes
  (`drain_seconds`, 900 by default), and the balancer's own draining is set to the same. On Azure the grace is a minute
  short of the notice. A request longer than that
  is cut, and no setting lifts that past what the cloud gives: an hour on AWS and GCP, fifteen minutes on Azure,
  where the scale set's notice is the shorter of the two limits. A fleet that runs hour-long simulations does not
  scale in during them. *Proposed*: a member that protects itself from scale-in while a request runs, which AWS and
  Azure have an API for.
- **An upgrade is a rolling replacement**, a new member warm before an old one drains: an
  instance refresh, a rolling update, a rolling upgrade. One at a time on AWS; as many as there are zones on GCP, which
  is the least a regional group takes; a fifth of them on Azure. A launch hook is what makes AWS wait for the first of
  that: its group counts an instance as healthy for as long as the grace lasts. *Unverified*: that Azure's Flexible scale
  sets do it, on which its own pages disagree.
- **Disks are a member's own and go with it.** A group whose members keep their disks cannot be autoscaled at all on
  GCP ("you cannot use autoscaling ... if your MIG has stateful configuration"), and is not wanted anywhere: what a
  member loses is a cache.
- **A connection is not for ever.** GCP's global balancer closes a WebSocket after 24 hours whatever it is doing, and
  an Application Gateway holds one to its request timeout; `limits.maxConnectionAge` is set under both, so that it is
  the server that ends a tunnel, between requests, and the client that opens the next.

**Without a cache there is no fleet**: a module refuses one, since what a member built would be nobody else's and would go
with it. So a member's server is always on its machine's network ([section 13.2](#132-a-shared-cache)), and it is not
reached but by the load balancer.

**One daemon for each machine** is what a fleet's module gives by construction: a member runs one container, and
that is one process. Nothing else on the machine competes for its cores, and `threadsMax` is the machine's.

**Kubernetes and ECS** follow the same rules and are the lesser half of this:

- `replicas` in the chart is refused over one until `workspaces.fixed` and every workspace's `readOnly` are set, where
  each would make a token of its own, and where they would share one volume; each replica keeps a volume of its own;
- **the chart tells what is in front of them** to keep a client on its pod, the way each reads it: NGINX's, the AWS
  controller's and Azure's Ingress by their annotations, for a week. A class it does not know, and a gateway -- Gateway
  API's own word for it is still experimental -- are refused until something says it: a policy among `extraObjects`,
  which the modules for GKE and AKS add. A Service of its own keeps a client by its address, which is all a balancer of
  connections knows. GKE's policy offers no strong cookie, so there a change of the number of replicas moves some users;
- **one for each node.** With more than one replica the pods refuse to share a node (a required anti-affinity on
  `kubernetes.io/hostname`; `onePerNode`, on by default), so a replica that has no node of its own waits, and the
  cluster's autoscaler adds one. The values for a fleet (`ci/fleet-values.yaml`) name a node pool for PartCAD alone, which
  is what makes the node the daemon's. A DaemonSet was weighed: it is one for each node by definition, and nothing scales
  it with load;
- **a pod is told how much of the node is its own.** PartCAD counts the cores the machine has, not the ones a
  container may use (`user_config.cpu_cores`), so a pod with a CPU limit is given `PC_THREADS_MAX` from that limit,
  through the downward API, rounded up. Without it a daemon limited to four cores of sixty-four starts sixty-four
  sandboxes;
- the number of replicas is a number: nothing here changes it with load. An autoscaler of pods that shares the field
  with the chart is **proposed**;
- the modules for a cluster take `replicas` and `resources`, say `fixed` and `readOnly` themselves, and need a `cache`;
- a second replica is sent requests once it is warm: what is in front asks `/readyz` there and not `/healthz`, which
  answers before the sandboxes are built;
- `aws-ecs` takes `replicas` the same way. EFS is then not made: two servers in one state directory are two that write
  into it, so the state is the task's own and goes with it. A Fargate task is the only thing on its share of a machine
  already.

### 13.2 A shared cache

**Built**, as stages 16 and 17: the tier, and what makes, names and reads one. PartCAD already had an object-store tier in its
cache, `cacheS3`
(`partcad/cache_backend_s3.py`): one object per entry under a bucket and a prefix, the furthest tier and the one that
outlives the others. Nothing in the deployment tooling used it, it spoke to S3 and what imitates S3, and the image
could not use it at all -- it was installed as `partcad[lint]`, without the `aws` extra the tier needs. Three things
changed: the tier reads the other two clouds' buckets, every module can make or adopt a bucket, and a client that
uses a remote uses its bucket.

**The tier.** One new option names the place, as a URL:

| `cacheBucket` | the store | how it is read |
| --- | --- | --- |
| `s3://<bucket>/<prefix>` | Amazon S3, and with `cacheBucketEndpointUrl` anything that speaks its API | `aioboto3`, as today, with every way AWS has of finding a credential |
| `gs://<bucket>/<prefix>` | Google Cloud Storage | its own API over HTTPS, with a bearer token |
| `az://<account>/<container>/<prefix>` | Azure Blob Storage | its own API over HTTPS, with a bearer token |

with `cacheBucketWrite` (true by default; false reads and never writes), `cacheBucketRegion`,
`cacheBucketEndpointUrl`, and the three windows the S3 tier
has (`cacheBucketMaxEntrySize`, `...MinEntrySize`, `...MinBuildTime`). The `cacheS3*` options stay and mean what they
meant: they are the older spelling of `cacheBucket: s3://...`, and a configuration that sets both to different places
is told so and uses `cacheBucket`. A credential in the URL -- a user, a shared access signature -- is refused, and so is
a prefix that a URL would not come through with (`..`, an empty segment). An endpoint that a token is sent to is
`https://`, or this machine's. `partcad_utils.cache_place` is what reads all of it, `partcad.cache_backend_https` the two new
stores, and `partcad.cache_tokens` where a token comes from.

A store that does not answer is weather, and silent. One that answers `401` or `403`, or that there is nobody to ask it as,
is a mistake, and is said once -- for S3 too, which it was not. A store says `403` of an object that is not there to
whoever may not list, so every reader is granted the listing of the prefix as well.

**No client library for the two new stores.** Both take a bearer token on a plain HTTPS request. Cloud Storage is
`GET`, `HEAD` and `PUT` on `https://storage.googleapis.com/<bucket>/<object>`; Blob Storage is the same three on
`https://<account>.blob.core.windows.net/<container>/<blob>`, with `x-ms-version` on each and
`x-ms-blob-type: BlockBlob` on a `PUT`. An object that is not there is `404` in both (`NoSuchKey`; `BlobNotFound`,
`ContainerNotFound`) and a miss; `401` and `403` are a configuration that is wrong, and are said once. So the tier
speaks to them with aiohttp, which the wheel has, and neither cloud's SDK is added to the wheel, the bundles or the
image. S3 has no bearer token: a request to it is signed, and finding the credential to sign with -- a profile, a
role, a pod's identity -- is what its SDK is for, so S3 stays with `aioboto3`.

Where a token for `gs://` or `az://` comes from, the first of these that answers:

1. `cacheBucketCredentialCommand`: a command that prints one, or JSON with `token` and `expiry`, as a remote's
   `command` credential does ([section 10.4](#104-credentials));
2. the workload's federated token, on AKS: the file `AZURE_FEDERATED_TOKEN_FILE` names, exchanged at the tenant's
   token endpoint for one for `https://storage.azure.com/`;
3. the machine's metadata service: `metadata.google.internal` with `Metadata-Flavor: Google`, which is also a GKE
   pod's workload identity; Azure's `169.254.169.254` with `Metadata: true`; neither is asked through a proxy;
4. the user's own login: Google's `application_default_credentials.json` (or the file
   `GOOGLE_APPLICATION_CREDENTIALS` names, a user's login too: a service account's key is a secret that does not expire,
   and is not read), refreshed at
   `https://oauth2.googleapis.com/token`; `az account get-access-token`.

The first two are somebody saying who to be: where one of them fails, that is said and nobody else is asked. A token
is kept until a minute before it expires and written to no log, and where nobody gives one, nobody is asked again for a
minute, since a build looks up an entry at a time. Cloud Storage can also be read through the S3
tier, with its interoperability keys and `cacheS3EndpointUrl`; those keys are a secret that does not expire, and
whether today's `botocore` checksums are accepted there is *unverified*, so no module does it.

**Who may write it is who everybody trusts.** An entry is found by the hash of what it was built from, and what is
stored under that name is taken as the result: there is nothing in a part's bytes to check them against. So whoever
can write the bucket can hand every reader geometry of their choosing under a name the reader trusts. Bazel, sccache
and Gradle say the same of their caches and draw the same line -- machines that are trusted write, everybody else
reads ([section 3.5](#35-more-than-one-server-and-a-cache-they-share)) -- and it is drawn here the same way:

- **A server writes; a client reads.** `pc remote use` sets `cacheBucketWrite: false`, and the module gives readers a
  role that cannot write, so the setting is not what holds it. That is the one case in which a bucket is read-only
  without anybody having said so: a bucket that **came from a remote**. The remote's own daemon writes it, and a
  bucket configured any other way -- in a user's file, a workspace's, the environment -- is read and written unless
  it says `cacheBucketWrite: false` itself. Confirmed by the owner, and how it is built.
- **A script in a sandbox's container does not write.** On a machine, a cache needs the server to be somebody to the
  cloud, and a script must not be. So where there is a cache the server's container is on the machine's own network
  (`--network host`), where the metadata service answers it, and the sandboxes' containers stay on Docker's bridge,
  where the rule in front of what Docker forwards refuses them as it did, and AWS's hop limit of one besides. *Not* a
  Docker network of its own, which is what this said first: Docker keeps its networks apart, and the server has to
  reach the sandboxes it starts on the default one. The server then listens at the address it was published at, and
  sees Caddy as `127.0.0.1` rather than as Docker's gateway. `instance_identity` remains the switch that lets scripts
  ask too, and a cache does not turn it on. *Unverified*: the rule, and this network, on a real machine.
- **A script that runs in the server's own container does**, and there are two kinds on a machine: a part in
  JavaScript, whose sandbox has no container of its own, and everything under `pythonSandbox: conda`. It is no more than
  such a script could do without a cache: that container has the machine's Docker socket. In a pod or a task there
  is one identity for everything in it, and every script has it: said in the module's description, and the reason a
  machine with Docker is the tier to prefer.
- **One bucket, one trust domain.** The cache holds what every workspace of a server built, by content, with nothing
  in a name saying whose it was: whoever may read the bucket may read every design that server has built. Its readers
  are the people who may see all of its workspaces, and two servers that must not see each other's work do not share
  a bucket. This is [section 9.3](#93-one-server-one-trust-domain) again, for storage.
- **An editor can poison it**, since an editor's script runs as the server with the server's right to write. That is
  no more than an editor could already do to that server's workspaces, and it reaches every reader of the bucket:
  one more reason the bucket's readers are that server's people and nobody else.

**In every module.** One variable, the same in each:

```hcl
cache = { create = true, expire_days = 90 }                   # have one made
cache = { bucket = "acme-cad-cache", prefix = "partcad/" }    # or use one that is there
cache_readers = ["group:cad@example.com"]                     # who may read it from their own machines
```

and none by default. With it a module:

- **makes the bucket, or takes the one named**: private, with the cloud's public access blocked (S3's Block Public
  Access; Cloud Storage's public access prevention and uniform bucket-level access; a storage account with public
  blob access and shared keys off, made with the `azapi` provider, since `azurerm_storage_account` writes the account's
  keys into Terraform's state whether or not anybody may use them), encrypted at rest, no versions kept, and -- for one it made -- a lifecycle rule
  that deletes an entry `expire_days` after it was written. A read does not renew an entry, so one that is still
  wanted is built once more and written again: the price of a rule the store runs by itself. A bucket that was there
  is not reconfigured: only access to it is granted, and with `manage_access = false` not even that;
- **lets the server read and write** under the prefix, as the machine's, the pod's or the task's own identity, which
  is granted this prefix and nothing else; on a machine, without letting a sandbox's container be that identity
  (above). A listing is granted of the whole bucket, since a request for one object names no prefix and is where a
  store needs it: whoever reads the cache in a bucket with other things in it can see what those are called. On GKE
  the pod is kept to nodes that have Workload Identity (`autopilot = true` on a cluster that has no others), because
  the metadata service that gives it the cache is the one that would otherwise make it the node; on EKS and AKS who
  the pod is comes from elsewhere, and that service stays refused. *Unverified*: each cloud's condition on the prefix;
- **lets `cache_readers` read** and not write: `s3:GetObject` and a listing of the prefix; `roles/storage.objectViewer`;
  `Storage Blob Data Reader`. The server's own is `s3:PutObject` besides, `roles/storage.objectUser`,
  `Storage Blob Data Contributor`. *Everybody* (`*`, `allUsers`) is no reader, and is refused;
- **tells the server**: `PC_CACHE_BUCKET` and its region in the server's own PartCAD environment;
- **says what it is**: outputs `cache_url`, and `cache_reader_role`: on AWS a role `cache_readers` may assume, which
  is what a profile on each engineer's machine names.

What they share is three modules that are nobody's to use, `cache-s3`, `cache-gcs` and `cache-azure`. The image is
installed with the `aws` extra, so the tier works in it on every cloud.

**A workspace follows its remote.** A server that has a cache says so to a caller who has said who they are:
`server.info` answers `cache: {url, region, endpointUrl}` (never `/v1/info`, which anybody may ask). What it says is
held to what a server may say (`cache_place.told_by_a_server`): a place and nothing else, an address of its own for S3
alone, whose requests are signed, and over TLS -- the other two would be sent the user's own login to that cloud.
`pc remote use <name>` writes it into the remote's entry, beside the settings that say this workspace uses that
remote ([section 10.7](#107-a-workspaces-own-settings)):

```yaml
remote: farm
remotes:
  farm:
    cache: { url: "s3://acme-cad-cache/partcad/", region: eu-central-1 }
```

- **A remote's cache is read and never written by a client**, because it is the remote's: nothing has to say so, and
  nothing in a file can say otherwise. `cacheBucket` is a bucket that is no remote's, and is read and written unless
  it says `cacheBucketWrite: false`. Where a workspace uses a remote that has a cache, that is its bucket; where it
  does not, or says `remoteNoCache`, the user's own `cacheBucket` is, if there is one. One that a command names itself, by
  `PC_CACHE_BUCKET` or `--cache-bucket`, is that command's. A `cacheBucket` that is the remote's cache by another way in is
  still not written, and with `remoteNoCache` not read.
- **The daemon is handed the result**, as `cacheBucket` and the options beside it, each of them said: which remote a workspace
  uses is the client's to know, and the daemon reads the user's own file beneath what it is sent.
- **The user's own configuration is not touched**, so another workspace of the same user keeps the cache it had.
- **A server that cannot be asked** -- nobody is logged in yet -- is used all the same, with no cache, and the command
  says to run it again.
- **What reads the bucket on this machine** is whatever PartCAD does here for that workspace: its daemon, with
  `remoteCacheOnly` or under `--remote local`, and the commands that run in the client. Where the remote serves the
  workspace, the server does the building and reads and writes the bucket itself.
- **Reading needs the user's own login to that cloud** with the reader role: `aws sso login`,
  `gcloud auth application-default login`, `az login`. Who to be there is said the way that cloud's own programs
  take it (`AWS_PROFILE`), and PartCAD has no option for it. With `s3://` on an installation without `aioboto3` the
  command says how to get it (`pip install 'partcad[aws]'`).
- A server whose bucket has changed since is noticed by `pc remote status`, which compares, and `pc remote use`
  again writes the new one.
- `pc healthcheck` has a check, `CacheBucket`, that the bucket can be read as this user, since a cache that cannot be
  reached is silent by design -- a miss and a debug line -- and would otherwise go unnoticed.

*Proposed*, not built: the server handing a caller a short-lived, read-only credential for its bucket
(`server.cache.credential`: an STS session, a downscoped token, a user delegation SAS), so that being logged in to
PartCAD is enough and nobody needs an identity in the cloud to read a cache.

*Proposed*, not built: entries signed by the server that wrote them, as Turborepo signs its artifacts, so that a
reader need trust the server and not everybody who may write the bucket.

## 14. GCP, AWS and Azure

For each cloud: a VM, which is the path with a Docker daemon and a real disk and so the one that runs everything
PartCAD can; a Kubernetes module, for an organisation that runs clusters; and, where one fits, the cloud's managed
container service.

### 14.1 GCP

| module | what it makes | reaching it | status |
| --- | --- | --- | --- |
| `gcp-vm` | a Compute Engine instance from a startup script that installs Docker and runs the image; a persistent disk; a service account; an instance group of one, for healing | `exposure = "none"`: no external address, a firewall rule admitting IAP's range (`35.235.240.0/20`) to port 22, and the port forwarded by `gcloud compute ssh --tunnel-through-iap`. `"private"`: `allowed_cidrs` of the VPC, with Caddy on the machine and an authority of its own. `"public"`: an external Application Load Balancer with a managed certificate, its backend timeout raised to 86,400 s, and IAP on it when `auth = "iap"` | built |
| `gcp-fleet` | a regional managed instance group from `gcp-vm`'s startup script, with an autoscaler on CPU and autohealing on `/readyz`; a global external Application Load Balancer whose backend is sticky by `STRONG_COOKIE_AFFINITY`, drains for `drain_seconds`, and has its timeout raised; the token file read from Secret Manager | `"private"`: an internal load balancer. `"public"`: the external one, with a managed certificate, and IAP on it with `auth = ["iap"]`; the internal one with a `certificate` that is there. No `"none"` | built |
| `gcp-gke` | on a cluster it is given: a storage class, a managed certificate, a `GCPBackendPolicy` with IAP, a workload identity binding (`instance_identity`), the chart | `"none"`: `kubectl port-forward`. `"private"`: an internal load balancer that passes connections on, and the server's own certificate. `"public"`: a Gateway | built |
| `gcp-cloud-run` | a second-generation service of one instance, always allocated, with a Filestore mount | Cloud Run's own address, IAM or IAP | proposed |

With `auth = "iap"` the server runs `proxy.jwt` with the `iap` preset and the backend service's audience, which the
module computes; a client's remote is `auth.type: oidc` against Google, with the desktop client the module's
documentation says how to create, and sends its identity token as the bearer. IAP lets nobody past to ask the server
who its provider is, so that remote names it (`pc remote add --issuer --client-id --login-token id`). The audience has the
backend service's number in it, and the backend is made of the machine: so the machine asks for the number as it starts,
with a role that lets it read backend services and nothing else, and does not start the server without it. On GKE it is the
Gateway's controller that makes the backend, under a name of its own, once the server is there, and a pod that could ask
would be a CAD script that could. So `gcp-gke` with IAP is applied twice: the first time the audience is nobody's and the
server lets nobody in, the output `backend_service` says how to find the name, and with that in `iap.backend_service` the
second apply gives the server its audience and lets people through IAP. GKE's documentation shows IAP with an OAuth client of
one's own; that `enabled: true` alone takes Google's is *unverified*.

Cloud Run is proposed and not decided because of what [section 3.3](#33-what-each-cloud-can-and-cannot-do) found: a
connection ends at 60 minutes whatever it is doing, and the only durable volume is NFS without locks, on which `git`
and conda both misbehave. It fits a team that renders small things and wants nothing to operate; it should not be
the first thing a reader of the documentation tries.

### 14.2 AWS

| module | what it makes | reaching it | status |
| --- | --- | --- | --- |
| `aws-vm` | an EC2 instance from user data kept under 16 KB; an EBS volume; an instance profile with Session Manager; a security group | `"none"`: no inbound rule at all, and the port forwarded by Session Manager. `"private"` and `"public"`: an Application Load Balancer, internal or internet-facing, with an ACM certificate and its idle timeout at 4,000 s; with `load_balancer_jwt`, a `jwt-validation` action in front of the server's own verification | built |
| `aws-fleet` | a launch template from `aws-vm`'s user data; an Auto Scaling group between `instances.min` and `.max` that tracks CPU, takes the load balancer's health checks with a grace as long as `warmup`, and holds a new instance and a leaving one by a lifecycle hook each, until the machine says that its server is ready, or has stopped; an Application Load Balancer whose target group is sticky by `lb_cookie`, with `deregistration_delay` at `drain_seconds` and the idle timeout at 4,000 s; the token file read from Secrets Manager | `"private"` or `"public"`: the load balancer, as for `aws-vm`. No `"none"` | built |
| `aws-eks` | on a cluster it is given: an EBS storage class, a Pod Identity association (`instance_identity`), the chart | `"none"`: `kubectl port-forward`. `"private"` and `"public"`: the AWS Load Balancer Controller's Ingress, as above | built |
| `aws-ecs` | a Fargate service of one task, an EFS file system for the state, an ALB, the execution role; a task role with `instance_identity` alone | the ALB, `"private"` or `"public"`. There is no `"none"`: Session Manager reaches a task only by a role that every CAD script in it would have | built |

The load balancer's own verification is asked for by a variable of its own, and is not what `auth = ["oidc"]` does by
itself: it takes one issuer, and `RS256` alone, where the server takes several. `/v1/info` and the metadata of RFC 9728
go past it, since they are how a client learns whom to log in with. A private server has the same load balancer, internal,
because an ACM certificate is what a VPC's machines already trust.

Fargate has no Docker daemon, so `aws-ecs` runs CAD scripts in the conda sandbox inside the task, and says so; KiCad
and a plugin's own container need `aws-vm`. Its stop timeout is 120 s at most, which bounds `shutdown.grace` there: over 90 s
is refused. Its state is on NFS, which section 3.3 has against it: that `git`, conda and the daemon's unix sockets are well
there is *unverified*, and the script in `server/tests/live/` is what would say.

### 14.3 Azure

| module | what it makes | reaching it | status |
| --- | --- | --- | --- |
| `azure-vm` | a Linux VM from cloud-init; a managed disk; a managed identity; a network security group | `"none"`: SSH through Bastion, with Entra login. `"private"`: `allowed_cidrs` of the virtual network, with Caddy on the machine and an authority of its own. `"public"`: the VM's own address with Caddy and a public certificate, restricted to `allowed_cidrs`, which it has to be told | built |
| `azure-fleet` | a scale set (Flexible) from `azure-vm`'s cloud-init, with autoscale on CPU, the Application Health extension on `/readyz` and a terminate notification; an Application Gateway v2 with cookie affinity, draining, and its request timeout at 86,400 s; the token file read from Key Vault | the gateway, internal for `"private"`, with a certificate from Key Vault: the proof on port 80 would reach whichever member the gateway chose. No `"none"` | built |
| `azure-aks` | on a cluster it is given: a disk storage class, a workload identity federation (`instance_identity`), the application registration of `entra`, the chart | `"none"`: `kubectl port-forward`. `"private"`: an internal load balancer, and the server's own certificate. `"public"`: a Gateway there is (`gateway`), Application Gateway for Containers among them, with no timeout on the route; without one a load balancer, and the server's own certificate | built |
| `azure-container-apps` | a container app of one replica with an Azure Files share | the app's ingress, with built-in authentication | proposed |

On Azure the identity layer is the server's own: `auth = "entra"` configures `oidc` with the tenant's issuer and an
application registration the module makes, and a client logs in with PKCE against it. The registration has the server's
three roles as roles of its own, which `entra_roles` gives to users and groups and a token carries: nobody has a token for
the server who was given none. Azure's built-in
authentication hands the app an unsigned header, so where it is used -- Container Apps -- the server still verifies
the bearer itself. An Application Gateway in front of the VM is **proposed**: it is the heaviest resource in any of
these modules, and its JWT validation is in preview. A fleet has no way round one -- it is what is sticky on Azure -- so
`azure-fleet` has it, for affinity and the certificate alone, with the server still the one that verifies.

On AKS a Gateway's own idle timeouts are its owner's: Application Gateway for Containers says five minutes for a stream that is
silent, which the server's ping never is, and nothing of how long a WebSocket may last.

Two things of Azure's differ from the other clouds. A network security group lets the whole virtual network in unless it is
told not to, so the module's last rule refuses everybody. And a public certificate is proven on port 80, by an authority
that does not say from where: that port is open to everybody with `"public"`, and what answers there is Caddy, with the
proof or with the way to 443, and never the server. A certificate brought from Key Vault, or proven by a DNS record, would
close that port, and is **proposed**. The vault of the token is made for it alone, because a role that writes a secret and cannot
read it is one a tenant would have to define.

Container Apps is proposed for the reason Cloud Run is, with one more: its documentation gives 240 seconds as the
request timeout, and whether a WebSocket that keeps sending outlives that has to be measured on a deployment before
anything is promised about it.

A fleet's module ([section 13.1](#131-a-fleet)) is the machine's module with a group where the instance was and a
balancer that is always there: the same boot script, the same image, the same configuration but for `workspaces.fixed`
and `readOnly`, and a disk per member that goes with the member. What it leaves out is what only one machine can have:
a token the machine makes for itself, a disk that outlives it, and a way in that is no listener at all.

### 14.4 What has not been run

Nothing in this section has been applied to a cloud account while writing it. Every module is checked the way
[section 16](#16-packaging-ci-and-release) says, which proves that it is well-formed and that its plan has the
properties the specifications name -- not that an instance boots. The script each machine starts with is taken out of those
plans and read by `shellcheck`, the configuration in it is one a server starts with (`--check`), and what puts the token
into the secret store is run with stand-ins for the cloud's programs. `server/tests/live/` holds, for each module, the
script that applies its example, runs `pc --remote` against it and destroys it; a module is marked *unverified* in
`server/README.md` until somebody with an account has run it and written down when.

## 15. Security

What the server is trusted with: the code in its workspaces, the credentials in its own configuration (git, plugin
and store keys, the object-store cache), and the machine's Docker daemon when it has one. What is assumed of the
network: nothing.

| threat | answer |
| --- | --- |
| an unauthenticated port on a network | cannot be configured ([section 8.1](#81-the-rule)); `--http` with no configuration refuses the network |
| a web page reaching a loopback listener | `Origin` refused unless listed; `Host` checked; and a token asked for |
| a credential in a URL, a log or a process list | never read from a query string; never logged; passed to the server in files, not arguments |
| a credential read from the configuration read-back | the token file holds hashes; `config_report` redacts the rest |
| a forged identity header | `proxy.headers` only from `trustedProxies`; `proxy.jwt` requires an audience |
| a token for another service replayed here | `audiences` is required of every issuer |
| a guessed or brute-forced token | 128 bits of secret; `429` after ten failures a minute |
| a client choosing the server's sandbox, or handing it credentials | a connection has a policy, and its contexts are built from the server's own configuration ([section 7.2](#72-what-a-remote-client-may-set)) |
| a path outside the workspace | a context and every other path outside the workspace's root is refused; the methods that take one are an administrator's |
| a client naming where a plugin's credentials are sent | its `parameters` replace the server's for a package whole ([section 7.2](#72-what-a-remote-client-may-set)) |
| a viewer changing a workspace | the method table, default-deny |
| a viewer acting on a third party with the server's credentials (a quote, a cart) | **not prevented**; keep those credentials off a server whose viewers are not trusted with them ([section 9.3](#93-one-server-one-trust-domain)) |
| an editor reaching beyond a workspace | **not prevented** in the `venv` and `conda` sandboxes; narrowed by `docker` ([section 9.3](#93-one-server-one-trust-domain)) |
| a CAD script reaching the instance's or the pod's identity in the cloud | on a machine of the Terraform modules it is in a container, which a firewall rule keeps from the metadata service, and on AWS the hop limit: **not prevented** for what runs in the server's own container where that has a cache ([section 13.2](#132-a-shared-cache)). In a cluster it is a NetworkPolicy: **not prevented** where the cluster does not enforce those, and with a cache the pod's own identity is every script's. Nor with `instance_identity`, nor on a cloud's machine the server was installed on by hand |
| a sandboxed script calling the server as somebody else | no credential is in a sandbox's environment; the socket admits by uid, which is the limit of the previous row |
| a client that stops reading, a frame of a gigabyte | the daemon's writer drops it; `limits.maxRequestSize` |
| a stolen audit log | holds no parameter and no credential |
| a cache entry somebody planted | a server writes the bucket and a client reads it, by the role it is given and by `cacheBucketWrite: false`; one bucket per server or fleet. **Not prevented** from an editor of that server ([section 13.2](#132-a-shared-cache)) |
| a design read out of the cache's bucket | its readers are the people who may see every workspace of that server; nothing in an entry's name says whose it was |
| a load balancer's cookie taken for who somebody is | the server reads no cookie; a request with one and no credential is `401` |
| a repository that configures whoever clones it | its `.partcad/config.yaml` is read, by the owner's decision, and only for which server and which cache: no command, no file, no `ssh://`, nothing about this machine; a credential is sent only to the address it was got for; and the user is told once that the repository sent the checkout to a remote ([section 10.7](#107-a-workspaces-own-settings)). **Not prevented**: a repository that names a server or a cache of its author's, which then decides what its parts look like -- as its scripts already do |
| a CAD script writing the cache | on a machine the server's container alone may be the machine to the cloud; in a pod or a task, **not prevented** in the conda sandbox ([section 13.2](#132-a-shared-cache)) |
| one request reading another's log, or failing for another's error | an event goes to the connection of the request it was made for, from every thread ([section 5.1](#51-one-process)) |
| a package's templates rendered in the process that authenticates | **accepted** with one process: it holds the tokens' hashes and the server's git credentials, and was no boundary between people before ([section 9.3](#93-one-server-one-trust-domain)) |
| a member of a fleet holding what the others lack | the list of workspaces is the configuration's and a workspace is read-only there ([section 13.1](#131-a-fleet)) |
| a tampered image or chart | **proposed**: cosign signatures from the release workflow's identity, and an SBOM |

What an enterprise review usually asks, and where the answer is: single sign-on (8.2, `oidc`); groups to roles
(9.1); no shared static secret (leave `token` out of a listener's `auth`); TLS 1.2 at least (8.2); secrets from a
store (7.1, 13); an audit trail (9.4); a non-root container (13); request and rate limits (5.4, 8.3). SCIM is not
offered and not needed: access follows the identity provider's groups, and there is no user record to provision.

## 16. Packaging, CI and release

**The wheel** gains one dependency, PyJWT, which
is pure Python -- `cryptography`, which it verifies with, is in the wheel's closure already. The server and the
client's link both use aiohttp, which is there too. No package, no entry point and no executable of a bundle is added:
six packages, four entry points, as before there was a server. `dev-tools/pyinstaller/README.md` is to be read before any
of that is touched. `tests/partcad_service_json_rpc/server` is ordinary source to every gate, and so is everything under
`src/`.

The cache's two new stores add no dependency: they are spoken to with
aiohttp, which is there. The **image** is installed with the `aws` extra as well as `lint`, since a server's cache in S3
needs `aioboto3`; the bundles carry it already.

**`./server` is a subject of its own** in `.github/actions/changed-scopes`, like `browsers/` and `ai-agents/`: a
change under it turns on one job, "Server (deployment tooling)" in `test.yml`, and nothing else (`server/service/`, which
is rendered from the source, is source as well); a change to the
server, to its schema or to the image turns it on too. The job installs pinned versions of Terraform, OpenTofu, Helm
and kubeconform and runs `pytest server/tests`:

- every file under `server/config/` and every `config:` in an example validates against the schema, and the server
  itself accepts it (`partcad-json-rpc --http --check`);
- every unit under `server/service/` is what the template renders, and `systemd-analyze verify` passes;
- `helm lint --strict`; the chart rendered with each file in `ci/` and with the defaults, through kubeconform; and
  assertions on what it rendered -- one replica, a claim, no root, probes, no Ingress unless asked;
- for every module, `terraform fmt -check`, `validate` on the oldest and the newest supported Terraform, and
  `terraform test` with mocked providers, on both and on OpenTofu, for the plan-level specifications of section 19 -- that `exposure = "none"`
  makes no inbound rule, that no plan holds a token, that every timeout in front is raised;
- `hadolint` and `shellcheck` reach `server/` through the hooks that already read the whole tree.

Run without those programs, the tests that need one skip and say which; the job sets `PC_TEST_SERVER_TOOLS=1`, under
which a missing program is a failure. The nightly run, which is every job, is how a provider release that breaks a
module is found by PartCAD first. Installing the chart on a kind cluster and running `pc --remote` against it is
**proposed** as a second job: it is the first test that would catch the image and the chart disagreeing.

**Release.** `dev-tools/bumpversion.toml` gains the chart's `version` and `appVersion` and the default
`partcad_version` of the Compose files and the modules -- one release, one number, as for everything else here. The
chart is pushed to `oci://ghcr.io/partcad/charts/partcad-server` by `deploy.yml` (`dev-tools/ci/publish-chart.sh`), after the
image it names and under the same approval, never over a version that is there, and is then asked for as somebody without
credentials would. The Terraform modules are published by being in the repository at a release's tag.

## 17. Documentation

- `docs/source/server/`: what a server is and when to want one; using one; a page per tier (one machine; Kubernetes; the
  clouds, together, since the modules take the same variables); authentication, with a worked example per layer; the
  configuration reference, whose keys `server/config/reference.py` writes out of the schema, held to it by a test;
  security, which is [section 9.3](#93-one-server-one-trust-domain) for administrators.
- `docs/source/server/tutorial_aws_cluster.rst`: a cluster for an organization on EC2, with its cache in S3, from an
  empty directory to an engineer's two editor windows. **Written ahead of what it describes**: it is the account of
  stages 13 to 20 as somebody deploying them meets them, and stage 21 holds it to what was built -- its Terraform
  becomes an example of the tree that every run validates, and a test reads its commands. Until then it says at its
  top what is not in a release.
- `docs/source/cli.rst` and the installation page: `pc server`, `pc remote`.
- `server/README.md`: the map of the directory, and for each module whether it has been run on a real account.
- `server/AGENTS.md`, `src/partcad_service_json_rpc/server/AGENTS.md`, and the root `AGENTS.md`'s list of packages and of what ships.
- The agents' skills (`ai-agents/common`): `sys-server`, for setting one up and for using one, and in `sys-healthcheck`
  that a workspace may be served from another machine.

## 18. Compatibility

- **Nothing changes for a machine with no remote configured.** `connect()` asks one question more, of the
  configuration it has already read.
- **`partcad-json-rpc --http` asks who is calling**, where it asked nobody and told every subscriber every event. Its
  `POST /rpc` and `GET /events` are gone: `POST /v1/rpc/<workspace>` answers what the first did. An address on a network
  takes a configuration.
- **The daemon's protocol is not changed at all.** A connection of a server's has a policy; one without it behaves as
  it does today.
- **An older client cannot reach a server**, having no link; an older editor extension reaches one through a newer
  `pc daemon start`, since the forwarder is `pc`'s. An older FreeCAD addon does not, and goes on using this machine's daemon.
- **`remoteSandbox` and `partcad-service-remote-docker` are untouched**, and are what a server on a managed platform
  is pointed at when it needs sandboxes in containers.
- **`partcad-server`, the program, and `partcad_server`, the package**, were in no release and do not exist. A unit, a
  values file or a module written for this branch before stage 14 names the program anew, and `workers` and
  `shutdown.workers` are no keys of a server's configuration any more: `limits.requests` and `limits.contexts` are.
- **A daemon serves requests on different contexts at once** ([section 5.6](#56-side-by-side)), on a user's machine
  too, and no command resizes it: `threadsMax` above the daemon's own, and `fileFingerprintSampleSize`, are read from
  the configuration it was started with. A client that sends one request at a time sees answers that come sooner and nothing else; every event gains
  the id of its request, which an older client passes over.
- **`remotes.<name>.roots` is gone** ([section 10.7](#107-a-workspaces-own-settings)), which no release has carried. A
  workspace's own two files are new: without either, everything is read as it was. `remoteWorkspace`, `cacheBucketProfile`
  and a login kept under a remote's name alone were on this branch and in no release: whoever has one logs in again.
- **`cacheS3*` keep their meaning.** `cacheBucket` is one more way to say the same tier, and the only way to say the
  other two stores.
- **A fleet changes nothing for one server.** `workspaces.fixed`, `readOnly` and `warmup` are off unless said.

## 19. Specifications

Each is something a test asserts. The stage that builds it is in brackets.

**The rule.**

1. A server exits non-zero, naming the listener, for each refusal of [section 8.1](#81-the-rule). [2]
2. `partcad-json-rpc --http` with no configuration refuses an address that is not loopback; on loopback it answers
   `403` to a request with an `Origin` or a `Host` that is not a loopback name. [1, 14]
3. No endpoint reads a credential from a query string; a request with `?token=` is `401` and the value is in no log.
   [2]

**The connection.**

4. Every method of the daemon's registry is in `METHOD_ACCESS`, and the table has no method the registry lacks. [1]
5. A method the table does not know is refused to a viewer and to an editor. [2]
6. What a client sends is served as it was sent and what is answered arrives as it was answered, attachments included. [2]
7. A `server.` method is the server's to answer, and the daemon's registry has none. [2]
8. Two connections to one workspace share its warm context; connections to two workspaces never do. [2, 14]
9. Over `limits.contexts` the context used longest ago is dropped, one that is being asked something never; over
   `limits.maxConnections` a connection is refused with `503` and `Retry-After`. [2, 14]
10. `SIGTERM` turns `/readyz` to `503`, lets a running request finish within `shutdown.grace`, and exits. [2]
11. `/healthz`, `/readyz` and `/v1/info` answer without a credential and name no workspace. [2]

**The policy.**

12. For a connection with a policy a context is built from the server's own configuration with only `CLIENT_OPTIONS` of the
    client's; a client's `pythonSandbox`, `internalStateDir`, `git.auth` and `cacheS3*` change nothing, and a bound
    is lowered and never raised. [1]
13. Every key of `OPTION_KEYS` and `SECTION_PATHS` is classified: the client's, a bound, or the server's. [1]
14. Under a policy a `context.create` outside its root is refused. [1]

**Authentication.**

15. A token file holds no secret: a token cannot be reconstructed from it. The first run of a listener asking for
    `token` with no file prints exactly one token, once, and writes the file `0600`. [2]
16. `oidc` refuses a token with a wrong issuer, a wrong audience, an expired `exp`, an algorithm not listed, `none`,
    a `kid` not in the set, and a required claim that differs; it accepts the same token corrected. [5]
17. A flood of unknown `kid`s fetches the key set at most once in ten seconds, and a failed fetch keeps the last
    good set. [5]
18. `proxy.headers` refuses a request carrying its headers from a peer outside `trustedProxies`. [5]
19. `proxy.jwt` with the `iap` preset refuses an assertion for another audience. [5]
20. An expired credential refuses the next request and lets the running one finish. [5]

**Authorization and audit.**

21. A viewer calling an editor's method is answered `-32005` and nothing is served. [2]
22. A principal with no role on a workspace is not shown it by `server.workspace.list` and cannot connect to it. [2]
23. Every call writes one audit line with the fields of [section 9.4](#94-the-audit-log); no line holds a parameter
    or a credential, which a test checks with a marker placed in both. [2]

**The client.**

24. With no remote configured, `connect()` behaves as it does today, and imports nothing it did not. [3]
25. A workspace whose settings name a remote is served by it; one that is not, is not; `--remote` and `PC_REMOTE`
    override. An unreachable remote is an error and starts no local daemon. [3]
26. The link maps the workspace's root in both directions, in values and in log text, between a POSIX client and a
    POSIX server and between a Windows client and a POSIX server, and touches no attachment. [3]
27. `pc daemon start` in a remote workspace prints a forwarder's endpoint; a client speaking the daemon's protocol to
    it is served by the server; `pc daemon stop` stops the forwarder and sends the server nothing. [3]
28. `ssh://` runs the remote `--stdio` service and needs no server. [3]
29. Credentials are written `0600`, and `pc config` shows none. [3]
30. A server that does not speak the client's `PartCAD-Protocol` is reported with both ranges. [3]

**Workspaces.**

31. A `git` workspace is cloned at its ref on first use; `sync` moves a clean tree and refuses a dirty one without
    `discard`. [4]
32. A client's `git.auth` is never used for a server's clone. [4]

**A service.**

33. `pc server install --user` then `uninstall` leaves the machine as it was; the unit names this installation's
    `partcad-json-rpc`. [6]
34. Every file in `server/service/` is what its template renders. [6]

**Deployment tooling.**

35. Every example configuration validates and is accepted by `partcad-json-rpc --http --check`. [7]
36. The chart renders one replica unless told more (72), a volume claim, a non-root security context and both probes, and no Ingress,
    route or network policy unless asked. [8]
37. Each VM module's plan with `exposure = "none"` has no inbound rule but SSH's, from the cloud's own tunnel, and none
    at all on AWS. [9]
38. No module's plan or state holds a token. [9]
39. Every module raises each timeout in front of the server to what [section 3.3](#33-what-each-cloud-can-and-cannot-do)
    gives as the product's maximum. [9, 10]
40. What of the server decides who is calling and what they may do does not import `partcad`;
    `partcad_service_json_rpc` does not import `partcad_client`. [2, 14]

**One process.**

41. A request on one context does not wait for a request on another: with one held open, a second on another context
    is answered. Two on one context are served one after the other, in the order section 5.1 gives. [13]
42. What a request logs and emits reaches the connection that sent it and no other, whichever thread made it, a
    pool's among them; an error logged for one request is not one of another's. Each event names its request. [13]
43. Every method of the registry is a context's, nobody's or everybody's, and a test fails until a new one is. One
    that is everybody's starts after what was running has ended, and nothing starts until it has. [13]
44. A request that names no context is served on the one its own connection made, whatever another connection made
    since. [13]
45. No request changes what the process is sized by: the sandbox slots and the pools are the daemon's own
    configuration's, whoever calls. [13]
46. After a reload no warm context is left on the modules that were replaced; with a server's configuration
    `activate` reloads nothing. [13]
47. `partcad-json-rpc --http` with a configuration serves what a program of its own first did: that one's suite passes
    against it, and the wheel has no `partcad-server` and no package `partcad_server`. [14]
48. A server is one process: it starts no other daemon, whatever number of workspaces is asked for, and a second
    one on the same state directory does not start. [14]
49. `--http` with no configuration serves the workspace it was started in on a loopback address and makes one token
    on its first run; nothing of it but health and `/v1/info` answers a caller who has not said who they are, and the
    routes `/rpc` and `/events` are gone. [14]
50. Who is calling, their role and what confines them are the connection's: of two connections to two workspaces in
    one process, neither reads or names a path of the other's, and a viewer's is refused what an editor's beside it
    is given. [14]
51. `/healthz` and `/readyz` answer, and a new connection is authenticated, while as many requests as
    `limits.requests` allows are running. [14]
52. The service's package does not import `partcad_client`, and no request is served on the thread that
    listens. [14]

**A workspace's own settings.**

53. A value in a workspace's `config.yaml` outranks the user's file and is outranked by `PC_*` and the command line,
    for a client run in that workspace and for that workspace's daemon; in any other workspace it is not seen. [15]
54. `internalStateDir` and `remotes` are refused there. A file that is a link, is another user's, or that others can
    write is passed over with a warning. No file inside a workspace's tree is read for settings. [15]
55. `pc remote use <name>` writes `remote` into the workspace's file and nothing into the user's; `--workspace`
    writes `remoteWorkspace`; `--local` takes them out. Two workspaces of one user, one given to a remote and one not,
    are served by the server and by this machine's daemon at the same time. [15]
56. A server, and a daemon under a server's policy, reads no workspace's file. A daemon whose workspace's file
    changes leaves as it does for the user's. [15]

**A shared cache.**

57. `cacheBucket` of each scheme reads, checks and writes an entry against a stand-in for its store. An object that
    is not there is a miss; any other failure is neither a miss nor a failure of the build. [16]
58. With `cacheBucketWrite: false` nothing is written to the bucket, whatever is built. [16]
59. `cacheS3*` alone behaves as it did; set beside a `cacheBucket` that names another place, `cacheBucket` is used and
    the user is told. [16]
60. A token for `gs://` or `az://` is had from the first of: the command configured, the workload's federated token,
    the machine's metadata service, the user's own login. It is fetched once until it is about to expire, and is in
    no log at any level. [16]
61. Every module given `cache.create` plans a bucket nobody outside may read, with a rule that expires what it holds,
    and grants the server reading and writing under its prefix and `cache_readers` reading alone. Given
    `cache.bucket` it plans no bucket and no change to one. [17]
62. No module grants a server's identity anything but its cache's prefix and, on a machine, its own token's
    secret; a fleet's member reads its secrets, and tells its own group. A machine's boot script lets the server's
    container ask the machine who it is and no sandbox's container, unless `instance_identity` says so. A script that runs
    in the server's own container -- a part in JavaScript, anything under the conda sandbox -- has the server's identity
    and can write the cache. [17]
62a. A server that is on its machine's network listens at the address it would have been published at and nowhere wider,
    and its metrics at none or on loopback. Without a cache it is bridged and published as it was. [17]
63. `server.info` names the cache to a caller who has authenticated, and `/v1/info` does not. [17]
64. `pc remote use` writes the remote's cache into the workspace's file, read-only, and leaves the user's file as it
    was; `--local` has neither used. [17, and 84 to 87]

**A fleet.**

65. With `workspaces.fixed`, `server.workspace.add` and `.remove` are refused. On a workspace that is `readOnly` an
    administrator's call of an editor's method is refused, a viewer's inline one is answered, and
    `server.workspace.sync` is an editor's as it was. [18]
65a. A file of `pc design render` or `pc design export` that the caller may not have written into the remote's workspace
    is written on their machine, under `-O` and nowhere else whatever the server calls it, and the command says once
    which of the two it was. All of one run's are held to `exportMaxSize` together, a README is not among them, and
    `--build-only` writes none. [21]
66. A `readOnly` workspace is moved to its ref when `refresh` has passed, with a client connected, between two
    requests and never during one. [18]
67. The link sends a remote the cookies that remote set, and no other; they are kept for their owner alone; and a
    request with a cookie and no credential is `401`. [18]
68. `/readyz` is `503` until `warmup` has finished or run out of time, and the log says which. [18]
69. Two servers under one configuration and one token file answer one client alike: with a stand-in for the balancer
    in front of both, a client keeps its member by its cookie, and when that member is stopped it is served by the
    other with no error but a slower answer. [18]
70. Each fleet module plans a group between `instances.min` and `instances.max`; a balancer whose targets are sticky
    by a cookie; draining for `drain_seconds` on the balancer and on the group; a health check on `/readyz`; one
    server's container on each member; and a configuration with `workspaces.fixed` and every workspace `readOnly`.
    Specifications 37 to 39 hold for it as for a machine: nothing reaches a member but its balancer, no plan holds a
    token, every timeout is raised. [19]
71. A member that is told it is leaving stops its server, and tells the group once the server has stopped. (Google tells
    a member nothing.) [19]
72. The chart renders more than one replica only when `workspaces.fixed` is set and every workspace is `readOnly`,
    and then with stickiness on what is in front of it, with pods that refuse to share a node, and with
    `PC_THREADS_MAX` from the pod's CPU limit where it has one. [20]

**The tutorial.**

73. Every command in `docs/source/server/tutorial_aws_cluster.rst` is one `pc` has, with the options it is given
    there, and steps 3 to 5 are run as they are written, against a server configured as the module configures one and a
    store that speaks S3; its Terraform is `server/terraform/examples/aws-fleet`, included from that file, which
    validates and plans as every example does; and every variable and output it names is one of the module's. [21]

**From the owner's review.**

74. `pc remote use <name>` has one form, with `--workspace` and `--cache-profile` to say which and as whom:
    `--cache-only` and `--no-cache` are no options of it. After it every command in that checkout, and what an
    editor asks there, goes to that remote until `pc remote use --local`. [22]
75. A bucket a remote named is written into a workspace's settings with `cacheBucketWrite: false`. A bucket
    configured any other way is read and written unless it says otherwise, and a server writes its own. [17, 22]
76. `daemon.restart` from afar is answered to the server's administrator and refused to everybody else with
    `-32005`; `daemon.stop` and `daemon.settings` from afar are refused as before. [22]
77. After `daemon.restart`: `/readyz` is `503`; every open connection, of whichever caller, has the event
    `server.restarting`; a request that ends within `shutdown.grace` is answered as usual; what was waiting for its turn
    is answered `-32006` at once, and so is what arrives and what does not end in time; every tunnel is closed with
    `1012`; and the process ends with a status that each unit, Compose file and module of `server/` starts it again on. [22]
78. A client told so forgets that remote's cookies, connects again and asks once more what writes nothing: with two
    servers behind a stand-in for a balancer, a command that was running on the one restarted ends with its result,
    from the other, and one line that says so. A request that writes is not repeated, and its command says to run it
    again. [22]
79. With nothing said, as many contexts stay warm as the machine has cores, as `cpu_cores` counts them, and never
    fewer than 16. [22]

**Two files of a workspace, and a stop that says so.** These take the place of 53 to 56 where they differ, of 64's
and 75's wording, and of 74. In 77, what is said of `daemon.restart` is so of any stop.

80. A value in `<root>/.partcad/config.yaml` outranks the user's file and is outranked by the checkout's file, by
    `PC_*` and by the command line, for every client run in that workspace. [23]
81. From the repository's file only the keys of section 10.7's table are taken. Any other is passed over with a
    warning that names it: a credential's command, a file, `service`, a remote that is not `https://`, a sandbox,
    the state directory; and what is said of a bucket where none is named beside it. [23]
82. `pc remote login` refuses a name the user has at another address than the repository says. A credential kept for a remote is sent to the address it was obtained for and to no other; a remote whose entry
    names another is sent none, and the command says to log in. A command that prints one is run for the address it was
    written beside. `PC_REMOTE_TOKEN` is not sent to an address that only the repository's file says. [23]
83. The first command in a checkout that its repository's file sends to a remote says so, once. [23]
84. `pc remote use <name>` writes `remote`, and `remotes.<name>.cache` as the server says it, into the checkout's
    file; `--cache-only` and `--no-cache` write `remoteCacheOnly` and `remoteNoCache` besides; `--local` writes
    `remote: local`. `--workspace` and `--cache-profile` are no options, and `remoteWorkspace` and
    `cacheBucketProfile` no keys. [23]
85. `--save` writes the same, with what a repository's file may carry of the remote's entry, into
    `<root>/.partcad/config.yaml`, making the directory and the file where there is none and leaving what else the
    file says, and takes it out of the checkout's file; a clone of that repository, with nothing else said, uses
    that remote. `--local --save` takes it out again. A remote that such a file may not carry is refused. [23]
86. With `remoteCacheOnly` this machine's daemon serves the workspace and reads the remote's bucket; with
    `remoteNoCache` the remote serves it and no request goes to the bucket from here; each holds over a repository's
    file that says otherwise. [23]
87. A remote's cache is never written by a client, whatever a file says. `cacheBucket` is read and written unless it
    says otherwise, and a server writes its own. [23]
88. A daemon reads neither file and does not restart when one changes. Two sessions of one daemon that bring two
    configurations are each served by their own, and the editor extension's session brings the one `pc` resolved
    for its workspace. [23]
89. On `SIGTERM` every connection is told what `daemon.restart` tells it and what was not finished is answered
    `-32006`: with two servers behind a stand-in for a balancer, a command running on the one that is stopped ends
    with its result, from the other. [23]

## 20. Roadmap

Each stage is one reviewable change that leaves the tree working, with its tests and its documentation in it. Stages 1 to
11 are told as they were built, with a gateway and workers, which stage 14 made one process.

| stage | what | proves itself by |
| --- | --- | --- |
| 1 | **Groundwork.** `partcad_utils.server_policy` (the method table, the client-option policy) and `server_protocol`; the worker's `--server-policy` (configuration, confinement); `--http` held to the rule | specifications 2, 4, 12 to 14 |
| 2 | **The gateway.** `partcad_server`, `partcad-server`, the configuration and its schema, listeners, health and info, the tunnel and the relay, workers, `peer` and `token`, roles, the audit log, `directory` workspaces, `pc server run`, `check` and `token` | 1, 3, 5 to 11, 15, 21 to 23, 40; an end-to-end test with a real daemon behind a gateway on loopback |
| 3 | **The client.** Remotes, the link (`https`, `unix`, `ssh`), paths, `connect()`, the forwarder and `pc daemon start`, `pc remote`, `token` and `command` credentials, versions | 24 to 30; `pc --remote` listing and rendering a package served by stage 2's gateway |
| 4 | **Workspaces.** The `git` source, `server.workspace.*`, `pc server workspace` | 31, 32 |
| 5 | **The identity layers.** `oidc`, `proxy.jwt` and its presets, `proxy.headers`, `mtls`, credential expiry, RFC 9728 metadata; `pc remote login` with PKCE and the device grant | 16 to 20, against a test issuer run in the test |
| 6 | **A service.** `pc server install`, `uninstall`, `status`; the templates and `server/service/` | 33, 34 |
| 7 | **`./server`.** The directory, its README and AGENTS, the example configurations, the image's entrypoint, Compose and its two variants, the `changed-scopes` subject and the CI job | 35 |
| 8 | **The chart.** | 36 |
| 9 | **The VM modules**, three clouds. | 37 to 39 |
| 10 | **The Kubernetes modules**, three clouds, and `aws-ecs`. | 39 |
| 11 | **Documentation and release.** `docs/source/server/`, the skills, `bumpversion.toml`, the chart's publication | the documentation builds; a version bump moves every number |
| 11b | **The 3D view through a server** ([section 10.6](#106-the-3d-view)): a show is returned to whoever asked for it, and drawn by the editor on their machine | a show through the forwarder reaches an editor's port on the client's side and none on the server's |
| 13 | **Requests side by side** ([section 5.6](#56-side-by-side)): a turn for each context; events and log records to the request they are for, from every thread; the process lock, the current context, the registry and the sizes no longer the process's; a reload that is everybody's | 41 to 46; the daemon's whole suite, and a test that holds two contexts busy at once |
| 14 | **The server in the daemon** ([section 5.1](#51-one-process)): `partcad-json-rpc --http` is the server, in one process; a connection carries who, which role and which policy; `partcad_server` moves into the service's package without its workers and its relay; `partcad-server` and the old HTTP transport go; everything that names the program follows | 47 to 52; the whole of the gateway's and the deployment tooling's suites, unchanged in what they assert |
| 15 | **A workspace's own settings** ([section 10.7](#107-a-workspaces-own-settings)): `partcad_utils.workspace_config`, read by clients and by the workspace's daemon; `pc remote use` writes there, with `--workspace`; `roots` goes; `pc config` and `pc remote status` say what is the workspace's | 53 to 56 |
| 16 | **The cache's bucket tier** ([section 13.2](#132-a-shared-cache)): `cacheBucket` for S3, Cloud Storage and Blob Storage, read-only use, where a token comes from | 57 to 60 |
| 17 | **The cache in every deployment**: the `cache` variable of each module, the server's container alone being somebody to the cloud, the image with the `aws` extra, `server.info`, the cache `pc remote use` writes, `--cache-only`, the healthcheck | 61 to 64 |
| 18 | **A fleet, in the server and the client** ([section 13.1](#131-a-fleet)): `workspaces.fixed`, `readOnly`, `refresh` between requests, `warmup`, the `node` of an audit line, the link's cookies | 65 to 69 |
| 19 | **The fleet modules**: `aws-fleet`, `gcp-fleet`, `azure-fleet` | 70, 71 |
| 20 | **More than one replica** in the chart and `aws-ecs`, one for each node | 72 |
| 21 | **The tutorial held to what was built**: `docs/source/server/tutorial_aws_cluster.rst` against the commands and the module, with its Terraform an example of the tree | 73 |
| 22 | **From the owner's review**: `pc remote use` with one form; `daemon.restart`, and a client that asks another server ([section 5.5](#55-stopping)); a warm context for each core, sixteen at least | 74 to 79 |
| 23 | **Two files of a workspace**: `<root>/.partcad/config.yaml` under the checkout's file, and what may be in it; `--save`; `--cache-only` and `--no-cache` as settings; the remote's cache in its entry; no `--workspace`, no `--cache-profile`; a daemon that reads neither file; a stop that tells clients what a restart does | 80 to 89 |
| 12 | *Proposed, and not built:* `mirror` workspaces; `gcp-cloud-run`; `azure-container-apps`; an Application Gateway, and a certificate from Key Vault or proven by DNS, on Azure; a Docker sidecar in the chart; a preset for an ALB's browser login; the kind job; signatures and an SBOM | -- |

**Every stage but 12 is built**, in the order of the table; what of them nobody has run is at the top of this
file. Stages 1 to 3 are the product: after them a team can run a server on a machine it has and point `pc` and the
editor at it. Stages 4 to 6 make it something an organisation would run, 7 to 10 are the deployment tooling the
request asked for, and 13 to 23 make several machines one server, with a cache they share, that a repository can name.

## 21. Open questions

For the owner. Each has an answer this record assumed, so that nothing waits on it.

1. **Is the Python under `./server`, or under `src/`?** Assumed: under `src/`, with `./server` holding what
   is deployed rather than imported. Everything in the wheel is under `src/` today, and the linters' scope, the
   coverage paths, pyright's environments and the bundle's spec all say so. The other answer is a second root in
   `pyproject.toml`, which keeps the component in one directory and costs an entry in
   each of those.
2. **May a client's `git.auth` ever be used by a server**, so that a person's own access to a private dependency
   works there? Assumed: no; a server reads private repositories with its own identity.
3. **Tokens in the operating system's keyring?** Assumed: a `0600` file, as `gh` falls back to and `az` and `gcloud`
   use on Linux; a keyring is a dependency per platform.
4. **A Windows server.** Assumed: none. The server is told who is calling through a unix socket, and
   refuses to run there; WSL and the image do. A service would then need a wrapper (pywin32, WinSW, NSSM) besides.
5. **A process per workspace in a container of its own** -- a pod per workspace, as JupyterHub's spawners make -- which
   is what would turn [section 9.3](#93-one-server-one-trust-domain) into isolation. Assumed: not now; a second
   deployment is the answer until somebody needs a hundred workspaces behind one name.
6. **Should the server speak MCP itself**, over Streamable HTTP, so that an agent with no PartCAD installed can use
   a deployment? Assumed: no; `pc mcp` is a client, as it is today, and reaches a server through a remote. The
   server already serves the RFC 9728 metadata an MCP resource server would.
7. **The chart and the modules in this repository or in ones of their own?** Assumed: here, under one version and
   one CI, which is what Coder and MLflow do; the Terraform Registry would need a repository per module.
8. **Is `partcad-server` kept as a second name** for the daemon's `--http`
   ([section 5.1](#51-one-process))? Assumed: no, and it is gone. It was never released, and one name is the point.
9. **One daemon for all of a user's workspaces on their own machine**, now that a daemon can serve several at once?
   Two editor windows are two daemons today, and each takes every core. Assumed: not in these stages. Where a
   workspace's daemon is found is what every client, the editor extension and the FreeCAD addon agree on
   (`partcad_utils.workspace`), and it is a change of its own.
10. **May a client ever write to its remote's cache?** Assumed: no ([section 13.2](#132-a-shared-cache)). What a
    developer's machine built would save a server the work, and would make every developer's machine something the
    server's readers trust.
11. **Stickiness by workspace rather than by user**, so that two people on one workspace share a warm context? Assumed:
    by user, which is what the balancers offer; by workspace needs a routing layer of PartCAD's own.
12. **A server that refuses the `none` sandbox**, in which a CAD script runs in the one process every user of the
    machine depends on? Assumed: it warns as it starts, and is not refused; the image and every module choose another.
13. **A request that names its commit**, so that a checkout given to a fleet is shown at its own `HEAD`
    ([section 13.1](#131-a-fleet))? Assumed: not now; a fleet shows the branch its configuration names.
14. **A cache credential from the server**, so that nobody needs an identity in the cloud to read a cache
    ([section 13.2](#132-a-shared-cache))? Assumed: not now; the reader's own login.
15. **Sandbox environments baked into a machine image** for a fleet, so that a new member is warm at boot? Assumed:
    no; `warmup` builds them before a member takes traffic, and an image per release and per set of packages is one
    more thing to build and keep.

## 22. Sources

Read on 2026-12-25. A claim marked *unverified* in the text was not confirmed from one of these.

**Daemons and servers.**
Docker: [dockerd](https://docs.docker.com/reference/cli/dockerd/),
[remote access](https://docs.docker.com/engine/daemon/remote-access/),
[protecting access](https://docs.docker.com/engine/security/protect-access/),
[contexts](https://docs.docker.com/engine/manage-resources/contexts/),
[rootless](https://docs.docker.com/engine/security/rootless/).
BuildKit: [README](https://github.com/moby/buildkit#expose-buildkit-as-a-tcp-service),
[remote driver](https://docs.docker.com/build/builders/drivers/remote/).
Ollama: [FAQ](https://docs.ollama.com/faq), [authentication](https://docs.ollama.com/api/authentication).
code-server and Coder: [guide](https://coder.com/docs/code-server/guide),
[server options](https://coder.com/docs/reference/cli/server), [OIDC](https://coder.com/docs/admin/users/oidc-auth),
[roles](https://coder.com/docs/admin/users/groups-roles).
Jupyter: [security](https://jupyter-server.readthedocs.io/en/latest/operators/security.html),
[JupyterHub web security](https://jupyterhub.readthedocs.io/en/stable/explanation/websecurity.html),
[spawners](https://jupyterhub.readthedocs.io/en/stable/reference/spawners.html),
[The Littlest JupyterHub](https://tljh.jupyter.org/en/latest/), [Zero to JupyterHub](https://z2jh.jupyter.org/en/stable/).
Bazel: [bazel-remote](https://github.com/buchgr/bazel-remote), [BuildBuddy](https://www.buildbuddy.io/docs/guide-auth/),
[Buildbarn](https://github.com/buildbarn/bb-storage).
VS Code: [Remote SSH](https://code.visualstudio.com/docs/remote/ssh),
[tunnels](https://code.visualstudio.com/docs/remote/tunnels).
MCP 2026-07-28: [Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http),
[authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization),
[changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog).
CAD services: [Zoo](https://zoo.dev/docs/developer-tools/api/authentication),
[Onshape](https://onshape-public.github.io/docs/auth/apikeys/),
[Autodesk Design Automation](https://aps.autodesk.com/en/docs/design-automation/v3/reference/http/workitems-POST/).

**Incidents.**
[CVE-2024-28224](https://www.nccgroup.com/research/technical-advisory-ollama-dns-rebinding-attack-cve-2024-28224/),
[CVE-2024-37032](https://www.wiz.io/blog/probllama-ollama-vulnerability-cve-2024-37032),
[CVE-2025-49596](https://github.com/advisories/GHSA-7f8r-222p-6f5g),
[CVE-2025-66416](https://nvd.nist.gov/vuln/detail/CVE-2025-66416),
[exposed Docker APIs](https://www.akamai.com/blog/security-research/2025/sep/new-malware-targeting-docker-apis-akamai-hunt),
[exposed Jupyter servers](https://www.aquasec.com/blog/cyber-attacks-data-science-tools/).

**GCP.**
[Cloud Run quotas](https://docs.cloud.google.com/run/quotas),
[WebSockets](https://docs.cloud.google.com/run/docs/triggering/websockets),
[NFS mounts](https://docs.cloud.google.com/run/docs/configuring/services/nfs-volume-mounts),
[IAP on Cloud Run](https://docs.cloud.google.com/run/docs/securing/identity-aware-proxy-cloud-run),
[Autopilot security](https://docs.cloud.google.com/kubernetes-engine/docs/concepts/autopilot-security),
[GKE Sandbox](https://docs.cloud.google.com/kubernetes-engine/docs/concepts/sandbox-pods),
[Gateway resources](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/configure-gateway-resources),
[container startup agent](https://docs.cloud.google.com/compute/docs/deprecations/container-startup-agent-on-compute),
[backend service timeout](https://docs.cloud.google.com/load-balancing/docs/https/request-distribution#timeout-bes),
[IAP signed headers](https://docs.cloud.google.com/iap/docs/signed-headers-howto),
[IAP programmatic access](https://docs.cloud.google.com/iap/docs/authentication-howto),
[IAP TCP forwarding](https://docs.cloud.google.com/iap/docs/using-tcp-forwarding).

**AWS.**
[Fargate security](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-security-considerations.html),
[Fargate storage](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-task-storage.html),
[task definition parameters](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task_definition_parameters.html),
[EKS Auto Mode](https://docs.aws.amazon.com/eks/latest/userguide/automode.html),
[EKS sandboxing](https://docs.aws.amazon.com/eks/latest/userguide/sandboxing.html),
[user data](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/user-data.html),
[App Runner](https://docs.aws.amazon.com/apprunner/latest/dg/develop.html),
[ALB attributes](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/edit-load-balancer-attributes.html),
[ALB authentication](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/listener-authenticate-users.html),
[ALB JWT verification](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/listener-verify-jwt.html),
[API Gateway quotas](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-quotas.html).

**Azure.**
[Container Apps ingress](https://learn.microsoft.com/en-us/azure/container-apps/ingress-overview),
[storage mounts](https://learn.microsoft.com/en-us/azure/container-apps/storage-mounts),
[authentication](https://learn.microsoft.com/en-us/azure/container-apps/authentication),
[built-in authentication](https://learn.microsoft.com/en-us/azure/app-service/overview-authentication-authorization),
[user identities](https://learn.microsoft.com/en-us/azure/app-service/configure-authentication-user-identities),
[Entra provider](https://learn.microsoft.com/en-us/azure/app-service/configure-authentication-provider-aad),
[authentication flows](https://learn.microsoft.com/en-us/entra/identity/conditional-access/concept-authentication-flows),
[claims validation](https://learn.microsoft.com/entra/identity-platform/claims-validation),
[AKS Pod Sandboxing](https://learn.microsoft.com/en-us/azure/aks/use-pod-sandboxing),
[AKS application routing](https://learn.microsoft.com/en-us/azure/aks/app-routing),
[Application Gateway limits](https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/azure-subscription-service-limits),
[App Service timeouts](https://learn.microsoft.com/en-us/troubleshoot/azure/app-service/web-request-times-out-app-service).

**Identity.**
[RFC 8252](https://www.rfc-editor.org/rfc/rfc8252.html), [RFC 8628](https://www.rfc-editor.org/rfc/rfc8628.html),
RFC 8707, RFC 9728,
[Kubernetes authentication](https://kubernetes.io/docs/reference/access-authn-authz/authentication/),
[Vault JWT](https://developer.hashicorp.com/vault/api-docs/auth/jwt),
[Envoy `jwt_authn`](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_filters/jwt_authn_filter),
[oauth2-proxy](https://oauth2-proxy.github.io/oauth2-proxy/configuration/overview/),
[Pomerium](https://www.pomerium.com/docs/capabilities/getting-users-identity),
[Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/),
[Tailscale Serve](https://tailscale.com/kb/1312/serve),
[GitHub Actions OIDC](https://docs.github.com/en/actions/reference/security/oidc),
[GitLab ID tokens](https://docs.gitlab.com/ci/secrets/id_token_authentication/),
[PyJWT](https://pyjwt.readthedocs.io/en/stable/usage.html),
[CVE-2024-53861](https://nvd.nist.gov/vuln/detail/CVE-2024-53861),
[CVE-2024-33663](https://nvd.nist.gov/vuln/detail/cve-2024-33663).

**Fleets and stickiness.**
[ALB sticky sessions](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/edit-target-group-attributes.html#sticky-sessions),
[target group attributes](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/load-balancer-target-groups.html#target-group-attributes),
[Auto Scaling lifecycle hooks](https://docs.aws.amazon.com/autoscaling/ec2/userguide/lifecycle-hooks.html),
[instance scale-in protection](https://docs.aws.amazon.com/autoscaling/ec2/userguide/ec2-auto-scaling-instance-protection.html),
[target tracking](https://docs.aws.amazon.com/autoscaling/ec2/userguide/as-scaling-target-tracking.html),
[GCP session affinity](https://cloud.google.com/load-balancing/docs/https/request-distribution#session_affinity),
[GCP connection draining](https://cloud.google.com/load-balancing/docs/enabling-connection-draining),
[GCP autoscaler](https://cloud.google.com/compute/docs/autoscaler),
[stateful MIGs](https://cloud.google.com/compute/docs/instance-groups/configuring-stateful-migs),
[Application Gateway HTTP settings](https://learn.microsoft.com/en-us/azure/application-gateway/configuration-http-settings),
[Application Gateway WebSockets](https://learn.microsoft.com/en-us/azure/application-gateway/application-gateway-websocket),
[scale set orchestration modes](https://learn.microsoft.com/en-us/azure/virtual-machine-scale-sets/virtual-machine-scale-sets-orchestration-modes),
[terminate notification](https://learn.microsoft.com/en-us/azure/virtual-machine-scale-sets/virtual-machine-scale-sets-terminate-notification),
[ingress-nginx annotations](https://kubernetes.github.io/ingress-nginx/user-guide/nginx-configuration/annotations/),
[Gateway API GEP-1619](https://gateway-api.sigs.k8s.io/geps/gep-1619/),
[Coder high availability](https://coder.com/docs/admin/networking/high-availability),
[CloudBees CI high availability](https://docs.cloudbees.com/docs/cloudbees-ci/latest/ha/specific-ha-installation-traditional),
[GitLab Runner autoscaling](https://docs.gitlab.com/runner/configuration/autoscale/),
[BuildKit on Kubernetes](https://github.com/moby/buildkit/tree/master/examples/kubernetes).

**Object stores and shared caches.**
[Cloud Storage XML API](https://cloud.google.com/storage/docs/xml-api/put-object-upload),
[request endpoints](https://cloud.google.com/storage/docs/request-endpoints),
[Compute Engine workload credentials](https://cloud.google.com/compute/docs/access/authenticate-workloads),
[Application Default Credentials](https://cloud.google.com/docs/authentication/application-default-credentials),
[Cloud Storage IAM roles](https://cloud.google.com/storage/docs/access-control/iam-roles),
[Cloud Storage interoperability](https://cloud.google.com/storage/docs/interoperability),
[Put Blob](https://learn.microsoft.com/en-us/rest/api/storageservices/put-blob),
[authorizing Blob Storage with Entra](https://learn.microsoft.com/en-us/rest/api/storageservices/authorize-with-azure-active-directory),
[Blob Storage error codes](https://learn.microsoft.com/en-us/rest/api/storageservices/blob-service-error-codes),
[managed identity tokens](https://learn.microsoft.com/en-us/entra/identity/managed-identities-azure-resources/how-to-use-vm-token),
[AKS workload identity](https://learn.microsoft.com/en-us/azure/aks/workload-identity-overview),
[S3 Block Public Access](https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-control-block-public-access.html),
[S3 lifecycle](https://docs.aws.amazon.com/AmazonS3/latest/userguide/lifecycle-configuration-examples.html),
[AWS SDK data integrity](https://docs.aws.amazon.com/sdkref/latest/guide/feature-dataintegrity.html),
[Bazel remote caching](https://bazel.build/remote/caching),
[Gradle build cache](https://docs.gradle.org/current/userguide/build_cache.html),
[sccache on Cloud Storage](https://github.com/mozilla/sccache/blob/main/docs/Gcs.md),
[Nx remote cache](https://nx.dev/docs/features/ci-features/remote-cache),
[Turborepo remote caching](https://turborepo.dev/docs/core-concepts/remote-caching).

**Deployment tooling.**
[Langfuse](https://github.com/langfuse/langfuse-terraform-aws), [Atlantis](https://github.com/runatlantis/terraform-gce-atlantis),
[Vault](https://github.com/hashicorp/vault-helm), [Coder](https://coder.com/docs/install),
[n8n](https://github.com/n8n-io/n8n-hosting), [MLflow](https://github.com/mlflow/mlflow),
[Terraform test mocking](https://developer.hashicorp.com/terraform/language/tests/mocking),
[OpenTofu test](https://opentofu.org/docs/cli/commands/test/),
[publishing modules](https://developer.hashicorp.com/terraform/registry/modules/publish).
