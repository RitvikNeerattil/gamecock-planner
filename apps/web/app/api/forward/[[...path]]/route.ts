import type { NextRequest } from "next/server";

const hopByHopHeaders = [
  "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
  "te", "trailer", "transfer-encoding", "upgrade",
];

function endToEndHeaders(incoming: Headers) {
  const headers = new Headers(incoming);
  for (const field of incoming.get("connection")?.split(",") ?? []) {
    const name = field.trim();
    if (name) headers.delete(name);
  }
  for (const name of hopByHopHeaders) headers.delete(name);
  return headers;
}

async function forward(
  request: NextRequest,
  context: { params: Promise<{ path?: string[] }> },
) {
  try {
    const { path = [] } = await context.params;
    if (path.some((segment) => segment === "." || segment === "..")) {
      return new Response(null, { status: 404 });
    }
    const origin = process.env.API_INTERNAL_ORIGIN ?? "http://127.0.0.1:8000";
    const url = new URL(`/api/${path.map(encodeURIComponent).join("/")}`, origin);
    url.search = request.nextUrl.search;

    const headers = endToEndHeaders(request.headers);
    headers.delete("host");
    // The web server has already answered it, and fetch refuses to send it.
    headers.delete("expect");
    headers.set("accept-encoding", "identity");

    // Hand the request stream directly to Node fetch without reading or spooling it.
    const init: RequestInit & { duplex: "half" } = {
      method: request.method,
      headers,
      body: request.body,
      signal: request.signal,
      duplex: "half",
      cache: "no-store",
      redirect: "manual",
    };
    const upstream = await fetch(url, init);
    const responseHeaders = endToEndHeaders(upstream.headers);
    if (responseHeaders.has("content-encoding")) {
      // Fetch decoded the upstream body, so the original encoding and length no longer apply.
      responseHeaders.delete("content-encoding");
      responseHeaders.delete("content-length");
    }
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch {
    return Response.json(
      { detail: { code: "api-unavailable", message: "The planner service is not available." } },
      { status: 502, headers: { "Cache-Control": "no-store" } },
    );
  }
}

export {
  forward as GET,
  forward as HEAD,
  forward as POST,
  forward as PUT,
  forward as PATCH,
  forward as DELETE,
  forward as OPTIONS,
};
