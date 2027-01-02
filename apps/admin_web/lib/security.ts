import { createCipheriv, createDecipheriv, randomBytes } from "node:crypto";
import { z } from "zod";

function secret() {
  const key = process.env.PORTAL_TOKEN_KEY;
  if (!key || !/^[a-f0-9]{64}$/.test(key)) throw Error("Invalid portal key");
  return Buffer.from(key, "hex");
}

export function seal(value: string, binding: string) {
  const iv = randomBytes(12);
  const cipher = createCipheriv("aes-256-gcm", secret(), iv);
  cipher.setAAD(Buffer.from(binding));
  const data = Buffer.concat([cipher.update(value, "utf8"), cipher.final()]);
  return Buffer.concat([iv, cipher.getAuthTag(), data]).toString("base64url");
}

export function open(value: string, binding: string) {
  const bytes = Buffer.from(value, "base64url");
  const cipher = createDecipheriv("aes-256-gcm", secret(), bytes.subarray(0, 12));
  cipher.setAAD(Buffer.from(binding));
  cipher.setAuthTag(bytes.subarray(12, 28));
  return Buffer.concat([cipher.update(bytes.subarray(28)), cipher.final()]).toString("utf8");
}

const profile = z.object({
  email: z.string(),
  user_id: z.guid(),
  is_super_admin: z.boolean(),
  is_active: z.boolean(),
  memberships: z.array(z.object({
    membership_id: z.guid(),
    society_id: z.guid(),
    society_name: z.string(),
    status: z.string(),
    roles: z.array(z.string()),
    permissions: z.array(z.string()),
  })),
});

export function identity(raw: unknown) {
  const me = profile.parse(raw);
  const choices = me.is_super_admin ? [] : me.memberships
    .filter(m => m.status === "ACTIVE" && m.roles.includes("society_admin"))
    .map(m => ({ society_id: m.society_id, name: m.society_name, permissions: m.permissions }));
  if (!me.is_active || (!me.is_super_admin && !choices.length)) return null;
  return { email: me.email, platform: me.is_super_admin, choices };
}

export function permitted(permissions: string[], section: string, write: boolean) {
  switch (section) {
    case "audit": return !write && permissions.includes("audit:read");
    case "residents":
    case "occupancies": return permissions.includes("resident:manage") && (write || permissions.includes("resident:read"));
    case "leases":
    case "ownerships":
    case "vehicles":
      return permissions.includes(write ? "property:manage" : "property:read") && permissions.includes("resident:manage");
    case "units":
    case "buildings":
    case "types":
    case "floors":
      return permissions.includes(write ? "property:manage" : "property:read");
    default: return false;
  }
}

export function validOrigin(headers: Headers, origin: string) {
  return !!origin && headers.get("origin") === origin &&
    headers.get("content-type") === "application/json" &&
    headers.get("x-portal") === "1" &&
    (!headers.has("sec-fetch-site") || headers.get("sec-fetch-site") === "same-origin");
}
