import {
  api,
  User,
  Product,
  money,
  date,
  fields,
  go,
  useLoad,
  Input,
  Pager,
} from "./shared";
import React, {
  useState as state,
  useEffect as effect,
  FormEvent,
} from "react";
import { createRoot } from "react-dom/client";
import {
  Orbit,
  Sun,
  Moon,
  Menu,
  X,
  ArrowRight,
  ArrowUpRight,
  Headphones,
  Camera,
  Backpack,
  Mountain,
  PenTool,
  Coffee,
  Dumbbell,
  Monitor,
  Package,
  RefreshCw,
  ShoppingBag,
  Search,
  Layers,
  Activity,
  Sparkles,
  LogOut,
  Lock,
  Check,
  MousePointerClick,
  SlidersHorizontal,
} from "lucide-react";
import "./style.css";
import { Admin } from "./admin";
import { Security } from "./security";
import { Operations } from "./operations";
type Feed = {
  items: Product[];
  rid: string;
  arm: string;
  cold: boolean;
  updates: number;
  version: number;
  ms: number;
};
type EventRow = {
  eid: string;
  title: string;
  kind: string;
  processed: string;
  received: string;
};
const icons: Record<string, typeof Package> = {
  Audio: Headphones,
  Trail: Mountain,
  Photo: Camera,
  Travel: Backpack,
  Studio: PenTool,
  Kitchen: Coffee,
  Fitness: Dumbbell,
  Desk: Monitor,
};
function Logo() {
  return (
    <a className="logo" href="#home">
      <Orbit size={29} />
      Meridian
    </a>
  );
}
function Hero({ u }: { u: User | null }) {
  const [pick, choose] = state("Audio");
  const demo: Record<string, string[]> = {
    Audio: ["Studio headphones", "Portable speaker", "Travel earbuds"],
    Trail: ["Alpine tent", "Compact lantern", "Field compass"],
    Photo: ["Portrait lens", "Pocket camera", "Travel tripod"],
  };
  return (
    <>
      <section className="hero">
        <div>
          <div className="eyebrow">
            <span className="dot" />
            Personalized discovery
          </div>
          <h1>
            Find your
            <br />
            <i>next favorite.</i>
          </h1>
          <p>
            Explore products picked for your interests. Each click helps
            Meridian learn what deserves a spot on your shelf.
          </p>
          <div className="flex gap-3 flex-wrap">
            <a className="primary" href={u ? "#feed" : "#register"}>
              {u ? "Open my feed" : "Get started"} <ArrowRight />
            </a>
            <a className="secondary" href="#how">
              How it works
            </a>
          </div>
        </div>
        <div className="visual">
          <div className="preview">
            <div className="flex items-center justify-between mb-5">
              <b className="flex items-center gap-2">
                <Sparkles size={18} /> Sample shelf
              </b>
              <small>Preview</small>
            </div>
            <div className="flex gap-2 mb-5">
              {Object.keys(demo).map((n) => (
                <button
                  className={pick === n ? "pill selected" : "pill"}
                  key={n}
                  onClick={() => choose(n)}
                >
                  {n}
                </button>
              ))}
            </div>
            {demo[pick].map((name, i) => {
              let Icon = icons[pick];
              return (
                <div className="sample" key={name}>
                  <div className={"tile tone" + i}>
                    <Icon />
                  </div>
                  <div className="flex-1">
                    <b>{name}</b>
                    <div className="track">
                      <span style={{ width: 95 - 17 * i + "%" }} />
                    </div>
                  </div>
                  <small>0{i + 1}</small>
                </div>
              );
            })}
            <div className="flex gap-2 items-center text-xs mt-5">
              <MousePointerClick size={16} />
              Choose an interest to preview the ranking.
            </div>
          </div>
        </div>
      </section>
      <How />
    </>
  );
}
function How() {
  return (
    <section className="py-12">
      <div className="eyebrow">Behind your feed</div>
      <h2>How recommendations work</h2>
      <div className="cards">
        {[Layers, Activity, SlidersHorizontal].map((Icon, i) => (
          <article className="panel" key={i}>
            <Icon className="accent mb-6" />
            <h3>
              {
                [
                  "Find candidates",
                  "Learn from activity",
                  "Balance the selection",
                ][i]
              }
            </h3>
            <p>
              {
                [
                  "Two neural networks represent shoppers and products. FAISS finds nearby products.",
                  "The event worker updates your preferences as you explore and add products to your cart.",
                  "A ranking policy combines relevance and popularity, then makes room for different categories.",
                ][i]
              }
            </p>
          </article>
        ))}
      </div>
    </section>
  );
}
function Auth({ route, set }: { route: string; set: (u: User) => void }) {
  const [err, error] = state(""),
    [busy, wait] = state(false);
  const title: Record<string, string> = {
    login: "Welcome back",
    register: "Create your account",
    forgot: "Recover your account",
    reset: "Set a new password",
  };
  async function submit(e: FormEvent<HTMLFormElement>) {
    const data = fields(e);
    wait(true);
    error("");
    try {
      const r = await api<User & {email_enabled?: boolean}>("auth/" + route, data);
      if (route === "forgot") {
        sessionStorage.setItem(
          "recovery",
          r.email_enabled
            ? "If your account exists, check your inbox."
            : "Email is disabled. Ask your local administrator for a recovery code.",
        );
        go("reset");
      } else if (route === "reset") {
        sessionStorage.removeItem("recovery");
        go("login");
      } else {
        set(r);
        const s=await api<{verified:boolean;required:boolean;require_mfa:boolean;mfa:boolean}>("security")
        go((s.required&&!s.verified)||(s.require_mfa&&!s.mfa)?"security":r.admin?"overview":"feed");
      }
    } catch (e) {
      error(String(e));
    } finally {
      wait(false);
    }
  }
  return (
    <div className="auth">
      <section className="panel">
        <Lock className="accent" />
        <h2>{title[route]}</h2>
        {route === "reset" && <p>{sessionStorage.getItem("recovery")}</p>}
        <form onSubmit={submit}>
          {route === "register" && <Input label="Display name" name="name" />}
          {route !== "reset" ? (
            <Input label="Email address" name="email" type="email" />
          ) : (
            <Input label="Recovery code" name="code" />
          )}
          {route !== "forgot" && (
            <Input
              label="Password · 12 to 128 characters"
              name="password"
              type="password"
            />
          )}
          {route==="login" && <label>Authenticator or recovery code (if enabled)<input name="otp" autoComplete="one-time-code" maxLength={100}/></label>}
          {err && <p role="alert">{err}</p>}
          <button disabled={busy} className="primary">
            {busy
              ? "Please wait…"
              : (
                  {
                    register: "Create account",
                    login: "Sign in",
                    forgot: "Request code",
                    reset: "Reset password",
                  } as Record<string, string>
                )[route]}
            <ArrowRight />
          </button>
        </form>
        <div className="flex flex-wrap gap-4 mt-5 text-sm">
          {route === "login" ? (
            <>
              <a href="#forgot">Forgot password?</a>
              <a href="#register">Create account</a>
            </>
          ) : (
            <a href="#login">Back to sign in</a>
          )}
          {route === "forgot" && <a href="#reset">Enter code</a>}
        </div>
      </section>
    </div>
  );
}
function Shelf({ feed }: { feed: boolean }) {
  const [q, query] = state(""),
    [page, set] = state(0),
    [feedback, msg] = state(""),
    [chosen, select] = state<Product | null>(null),
    [added, mark] = state<string[]>([]);

  const [filters,filter]=state("")
  type Discovery={items:Product[];categories:string[];more:boolean}
  const {data,busy,err,reload}=useLoad<Feed|Discovery>(
    feed?"recommend":"discover?page="+page+"&q="+encodeURIComponent(q)+"&"+filters,feed)
  const rec=data&&"rid" in data?data:null
  const library=data&&"categories" in data?data:null
  const items=data?.items||[]
  async function toggleSaved(p:Product){
    try{
      await api("saved",{item:p.id,saved:!p.saved},"PUT")
      msg(p.saved?"Removed from saved items.":"Saved to your collection.")
      reload()
    }catch(e){msg(String(e))}
  }
  async function send(item: string, kind: string) {
    try {
      await api("events", {
        item,
        kind,
        eid: crypto.randomUUID(),
        rid: rec?.rid || null,
      });
      if (kind === "cart") {
        mark((v) => [...v, item]);
        msg("Added to cart history.");
      }
    } catch (e) {
      msg(String(e));
    }
  }
  return (
    <section>
      <div className="row">
        <div>
          <small>{feed ? "Your recommendations" : "Browse products"}</small>
          <h2>{feed ? "For you" : "Catalog"}</h2>
        </div>
        {feed ? (
          <button
            className="secondary"
            disabled={busy}
            onClick={() => {
              reload();
              mark([]);
              msg("");
            }}
          >
            <RefreshCw />
            Refresh feed
          </button>
        ) : (
          <form
            className="search"
            onSubmit={(e) => {
              const v = fields(e);
              query(String(v.q));
              const qs=new URLSearchParams()
              qs.set("category",String(v.category||""))
              qs.set("sort",String(v.sort||"popular"))
              qs.set("saved",v.saved?"true":"false")
              if(v.minimum)qs.set("minimum",String(Math.round(Number(v.minimum)*100)))
              if(v.maximum)qs.set("maximum",String(Math.round(Number(v.maximum)*100)))
              filter(qs.toString())
              set(0);
            }}
          >
            <input name="q" aria-label="Search products" placeholder="Search products" maxLength={100}/>
            <select name="category" aria-label="Category"><option value="">All categories</option>{library?.categories.map(c=><option key={c}>{c}</option>)}</select>
            <select name="sort" aria-label="Sort"><option value="popular">Popular</option><option value="newest">Newest</option><option value="low">Price ↑</option><option value="high">Price ↓</option></select>
            <input type="number" name="minimum" aria-label="Minimum price" placeholder="Min $" step="0.01" min="0"/>
            <input type="number" name="maximum" aria-label="Maximum price" placeholder="Max $" step="0.01" min="0"/>
            <label className="v3saved"><input type="checkbox" name="saved"/> Saved only</label>
            <button aria-label="Search">
              <Search />
            </button>
          </form>
        )}
      </div>
      {rec && (
        <p>
          {rec.cold
            ? "Start exploring to personalize your feed."
            : rec.updates + " interactions shaped your feed."}{" "}
          · Model v{rec.version} · {rec.ms} ms
        </p>
      )}
      <p role="status">
        {err ||
          feedback ||
          (busy
            ? "Loading…"
            : items.length
              ? ""
              : "No matches. Try a different search or browse the catalog.")}
      </p>
      <div className="cards products">
        {items.map((p, i) => {
          const Icon = icons[p.category] || Package;
          return (
            <article key={p.id} className="product">
              <button
                className={"art tone" + (i % 5)}
                onClick={() => {
                  select(p);
                  send(p.id, "click");
                }}
                aria-label={"Inspect " + p.title}
              >
                <Icon strokeWidth={1.35} />
                <ArrowUpRight size={18} />
              </button>
              <div className="p-4">
                {!feed&&<button className="v3save" aria-pressed={!!p.saved} onClick={()=>toggleSaved(p)}>{p.saved?"♥ Saved":"♡ Save"}</button>}
                {p.reason&&<small className="block">{p.reason}</small>}
                <small>{p.category}</small>
                <h3>{p.title}</h3>
                <div className="row mt-4">
                  <b>{money(p.price_cents / 100)}</b>
                  <button
                    className="secondary"
                    disabled={added.includes(p.id)}
                    onClick={() => send(p.id, "cart")}
                  >
                    {added.includes(p.id) ? (
                      <>
                        <Check />
                        Added
                      </>
                    ) : (
                      <>
                        <ShoppingBag />
                        Add
                      </>
                    )}
                  </button>
                </div>
              </div>
            </article>
          );
        })}
      </div>
      {!feed && <Pager page={page} set={set} count={library?.more?12:0} size={12} />}
      {chosen && (
        <div className="overlay">
          <dialog ref={d=>{if(d&&!d.open)d.showModal()}} onCancel={()=>select(null)} className="panel v3dialog" aria-label="Product details">
            <div className="row">
              <small>{chosen.category}</small>
              <button onClick={() => select(null)} aria-label="Close">
                <X />
              </button>
            </div>
            <h2>{chosen.title}</h2>
            <p>
              {money(chosen.price_cents / 100)} · {chosen.id}
            </p>
            <button
              className="primary"
              disabled={added.includes(chosen.id)}
              onClick={() => {
                send(chosen.id, "cart");
                select(null);
              }}
            >
              Add to cart
            </button>
          </dialog>
        </div>
      )}
    </section>
  );
}
function History() {
  const { data, err, reload } = useLoad<EventRow[]>("history");
  return (
    <section>
      <div className="row">
        <h2>My activity</h2>
        <button className="secondary" onClick={reload}>
          <RefreshCw />
          Refresh
        </button>
      </div>
      <p>
        Last 50 interactions. Cart actions record interest and do not charge
        you.
      </p>
      <div className="panel">
        {err ||
          (!data?.length
            ? "No activity yet."
            : data.map((e) => (
                <div className="line" key={e.eid}>
                  <b>{e.title}</b>
                  <small>{e.kind}</small>
                  <span>{date(e.received)}</span>
                  {e.processed ? "Processed" : "Queued"}
                </div>
              )))}
      </div>
    </section>
  );
}
function Profile({ u, set }: { u: User; set: (x: User | null) => void }) {
  const [info, msg] = state("");
  return (
    <section>
      <h2>Account settings</h2>
      <p>
        {u.email} · {u.admin ? "Administrator" : "Member"}
      </p>
      <div className="grid md:grid-cols-2 gap-5">
        <form
          className="panel"
          onSubmit={async (e) => {
            const d = fields(e);
            try {
              set(await api<User>("me", d, "PATCH"));
              msg("Profile saved");
            } catch (e) {
              msg(String(e));
            }
          }}
        >
          <h3>Personal information</h3>
          <Input label="Display name" name="name" value={u.name} />
          <button className="primary">Save profile</button>
        </form>
        <form
          className="panel"
          onSubmit={async (e) => {
            const d = fields(e);
            try {
              await api("me/password", d);
              set(null);
              go("login");
            } catch (e) {
              msg(String(e));
            }
          }}
        >
          <h3>Change password</h3>
          <Input label="Current password" name="current" type="password" />
          <Input label="New password" name="password" type="password" />
          <button className="primary">Change and sign out everywhere</button>
        </form>
      </div>
      <p role="status">{info}</p>
    </section>
  );
}
function App() {
  const [u, set] = state<User | null>(null),
    [ready, loaded] = state(false),
    [route, change] = state(location.hash.slice(1) || "home"),
    [menu, toggle] = state(false),
    [dark, theme] = state(localStorage.theme === "dark");
  effect(() => {
    const onRoute = () => {
      change(location.hash.slice(1) || "home");
      toggle(false);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", onRoute);
    window.addEventListener("expired", () => {
      set(null);
      go("login");
    });
    api<User>("me")
      .then(set)
      .catch(() => {})
      .finally(() => loaded(true));
  }, []);
  effect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.theme = dark ? "dark" : "light";
  }, [dark]);
  const auth = ["login", "register", "forgot", "reset"].includes(route);
  return (
    <>
      <header>
        <nav>
          <Logo />
          <div
            className={"links " + (menu ? "open" : "")}
            onClick={() => toggle(false)}
          >
            {(u
              ? [
                  ["feed", "For you"],
                  ["catalog", "Catalog"],
                  ["activity", "Activity"],
                  ...(u.admin ? [["overview", "Admin"]] : []),
                  ["profile", "Account"],
                  ["security","Security"],
                  ...(u.admin?[["ops","Operations"]]:[]),
                ]
              : [
                  ["home", "Home"],
                  ["how", "How it works"],
                ]
            ).map(([r, n]) => (
              <a
                key={r}
                className={route === r ? "current" : ""}
                href={"#" + r}
              >
                {n}
              </a>
            ))}
          </div>
          <button
            className="icon"
            onClick={() => theme(!dark)}
            aria-label="Toggle theme"
          >
            {dark ? <Sun /> : <Moon />}
          </button>
          {u ? (
            <button
              className="secondary"
              onClick={async () => {
                await api("auth/logout", {});
                set(null);
                go("home");
              }}
            >
              <LogOut />
              Sign out
            </button>
          ) : (
            <>
              <a href="#login">Sign in</a>
              <a className="primary hidden sm:flex" href="#register">
                Get started
              </a>
            </>
          )}
          <button
            className="md:hidden"
            aria-label="Menu"
            onClick={() => toggle(!menu)}
          >
            {menu ? <X /> : <Menu />}
          </button>
        </nav>
      </header>
      <main>
        {!ready ? (
          <p>Loading…</p>
        ) : route === "home" ? (
          <Hero u={u} />
        ) : route === "how" ? (
          <How />
        ) : auth || !u ? (
          <Auth key={route} route={auth ? route : "login"} set={set} />
        ) : route==="security" ? (<Security/>
        ) : route==="ops" && u.admin ? (<Operations/>
        ) : route === "profile" ? (
          <Profile u={u} set={set} />
        ) : route === "activity" ? (
          <History />
        ) : ["feed", "catalog"].includes(route) ? (
          <Shelf key={route} feed={route === "feed"} />
        ) : u.admin ? (
          <Admin key={route} u={u} route={route} />
        ) : (
          <p>Administrator access required.</p>
        )}
      </main>
      <footer>
        <Logo />
        <span>Personalized discovery</span>
        <a href="#how">How it works ↗</a>
      </footer>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
