"use client";
import { useEffect, useState, useRef, type FormEvent } from "react";
import { z } from "zod";
import { can, type Op, queue, dossier, gates, assignments, devices, credential, statuses, types } from "../lib/operations";
import type { Identity, Row } from "../lib/catalog";

type Props = {who:Identity;society:string;section:"approvals"|"gates"};
type Pair = z.infer<typeof credential>;
type Item = z.infer<typeof queue>["items"][number];
type Gate = z.infer<typeof gates>[number];
type Guard = z.infer<typeof assignments>[number];
const when = (s?:string|null)=>s ? new Date(s).toLocaleString() : "—";
const human = (s:string)=>s.replaceAll("_"," ").toLowerCase();
function renderValue(x:unknown):React.ReactNode {
  if(x==null || x==="") return "—";
  if(typeof x==="boolean") return x?"Yes":"No";
  if(typeof x!=="object") return String(x);
  if(Array.isArray(x)) return x.length ? <ul>{x.map((v,i)=><li key={i}>{renderValue(v)}</li>)}</ul> : "None";
  return <dl>{Object.entries(x).map(([k,v])=><div key={k}><dt>{human(k)}</dt><dd>{renderValue(v)}</dd></div>)}</dl>;
}
async function call(society:string,op:Op,fields:Row,signal?:AbortSignal):Promise<unknown>{
  const res=await fetch("/api/backend/operations",{
    method:"POST",headers:{"Content-Type":"application/json","X-Portal":"1"},
    cache:"no-store",signal,body:JSON.stringify({society,op,fields}),
  });
  if(res.status===401) window.dispatchEvent(new Event("session-ended"));
  if(!res.ok){
    const data=await res.json().catch(()=>null);
    throw Error(data?.detail || "Request failed. Reload and check the record.");
  }
  if(op==="download"){
    if(!res.headers.get("content-disposition")?.startsWith("attachment")) throw Error("Download unavailable.");
    const blob=await res.blob();
    if(signal?.aborted || !blob.size) throw Error("Incomplete download.");
    const link=document.createElement("a");
    link.href=URL.createObjectURL(blob);
    link.download=res.headers.get("content-disposition")?.match(/application-proof\.(pdf|jpg|png)/)?.[0] || "proof";
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),30000);
    return;
  }
  return res.json();
}

export default function Operations(props:Props){
  const {section,society,who}=props;
  const [item,setItem]=useState<Item>(),[gate,setGate]=useState<Gate>(),[guard,setGuard]=useState<Guard>();
  const [status,setStatus]=useState(""),[kind,setKind]=useState(""),[page,setPage]=useState(0);
  const op=section==="approvals" ? item?"detail":"queue" : guard?"devices":gate?"assignments":"gates";
  const [revision,reload]=useState(0);
  if(!society || !can(who,society,op)) return <p role="alert">Select a society with permission to access this section.</p>;
  function back(){
    if(guard) setGuard(undefined);
    else if(gate) setGate(undefined);
    else setItem(undefined);
    setPage(0);
  }
  return <div className="ops">
    <div className="title bar"><h1>{section==="approvals"?"Resident approvals":"Gates & guards"}</h1>
      {(item||gate) && <button className="ghost" onClick={back}>Back</button>}
      <button className="ghost" onClick={()=>reload(v=>v+1)}>Reload</button>
    </div>
    {op==="queue" && <div className="bar">
      <label>Status<select value={status} onChange={e=>{setStatus(e.target.value);setPage(0)}}>
        <option value="">All submissions</option>{statuses.map(v=><option key={v} value={v}>{human(v)}</option>)}
      </select></label>
      <label>Request type<select value={kind} onChange={e=>{setKind(e.target.value);setPage(0)}}>
        <option value="">All types</option>{types.map(v=><option key={v}>{v}</option>)}
      </select></label>
    </div>}
    <Panel key={[op,page,kind,status,revision].join("/")} {...props} op={op} item={item} gate={gate} guard={guard}
      page={page} status={status} kind={kind} change={setPage}
      selectItem={setItem} selectGate={v=>{setGate(v);setPage(0)}} selectGuard={v=>{setGuard(v);setPage(0)}}/>
  </div>;
}

