import React, { useState, FormEvent } from "react";
import {
  api,
  User,
  Product,
  Input,
  Pager,
  date,
  money,
  useLoad,
  fields,
} from "./shared";
import {
  RefreshCw,
  ChartColumn,
  Package,
  Users,
  FlaskConical,
  ShieldCheck,
  Brain,
} from "lucide-react";
type Arm = {
  arm: string;
  requests: number;
  users: number;
  ctr: number;
  diversity: number;
  p95_ms: number;
  revenue: number;
  revenue_per_request: number;
  wilson95: number[];
};
type Metrics = {
  experiment: string;
  arms: Arm[];
  pending: number;
  lag_seconds: number;
  alerts: string[];
  counts: Record<string, number>;
  runs: {
    version: number;
    created: string;
    run_id: string;
    loss: number[];
    pairs: number;
  }[];
  experiments: { name: string; percent: number; live: boolean }[];
  orders: {
    uid: string;
    rid: string;
    item: string;
    title: string;
    received: string;
  }[];
};
type Log = {
  id: number;
  created: string;
  actor: string;
  action: string;
  target: string;
};
const percent = (v: number) => (100 * v).toFixed(1) + "%";
function Charts({ m }: { m: Metrics }) {
  return (
    <>
      <div className="stats">
        {Object.entries(m.counts).map(([k, n]) => (
          <article className="panel" key={k}>
            <small>{k}</small>
            <strong>{n.toLocaleString()}</strong>
          </article>
        ))}
      </div>
      <section className="panel">
        <div className="row">
          <h3>{m.experiment}</h3>
          <small>
            {m.pending} pending · {m.lag_seconds.toFixed(1)}s lag
          </small>
        </div>
        {m.alerts.map((a) => (
          <div className="alert" key={a}>
            {a}
          </div>
        ))}
        <div className="grid md:grid-cols-2 gap-6 mt-5">
          {["A", "B"].map((letter) => {
            const a = m.arms.find((x) => x.arm === letter);
            return (
              <article key={letter}>
                <h3>Variant {letter}</h3>
                {!a ? (
                  <p>Waiting for exposures</p>
                ) : (
                  <>
                    <p>
                      {a.users} shoppers · {a.requests} requests
                    </p>
                    {Object.entries({
                      "Click rate": a.ctr,
                      Diversity: a.diversity,
                    }).map(([k, n]) => (
                      <div className="mb-4" key={k}>
                        <div className="row">
                          {k}
                          <b>{percent(n)}</b>
                        </div>
                        <div className="track">
                          <span style={{ width: percent(n) }} />
                        </div>
                      </div>
                    ))}
                    <div className="line">
                      User click interval (95%){" "}
                      <b>{a.wilson95.map(percent).join(" – ")}</b>
                    </div>
                    <div className="line">
                      P95 latency <b>{a.p95_ms.toFixed(1)} ms</b>
                    </div>
                    <div className="line">
                      Revenue <b>{money(a.revenue)}</b>
                    </div>
                    <div className="line">
                      Revenue per request <b>{money(a.revenue_per_request)}</b>
                    </div>
                  </>
                )}
              </article>
            );
          })}
        </div>
      </section>
    </>
  );
}
export function Admin({ u, route }: { u: User; route: string }) {
  const [page, set] = useState(0),
    [q, query] = useState(""),
    [info, msg] = useState(""),
    [edit, choose] = useState<Product | null>(null),
    [run, pick] = useState("");
  const path =
    route === "users"
      ? "admin/users"
      : route === "products"
        ? "items"
        : route === "audit"
          ? "admin/audit"
          : "admin/metrics";
  const result = useLoad<Metrics | Log[] | User[] | Product[]>(
    path +
      "?page=" +
      page +
      "&all_items=true&q=" +
      encodeURIComponent(q) +
      (run ? "&name=" + encodeURIComponent(run) : ""),
  );
  const { data, err, busy, reload } = result;
  async function save(url: string, body: unknown, method = "POST") {
    msg("");
    try {
      await api(url, body, method);
      msg("Saved successfully");
      choose(null);
      reload();
      return true;
    } catch (e) {
      msg(String(e));
      return false;
    }
  }
  const m = Array.isArray(data) ? null : data;
  const tabs = [
    "overview",
    "products",
    "users",
    "experiments",
    "models",
    "audit",
  ];
  return (
    <section>
      <small>Workspace / Administrator</small>
      <div className="row">
        <h2 className="capitalize">{route}</h2>
        <button className="secondary" disabled={busy} onClick={reload}>
          <RefreshCw />
          Refresh
        </button>
      </div>
      <div className="tabs">
        {tabs.map((t, i) => {
          const Icon = [
            ChartColumn,
            Package,
            Users,
            FlaskConical,
            Brain,
            ShieldCheck,
          ][i];
          return (
            <a href={"#" + t} key={t} className={t === route ? "selected" : ""}>
              <Icon size={17} />
              {t}
            </a>
          );
        })}
      </div>
      <p role="status">{err || info || (busy ? "Loading…" : "")}</p>
      {m && route === "overview" && (
        <>
          <Charts m={m} />
          <div className="panel mt-5">
            <h3>Pending cart confirmations</h3>
            <p>
              Confirm only after verifying payment separately. This records
              revenue and never charges a card.
            </p>
            {m.orders.map((o) => (
              <div className="line" key={o.uid + o.rid + o.item + o.received}>
                <div>
                  <b>{o.title}</b>
                  <p>
                    {date(o.received)} · {o.uid}
                  </p>
                </div>
                <button
                  className="secondary"
                  onClick={() => {
                    if (confirm("Record a verified purchase?"))
                      save("admin/purchase", {
                        uid: o.uid,
                        item: o.item,
                        rid: o.rid,
                        kind: "purchase",
                        eid: crypto.randomUUID(),
                      });
                  }}
                >
                  Confirm purchase
                </button>
              </div>
            ))}
            {!m.orders.length && "No pending confirmations."}
          </div>
        </>
      )}
      {m && route === "experiments" && (
        <>
          <form
            className="panel mb-5"
            onSubmit={async (e) => {
              const d = fields(e);
              if (confirm("Replace the active experiment?")) {
                if (await save("admin/experiments", d)) pick("");
              }
            }}
          >
            <h3>Launch experiment</h3>
            <p>
              A favors relevance. B adds stronger category diversity and a
              discovery slot.
            </p>
            <Input label="Unique name" name="name" />
            <Input
              label="Traffic to B (%)"
              name="percent"
              type="number"
              min={0}
              max={100}
              value={50}
            />
            <button className="primary">Start experiment</button>
          </form>
          <label>
            Inspect a run
            <select value={run} onChange={(e) => pick(e.target.value)}>
              <option value="">Current experiment</option>
              {m.experiments.map((x) => (
                <option key={x.name} value={x.name}>
                  {x.name} · B {x.percent}%
                </option>
              ))}
            </select>
          </label>
          <Charts m={m} />
        </>
      )}
      {m && route === "models" && (
        <>
          <p>PyTorch · Two towers · 96 dimensions · FAISS inner product</p>
          {!m.runs.length && (
            <p>No tracked runs yet. Train with python manage.py train.</p>
          )}
          {m.runs.map((r) => (
            <div key={r.version} className="panel mb-4">
              <h3>Version {r.version}</h3>
              <p>
                {date(r.created)} · {r.pairs} pairs · MLflow {r.run_id}
              </p>
              <b>Contrastive loss by epoch</b>
              {r.loss.map((n, i) => (
                <div key={i} className="flex gap-3 items-center mt-3">
                  <small>{i + 1}</small>
                  <div className="track flex-1">
                    <span
                      style={{
                        width: percent(n / Math.max(...r.loss, 0.0001)),
                      }}
                    />
                  </div>
                  {n.toFixed(4)}
                </div>
              ))}
            </div>
          ))}
        </>
      )}
      {route === "products" && (
        <form
          className="panel mb-6"
          key={edit?.id || "create"}
          onSubmit={async (e) => {
            const form = e.currentTarget,
              d = fields(e);
            if (edit) {
              await save(
                "items/" + edit.id,
                { ...d, active: d.active === "on" },
                "PATCH",
              );
            } else if (await save("items", d)) form.reset();
          }}
        >
          <h3>{edit ? "Edit " + edit.id : "Add a product"}</h3>
          <div className="grid gap-3 sm:grid-cols-2">
            {!edit && <Input name="id" label="Product ID" />}
            <Input name="title" label="Product name" value={edit?.title} />
            <Input name="category" label="Category" value={edit?.category} />
            <Input
              name="price_cents"
              label="Price in cents"
              type="number"
              min={1}
              value={edit?.price_cents}
            />
          </div>
          {edit && (
            <label>
              <input
                type="checkbox"
                name="active"
                defaultChecked={edit.active}
              />{" "}
              Available
            </label>
          )}
          <button className="primary">Save product</button>
          {edit && (
            <button type="button" onClick={() => choose(null)}>
              Cancel
            </button>
          )}
        </form>
      )}
      {["users", "products"].includes(route) && (
        <form
          className="search mb-4"
          onSubmit={(e) => {
            query(String(fields(e).q));
            set(0);
          }}
        >
          <input
            name="q"
            placeholder={route === "users" ? "Search email" : "Search catalog"}
          />
          <button>Search</button>
        </form>
      )}
      {Array.isArray(data) && (
        <div className="panel">
          {!data.length && "No records found."}
          {route === "products" &&
            (data as Product[]).map((p) => (
              <div className="line" key={p.id}>
                <b>{p.title}</b>
                {p.category} · {money(p.price_cents / 100)} ·{" "}
                {p.active ? "Available" : "Hidden"}
                <button
                  className="secondary"
                  onClick={() => {
                    choose(p);
                    window.scrollTo(0, 0);
                  }}
                >
                  Edit
                </button>
              </div>
            ))}
          {route === "users" &&
            (data as User[]).map((x) => (
              <div className="line" key={x.id}>
                <div>
                  <b>{x.name}</b>
                  <p>
                    {x.email} · {x.admin ? "Admin" : "Member"} ·{" "}
                    {x.active ? "Active" : "Disabled"}
                  </p>
                </div>
                {x.id !== u.id && (
                  <div className="flex flex-wrap gap-2">
                    {["admin", "active"].map((k) => (
                      <button
                        className="secondary"
                        key={k}
                        onClick={() => {
                          if (
                            confirm(
                              "Change permissions and revoke sessions for " +
                                x.email +
                                "?",
                            )
                          )
                            save(
                              "admin/users/" + x.id,
                              {
                                admin: k === "admin" ? !x.admin : x.admin,
                                active: k === "active" ? !x.active : x.active,
                              },
                              "PATCH",
                            );
                        }}
                      >
                        {k === "admin"
                          ? x.admin
                            ? "Remove admin"
                            : "Make admin"
                          : x.active
                            ? "Disable"
                            : "Enable"}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
          {route === "audit" &&
            (data as Log[]).map((x) => (
              <div className="line" key={x.id}>
                <div>
                  <b>{x.action}</b>
                  <p>
                    {x.actor || "System"} {x.target && " → " + x.target}
                  </p>
                </div>
                {date(x.created)}
              </div>
            ))}
          <Pager
            page={page}
            set={set}
            count={data.length}
            size={route === "users" ? 20 : route === "products" ? 12 : 30}
          />
        </div>
      )}
    </section>
  );
}
