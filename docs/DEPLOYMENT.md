# Deployment guide

The supported setup is one server that runs the Compose stack behind a reverse proxy with HTTPS. CI builds and tests this stack from a clean clone on every pull request. The proxy examples below have not been run by us, so go through [the checks](#check-it) before you share the address.

## What you need

- A Linux server with Docker and the Compose plugin, and a domain name that points to it.
- Memory: the API process took 136 MB at start and 496 MB with all eight catalog years loaded, measured on Windows. Transcript parsing, the solver, Postgres and Next.js come on top. We suggest 2 GB.
- Processors: each audit or plan uses one while it runs. Most plans take a few seconds. We suggest at least two.

## 1. Settings

```sh
git clone https://github.com/RitvikNeerattil/gamecock-planner.git
cd gamecock-planner
cp .env.example .env
```

Edit `.env`. Git ignores this file, and it must stay out of the repository.

| Setting | Value |
|---|---|
| `POSTGRES_PASSWORD` | A long random password without characters that need URL encoding, for example from `openssl rand -hex 24`. Set it before the first start, because the database keeps the first one. |
| `FORWARDED_HOPS` | `1` behind the proxy below. See the warning there. |
| `SOLVERS` | How many audits and plans may run at once. Empty means one for each processor. Leave one processor free on a small server. |
| `CORS_ORIGINS` | Leave empty. The browser only talks to the web app, on the same address. |
| `WEB_PORT`, `API_PORT` | Change them only when 3000 or 8000 is taken. |

Both ports listen on `127.0.0.1` only, and the database publishes none. Keep it that way: only the proxy should be reachable from outside.

## 2. Start

```sh
docker compose up --build --detach --wait
```

The database is filled from the catalog in the repository before the API starts.

## 3. HTTPS

### Caddy

Caddy gets a certificate by itself, passes uploads on as they arrive and keeps no access log unless you turn one on.

```caddyfile
planner.example.org {
	header Strict-Transport-Security "max-age=31536000"
	reverse_proxy 127.0.0.1:3000
}
```

By default Caddy replaces any `X-Forwarded-For` that a visitor sends with the visitor's real address. That is what `FORWARDED_HOPS=1` expects.

### nginx

```nginx
server {
    listen 80;
    server_name planner.example.org;
    access_log off;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    server_name planner.example.org;
    # ssl_certificate and ssl_certificate_key

    access_log off;
    add_header Strict-Transport-Security "max-age=31536000" always;
    client_max_body_size 11m;

    location / {
        proxy_pass http://127.0.0.1:3000;
        proxy_http_version 1.1;
        proxy_request_buffering off;
        proxy_read_timeout 120s;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $remote_addr;
    }
}
```

- `proxy_request_buffering off` matters. Otherwise nginx writes larger uploads, which here are transcripts, to a temporary file.
- `X-Forwarded-For` must be `$remote_addr`. With `$proxy_add_x_forwarded_for` a visitor can add entries of their own.

### The address header

The API limits how many requests one address may send. `FORWARDED_HOPS` says how many entries at the end of `X-Forwarded-For` your own proxies wrote.

- `0`, the default, ignores the header. Behind a proxy all visitors then share one allowance, and a busy day locks everyone out.
- `1` is right behind one proxy that writes the header itself. Without such a proxy, any visitor can invent an address and avoid the limit.
- With a service such as a CDN in front of the proxy there are two, and both have to write the header.

## Check it

Use `demo/invented-transcript.pdf`, never a real transcript.

1. `curl -s http://127.0.0.1:8000/healthz` on the server answers `{"status":"ok","database":"ok"}`.
2. The site opens over HTTPS, and `http://` redirects to it.
3. Ports 3000, 8000 and 5432 do not answer from another computer.
4. Upload a transcript, run an audit and build a plan.
5. No upload is left on disk, and the proxy writes no request bodies. With nginx, look in its `client_body_temp` folder during an upload.
6. Send more than 120 audits within a minute from one computer. It gets "too many requests", and a second computer on another network does not.

## Updates

```sh
git pull
docker compose up --build --detach --wait
```

This also loads a new catalog. The database holds nothing but the catalog, so it needs no backup. To start over, `docker compose down --volumes` deletes it and the next start fills it again.

## Other hosts

A platform that runs containers works too, as long as:

- the web container reaches the API at `API_INTERNAL_ORIGIN`, and the API is not public;
- `python -m gamecock.catalog.seed` runs after `alembic upgrade head` and before the API gets a new version of the catalog;
- the platform does not store or log request bodies, and you know what it writes to `X-Forwarded-For`;
- the API runs as one process. The request limits and solver places are counted in each process, so with several the real limits are that many times higher.

## Before you announce it

The University's website says its content may not be redistributed without permission. The app stores facts and links, not text, but consider asking the University first. [PUBLIC_RELEASE_CHECKLIST.md](../PUBLIC_RELEASE_CHECKLIST.md) covers this and the choice of a license.
