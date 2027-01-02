import {test} from "node:test";
import assert from "node:assert/strict";
import {operate,can} from "../lib/operations.ts";
import {randomUUID} from "node:crypto";
const society=randomUUID(), request_id=randomUUID(), gate_id=randomUUID(),assignment_id=randomUUID();
const admin={platform:true,choices:[]};
const reader={platform:false,choices:[{society_id:society,permissions:["approval:read","security:gate:read"]}]};
const failed=(status)=>{throw Error(String(status))};
const never=()=>assert.fail("Unexpected API request");
const call=(op,fields,api=never,who=admin)=>operate(who,{society,op,fields},api,failed);
const request={request_id,submission_version:1};
const record={...request,society_id:society,unit_id:randomUUID(),status:"UNDER_REVIEW",request_type:"OWNER",
  profile_data:{},consent_data:{},relationship_data:{},family_members_data:[],emergency_contacts_data:[],occupancy_requested:false};
test("denies wrong tenant, missing permission and injected fields",async()=>{
  assert.equal(can(reader,randomUUID(),"queue"),false);
  await assert.rejects(call("approve",{...request,reconcile_identity:false},never,reader),/403/);
  await assert.rejects(call("createGate",{name:"Gate"},never,reader),/403/);
  await assert.rejects(call("gates",{page:0,society_id:randomUUID()}));
  await assert.rejects(call("constructor",{}));
});
test("queue filters are scoped and paged",async()=>{
  await call("queue",{page:2,status:"SUBMITTED",request_type:"OWNER"},async path=>{
    assert.equal(path,"approvals/societies/"+society+"?limit=20&offset=40&status=SUBMITTED&request_type=OWNER");
    return {items:[],total:0};
  },reader);
});
test("approval version, state, identity and tenant must match",async()=>{
  const payload={...request,reconcile_identity:false};
  await assert.rejects(call("approve",{request_id,reconcile_identity:false}));
  for(const change of [{submission_version:2},{status:"REJECTED"},{identity_match_flagged:true},{society_id:randomUUID()}])
    await assert.rejects(call("approve",payload,async()=>({...record,...change})),/409|404/);
});
test("reviewer cannot see documents without the document grant",async()=>{
  const detail=await call("detail",{request_id},async path=>path.endsWith("/history")?[]:record,reader);
  assert.equal(detail.documents,null);
});
test("superseded documents cannot be verified",async()=>{
  const old={document_id:randomUUID(),version:1,file_name:"file",document_type:"IDENTITY_PROOF",verification_status:"PENDING"};
  await assert.rejects(call("verify",{...request,document_id:old.document_id,verification_status:"VERIFIED"},
    async path=>path.endsWith("/documents")?[old,{...old,document_id:randomUUID(),replaces_document_id:old.document_id}]:record),/409/);
});
test("document URL must refer to this request and evidence",async()=>{
  const document_id=randomUUID();
  await assert.rejects(call("download",{...request,document_id},async path=>{
    if(path.endsWith("/documents"))return [{document_id,version:1,file_name:"proof",document_type:"IDENTITY_PROOF",verification_status:"PENDING"}];
    if(path.endsWith("/download"))return {download_url:"https://invalid.example/file"};
    return record;
  }),/502/);
});
test("correction payload retains version and excludes routing IDs",async()=>{
  await call("clarification",{...request,reason:"Missing page",requested_corrections:["Upload page two"]},async (path,method,body)=>{
    if(!method)return record;
    assert.equal(path,"approvals/"+request_id+"/clarification");
    assert.equal(method,"POST");
    assert.deepEqual(body,{submission_version:1,reason:"Missing page",requested_corrections:["Upload page two"]});
  });
});
test("rejects invalid assignment periods and path segments",async()=>{
  await assert.rejects(call("assignGuard",{gate_id,membership_id:randomUUID(),starts_at:"2027-01-03T00:00:00Z",ends_at:"2027-01-01T00:00:00Z"}));
  await assert.rejects(call("devices",{gate_id,assignment_id:"../bad",page:0}));
});
test("pairing requires the exact assignment path and a bodyless POST",async()=>{
  await call("pair",{gate_id,assignment_id},async(path,method,body)=>{
    assert.equal(path,`societies/${society}/gates/${gate_id}/assignments/${assignment_id}/devices`);
    assert.equal(method,"POST");assert.equal(body,undefined);
    return {device_id:randomUUID(),device_key:"test",expires_at:new Date().toISOString()};
  });
});
