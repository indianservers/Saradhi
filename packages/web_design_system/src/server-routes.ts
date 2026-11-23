import { cookies } from "next/headers";
import { createHash } from "node:crypto";
import { isSameOrigin } from "./request-origin";

const uuid = "[0-9a-fA-F-]{36}";
const readRoutes = [
  /^api\/v1\/compliance\/catalog$/,
  /^api\/v1\/compliance\/review-queue$/,
  new RegExp(`^api/v1/compliance/cities/${uuid}/policy$`),
  new RegExp(`^api/v1/compliance/(partner|restaurant)/${uuid}/review$`),
  new RegExp(`^api/v1/compliance/documents/${uuid}/content$`),
  new RegExp(`^api/v1/deliveries/${uuid}$`),
  /^api\/v1\/me$/,
  /^api\/v1\/me\/consents$/,
  /^api\/v1\/geo\/cities$/,
  /^api\/v1\/operations\/authorized-cities$/,
  /^api\/v1\/merchants\/branches$/,
  /^api\/v1\/ai\/models$/,
  /^api\/v1\/ai\/copilot\/status$/,
  /^api\/v1\/finance\/authorized-organizations$/,
  /^api\/v1\/finance\/refund-approvals$/,
  /^api\/v1\/bulk\/jobs$/,
  /^api\/v1\/bulk\/templates\/branches$/,
  /^api\/v1\/admin\/customers$/,
  /^api\/v1\/admin\/customers-export$/,
  new RegExp(
    `^api/v1/admin/customers/${uuid}(/(orders|payments|addresses|subscriptions|loyalty|referrals|campaigns|support|feedback|privacy|security))?$`,
  ),
  new RegExp(`^api/v1/bulk/imports/${uuid}$`),
  new RegExp(`^api/v1/bulk/imports/${uuid}/errors$`),
  /^api\/v1\/support\/tickets$/,
  new RegExp(`^api/v1/support/tickets/${uuid}/messages$`),
  new RegExp(
    `^api/v1/operations/cities/${uuid}/(dispatch|fleet|pilot-incidents)$`,
  ),
];
const writeRoutes = [
  new RegExp(`^api/v1/compliance/cities/${uuid}/policy$`),
  new RegExp(`^api/v1/compliance/(partner|restaurant)/${uuid}/decision$`),
  new RegExp(`^api/v1/compliance/documents/${uuid}/decision$`),
  new RegExp(`^api/v1/delivery-tasks/${uuid}/offer$`),
  /^api\/v1\/me\/consents$/,
  /^api\/v1\/admin\/customer-segments\/preview$/,
  /^api\/v1\/bulk\/imports$/,
  /^api\/v1\/bulk\/exports$/,
  new RegExp(`^api/v1/bulk/imports/${uuid}/(mapping|validate|dry-run|commit)$`),
  new RegExp(`^api/v1/bulk/jobs/${uuid}/cancel$`),
  new RegExp(`^api/v1/finance/refund-approvals/${uuid}/decision$`),
  new RegExp(
    `^api/v1/operations/pilot-incidents/${uuid}/(acknowledge|resolve)$`,
  ),
  new RegExp(`^api/v1/support/tickets/${uuid}/(claim|messages|resolve)$`),
];

function responseError(message: string, status: number) {
  return Response.json({ detail: message }, { status });
}

function sameOrigin(request: Request) {
  return isSameOrigin(request);
}

function apiBase() {
  const base = process.env.API_BASE_URL ?? "http://127.0.0.1:8000";
  const parsed = new URL(base);
  if (
    parsed.protocol !== "https:" &&
    parsed.hostname !== "localhost" &&
    parsed.hostname !== "127.0.0.1"
  ) {
    throw new Error("API_BASE_URL must use HTTPS outside local development");
  }
  return parsed;
}

