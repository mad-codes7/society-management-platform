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
const profile = z.object({
  email: z.string(),
  user_id: id,
  is_super_admin: z.boolean(),
  is_active: z.boolean(),
  memberships: z.array(
    z.object({ membership_id: id, society_id: id, status: z.string() }),
  ),
});
async function send(
  path: string,
  method = "GET",
  data?: unknown,
  token?: string,
) {
  const base = process.env.BACKEND_URL || "http://127.0.0.1:8000";
  const response = await fetch(
    base + (path === "openapi.json" ? "/" : "/api/v1/") + path,
    {
      method,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(12000),
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: "Bearer " + token } : {}),
      },
      body: data === undefined ? undefined : JSON.stringify(data),
    },
  );
  if (response.status === 204) return {};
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
async function context(db: PoolClient, raw: unknown) {
  const me = profile.parse(raw);
  if (!me.is_active) fail(403, "Inactive account.");
  const choices = me.is_super_admin
    ? []
    : (
        await db.query(
          "SELECT society_id,name,membership_id FROM admin_web.admins WHERE user_id=$1 AND enabled ORDER BY name",
          [me.user_id],
        )
      ).rows.filter((r) =>
        me.memberships.some(
          (m) =>
            m.status === "ACTIVE" &&
            m.membership_id === r.membership_id &&
            m.society_id === r.society_id,
        ),
      );
  if (!me.is_super_admin && !choices.length)
    fail(403, "An active society administrator role is required.");
  return { email: me.email, platform: me.is_super_admin, choices };
}
async function work(db: PoolClient, key: string, op: string, body: unknown) {
  if (op === "login") {
    const credentials = z
      .object({ email: z.email(), password: z.string().min(1).max(1024) })
      .parse(body);
    const t = tokens.parse(await send("auth/login", "POST", credentials));
    try {
      const who = await context(
        db,
        await send("auth/me", "GET", undefined, t.access_token),
      );
      const sid = randomBytes(32).toString("hex");
      await db.query(
        "DELETE FROM admin_web.sessions WHERE expires<=now() OR key_hash=$1",
        [key],
      );
      await db.query("INSERT INTO admin_web.sessions VALUES($1,$2,$3,$4)", [
        hash(sid),
        t.access_token,
        t.refresh_token,
        t.refresh_expires_at,
      ]);
      const res = result(who);
      res.cookies.set(cookie, sid, {
        ...options,
        expires: new Date(t.refresh_expires_at),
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
      "SELECT * FROM admin_web.sessions WHERE key_hash=$1 AND expires>now() FOR UPDATE",
      [key],
    )
  ).rows[0];
  if (op === "logout") {
    let revoked = true;
    if (row)
      await send("auth/logout", "POST", {
        refresh_token: row.refresh_token,
      }).catch(() => {
        revoked = false;
      });
    await db.query("DELETE FROM admin_web.sessions WHERE key_hash=$1", [key]);
    return result({ revoked });
  }
  if (!row) fail(401, "Sign in required.");
  let rotated = false;
  async function api(path: string, method = "GET", data?: unknown) {
    try {
      return await send(path, method, data, row.access_token);
    } catch (err) {
      if (!(err instanceof Failure) || err.status !== 401 || rotated) throw err;
      rotated = true;
      const t = await send("auth/refresh", "POST", {
        refresh_token: row.refresh_token,
      })
        .then((v) => tokens.parse(v))
        .catch(() => fail(401, "Session expired. Sign in again."));
      await db.query(
        "UPDATE admin_web.sessions SET access_token=$1,refresh_token=$2,expires=$3 WHERE key_hash=$4",
        [t.access_token, t.refresh_token, t.refresh_expires_at, key],
      );
      Object.assign(row, t);
      return send(path, method, data, t.access_token);
    }
  }
  const who = await context(db, await api("auth/me"));
  if (op === "me") return result(who);
  const q = input.parse(body);
  const s = q.society || "";
  const action = Object.hasOwn(actions, op) ? actions[op as Action] : undefined;
  const section =
    op === "reviewFile"
      ? "approvals"
      : (action?.section ?? sections.find((x) => x === op));
  if (!section) return fail(404, "Unknown operation.");
  if (platform(section)) {
    if (!who.platform) fail(403, "Platform access required.");
  } else if (
    !s ||
    (!who.platform && !who.choices.some((c) => c.society_id === s))
  )
    fail(403, "Select an authorized society.");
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
  if (section === "approvals") {
    const spec = await send("openapi.json");
    if (
      process.env.ENABLE_MB02 !== "true" ||
      !spec.paths?.["/api/v1/approvals/societies/{society_id}"]?.get
    ) {
      if (action || op === "reviewFile") fail(409, "Approval API unavailable.");
      return result({ items: [], total: 0, pending: true });
    }
  }
  if (op === "reviewFile") {
    const route = "approvals/" + id.parse(q.record);
    const file = await api(route);
    if (file.society_id !== s) fail(404, "Record unavailable in this society.");
    const history = await api(route + "/history");
    const documents = await api(route + "/documents");
    return result({ file, history, documents });
  }
  if (!action) {
    if (section === "administrators") {
      const rows = (
        await db.query("SELECT * FROM admin_web.admins ORDER BY name,email")
      ).rows;
      return result({ items: rows, total: rows.length });
    }
    if (section === "floors") {
      const buildings = await list(substitute(collections.buildings[2]));
      if (!buildings.items.some((b) => b.building_id === q.record))
        fail(403, "Invalid building.");
    }
    let path = substitute(route);
    if (["societies", "audit", "approvals"].includes(section)) {
      const search = new URLSearchParams({
        limit: "20",
        offset: String(q.page * 20),
      });
      if (q.query && section !== "approvals")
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
    const target =
      section === "approvals"
        ? await api("approvals/" + id.parse(q.record))
        : (await list(substitute(route))).items.find((x) => x[pk] === q.record);
    if (!target || target.society_id !== s)
      fail(404, "Record unavailable in this society.");
    try {
      data = validate(action.fields, q.fields, target);
    } catch (e) {
      return fail(422, (e as Error).message);
    }
    if (
      section === "approvals" &&
      target.submission_version !== data.submission_version
    )
      fail(409, "Submission changed. Reload before reviewing.");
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
    req.headers.get("origin") !==
      (process.env.PORTAL_ORIGIN || req.nextUrl.origin) ||
    req.headers.get("content-type") !== "application/json" ||
    req.headers.get("x-portal") !== "1"
  )
    return result({ detail: "Invalid request origin or headers." }, 403);
  const sid = req.cookies.get(cookie)?.value || "";
  if (!sid && op !== "login" && op !== "logout")
    return result({ detail: "Sign in required." }, 401);
  const key = hash(sid);
  let db: PoolClient | undefined;
  let res: NextResponse;
  try {
    const body = await req.json();
    if (!process.env.PORTAL_DATABASE_URL)
      fail(
        503,
        "Portal session database missing. Run start-dev.ps1, then restart Next.js.",
      );
    const pool = (globalPool.portal ??= new Pool({
      connectionString: process.env.PORTAL_DATABASE_URL,
      max: 12,
      connectionTimeoutMillis: 5000,
    }));
    db = await pool.connect();
    await db.query("BEGIN");
    try {
      res = await work(db, key, op, body);
    } catch (e) {
      if (e instanceof Failure && e.status === 401 && op !== "login")
        await db.query("DELETE FROM admin_web.sessions WHERE key_hash=$1", [
          key,
        ]);
      if (!(e instanceof Failure || e instanceof z.ZodError)) throw e;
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
