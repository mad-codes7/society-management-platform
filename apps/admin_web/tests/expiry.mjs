// Only modify this test's session in a marked demo database.
import {seal} from "../lib/security.ts";
import { Pool } from "pg";
import { createHash } from "node:crypto";
import assert from "node:assert/strict";
const base = "http://localhost:3001";
const db = new Pool({ connectionString: process.env.PORTAL_DATABASE_URL });
const { rows } = await db.query(
  "SELECT current_database() AS db,shobj_description(oid,'pg_database') AS marker FROM pg_database WHERE datname=current_database()",
);
assert.equal(rows[0].db, "society_management_demo");
assert.equal(rows[0].marker, "SMP local synthetic demo only");
let cookie = "";
async function post(op, data = {}) {
  return fetch(base + "/api/backend/" + op, {
    method: "POST",
    headers: {
      "X-Portal": "1",
      "Content-Type": "application/json",
      Origin: base,
      Cookie: cookie,
    },
    body: JSON.stringify(data),
  });
}
const login = await post("login", {
  email: "demo.indigo.admin@example.com",
  password: process.env.DEMO_SEED_PASSWORD,
});
assert.equal(login.status, 200);
cookie = login.headers.get("set-cookie").split(";")[0];
const key = createHash("sha256").update(cookie.split("=")[1]).digest("hex");
const update = await db.query(
  "UPDATE admin_web.sessions_v2 SET access_token=$2 WHERE key_hash=$1",
  [key, seal("expired-test", key + ":access")],
);
assert.equal(update.rowCount, 1);
const checks = await Promise.all([post("me"), post("me"), post("me")]);
assert.deepEqual(
  checks.map((r) => r.status),
  [200, 200, 200],
);
await db.query(
  "UPDATE admin_web.sessions_v2 SET expires=now()-interval '1 second' WHERE key_hash=$1",
  [key],
);
assert.equal((await post("me")).status, 401);
await db.end();
console.log(
  "Serialized access-token recovery and terminal session expiry passed",
);
