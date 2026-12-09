/*
 * KAIKOU Cloudflare Worker 代理
 * 作用：让公网静态版网页也能调用没有 CORS 头的 API（如阿里云 Token Plan）。
 * 浏览器 -> 本 Worker（带跨域头） -> 白名单内的 API 主机。
 *
 * 部署步骤：
 * 1. 登录 Cloudflare Dashboard
 * 2. 左侧 Workers & Pages -> Create -> 选 Worker
 * 3. 起名（如 kaikou-proxy）-> Deploy
 * 4. 点 Edit code，删掉默认代码，粘贴本文件全部内容 -> Deploy
 * 5. 复制分配的 https://<名字>.<账号>.workers.dev 地址
 * 6. 回到 KAIKOU 网页「设置」：调用方式选「云端代理（Cloudflare Worker）」，
 *    把地址填进「云端代理地址」，保存后测试连接。
 *
 * 安全：只允许 ALLOWED_ORIGINS 里的网站来源调用，只转发到
 * ALLOWED_HOSTS 里的 API 主机，不是开放代理。API Key 只经你自己的
 * Worker 转发到目标接口，不落盘。不要把代理地址公开给陌生人使用。
 * 若你的网页部署在别的域名，把该域名加进 ALLOWED_ORIGINS 后重新部署。
 */

const ALLOWED_ORIGINS = [
  "https://qgc-code.github.io",
];

const ALLOWED_HOSTS = new Set([
  "token-plan.cn-beijing.maas.aliyuncs.com",
  "dashscope.aliyuncs.com",
  "api.deepseek.com",
  "api.moonshot.cn",
  "open.bigmodel.cn",
]);

function corsHeaders(origin) {
  return {
    "Access-Control-Allow-Origin": origin,
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization, X-Kaikou-Target",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  };
}

function jsonError(status, message, origin) {
  const headers = { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" };
  if (origin) Object.assign(headers, corsHeaders(origin));
  return new Response(JSON.stringify({ error: { message, type: "kaikou_proxy_error" } }), { status, headers });
}

export default {
  async fetch(request) {
    const origin = request.headers.get("Origin") || "";
    if (!ALLOWED_ORIGINS.includes(origin)) {
      return jsonError(403, "来源不被允许：本代理只接受 " + ALLOWED_ORIGINS.join(", ") + " 的请求。", null);
    }
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders(origin) });
    }
    if (request.method !== "POST") {
      return jsonError(405, "只接受 POST 请求。", origin);
    }
    const targetBase = request.headers.get("X-Kaikou-Target") || "";
    let target;
    try {
      target = new URL(targetBase);
    } catch (e) {
      return jsonError(400, "缺少或无法解析目标接口地址（X-Kaikou-Target）。", origin);
    }
    if (target.protocol !== "https:" || target.username || target.password ||
        (target.port && target.port !== "443") || target.search || target.hash) {
      return jsonError(400, "目标接口地址不合法：只接受无账号、无查询参数的 https 地址。", origin);
    }
    if (!ALLOWED_HOSTS.has(target.hostname)) {
      return jsonError(403, "目标主机不在白名单内：" + target.hostname, origin);
    }
    const basePath = target.pathname.replace(/\/+$/, "");
    target.pathname = basePath.endsWith("/chat/completions") ? basePath : basePath + "/chat/completions";

    const headers = new Headers();
    const contentType = request.headers.get("Content-Type");
    if (contentType) headers.set("Content-Type", contentType);
    const authorization = request.headers.get("Authorization");
    if (authorization) headers.set("Authorization", authorization);
    const accept = request.headers.get("Accept");
    if (accept) headers.set("Accept", accept);

    let upstream;
    try {
      upstream = await fetch(target.toString(), {
        method: "POST",
        headers,
        body: request.body,
        redirect: "manual",
      });
    } catch (e) {
      return jsonError(502, "代理转发失败，目标接口不可达：" + (e && e.message ? e.message : e), origin);
    }
    const respHeaders = new Headers(corsHeaders(origin));
    const upstreamType = upstream.headers.get("Content-Type");
    if (upstreamType) respHeaders.set("Content-Type", upstreamType);
    respHeaders.set("Cache-Control", "no-store");
    respHeaders.set("Access-Control-Expose-Headers", "Content-Type");
    return new Response(upstream.body, { status: upstream.status, headers: respHeaders });
  },
};
