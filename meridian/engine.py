import os
import random
import time
import uuid
from pathlib import Path

import numpy as np
import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from meridian.model import WEIGHT, D, assign, encode, features, fit, profile, rank, unit

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
URL = os.environ.get("DATABASE_URL", "")


def connect():
    if not URL:
        raise RuntimeError("Configure DATABASE_URL in .env first")
    return psycopg.connect(URL, row_factory=dict_row)


def init(c):
    c.execute((ROOT / "schema.sql").read_text())
    if not c.execute("select 1 from model").fetchone():
        c.execute(
            "insert into model(version,weights) values(0,%s)",
            (Jsonb(fit({"zero": np.ones(D)}, [])),),
        )


def insert_item(c, id, title, category, price_cents):
    _, _, b, centers = current(c)
    x = features(id, title, category)
    v = encode(x, b)
    return c.execute(
        """insert into catalog(id,title,category,price_cents,features,embedding,bucket)
    values(%s,%s,%s,%s,%s,%s,%s) on conflict do nothing""",
        (
            id,
            title,
            category,
            price_cents,
            x.tolist(),
            v.tolist(),
            int((centers @ v).argmax()),
        ),
    ).rowcount


def rebuild(c):
    version = (
        c.execute("select version from model for update").fetchone()["version"] + 1
    )
    items = {
        r["id"]: np.array(r["features"])
        for r in c.execute("select id,features from catalog order by id")
    }
    if not items:
        raise ValueError("Add items first")
    events = [
        (r["uid"], r["item"], r["kind"])
        for r in c.execute(
            "select uid,item,kind from events where processed is not null order by seq"
        )
    ]
    w = fit(items, events)
    a, b, centers = [np.asarray(w[key]) for key in ("user", "item", "centers")]

    def updates():
        for key, x in items.items():
            v = encode(x, b)
            yield v.tolist(), int((centers @ v).argmax()), key

    with c.cursor() as cur:
        cur.executemany(
            "update catalog set embedding=%s,bucket=%s where id=%s", updates()
        )
        users = c.execute("select uid,features from profiles").fetchall()
        cur.executemany(
            "update profiles set embedding=%s where uid=%s",
            ((encode(r["features"], a).tolist(), r["uid"]) for r in users),
        )
    c.execute("update model set weights=%s,version=version+1", (Jsonb(w),))
    from meridian.training import track

    run_id = track(w, version, ROOT)
    c.execute(
        "insert into training_runs(version,run_id,loss,pairs) values(%s,%s,%s,%s)",
        (version, run_id, Jsonb(w["loss"]), w["pairs"]),
    )
    return {k: w[k] for k in ("pairs", "loss")}


def seed(c):
    if c.execute("select 1 from catalog limit 1").fetchone():
        raise ValueError("Seed requires an empty catalog")
    from datetime import datetime, timedelta, timezone

    origin = datetime(2024, 1, 1, tzinfo=timezone.utc)
    rng = random.Random(7)
    groups = [
        "Audio",
        "Trail",
        "Studio",
        "Kitchen",
        "Travel",
        "Fitness",
        "Desk",
        "Photo",
    ]
    names = [
        "Headphones Speaker Earbuds Microphone",
        "Tent Lantern Compass Hammock",
        "Brush Pencil Easel Canvas",
        "Kettle Grinder Skillet Mug",
        "Backpack Pouch Suitcase Pillow",
        "Mat Dumbbell Band Roller",
        "Keyboard Monitor Mouse Lamp",
        "Lens Tripod Camera Flash",
    ]
    items = {}
    counts = {}
    for j, cat in enumerate(groups):
        for i in range(48):
            key = f"p{j}-{i:02}"
            title = f"{['Slate', 'Cedar', 'Dune', 'Orion'][i // 12]} {names[j].split()[i % 4]} {i // 4 % 3 + 1}"
            x = features(key, title, cat)
            items[key] = x
            counts[key] = 0
            c.execute(
                "insert into catalog(id,title,category,price_cents,features,embedding,bucket) values(%s,%s,%s,%s,%s,%s,0)",
                (key, title, cat, rng.randrange(10, 350) * 100, x.tolist(), x.tolist()),
            )
    with c.cursor() as cur:
        with cur.copy(
            "copy events(eid,uid,item,kind,processed,occurred) from stdin"
        ) as stream:
            for u in range(400):
                x = np.zeros(D)
                uid = f"user-{u}"
                for i in range(20):
                    cat = rng.choice(
                        [u % 8] * 6 + [(u + 1) % 8] * 2 + [rng.randrange(8)]
                    )
                    key = f"p{cat}-{rng.randrange(46):02}"
                    kind = rng.choice(["view", "click", "click", "cart"])
                    counts[key] += WEIGHT[kind]
                    x = profile(x, items[key], kind)
                    stream.write_row(
                        (
                            uuid.uuid4(),
                            uid,
                            key,
                            kind,
                            "now",
                            origin + timedelta(days=i, seconds=u),
                        )
                    )
                items[("profile", uid)] = x
        cur.executemany(
            "insert into profiles(uid,features,embedding,updates) values(%s,%s,%s,20)",
            (
                (k[1], v.tolist(), v.tolist())
                for k, v in items.items()
                if isinstance(k, tuple)
            ),
        )
        cur.executemany(
            "update catalog set popularity=%s where id=%s",
            ((v, k) for k, v in counts.items()),
        )
    return rebuild(c)


