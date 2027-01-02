import { operate } from "../../../../lib/operations";
import { identity, permitted, open, seal, validOrigin } from "../../../../lib/security";
import { NextRequest, NextResponse } from "next/server";
import { createHash, randomBytes } from "node:crypto";
import { Pool, PoolClient } from "pg";
import { z } from "zod";
import {
  actions,
  sections,
  platform,
  collections,
  validate,
  payload,
  id,
  Row,
  Action,
} from "../../../../lib/catalog";
const globalPool = globalThis as typeof globalThis & { portal?: Pool };
const cookie =
  process.env.NODE_ENV === "production" ? "__Host-smp-admin" : "smp-admin";
const options = {
  httpOnly: true,
  path: "/",
  sameSite: "strict" as const,
  secure: process.env.NODE_ENV === "production",
};
function result(data: unknown, status = 200) {
  return NextResponse.json(data ?? {}, {
    status,
    headers: {
      "Cache-Control": "private, no-store",
      "X-Content-Type-Options": "nosniff",
    },
  });
}
class Failure extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}
const fail = (status: number, msg: string): never => {
  throw new Failure(status, msg);
};
const hash = (value: string) =>
  createHash("sha256").update(value).digest("hex");
const input = z
  .object({
    society: id.optional(),
    record: id.optional(),
    user: id.optional(),
    fields: z.record(z.string(), z.unknown()).default({}),
    page: z.number().int().min(0).max(100000).default(0),
    query: z.string().max(80).default(""),
  })
  .strict();
