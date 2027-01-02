import { z } from "zod";

const id = z.guid();
const version = z.number().int().positive();
const note = z.string().trim().min(1).max(1000);
const date = z.iso.datetime({offset:true});
const request = {request_id:id};
const decision = {...request, submission_version:version};
const gate = {gate_id:id};
const assignment = {...gate, assignment_id:id};
const paging = {page:z.number().int().min(0).max(100000)};
export const statuses = ["SUBMITTED","RESUBMITTED","UNDER_REVIEW","CLARIFICATION_REQUIRED","APPROVED","REJECTED"] as const;
export const types = ["OWNER","TENANT","OCCUPANT"] as const;
const schemas = {
  queue: z.strictObject({...paging,status:z.enum(statuses).optional(),request_type:z.enum(types).optional()}),
  detail: z.strictObject(request),
  download: z.strictObject({...decision,document_id:id}),
  verify: z.strictObject({...decision,document_id:id,verification_status:z.enum(["REJECTED","VERIFIED"]),remarks:note.optional()}),
  review: z.strictObject(decision),
  approve: z.strictObject({...decision,remarks:note.optional(),reconcile_identity:z.boolean()}),
  reject: z.strictObject({...decision,reason:note}),
  clarification: z.strictObject({...decision,reason:note,requested_corrections:z.array(note).min(1).max(30)}),
  gates: z.strictObject(paging),
  createGate: z.strictObject({name:note.max(100)}),
  editGate: z.strictObject({...gate,name:note.max(100),status:z.enum(["ACTIVE","INACTIVE"])}),
  assignments: z.strictObject({...gate,...paging}),
  assignGuard: z.strictObject({...gate,membership_id:id,starts_at:date,ends_at:date.optional()})
    .refine(x=>!x.ends_at || Date.parse(x.ends_at)>Date.parse(x.starts_at)),
  revokeGuard: z.strictObject(assignment),
  devices: z.strictObject({...assignment,...paging}),
  pair: z.strictObject(assignment),
  revokeDevice: z.strictObject({...assignment,device_id:id}),
};
export type Op = keyof typeof schemas;
const read = "approval:read", docs = "approval:document:read", manage = "security:gate:manage",
  assign = "security:guard:assign", device = "security:device:manage";
const grants:Record<Op,string[]> = {
  queue:[read],detail:[read],download:[read,docs],verify:[read,docs,"approval:document:verify"],
  review:[read,"approval:review"],clarification:[read,"approval:review"],
  approve:[read,"approval:decide"],reject:[read,"approval:decide"],
  gates:["security:gate:read"],createGate:[manage],editGate:[manage],
  assignments:[assign],assignGuard:[assign],revokeGuard:[assign],
  devices:[device],pair:[device],revokeDevice:[device],
};
type Who = {platform:boolean;choices:{society_id:string;permissions?:string[]}[]};
export function can(who:Who,s:string,op:Op) {
  return who.platform || who.choices.some(c=>c.society_id===s && grants[op].every(g=>c.permissions?.includes(g)));
}
const doc = z.object({document_id:id,replaces_document_id:id.nullish(),verification_status:z.enum(["VERIFIED","PENDING","REJECTED"]),
  file_name:z.string(),document_type:z.string(),version,verification_remarks:z.string().nullish()});
export function activeDocuments(rows:z.infer<typeof doc>[]) {
  const replaced = new Set(rows.map(d=>d.replaces_document_id));
  return rows.filter(d=>!replaced.has(d.document_id));
}
export const queue = z.object({total:z.number().int().nonnegative(),items:z.array(z.object({
  ...decision,applicant_name:z.string(),unit_number:z.string(),request_type:z.enum(types),status:z.enum(statuses),submitted_at:z.string().nullish()
}))});
export const file = z.object({...decision,society_id:id,status:z.enum(statuses),unit_id:id,request_type:z.enum(types),
  identity_match_flagged:z.boolean().nullish(),profile_data:z.record(z.string(),z.unknown()),
  relationship_data:z.record(z.string(),z.unknown()),family_members_data:z.array(z.unknown()),
  emergency_contacts_data:z.array(z.unknown()),consent_data:z.record(z.string(),z.unknown()),
  occupancy_requested:z.boolean(),move_in_date:z.string().nullish(),requested_corrections:z.array(z.string()).nullish(),
  review_remarks:z.string().nullish(),submitted_at:z.string().nullish()});