type View = {op:"queue";rows:z.infer<typeof queue>} | {op:"detail";rows:z.infer<typeof dossier>} |
  {op:"gates";rows:Gate[]} | {op:"assignments";rows:Guard[]} | {op:"devices";rows:z.infer<typeof devices>};
type PanelProps=Props & {op:View["op"];item?:Item;gate?:Gate;guard?:Guard;page:number;status:string;kind:string;
  change:(n:number)=>void;selectItem:(v:Item)=>void;selectGate:(v:Gate)=>void;selectGuard:(v:Guard)=>void};
function Panel(p:PanelProps){
  const {op,item,gate,guard,page,society,status,kind}=p;
  const [view,set]=useState<View>(),[error,fail]=useState(""),[message,notify]=useState("");
  const [pair,key]=useState<Pair>(),[busy,lock]=useState(false),[rev,refresh]=useState(0);
  const saving=useRef(false),life=useRef<AbortController|null>(null);
  const allowed=(action:Op)=>can(p.who,society,action);
  const gid=gate?.gate_id,aid=guard?.assignment_id,rid=item?.request_id;
  useEffect(()=>{
    const ctrl=new AbortController();
    life.current=ctrl;
    const query=op==="detail"?{request_id:rid}:op==="queue"?{page,status:status||undefined,request_type:kind||undefined}:
      {page,gate_id:gid,assignment_id:aid};
    call(society,op,query,ctrl.signal).then(data=>{
      if(ctrl.signal.aborted)return;
      switch(op){
        case "queue":set({op,rows:queue.parse(data)});break;
        case "detail":set({op,rows:dossier.parse(data)});break;
        case "gates":set({op,rows:gates.parse(data)});break;
        case "assignments":set({op,rows:assignments.parse(data)});break;
        case "devices":set({op,rows:devices.parse(data)});break;
      }
    }).catch(e=>{if(!ctrl.signal.aborted)fail(e instanceof z.ZodError?"Unexpected response. Check the backend version.":e.message)});
    return ()=>ctrl.abort();
  },[op,society,page,status,kind,gid,aid,rid,rev]);
  useEffect(()=>{
    if(!pair)return;
    const hide=()=>key(undefined);
    const timer=setTimeout(hide,Math.max(0,Date.parse(pair.expires_at)-Date.now()));
    window.addEventListener("pagehide",hide);
    return ()=>{clearTimeout(timer);window.removeEventListener("pagehide",hide)};
  },[pair]);
  async function run(action:Op,fields:Row,prompt?:string){
    if(saving.current || (prompt && !window.confirm(prompt)))return;
    const signal=life.current?.signal;
    saving.current=true;lock(true);fail("");notify("");key(undefined);
    try{
      const result=await call(society,action,fields,signal);
      if(signal?.aborted || action==="download")return;
      if(action==="pair")key(credential.parse(result));
      notify("Saved. Check the updated records below.");
      set(undefined);refresh(v=>v+1);
    }catch(e){
      if(!signal?.aborted)fail((e instanceof Error?e.message:"Request failed.")+" Reload before retrying a change.");
    }finally{saving.current=false;lock(false)}
  }
  function submit(fn:(data:FormData)=>void){
    return (e:FormEvent<HTMLFormElement>)=>{e.preventDefault();fn(new FormData(e.currentTarget))};
  }
  function pager(next:boolean){
    return <footer><span>Page {page+1}</span>
      <button disabled={!page} onClick={()=>p.change(page-1)}>Previous</button>
      <button disabled={!next} onClick={()=>p.change(page+1)}>Next</button></footer>;
  }
  const parent={gate_id:gid,assignment_id:aid};
  const info=view?.op==="detail"?view.rows:null;
  const f=info?.file;
  const versioned={request_id:rid,submission_version:f?.submission_version};
  const reviewing=f?.status==="UNDER_REVIEW";
  return <>
    {error && <p role="alert">{error}</p>}
    {message && <p role="status" className="notice">{message}</p>}
    {pair && <section><h2>One-time pairing key</h2>
      <p>Give this only to the assigned guard through a secure channel. Expires {when(pair.expires_at)}.</p>
      <code>{pair.device_key}</code><button onClick={()=>key(undefined)}>Hide permanently</button></section>}
    {!view && !error && <p role="status">Loading…</p>}
    <fieldset disabled={busy} aria-busy={busy}>
    {view?.op==="queue" && <section>
      <h2>{view.rows.total} applications</h2>
      {view.rows.items.map(r=><div className="bar entry" key={r.request_id}>
        <div><strong>{r.applicant_name}</strong> · Flat {r.unit_number} · {human(r.request_type)}
        <p>{human(r.status)} · Version {r.submission_version} · {when(r.submitted_at)}</p></div>
        <button onClick={()=>p.selectItem(r)}>View application</button></div>)}
      {!view.rows.items.length && <p>No matching applications.</p>}
      {pager((page+1)*20<view.rows.total)}</section>}
    {info && f && item && <>
      <section><h2>{item.applicant_name} · Flat {item.unit_number}</h2>
        <p>{human(f.request_type)} · {human(f.status)} · Submission {f.submission_version}</p>
        {renderValue({profile:f.profile_data,unit_reference:f.unit_id,relationship:f.relationship_data,
          occupancy_requested:f.occupancy_requested,move_in_date:f.move_in_date,family:f.family_members_data,
          emergency_contacts:f.emergency_contacts_data,consent:f.consent_data,
          review_notes:f.review_remarks,requested_corrections:f.requested_corrections})}
        {f.identity_match_flagged && <p role="alert">Potential identity match. Resolve this before approval.</p>}
        {allowed("review") && ["SUBMITTED","RESUBMITTED"].includes(f.status) &&
          <button onClick={()=>run("review",versioned,"Start review of this submission?")}>Start review</button>}
      </section>
      <section><h2>Current KYC documents</h2>
        {!info.documents ? <p>Document access restricted.</p> : !info.documents.length && <p>No current documents.</p>}
        {info.documents?.map(d=><div className="entry" key={d.document_id}>
          <strong>{human(d.document_type)} · {d.file_name}</strong>
          <p>Version {d.version} · {human(d.verification_status)} {d.verification_remarks}</p>
          <button className="ghost" onClick={()=>run("download",{...versioned,document_id:d.document_id})}>Download securely</button>
          {reviewing && allowed("verify") && <form onSubmit={submit(data=>run("verify",{...versioned,document_id:d.document_id,
            verification_status:data.get("result"),remarks:String(data.get("notes")).trim()||undefined},
            "Record this verification for "+d.file_name+"?"))}>
            <label>Verification<select name="result" required defaultValue=""><option value="">Choose outcome</option>
              <option value="VERIFIED">Verified</option><option value="REJECTED">Rejected</option></select></label>
            <label>Document remarks<input name="notes" maxLength={1000}/></label>
            <label><input type="checkbox" required/> I reviewed this document</label>
            <button>Save verification</button></form>}
        </div>)}
      </section>
      {reviewing && <section><h2>Decision</h2>
        {allowed("clarification") && <form onSubmit={submit(data=>run("clarification",{...versioned,reason:data.get("reason"),
          requested_corrections:String(data.get("corrections")).split("\n").map(x=>x.trim()).filter(Boolean)},"Return application for corrections?"))}>
          <label>Reason<input name="reason" required pattern=".*\S.*" maxLength={1000}/></label>
          <label>Corrections, one per line<textarea name="corrections" required maxLength={4000}/></label>
          <button className="ghost">Request corrections</button></form>}
        {allowed("approve") && <>
          <form onSubmit={submit(data=>run("reject",{...versioned,reason:data.get("reason")},"Reject this application?"))}>
            <label>Rejection reason<input name="reason" required pattern=".*\S.*" maxLength={1000}/></label><button className="ghost">Reject application</button>
          </form>
          {info.documents && (!info.documents.length || info.documents.some(d=>d.verification_status!=="VERIFIED")) ?
            <p>Verify all current documents before approving.</p> :
            <form onSubmit={submit(data=>run("approve",{...versioned,remarks:String(data.get("remarks")).trim()||undefined,
              reconcile_identity:data.has("match")},"Approve "+item.applicant_name+" for flat "+item.unit_number+"?"))}>
              {f.identity_match_flagged && <label><input name="match" type="checkbox" required/> I resolved the identity match</label>}
              <label>Approval remarks<input name="remarks" maxLength={1000}/></label><button>Approve resident</button>
            </form>}
        </>}
        {!allowed("approve") && !allowed("clarification") && <p>Decision access restricted.</p>}
      </section>}
      <section><h2>Application history</h2>{info.history.map((h,i)=><p key={i}>{when(h.created_at)} · {human(h.action)} · v{h.submission_version} {h.reason}</p>)}</section>
    </>}
    {view?.op==="gates" && <section>
      {allowed("createGate") && <form onSubmit={submit(data=>run("createGate",{name:data.get("name")}))}>
        <label>New gate name<input name="name" required maxLength={100} pattern=".*\S.*"/></label><button>Add gate</button>
      </form>}
      {!view.rows.length && <p>No gates on this page.</p>}
      {view.rows.map(g=><div key={g.gate_id} className="entry">
        <div className="bar"><strong>{g.name} · {human(g.status)}</strong>
          {allowed("assignments") && <button onClick={()=>p.selectGate(g)}>Guard assignments</button>}</div>
        {allowed("editGate") && <details><summary>Edit gate</summary>
          <form onSubmit={submit(data=>run("editGate",{gate_id:g.gate_id,name:data.get("name"),status:data.get("status")},
            "Save changes to "+g.name+"? Gate status affects all assigned guards."))}>
            <label>Name<input required name="name" defaultValue={g.name} maxLength={100} pattern=".*\S.*"/></label>
            <label>Status<select name="status" defaultValue={g.status}><option>ACTIVE</option><option>INACTIVE</option></select></label>
            <button>Save gate</button>
          </form></details>}
      </div>)}
      {pager(view.rows.length===20)}</section>}
    {view?.op==="assignments" && gate && <section><h2>{gate.name} · Assignments</h2>
      {gate.status==="ACTIVE" && <form onSubmit={submit(data=>{
        const start=new Date(String(data.get("start")));
        const end=data.get("end")?new Date(String(data.get("end"))):null;
        if(!Number.isFinite(+start) || (end && !(end>start)))return fail("Enter a valid period with end after start.");
        run("assignGuard",{gate_id:gid,membership_id:String(data.get("membership")).trim(),starts_at:start.toISOString(),
          ends_at:end?.toISOString()},"Assign this guard to "+gate.name+"?");
      })}>
        <label>Guard membership ID<input name="membership" required maxLength={36} pattern="[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}"/></label>
        <p>Use the guard’s society membership UUID. Times use {Intl.DateTimeFormat().resolvedOptions().timeZone}.</p>
        <label>Starts<input type="datetime-local" required name="start"/></label>
        <label>Ends (optional)<input type="datetime-local" name="end"/></label><button>Assign guard</button></form>}
      {!view.rows.length && <p>No assignments on this page.</p>}
      {view.rows.map(a=><div key={a.assignment_id} className="entry">
        <strong>{a.membership_id} · {human(a.status)}</strong>
        <p>{when(a.starts_at)} to {a.ends_at?when(a.ends_at):"open-ended"}</p>
        <div className="bar">{allowed("devices") && <button onClick={()=>p.selectGuard(a)}>Devices</button>}
        {["ACTIVE","SCHEDULED"].includes(a.status) && <button className="ghost" onClick={()=>run("revokeGuard",
          {gate_id:gid,assignment_id:a.assignment_id},"Revoke gate access for "+a.membership_id+"?")}>Revoke assignment</button>}</div>
      </div>)}
      {pager(view.rows.length===20)}</section>}
    {view?.op==="devices" && guard && gate && <section>
      <h2>{gate.name} · Guard devices</h2><p>Membership {guard.membership_id}</p>
      {guard.status==="ACTIVE" && gate.status==="ACTIVE" &&
        <button disabled={!!pair} onClick={()=>run("pair",parent,"Issue a pairing key for this guard?")}>Issue pairing key</button>}
      {!view.rows.length && <p>No devices on this page.</p>}
      {view.rows.map(d=><div className="entry" key={d.device_id}><strong>{d.device_id} · {human(d.status)}</strong>
        <p>Expires {when(d.expires_at)}</p>
        {["PENDING","ACTIVE"].includes(d.status) && <button className="ghost" onClick={()=>run("revokeDevice",
          {...parent,device_id:d.device_id},"Revoke this device or pairing key?")}>Revoke device</button>}</div>)}
      {pager(view.rows.length===20)}</section>}
    </fieldset>
  </>;
}