const tokens = z.object({
  access_token: z.string().min(1),
  refresh_token: z.string().min(1),
  refresh_expires_at: z.string(),
});
async function send(
  path: string,
  method = "GET",
  data?: unknown,
  token?: string,
  retryKey?: string,
) {
  const base = process.env.BACKEND_URL || "http://127.0.0.1:8000";
  const response = await fetch(
    base + "/api/v1/" + path,
    {
      method,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(12000),
      headers: {
        "Content-Type": "application/json",
        ...(retryKey ? {"Idempotency-Key":retryKey} : {}),
        ...(token ? { Authorization: "Bearer " + token } : {}),
      },
      body: data === undefined ? undefined : JSON.stringify(data),
    },
  );
  if (response.status === 204) return {};
  if (response.ok && path.includes("/content?token=")) {
    const mime = response.headers.get("content-type")?.split(";")[0];
    const ext = mime==="application/pdf" ? "pdf" : mime==="image/png" ? "png" : mime==="image/jpeg" ? "jpg" : null;
    if (!ext || !response.body) return fail(502,"Unsupported document.");
    return new NextResponse(response.body,{headers:{
      "Content-Type":"application/octet-stream",
      "Content-Disposition":'attachment; filename="application-proof.'+ext+'"',
      "Cache-Control":"private, no-store",
      "Content-Security-Policy":"sandbox",
      "X-Content-Type-Options":"nosniff",
    }});
  }
  const json = await response.json().catch(() => null);
  if (!response.ok) {
    const status = response.status;
    const detail = json?.detail;
    const message =
      status >= 500
        ? "Backend failed. Check the demo database and API log."
        : status === 401
          ? path === "auth/login"
            ? "Check your email and password."
            : "Session expired. Sign in again."
          : status === 429
            ? "Too many attempts. Retry after " +
              (response.headers.get("retry-after") || 60) +
              " seconds."
            : typeof detail === "string"
              ? detail
              : status === 422
                ? "Check the submitted fields."
                : "Request failed (" + status + ").";
    fail(status, message);
  }
  if (!json) fail(502, "Unexpected API response.");
  return json;
}
function context(raw: unknown) {
  return identity(raw) ?? fail(403, "An active administrator role is required.");
}
function expiry(raw: string) {
  const time = Date.parse(raw);
  if (!Number.isFinite(time) || time <= Date.now()) return fail(401, "Session expired.");
  return new Date(time);
}
async function work(db: PoolClient, key: string, op: string, body: unknown) {
  if (op === "login") {
    const credentials = z
      .object({ email: z.email(), password: z.string().min(1).max(1024) })
      .parse(body);
    const t = tokens.parse(await send("auth/login", "POST", credentials));
    try {
      const who = context(
        await send("auth/me", "GET", undefined, t.access_token),
      );
      const sid = randomBytes(32).toString("hex");
      await db.query(
        "DELETE FROM admin_web.sessions_v2 WHERE expires<=now() OR key_hash=$1",
        [key],
      );
      const k = hash(sid);
      const until = expiry(t.refresh_expires_at);
      await db.query(
        "INSERT INTO admin_web.sessions_v2(key_hash,access_token,refresh_token,expires) VALUES($1,$2,$3,$4)",
        [k, seal(t.access_token, k + ":access"), seal(t.refresh_token, k + ":refresh"), until],
      );
      const res = result(who);
      res.cookies.set(cookie, sid, {
        ...options,
        expires: until,
      });
      return res;
    } catch (e) {
      await send("auth/logout", "POST", {
        refresh_token: t.refresh_token,
      }).catch(() => {});
      throw e;
    }
  }
  const row = (
    await db.query(
      "SELECT * FROM admin_web.sessions_v2 WHERE key_hash=$1 AND expires>clock_timestamp() FOR UPDATE",
      [key],
    )
  ).rows[0];
  if (row && row.expires.getTime() <= Date.now()) return fail(401, "Session expired.");
  if (row) {
    row.access_token = open(row.access_token, key + ":access");
    row.refresh_token = open(row.refresh_token, key + ":refresh");
  }
  if (op === "logout") {
    let revoked = true;
    if (row)
      await send("auth/logout", "POST", {
        refresh_token: row.refresh_token,
      }).catch(() => {
        revoked = false;
      });
    await db.query("DELETE FROM admin_web.sessions_v2 WHERE key_hash=$1", [key]);
    return result({ revoked });
  }
  if (!row) fail(401, "Sign in required.");
  let rotated = false;
  async function api(path: string, method = "GET", data?: unknown) {
    const retryKey = method==="POST" && /^approvals\/[^/]+\/(review|clarification|approve|reject)$/.test(path) ? randomBytes(16).toString("hex") : undefined;
    try {
      return await send(path, method, data, row.access_token, retryKey);
    } catch (err) {
      if (!(err instanceof Failure) || err.status !== 401 || rotated) throw err;
      rotated = true;
      const t = await send("auth/refresh", "POST", {
        refresh_token: row.refresh_token,
      })
        .then((v) => tokens.parse(v))
        .catch((e) => {
          if (e instanceof Failure && [400,401,403,422].includes(e.status))
            return fail(401, "Session expired. Sign in again.");
          throw e;
        });
      const updated = await db.query(
        "UPDATE admin_web.sessions_v2 SET access_token=$1,refresh_token=$2,expires=least(expires,$3) WHERE key_hash=$4 AND expires>clock_timestamp()",
        [seal(t.access_token, key + ":access"), seal(t.refresh_token, key + ":refresh"), expiry(t.refresh_expires_at), key],
      );
      if (!updated.rowCount) return fail(401, "Session expired.");
      Object.assign(row, t);
      return send(path, method, data, t.access_token, retryKey);
    }
  }
  const who = context(await api("auth/me"));
  if (op === "me") return result(who);
  if(op==="operations"){
    const output = await operate(who,body,api,fail);
    return output instanceof NextResponse ? output : result(output);
  }
  const q = input.parse(body);
  const s = q.society || "";
  const action = Object.hasOwn(actions, op) ? actions[op as Action] : undefined;
  const section = action?.section ?? sections.find(x=>x===op);
  if (!section) return fail(404, "Unknown operation.");
  if (platform(section)) {
    if (!who.platform) fail(403, "Platform access required.");
  } else if (
    !s ||
    (!who.platform && !who.choices.some((c) => c.society_id === s))
  )
    fail(403, "Select an authorized society.");
  if (!who.platform) {
    const choice = who.choices.find(c => c.society_id === s);
    if (!choice || !permitted(choice.permissions, section, !!action))
      return fail(403, "Insufficient permissions.");
  }
  const list = async (path: string) => {
    const v = await api(path);
    if (!Array.isArray(v) && !Array.isArray(v.items))
      fail(502, "Unexpected list shape.");
    return {
      items: (Array.isArray(v) ? v : v.items) as Row[],
      total: Number(v.total ?? v.length ?? v.items.length),
    };
  };
  const [, pk, route] = collections[section];
  const substitute = (p: string) =>
    p
      .split("/")
      .map((k) => (k === "S" ? s : k === "I" ? id.parse(q.record) : k))
      .join("/")
      .replace("society_id=S", "society_id=" + s);
  if (!action) {
    if (section === "administrators")
      return result({ items: [], total: 0, pending: true });
    if (section === "floors") {
      const buildings = await list(substitute(collections.buildings[2]));
      if (!buildings.items.some((b) => b.building_id === q.record))
        fail(403, "Invalid building.");
    }
    let path = substitute(route);
    if (["societies", "audit"].includes(section)) {
      const search = new URLSearchParams({
        limit: "20",
        offset: String(q.page * 20),
      });
      if (q.query)
        search.set(section === "audit" ? "action" : "search", q.query);
      path += (path.includes("?") ? "&" : "?") + search;
    }
    return result(await list(path));
  }
  const a = op as Action;
  let data: Row;
  try {
    data = validate(action.fields, q.fields);
  } catch (err) {
    return fail(422, (err as Error).message);
  }
  if (action.row && !platform(section)) {
    const target = (await list(substitute(route))).items.find((x) => x[pk] === q.record);
    if (!target || target.society_id !== s)
      fail(404, "Record unavailable in this society.");
    try {
      data = validate(action.fields, q.fields, target);
    } catch (e) {
      return fail(422, (e as Error).message);
    }
  }
  let path = substitute(action.path);
  if (path.includes("/U"))
    path = path.replace("/U", "/" + id.parse(data.user_id ?? q.user));
  if (path.includes("/M"))
    path = path.replace("/M", "/" + id.parse(data.membership_id));
  if (path.endsWith("/R")) {
    const role = (await list("rbac/roles")).items.find(
      (r) => r.code === "society_admin" && r.is_active,
    );
    path = path.replace("/R", "/" + id.parse(role?.role_id));
  }
  const value = payload(a, data, s);
  const response = await api(
    path,
    action.method,
    Object.keys(value).length ? value : undefined,
  );
  return result({
    saved: true,
    user_id: response.user_id,
    membership_id: response.membership_id,
  });
}
export async function POST(
  req: NextRequest,
  ctx: { params: Promise<{ path: string[] }> },
) {
  const { path } = await ctx.params;
  const op = path[0];
  if (Number(req.headers.get("content-length")) > 32768)
    return result({ detail: "Request too large." }, 413);
  if (
    path.length !== 1 ||
    !validOrigin(req.headers, process.env.PORTAL_ORIGIN ||
      (process.env.NODE_ENV === "production" ? "" : req.nextUrl.origin))
  )
    return result({ detail: "Invalid request origin or headers." }, 403);
  const sid = req.cookies.get(cookie)?.value || "";
  if (!sid && op !== "login" && op !== "logout")
    return result({ detail: "Sign in required." }, 401);
  const key = hash(sid);
  let db: PoolClient | undefined;
  let res: NextResponse;
  try {
    const reader = req.body?.getReader();
    if (!reader) return result({ detail: "JSON body required." }, 400);
    let length = 0;
    const parts: Uint8Array[] = [];
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      length += chunk.value.length;
      if (length > 32768) {
        await reader.cancel();
        return result({ detail: "Request too large." }, 413);
      }
      parts.push(chunk.value);
    }
    let body: unknown;
    try {
      body = JSON.parse(Buffer.concat(parts).toString("utf8"));
    } catch {
      return result({ detail: "Invalid JSON." }, 400);
    }
    if (!process.env.PORTAL_DATABASE_URL)
      fail(
        503,
        "Portal session database missing. Run setup-dev.ps1, then restart Next.js.",
      );
    if (new URL(process.env.PORTAL_DATABASE_URL!).username !== "smp_portal")
      return result({ detail: "Dedicated session login required." }, 503);
    const pool = (globalPool.portal ??= new Pool({
      connectionString: process.env.PORTAL_DATABASE_URL,
      max: 12,
      statement_timeout: 15000,
      connectionTimeoutMillis: 5000,
    }));
    db = await pool.connect();
    await db.query("BEGIN");
    try {
      res = await work(db, key, op, body);
    } catch (e) {
      if (e instanceof Failure && e.status === 401 && op !== "login")
        await db.query("DELETE FROM admin_web.sessions_v2 WHERE key_hash=$1", [
          key,
        ]);
      // Commit any successful refresh even if a later upstream call failed.
      if (!(e instanceof Failure || e instanceof z.ZodError)) {
        if (op === "login") throw e;
        e = new Failure(503, "Service unavailable. Check before retrying.");
      }
      res = result(
        {
          detail: e instanceof Failure ? e.message : "Invalid request fields.",
        },
        e instanceof Failure ? e.status : 422,
      );
    }
    await db.query("COMMIT");
  } catch {
    if (db) await db.query("ROLLBACK").catch(() => {});
    res = result(
      {
        detail:
          "Portal service unavailable. Check PostgreSQL and FastAPI. Refresh before retrying a change.",
      },
      503,
    );
  } finally {
    db?.release();
  }
  if (op === "logout" || (res.status === 401 && op !== "login"))
    res.cookies.set(cookie, "", { ...options, maxAge: 0 });
  return res;
}
