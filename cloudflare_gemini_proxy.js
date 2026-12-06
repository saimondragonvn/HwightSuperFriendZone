// Dán toàn bộ code này vào Cloudflare Workers (miễn phí 100.000 req/ngày)
// Sau đó dán URL Worker (VD: https://gemini-proxy.yourname.workers.dev)
// vào Web Dashboard -> AI & Gemini Keys -> GEMINI_BASE_URL (hoặc .env)
export default {
  async fetch(request) {
    const url = new URL(request.url);
    url.hostname = "generativelanguage.googleapis.com";
    const headers = new Headers(request.headers);
    headers.delete("host");
    headers.delete("cf-connecting-ip");
    headers.delete("x-forwarded-for");
    return fetch(new Request(url.toString(), {
      method: request.method,
      headers,
      body: request.method === "GET" || request.method === "HEAD" ? undefined : request.body,
    }));
  },
};
