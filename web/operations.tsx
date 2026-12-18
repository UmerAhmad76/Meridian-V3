import {date,useLoad} from "./shared"
type Scores={"recall@10":number;"ndcg@10":number;"coverage@10":number}
type Ops={worker:null|{age:number;batch:number};candidates:{id:number;report:{tower:Scores;content:Scores;popularity:Scores;selected:string;users:number}}[];deployments:{version:number;candidate:number;deployed:string;reason:string}[];days:{day:string;requests:number;latency:number}[]}
export function Operations(){
 const {data,err,reload}=useLoad<Ops>("admin/operations")
 if(!data)return <p role="status">{err||"Loading operations…"}</p>
 const peak=Math.max(1,...data.days.map(x=>x.requests))
 return <section><div className="row"><h2>Operations</h2><button className="secondary" onClick={reload}>Refresh data</button></div>
 <p role="alert">{err}</p><div className="panel"><h3>Event processing</h3>
 <p>{data.worker?"Last heartbeat "+Math.max(0,Math.round(data.worker.age))+"s ago · "+(data.worker.age>90?"Check worker":"Online"):"Waiting for a worker heartbeat"}</p>
 <h3>Recommendation requests · 14 days</h3>
 {!data.days.length&&<p>No recommendation activity yet.</p>}
 {data.days.map(x=><div key={x.day} className="v3day"><span>{x.day}</span><div className="track"><span style={{width:100*x.requests/peak+"%"}}/></div><b>{x.requests}</b><small>{x.latency} ms avg</small></div>)}</div>
 <h3 className="mt-6">Candidate evaluation</h3>
 {!data.candidates.length&&<p>Run python -m meridian.registry stage to evaluate a candidate.</p>}
 {data.candidates.map(c=><article className="panel mt-4" key={c.id}><h3>Candidate {c.id} · {c.report.selected}</h3><p>{c.report.users} held-out shoppers</p>
 {(["tower","content","popularity"] as const).map(k=><div className="line" key={k}><b>{k}</b><span>Recall@10 {(100*c.report[k]["recall@10"]).toFixed(2)}%</span><span>NDCG@10 {c.report[k]["ndcg@10"].toFixed(4)}</span><span>Coverage {(100*c.report[k]["coverage@10"]).toFixed(1)}%</span></div>)}</article>)}
 <h3 className="mt-6">Publication history</h3>
 {!data.deployments.length&&<p>No managed deployments yet.</p>}
 {data.deployments.map(d=><div className="line" key={d.version}><b>v{d.version} · {d.reason}</b><span>Candidate {d.candidate}</span><small>{date(d.deployed)}</small></div>)}</section>
}