type RefreshedSession = {
  access_token: string;
  refresh_token: string;
  expires_in: number;
};
// Coalesce concurrent requests in this server process so a dashboard's
// parallel reads do not submit the same rotating refresh token twice.
// Completed results are not cached; backend replay/revocation checks remain.
type PendingRefresh = { work?: Promise<RefreshedSession | null>; users: number };
// Next can instantiate a server module more than once during development.
// Keep the in-flight coordinator shared by those instances in this process.
const refreshRuntime = globalThis as typeof globalThis & {
  quickbuddyPendingRefreshes?: Map<string, PendingRefresh>;
};
const pendingRefreshes = refreshRuntime.quickbuddyPendingRefreshes ??= new Map<string, PendingRefresh>();
function retainRefresh(raw: string) {
  const key = createHash("sha256").update(raw).digest("hex");
  const pending = pendingRefreshes.get(key) ?? { users: 0 };
  pending.users += 1;
  pendingRefreshes.set(key, pending);
}
function refreshSession(raw: string): Promise<RefreshedSession | null> {
  const key = createHash("sha256").update(raw).digest("hex");
  const pending = pendingRefreshes.get(key)!;
  if (pending.work) return pending.work;
  const work = (async () => {
      const response = await fetch(new URL("/api/v1/auth/refresh", apiBase()), {
        method: "POST",
        headers: { "content-type": "application/json", accept: "application/json" },
        body: JSON.stringify({ refresh_token: raw }),
        cache: "no-store",
        signal: AbortSignal.timeout(10_000),
      });
      if (!response.ok) return null;
      const session = (await response.json()) as Partial<RefreshedSession>;
      return session.access_token && session.refresh_token && session.expires_in
        ? session as RefreshedSession : null;
  })();
  pending.work = work;
  return work;
}
function releaseRefresh(raw: string) {
  const key = createHash("sha256").update(raw).digest("hex");
  const pending = pendingRefreshes.get(key);
  if (pending && --pending.users === 0) pendingRefreshes.delete(key);
}

export async function backendProxy(request: Request, path: string[]) {
  const route = path.join("/");
  const method = request.method.toUpperCase();
  const allowed =
    method === "GET"
      ? readRoutes.some((pattern) => pattern.test(route))
      : method === "POST" && writeRoutes.some((pattern) => pattern.test(route));
  if (!allowed)
    return responseError("Backend route is not allowed by this proxy.", 404);
  if (method !== "GET" && !sameOrigin(request))
    return responseError("Cross-origin request rejected.", 403);

  const jar = await cookies();
  const token = jar.get("qb_access")?.value;
  const refreshToken = jar.get("qb_refresh")?.value;
  if (!token && !refreshToken)
    return responseError("Authentication required.", 401);
  // Retain at request entry, before the upstream call: another request can
  // rotate the token while this request is still waiting for its first 401.
  if (refreshToken) retainRefresh(refreshToken);
  try {
  const upstream = new URL(`/${route}`, apiBase());
  upstream.search = new URL(request.url).search;
  const headers = new Headers({
    accept: "application/json",
    ...(token ? { authorization: `Bearer ${token}` } : {}),
  });
  for (const header of ["idempotency-key", "x-bulk-entity"]) {
    const value = request.headers.get(header);
    if (value) headers.set(header, value);
  }
  let body: string | undefined;
  if (method !== "GET") {
    const length = Number(request.headers.get("content-length") ?? "0");
    const contentType =
      request.headers.get("content-type")?.toLowerCase() ?? "";
    const isCsv =
      route === "api/v1/bulk/imports" && contentType.startsWith("text/csv");
    if (!isCsv && !contentType.startsWith("application/json"))
      return responseError(
        "JSON or supported CSV content type is required.",
        415,
      );
    const maxBytes = isCsv ? 5 * 1024 * 1024 : 16_384;
    if (length > maxBytes)
      return responseError("Request body is too large.", 413);
    headers.set(
      "content-type",
      isCsv ? "text/csv; charset=utf-8" : "application/json",
    );
    body = await request.text();
    if (new TextEncoder().encode(body).byteLength > maxBytes)
      return responseError("Request body is too large.", 413);
  }
    // Expired access cookies disappear from the browser before an upstream
    // request can return 401. Use the same validated refresh path in that case.
    let response = token ? await fetch(upstream, {
      method,
      headers,
      body,
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    }) : responseError("Authentication required.", 401);
    if (response.status === 401) {
      if (refreshToken) {
        const session = await refreshSession(refreshToken);
        if (session) {
          if (
            session.access_token &&
            session.refresh_token &&
            session.expires_in
          ) {
            const secure = new URL(request.url).protocol === "https:";
            const options = {
              httpOnly: true,
              secure,
              sameSite: "lax" as const,
              path: "/",
            };
            jar.set("qb_access", session.access_token, {
              ...options,
              maxAge: session.expires_in,
            });
            jar.set("qb_refresh", session.refresh_token, {
              ...options,
              maxAge: 60 * 60 * 24 * 30,
            });
            headers.set("authorization", `Bearer ${session.access_token}`);
            response = await fetch(upstream, {
              method,
              headers,
              body,
              cache: "no-store",
              signal: AbortSignal.timeout(10_000),
            });
          }
        } else {
          jar.delete("qb_access");
          jar.delete("qb_refresh");
        }
      }
    }
    return new Response(response.body, {
      status: response.status,
      headers: {
        "content-type":
          response.headers.get("content-type") ?? "application/json",
        "cache-control": "no-store",
        "x-content-type-options": "nosniff",
        ...(response.headers.get("content-disposition")
          ? {
              "content-disposition": response.headers.get(
                "content-disposition",
              )!,
            }
          : {}),
      },
    });
  } catch {
    return responseError("Configured backend is unavailable.", 503);
  } finally {
    if (refreshToken) releaseRefresh(refreshToken);
  }
}

