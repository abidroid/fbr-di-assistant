# Learning Log: Phase 11 (Deployment)

Concepts: a VPS is a rented always-on Linux computer; SSH keys are a padlock (public key, given to
servers) and its only key (private key, never leaves the laptop); a Docker image is a frozen
package built from a Dockerfile, a container is a running copy of it, and a volume is storage that
survives rebuilds; a multi-stage build keeps only the output of an earlier stage (built React files
without Node); Docker Compose starts several containers on one private network where they find
each other by service name; a reverse proxy (Caddy) is the only public door and forwards `/api/*`
to the API; Caddy gets free Let's Encrypt certificates automatically, and sslip.io gives a free name
for an IP address; Docker-published ports bypass `ufw`, so only Caddy publishes ports; secrets live
in `.env` on the server, never in an image or Git.

Deployed on 2026-11-28: Contabo Cloud VPS 8 (8 vCPU / 24 GB RAM, Ubuntu 24.04, Hub Europe),
https://77-216-135-245.sslip.io.

Problems met and fixed:

| Problem | Cause | Fix |
| --- | --- | --- |
| `uv lock` kept CUDA torch | `[tool.uv.sources]` applies only to direct dependencies | list torch and torchvision directly |
| FastAPI deprecation warning | `root_path` moved to the server command | `fastapi run --root-path /api` |
| Password login still enabled | the image's `50-cloud-init.conf` is read first | `00-hardening.conf` drop-in |
| Live site listed unsearchable documents | database shared with the laptop, vectors only on the laptop | separate Neon branch for production |
| `relation "users" already exists` | schema-only branch has tables but no Alembic version row | `alembic stamp head` |

Measured on the live server (one question): rerank 64.9 s of 73.9 s total, about 3-4x the laptop,
because the vCPUs are shared and JSON-sample chunks are long.

**1. What runs where in production?**

My words: _(to add before the video)_

Fuller answer (from review): one Contabo VPS runs three Docker containers started by
`docker-compose.prod.yml`. `caddy` is the only container with public ports (80 and 443): it serves
the built React files, forwards every `/api/*` request to the `api` container with the prefix
removed, and gets and renews the HTTPS certificate. `api` is FastAPI with BGE-M3, BM25 and the
reranker loaded in memory (one worker, ~5 GB). `qdrant` stores the vectors and is reachable only
by `api` on the private Docker network. Outside the server, in the cloud: Neon PostgreSQL (users
and document rows, its own `live` branch), Anthropic (answers, rewrites, captions, guardrail
classifier) and Langfuse (traces). Volumes on the server keep uploads, model weights, vectors and
certificates across rebuilds.

**2. What does Caddy do, and why is Qdrant not published?**

My words: _(to add before the video)_

Fuller answer (from review): Caddy is the reverse proxy: every request from the internet reaches
it first. It answers page requests with the React files (sending `index.html` for React routes
such as `/login`), forwards `/api/*` to `api:8000`, redirects HTTP to HTTPS, adds security headers
and obtains the Let's Encrypt certificate for the sslip.io name by itself. Because the site and
the API share one origin, there is no CORS preflight and only one service needs public ports.
Qdrant has no authentication in our setup, so if its port were published anyone could read or
delete every user's vectors. Docker's published ports bypass `ufw`, so the firewall would not save
us; the only safe choice is to publish nothing except Caddy's 80/443.

**3. Why one uvicorn worker, and why are the model weights in a volume rather than the image?**

My words: _(to add before the video)_

Fuller answer (from review): each uvicorn worker is a separate process with its own memory, so
every worker would load its own ~5 GB copy of BGE-M3 and the reranker; two workers would double
RAM use without making reranking faster, because one rerank already uses all CPU cores. One worker
with async I/O handles many waiting requests at once, and CPU work runs in threads. The weights
(~4.5 GB) live in the `models` volume because baking them into the image would make every image
build and download gigabytes bigger and slower; in a volume they download once on the first start
and every later rebuild or restart reuses them (a restart is ready in about a minute).