def ingest(c, eid, uid, item, kind, rid=None, occurred=None):
    c.execute("select pg_advisory_xact_lock(hashtext(%s))", (uid,))
    cents = 0
    if rid:
        r = c.execute(
            "select prices[array_position(items,%s)] price from exposures where rid=%s and uid=%s",
            (item, rid, uid),
        ).fetchone()
        if not r or not r["price"]:
            raise ValueError("Exposure does not match user and item")
        if kind == "purchase":
            cents = r["price"]
    if not c.execute("select 1 from catalog where id=%s", (item,)).fetchone():
        raise ValueError("Unknown product")
    if not c.execute(
        """insert into events(eid,uid,item,kind,rid,cents,occurred) values(%s,%s,%s,%s,%s,%s,coalesce(%s,clock_timestamp()))
    on conflict(eid) do nothing""",
        (eid, uid, item, kind, rid, cents, occurred),
    ).rowcount:
        old = c.execute(
            "select uid,item,kind,rid,occurred from events where eid=%s", (eid,)
        ).fetchone()
        if tuple(old[k] for k in ("uid", "item", "kind", "rid")) != (
            uid,
            item,
            kind,
            rid,
        ) or (occurred is not None and old["occurred"] != occurred):
            raise ValueError("Event ID reused with different data")
        return False
    c.execute("notify meridian_events")
    return True


def process(c, limit=256):
    # One ordered consumer per database. The transaction owns both the cursor and writes.
    if not c.execute("select pg_try_advisory_xact_lock(100,1) locked").fetchone()[
        "locked"
    ]:
        return 0
    rows = c.execute(
        """select seq,uid,item,kind from events where processed is null order by seq limit %s for update""",
        (limit,),
    ).fetchall()
    if not rows:
        return 0
    _, a, b, centers = current(c)
    users = {
        r["uid"]: [np.asarray(r["features"]), r["updates"]]
        for r in c.execute(
            "select uid,features,updates from profiles where uid=any(%s)",
            (list({r["uid"] for r in rows}),),
        )
    }
    products = {
        r["id"]: r
        for r in c.execute(
            "select id,features,embedding,popularity from catalog where id=any(%s)",
            (list({r["item"] for r in rows}),),
        )
    }
    for r in rows:
        uid, kind = r["uid"], r["kind"]
        p = products[r["item"]]
        x, n = users.get(uid, (np.zeros(D), 0))
        # Blend prior shopper context into the item, keeping a content anchor.
        v = unit(
            0.8 * np.array(p["embedding"])
            + 0.17 * encode(p["features"], b)
            + 0.03 * encode(x, a)
        )
        p["embedding"] = v.tolist()
        p["popularity"] += WEIGHT[kind]
        users[uid] = [profile(x, p["features"], kind), n + 1]
    with c.cursor() as cur:
        cur.executemany(
            """insert into profiles(uid,features,embedding,updates) values(%s,%s,%s,%s)
        on conflict(uid) do update set features=excluded.features,embedding=excluded.embedding,
        updates=excluded.updates,updated=clock_timestamp()""",
            (
                (uid, x.tolist(), encode(x, a).tolist(), n)
                for uid, (x, n) in users.items()
            ),
        )
        cur.executemany(
            "update catalog set popularity=%s,embedding=%s,bucket=%s where id=%s",
            (
                (
                    p["popularity"],
                    p["embedding"],
                    int((centers @ p["embedding"]).argmax()),
                    p["id"],
                )
                for p in products.values()
            ),
        )
    c.execute(
        "update events set processed=clock_timestamp() where seq=any(%s)",
        ([r["seq"] for r in rows],),
    )
    return len(rows)


def _consume():
    with connect() as listener, connect() as c:
        listener.autocommit = True
        listener.execute("listen meridian_events")
        while True:
            with c.transaction():
                n = process(c)
                c.execute(
                    """insert into worker_status values('events',clock_timestamp(),%s)
                on conflict(name) do update set seen=excluded.seen,batch=excluded.batch""",
                    (n,),
                )
            if not n:
                for _ in listener.notifies(timeout=0.5, stop_after=1):
                    break


