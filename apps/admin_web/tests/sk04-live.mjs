// Writes disposable synthetic records. Never point this suite at shared infrastructure.
import assert from "node:assert/strict";
import { randomUUID, randomInt } from "node:crypto";
import { Pool } from "pg";

const password=process.env.DEMO_SEED_PASSWORD;
const dbUrl=new URL(process.env.PORTAL_DATABASE_URL);
assert.equal(dbUrl.host,"127.0.0.1:5433");
assert.equal(dbUrl.pathname,"/society_management_demo");
assert.equal(process.env.BACKEND_URL,"http://127.0.0.1:8000");
assert.ok(password && process.argv.includes("--write-demo"));
const db=new Pool({connectionString:dbUrl.href});
try {
  const {rows}=await db.query("SELECT shobj_description(oid,'pg_database') AS marker FROM pg_database WHERE datname=current_database()");
  assert.equal(rows[0].marker,"SMP local synthetic demo only");
} finally {await db.end()}
const origin="http://localhost:3001";
const society="04100000-0000-4000-8000-000000000001";
const indigo="04100000-0000-4000-8000-000000000002";
const tag=randomUUID().slice(0,8);
let cookie="";
const logins=[];
async function portal(op,data,expected=200){
  const res=await fetch(origin+"/api/backend/"+op,{
    method:"POST",redirect:"error",headers:{"Content-Type":"application/json",Origin:origin,"X-Portal":"1",Cookie:cookie},
    body:JSON.stringify(data)
  });
  assert.equal(res.status,expected,op+" "+(data.op||"")+" HTTP "+res.status);
  if(op==="login")cookie=res.headers.get("set-cookie").split(";")[0];
  return data.op==="download"?Buffer.from(await res.arrayBuffer()):res.json();
}
const admin=(op,fields,code)=>portal("operations",{society,op,fields},code);
async function backend(path,data,token,key,expected,method="POST"){
  const headers={};
  if(token)headers.Authorization="Bearer "+token;
  if(key)headers["X-Guard-Device-Key"]=key;
  const multipart=data instanceof FormData;
  if(!multipart)headers["Content-Type"]="application/json";
  const res=await fetch(process.env.BACKEND_URL+"/api/v1/"+path,{
    method,headers,redirect:"error",body:multipart?data:JSON.stringify(data)
  });
  assert.ok(expected?res.status===expected:res.ok,path+" HTTP "+res.status);
  if(expected || res.status===204)return;
  return res.json();
}
async function login(email,pw){
  const result=await backend("auth/login",{email,password:pw});
  logins.push(result.refresh_token);
  return result.access_token;
}
try {
  await portal("login",{email:"demo.amber.admin@example.com",password});
  await portal("operations",{society:indigo,op:"gates",fields:{page:0}},403);
  await portal("operations",{society:indigo,op:"queue",fields:{page:0}},403);
  const main=(await admin("gates",{page:0})).find(g=>g.name==="Demo Main Gate");
  assert.ok(main,"Run --demo-gates on the isolated demo first");
  const guard=await login("demo.amber.guard@example.com",password);
  const {gate_id}=await admin("createGate",{name:"Test "+tag});
  const membership_id=(await backend("auth/me",undefined,guard,undefined,undefined,"GET")).memberships.find(m=>m.society_id===society).membership_id;
  const {assignment_id}=await admin("assignGuard",{gate_id,membership_id,starts_at:new Date(Date.now()-1000).toISOString()});
  const parent={gate_id,assignment_id};
  const gatePath="societies/"+society+"/gates/"+gate_id;
  try {
    const pairing=await admin("pair",parent);
    const device=await backend(gatePath+"/devices/enroll",undefined,guard,pairing.device_key);
    await backend(gatePath+"/authorize",undefined,guard,device.device_key);
    await admin("revokeDevice",{...parent,device_id:device.device_id});
    await backend(gatePath+"/authorize",undefined,guard,device.device_key,403);
  } finally {
    await admin("revokeGuard",parent);
    await admin("editGate",{gate_id,name:"Test "+tag,status:"INACTIVE"});
  }
  console.log("Tenant isolation, pairing, guard authorization and revocation passed");
  await portal("building",{society,fields:{name:"Test "+tag,total_floors:"2"}});
  const building_id=(await portal("buildings",{society})).items.find(b=>b.name==="Test "+tag).building_id;
  const floor_id=(await portal("floors",{society,record:building_id})).items[0].floor_id;
  await portal("unit",{society,fields:{building_id,floor_id,unit_number:tag}});
  const unit_id=(await portal("units",{society})).items.find(u=>u.building_id===building_id).unit_id;
  const email="test."+tag+"@example.com",pw=randomUUID()+"!Aa7";
  const profile={first_name:"Test",last_name:tag,mobile:"9"+randomInt(100000000,999999999)};
  await backend("onboarding/register",{...profile,email,password:pw});
  const token=await login(email,pw);
  const {selection_id}=await backend("onboarding/resolve-society",{society_code:"DEMO-01"},token);
  const {request_id}=await backend("approvals/",{selection_id,society_id:society,unit_id,profile,request_type:"OWNER",
    ownership:{share_percentage:100,start_date:"2026-01-01"},consent:{identity_verification:true,document_review:true}},token);
  const proof=Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=","base64");
  const upload=new FormData();
  upload.set("document_type","OWNERSHIP_PROOF");
  upload.set("file",new Blob([proof],{type:"image/png"}),"test.png");
  const {document_id}=await backend("approvals/"+request_id+"/documents",upload,token);
  const {submission_version}=await backend("approvals/"+request_id+"/submit",undefined,token);
  const request={request_id,submission_version};
  await admin("review",request);
  await admin("approve",{...request,reconcile_identity:false},409);
  assert.deepEqual(await admin("download",{...request,document_id}),proof);
  await admin("verify",{...request,document_id,verification_status:"VERIFIED"});
  await admin("approve",{...request,reconcile_identity:false});
  const detail=await admin("detail",{request_id});
  assert.equal(detail.file.status,"APPROVED");
  assert.ok(detail.history.some(h=>h.status==="APPROVED"));
  const audit=await portal("audit",{society,query:"APPROVAL_APPROVED_AND_ACTIVATED"});
  assert.ok(audit.items.some(e=>e.entity_id===request_id));
  console.log("Resident application, evidence, decision and audit passed");
} finally {
  if(cookie)await portal("logout",{}).catch(()=>console.warn("Check portal logout"));
  for(const refresh_token of logins)await backend("auth/logout",{refresh_token}).catch(()=>console.warn("Check API logout"));
}