export async function sessionRoute(request: Request) {
  if (!sameOrigin(request))
    return responseError("Cross-origin request rejected.", 403);
  const jar = await cookies();
  const base = apiBase();
  if (request.method === "POST") {
    const length = Number(request.headers.get("content-length") ?? "0");
    if (length > 8_192) return responseError("Request body is too large.", 413);
    if (
      !request.headers
        .get("content-type")
        ?.toLowerCase()
        .startsWith("application/json")
    ) {
      return responseError("JSON content type is required.", 415);
    }
    let credentials: unknown;
    try {
      credentials = await request.json();
    } catch {
      return responseError("Invalid sign-in request.", 400);
    }
    if (
      !credentials ||
      typeof credentials !== "object" ||
      !("email" in credentials) ||
      !("password" in credentials) ||
      typeof credentials.email !== "string" ||
      typeof credentials.password !== "string"
    ) {
      return responseError("Email and password are required.", 400);
    }
    try {
      const upstream = await fetch(new URL("/api/v1/auth/login", base), {
        method: "POST",
        headers: {
          "content-type": "application/json",
          accept: "application/json",
        },
        body: JSON.stringify(credentials),
        cache: "no-store",
        signal: AbortSignal.timeout(10_000),
      });
      if (!upstream.ok)
        return new Response(upstream.body, {
          status: upstream.status,
          headers: {
            "content-type": "application/json",
            "cache-control": "no-store",
          },
        });
      const token = (await upstream.json()) as {
        access_token?: string;
        refresh_token?: string;
        expires_in?: number;
      };
      if (!token.access_token || !token.refresh_token || !token.expires_in)
        return responseError(
          "Authentication provider returned an invalid session.",
          502,
        );
      const secure = new URL(request.url).protocol === "https:";
      const options = {
        httpOnly: true,
        secure,
        sameSite: "lax" as const,
        path: "/",
      };
      jar.set("qb_access", token.access_token, {
        ...options,
        maxAge: token.expires_in,
      });
      jar.set("qb_refresh", token.refresh_token, {
        ...options,
        maxAge: 60 * 60 * 24 * 30,
      });
      return Response.json(
        { authenticated: true },
        { headers: { "cache-control": "no-store" } },
      );
    } catch {
      return responseError("Configured backend is unavailable.", 503);
    }
  }

  if (request.method === "DELETE") {
    const access = jar.get("qb_access")?.value;
    const refresh = jar.get("qb_refresh")?.value;
    if (access && refresh) {
      try {
        await fetch(new URL("/api/v1/auth/logout", base), {
          method: "POST",
          headers: {
            authorization: `Bearer ${access}`,
            "content-type": "application/json",
          },
          body: JSON.stringify({ refresh_token: refresh }),
          cache: "no-store",
          signal: AbortSignal.timeout(10_000),
        });
      } catch {
        /* Always clear the local session, including during an outage. */
      }
    }
    jar.delete("qb_access");
    jar.delete("qb_refresh");
    return Response.json(
      { authenticated: false },
      { headers: { "cache-control": "no-store" } },
    );
  }
  return responseError("Method not allowed.", 405);
}