export const dossier = z.object({file,documents:z.array(doc).nullable(),history:z.array(z.object({
  action:z.string(),status:z.string(),created_at:z.string(),reason:z.string().nullish(),submission_version:z.number()
}))});
export const gates = z.array(z.object({...gate,society_id:id,name:z.string(),status:z.enum(["ACTIVE","INACTIVE"])}));
export const assignments = z.array(z.object({...assignment,society_id:id,membership_id:id,starts_at:z.string(),
  ends_at:z.string().nullish(),status:z.enum(["ACTIVE","REVOKED","EXPIRED","SCHEDULED"])}));
export const devices = z.array(z.object({device_id:id,assignment_id:id,society_id:id,status:z.enum(["PENDING","ACTIVE","REVOKED","EXPIRED"]),expires_at:z.string()}));
export const credential = z.object({device_id:id,device_key:z.string().min(1),expires_at:date});

type Call = (path:string,method?:string,data?:unknown)=>Promise<unknown>;
export async function operate(who:Who,raw:unknown,api:Call,fail:(status:number,msg:string)=>never) {
  const {society:s,op,fields} = z.strictObject({society:id,op:z.enum(Object.keys(schemas) as [Op,...Op[]]),fields:z.unknown()}).parse(raw);
  if(!can(who,s,op)) return fail(403,"Access denied for this society.");
  const x = schemas[op].parse(fields) as Record<string,unknown>;
  const {gate_id,assignment_id,device_id,request_id,document_id,page,...body} = x;
  const params = new URLSearchParams({limit:"20",offset:String(Number(page)*20)});
  const root = "societies/"+s+"/gates";
  const g = root+"/"+gate_id;
  const a = g+"/assignments";
  const d = a+"/"+assignment_id+"/devices";
  switch(op) {
    case "gates": return gates.parse(await api(root+"?"+params));
    case "createGate": return api(root,"POST",body);
    case "editGate": return api(g,"PATCH",body);
    case "assignments": return assignments.parse(await api(a+"?"+params));
    case "assignGuard": return api(a,"POST",body);
    case "revokeGuard": return api(a+"/"+assignment_id+"/revoke","POST");
    case "devices": return devices.parse(await api(d+"?"+params));
    case "pair": return credential.parse(await api(d,"POST"));
    case "revokeDevice": return api(d+"/"+device_id+"/revoke","POST");
    case "queue":
      for(const [k,v] of Object.entries(body)) if(v) params.set(k,String(v));
      return queue.parse(await api("approvals/societies/"+s+"?"+params));
  }
  const path = "approvals/"+request_id;
  const current = file.parse(await api(path));
  if(current.society_id!==s || current.request_id!==request_id) return fail(404,"Application unavailable.");
  const documents = async()=>activeDocuments(z.array(doc).parse(await api(path+"/documents")));
  if(op==="detail") return dossier.parse({file:current,history:await api(path+"/history"),
    documents:can(who,s,"download") ? await documents() : null});
  if(current.submission_version!==body.submission_version) return fail(409,"Submission changed. Reload before continuing.");
  if(op==="download" || op==="verify"){
    if(!(await documents()).some(row=>row.document_id===document_id)) return fail(409,"Document replaced or unavailable.");
    if(op==="download"){
      const prefix = path+"/documents/"+document_id;
      const {download_url} = z.object({download_url:z.string()}).parse(await api(prefix+"/download"));
      const expected = "/api/v1/"+prefix+"/content?token=";
      if(!download_url.startsWith(expected)) return fail(502,"Unexpected download path.");
      const token = new URLSearchParams(download_url.split("?")[1]).get("token");
      if(!token) return fail(502,"Missing download credential.");
      return api(prefix+"/content?token="+encodeURIComponent(token));
    }
  }
  if(op==="review" ? !["SUBMITTED","RESUBMITTED"].includes(current.status) : current.status!=="UNDER_REVIEW")
    return fail(409,"Review status changed. Reload the application.");
  if(op==="approve" && current.identity_match_flagged && !body.reconcile_identity)
    return fail(409,"Resolve the identity match first.");
  await api(path+"/"+(op==="verify" ? "documents/"+document_id+"/verify" : op),"POST",body);
  return {saved:true};
}
