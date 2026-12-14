// Cloudflare Workers Reverse Proxy cho Google Gemini (miễn phí 100.000 req/ngày)
// Khuyến nghị bật Smart Placement trong Cloudflare Dashboard -> Worker -> Settings -> Placement
// Sau đó dán URL Worker (VD: https://gemini-proxy.yourname.workers.dev)
// vào Web Dashboard -> AI & Gemini Keys -> GEMINI_BASE_URL (hoặc .env)
export default {
  async fetch(request) {
    const incomingUrl = new URL(request.url);

    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
          "Access-Control-Allow-Headers": "Content-Type, Authorization, x-goog-api-key",
        },
      });
    }

    if (incomingUrl.pathname === "/" || incomingUrl.pathname === "/health") {
      return new Response(
        JSON.stringify({ ok: true, service: "gemini-proxy", target: "generativelanguage.googleapis.com" }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    }

    const targetUrl = new URL(incomingUrl.pathname + incomingUrl.search, "https://generativelanguage.googleapis.com");
    const cleanHeaders = new Headers();
    const contentType = request.headers.get("content-type");
    if (contentType) cleanHeaders.set("content-type", contentType);
    const apiKey = request.headers.get("x-goog-api-key");
    if (apiKey) cleanHeaders.set("x-goog-api-key", apiKey);
    cleanHeaders.set("accept", "application/json");
    cleanHeaders.set("user-agent", "GeminiProxyWorker/2.0");

    const resp = await fetch(targetUrl.toString(), {
      method: request.method,
      headers: cleanHeaders,
      body: request.method === "GET" || request.method === "HEAD" ? undefined : request.body,
    });

    const outHeaders = new Headers(resp.headers);
    outHeaders.set("Access-Control-Allow-Origin", "*");
    return new Response(resp.body, {
      status: resp.status,
      statusText: resp.statusText,
      headers: outHeaders,
    });
  },
};
