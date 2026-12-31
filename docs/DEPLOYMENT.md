# Deployment guide

The supported setup is one server that runs the Compose stack behind a reverse proxy with HTTPS. CI builds and tests this stack from a clean clone on every pull request. The proxy examples below were tried on one computer, not on a public server with a real certificate, so go through [the checks](#check-it) before you share the address.

## What you need

- A Linux server with Docker Engine 28 or later and the Compose plugin, and a domain name that points to it. Before version 28, other computers on the same local network could reach ports that are published on `127.0.0.1`.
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
| `WEB_PORT`, `API_PORT` | Change them only when 3000 or 8000 is taken. If you change `WEB_PORT`, put the same number in place of 3000 in the proxy file below. If you change `API_PORT`, use it in place of 8000 in the checks. |

Both ports listen on `127.0.0.1` only, and the database publishes none. Keep it that way: only the proxy should be reachable from outside.

## 2. Start

```sh
docker compose up --build --detach --wait
```

The database is filled from the catalog in the repository before the API starts.

## 3. HTTPS

Both examples forward to port 3000. **Use your own `WEB_PORT` there if you changed it.** Otherwise transcripts go to whatever else listens on 3000.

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

nginx needs a certificate before it accepts this file. With certbot and its nginx plugin:

```sh
sudo certbot certonly --nginx -d planner.example.org --deploy-hook "systemctl reload nginx"
```

Then add the file, with your own domain name in all four places, and run `sudo nginx -t` before you reload nginx.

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
    ssl_certificate /etc/letsencrypt/live/planner.example.org/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/planner.example.org/privkey.pem;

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
- The examples do not cover a CDN in front of the proxy. The nginx example would then write the address of the CDN, and `2` would trust an entry that nobody checked. The proxy first has to accept the header from the CDN's own addresses only: `trusted_proxies` in Caddy, `set_real_ip_from` in nginx. Work out the value from what then arrives, and run check 6 again.

## Check it

Use `demo/invented-transcript.pdf`, never a real transcript.

1. `curl -s http://127.0.0.1:8000/healthz` on the server answers `{"status":"ok","database":"ok"}`.
2. The site opens over HTTPS, and `http://` redirects to it.
3. Port 5432 and the ports in `WEB_PORT` and `API_PORT`, 3000 and 8000 unless you changed them, do not answer from another computer.
4. Upload a transcript, run an audit and build a plan.
5. No upload is written to disk. The demo file is too small to show this, because nginx keeps small uploads in memory. Send a copy of it with 1 MB of zeros at the end, which takes about ten seconds:

   ```sh
   { cat demo/invented-transcript.pdf; head -c 1000000 /dev/zero; } > /tmp/large.pdf
   curl --limit-rate 100k -w '\n%{http_code}\n' -F "file=@/tmp/large.pdf;type=application/pdf" https://planner.example.org/api/v1/transcripts/parse
   ```

   While it runs, look into the proxy's folder for temporary files on the server, for nginx on Debian `/var/lib/nginx/body`. Two things must hold: the folder stays empty, and the answer is the courses of the demo transcript with `200`. With any other answer, such as `413`, the proxy may have refused the file before it read it, and the empty folder proves nothing.

6. The request limit counts each visitor alone. Each address may send 120 audits at once, and gets two more every second. On one computer, use up the allowance and keep it used up:

   ```sh
   while true; do seq 200 | xargs -P 20 -I{} curl -s -o /dev/null -w '%{http_code}\n' -X POST \
     -H 'Content-Type: application/json' -d '{}' https://planner.example.org/api/v1/audit | sort | uniq -c; done
   ```

   In the first round about 120 answers are `422`, because the request is empty, and the rest are `429`. Later rounds are nearly all `429`. While it still runs, send 100 requests from a second computer in another network: the same command once, without the loop and with `seq 100`. All 100 answers must be `422`. If most are `429`, all visitors share one allowance: check `FORWARDED_HOPS`. One request is not enough to tell, because a shared allowance also lets one through now and then.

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

The University's website says its content may not be redistributed without permission. The app stores facts and links, and only short excerpts of text, but consider asking the University first. [PUBLIC_RELEASE_CHECKLIST.md](../PUBLIC_RELEASE_CHECKLIST.md) covers this and the choice of a license.
