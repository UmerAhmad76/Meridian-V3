import {useState,FormEvent} from "react";
import {api,fields,useLoad,go,date} from "./shared";
type Status={verified:boolean;mfa:boolean;email_enabled:boolean;required:boolean;require_mfa:boolean;sessions:{id:string;expires:string;current:boolean}[]}
export function Security(){
 const {data:s,err,reload}=useLoad<Status>("security")
 const [info,msg]=useState(""), [secret,setSecret]=useState(""), [busy,wait]=useState(false)
 const [codes,setCodes]=useState<string[]>([])
 async function run(action:string,body:unknown={},method="POST"){
   if(busy)return
   wait(true);msg("")
   try{
     const r=await api<{secret?:string;recovery?:string[]}>("security/"+action,body,method)
     if(r.secret)setSecret(r.secret)
     if(r.recovery){setCodes(r.recovery);setSecret("");return}
     if(action==="logout-all"){location.replace("#login");location.reload();return}
     msg(action==="resend"?"Check your email for the verification code.":"Settings updated.")
     reload()
   }catch(e){msg(String(e))}finally{wait(false)}
 }
 function submit(action:string,e:FormEvent<HTMLFormElement>){const d=fields(e);e.currentTarget.reset();void run(action,d)}
 if(codes.length)return <section className="panel"><h2>Save your recovery codes</h2><p>Each code works once. All sessions have been closed. Save these before leaving this page.</p><pre>{codes.join("\n")}</pre><button className="primary" onClick={()=>{go("login");location.reload()}}>I saved my codes</button></section>
 if(!s)return <p role="status">{err||"Checking account security…"}</p>
 return <section className="v3security">
 <h2>Security</h2><p role="status">{err||info}</p>
 <div className="grid md:grid-cols-2 gap-5">
 <article className="panel"><h3>Email verification</h3>
 {s.verified?<p>Verified</p>:!s.email_enabled?<p>Email delivery is disabled on this server.</p>:<>
 <p>{s.required?"Verify your email to use Meridian.":"Confirm ownership of your address."}</p>
 <form onSubmit={e=>submit("verify",e)}><label>Verification code<input name="code" required autoComplete="one-time-code"/></label>
 <button className="primary" disabled={busy}>Verify email</button></form>
 <button className="secondary mt-3" disabled={busy} onClick={()=>run("resend")}>Resend code</button></>}
 </article>
 <article className="panel"><h3>Two-step sign-in</h3>
 {s.mfa?<p>Authenticator enabled. Use an unused recovery code if you lose your device.</p>:secret?<>
 <p>Enter this setup key in your authenticator app. Choose a time-based account.</p>
 <code>{secret}</code><form onSubmit={e=>submit("activate",e)}>
 <label>Six-digit code<input name="code" required inputMode="numeric" pattern="[0-9]{6}" autoComplete="one-time-code"/></label>
 <button className="primary" disabled={busy}>Activate and sign out everywhere</button></form></>:<>
 <p>{s.require_mfa?"Required for administrator access.":"Use an authenticator app to protect your account."}</p>
 <form onSubmit={e=>submit("enroll",e)}><label>Current password<input name="current" type="password" autoComplete="current-password" required/></label>
 <button className="primary" disabled={busy||(s.required&&!s.verified)}>Set up authenticator</button></form></>}
 </article></div>
 <article className="panel mt-5"><div className="row"><h3>Active sessions</h3>
 <button className="secondary" disabled={busy} onClick={()=>run("logout-all")}>Sign out everywhere</button></div>
 {s.sessions.map(x=><div key={x.id} className="line"><b>{x.current?"This session":"Other session"}</b><span>Expires {date(x.expires)}</span>
 {!x.current&&<button className="secondary" disabled={busy} onClick={()=>run("sessions/"+x.id,undefined,"DELETE")}>Revoke</button>}</div>)}</article></section>
}
