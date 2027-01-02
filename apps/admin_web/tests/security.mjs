import test from "node:test";
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { identity, permitted, seal, open, validOrigin } from "../lib/security.ts";

const id = "04100000-0000-4000-8000-000000000001";
const membership = { society_id:id, membership_id:id, society_name:"Amber",
  status:"ACTIVE", roles:["society_admin"], permissions:["property:read"] };
const user = { user_id:id, email:"test@example.com", is_active:true,
  is_super_admin:false, memberships:[membership] };

test("only active admin societies survive mixed memberships", () => {
  const resident = {...membership, society_id:id.replace(/1$/, "2"), roles:["tenant"]};
  const who = identity({...user, memberships:[resident,membership]});
  assert.deepEqual(who.choices, [{society_id:id,name:"Amber",permissions:["property:read"]}]);
  assert.equal(identity({...user,memberships:[resident]}), null);
  assert.equal(identity({...user,memberships:[{...membership,status:"INACTIVE"}]}), null);
  assert.equal(identity({...user,is_super_admin:true,is_active:false}), null);
  assert.equal(identity({...user,is_super_admin:true,memberships:[]}).platform,true);
  assert.throws(()=>identity({...user,memberships:[{...membership,permissions:undefined}]}));
});
test("read does not grant write, mixed operations require both grants", () => {
  assert.ok(permitted(membership.permissions,"units",false));
  assert.ok(!permitted(membership.permissions,"units",true));
  assert.ok(!permitted(["resident:manage"],"vehicles",true));
  assert.ok(permitted(["resident:manage","property:manage"],"vehicles",true));
  assert.ok(!permitted(["audit:read"],"unknown",false));
});
test("encrypted tokens reject tampering, substitution and incorrect keys", () => {
  process.env.PORTAL_TOKEN_KEY = randomBytes(32).toString("hex");
  const data = seal("example","a:access");
  assert.notEqual(data,seal("example","a:access"));
  assert.equal(open(data,"a:access"),"example");
  assert.throws(()=>open(data,"a:refresh"));
  assert.throws(()=>open(data,"b:access"));
  const bytes = Buffer.from(data,"base64url");
  bytes[28] ^= 1;
  assert.throws(()=>open(bytes.toString("base64url"),"a:access"));
  process.env.PORTAL_TOKEN_KEY = randomBytes(32).toString("hex");
  assert.throws(()=>open(data,"a:access"));
  delete process.env.PORTAL_TOKEN_KEY;
  assert.throws(()=>seal("example","a:access"));
});
test("CSRF checks require exact origin and custom JSON request", () => {
  const origin = "https://admin.example.com";
  const h = new Headers({origin,"content-type":"application/json","x-portal":"1"});
  assert.ok(validOrigin(h,origin));
  assert.ok(!validOrigin(h,origin+".invalid"));
  h.set("sec-fetch-site","cross-site");
  assert.ok(!validOrigin(h,origin));
  h.delete("sec-fetch-site");
  h.delete("x-portal");
  assert.ok(!validOrigin(h,origin));
});