def recommend(c, uid, k=10):
    start = time.perf_counter()
    version, _, _, centers = current(c)
    exp = c.execute("select name,percent from experiments where live").fetchone()
    arm = assign(uid, exp["name"], exp["percent"])
    user = c.execute(
        "select embedding,updates from profiles where uid=%s", (uid,)
    ).fetchone()
    q = np.asarray(user["embedding"]) if user else np.zeros(D)
    seen = {
        r["item"]
        for r in c.execute(
            "select item from events where uid=%s order by seq desc limit 100", (uid,)
        )
    }
    from meridian.retrieval import nearest

    matches, vectors = nearest(c, version, q if user else None)
    rows = c.execute(
        """with shortlist as (
       (select id,0 source from catalog where active order by popularity desc,id limit 130)
       union all
       (select id,1 source from catalog where active order by created desc,id limit 20)
       union all select unnest(%s::text[]),2
    ), hits as (select id,min(source) source from shortlist group by id)
    select c.id,title,category,price_cents,popularity
    from hits join catalog c using(id) where active
    order by source,case when source=1 then created end desc,popularity desc,c.id""",
        (matches,),
        binary=True,
    )
    candidates = {}
    for r in rows:
        v = vectors.get(r["id"])
        if r["id"] not in seen and v is not None:
            r["embedding"] = v
            candidates[r["id"]] = r
    weight = c.execute(
        "select coalesce((weights->>'pop_weight')::float,0.26) w from model"
    ).fetchone()["w"]
    result = rank(list(candidates.values()), q, arm, k, weight if user else 1.0)
    for r in result:
        r["reason"] = (
            "New to the catalog"
            if r["new"]
            else "Popular with shoppers"
            if not user
            else "Matched to your activity and catalog ranking"
        )
    rid = uuid.uuid4()
    diversity = len({r["category"] for r in result}) / max(1, len(result))
    ms = (time.perf_counter() - start) * 1000
    if result:
        c.execute(
            """insert into exposures(rid,uid,experiment,arm,items,prices,diversity,latency_ms,version)
        values(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                rid,
                uid,
                exp["name"],
                arm,
                [r["id"] for r in result],
                [r["price_cents"] for r in result],
                diversity,
                ms,
                version,
            ),
        )
    return {
        "rid": rid if result else None,
        "arm": arm,
        "experiment": exp["name"],
        "version": version,
        "cold": user is None,
        "updates": user["updates"] if user else 0,
        "diversity": round(diversity, 3),
        "ms": round(ms, 2),
        "items": result,
    }


_cache = {}


def current(c):
    version = c.execute("select version from model for share").fetchone()["version"]
    key = (
        c.info.dbname,
        c.execute("select current_schema() s").fetchone()["s"],
        version,
    )
    values = _cache.get(key)
    if values is None:
        w = c.execute("select weights from model").fetchone()["weights"]
        values = tuple(np.asarray(w[k]) for k in ("user", "item", "centers"))
        if len(_cache) > 8:
            _cache.clear()
        _cache[key] = values
    return version, *values


def metrics(c, name=None):
    if name is None:
        name = c.execute("select name from experiments where live").fetchone()["name"]
    rows = c.execute(
        """with per_request as (
    select x.rid,x.uid,x.arm,x.diversity,x.latency_ms,
    coalesce(sum(e.cents),0)::float revenue,
    count(*) filter(where e.kind='click')>0 clicked
    from exposures x left join events e on e.rid=x.rid and e.received<x.served+interval '24 hours'
    where x.experiment=%s group by x.rid)
    select arm,count(*) requests,count(distinct uid) users,
    count(distinct uid) filter(where clicked) clickers,avg(clicked::int)::float ctr,avg(diversity) diversity,
    percentile_cont(.95) within group(order by latency_ms) p95_ms,
    sum(revenue)/100 revenue,avg(revenue)/100 revenue_per_request
    from per_request group by arm order by arm""",
        (name,),
    ).fetchall()
    flags = []
    for r in rows:
        # Wilson interval on unique users, so repeat requests are not independent trials.
        n, z = r["users"], 1.96
        p = r["clickers"] / n
        center = (p + z * z / (2 * n)) / (1 + z * z / n)
        half = z * (p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5 / (1 + z * z / n)
        r["user_click_rate"] = p
        r["wilson95"] = [max(0.0, center - half), min(1.0, center + half)]
        if r["p95_ms"] > 150:
            flags.append(r["arm"] + " latency above 150 ms")
        if r["diversity"] < 0.3:
            flags.append(r["arm"] + " category diversity below 30%")
    if (
        len(rows) == 2
        and rows[1]["revenue_per_request"] < 0.95 * rows[0]["revenue_per_request"]
    ):
        flags.append("B revenue per request down more than 5%")
    if len(rows) < 2 or min(r["users"] for r in rows) < 100:
        flags.append("Limited sample · fewer than 100 users per arm")
    queue = c.execute(
        """select count(*) pending,coalesce(extract(epoch from now()-min(received)),0)::float lag_seconds from events where processed is null"""
    ).fetchone()
    return dict(experiment=name, arms=rows, alerts=flags, **queue)


def worker():
    import logging

    delay = 1
    while True:
        started = time.monotonic()
        try:
            _consume()
        except psycopg.Error as exc:
            logging.error(
                "Worker database error %s. Retry in %ss", type(exc).__name__, delay
            )
            time.sleep(delay)
            delay = 1 if time.monotonic() - started > 60 else min(30, delay * 2)
