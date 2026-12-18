from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from meridian.auth import admin, user

router = APIRouter(prefix="/api")


def connection():
    from meridian.api import pool

    with pool.connection() as c:
        yield c


class Product(BaseModel):
    id: str
    title: str
    category: str
    price_cents: int
    saved: bool


class Results(BaseModel):
    items: list[Product]
    more: bool
    categories: list[str]


@router.get("/discover", response_model=Results)
def discover(
    q: str = Query("", max_length=100),
    category: str = Query("", max_length=60),
    minimum: int = Query(0, ge=0, le=100000000),
    maximum: int = Query(100000000, ge=0, le=100000000),
    saved: bool = False,
    sort: Literal["newest", "popular", "low", "high"] = "popular",
    page: int = Query(0, ge=0, le=100000),
    u=Depends(user),
    c=Depends(connection),
):
    if minimum > maximum:
        raise HTTPException(422, "Check the price range")
    order = {
        "newest": "c.created desc",
        "popular": "c.popularity desc",
        "low": "c.price_cents",
        "high": "c.price_cents desc",
    }[sort]
    rows = c.execute(
        """select c.id,c.title,c.category,c.price_cents,s.item is not null as saved
       from catalog c left join saved_items s on s.item=c.id and s.owner=%s
       where c.active and (not %s or s.item is not null) and (%s='' or c.category=%s)
       and c.price_cents between %s and %s and position(lower(%s) in lower(c.title||' '||c.category||' '||c.id))>0
       order by """
        + order
        + ",c.id limit 13 offset %s",
        (u.id, saved, category, category, minimum, maximum, q, page * 12),
    ).fetchall()
    return {
        "items": rows[:12],
        "more": len(rows) > 12,
        "categories": [
            r["category"]
            for r in c.execute(
                "select distinct category from catalog where active order by category"
            )
        ],
    }


class Save(BaseModel):
    item: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,80}$")
    saved: bool


@router.put("/saved")
def save(data: Save, u=Depends(user), c=Depends(connection)):
    if data.saved:
        if not c.execute(
            "select 1 from catalog where id=%s and active", (data.item,)
        ).fetchone():
            raise HTTPException(404, "Product unavailable")
        c.execute(
            "insert into saved_items(owner,item) values(%s,%s) on conflict do nothing",
            (u.id, data.item),
        )
    else:
        c.execute(
            "delete from saved_items where owner=%s and item=%s", (u.id, data.item)
        )
    return {"saved": data.saved}


@router.get("/admin/operations")
def operations(a=Depends(admin), c=Depends(connection)):
    return {
        "worker": c.execute(
            "select seen,batch,extract(epoch from now()-seen)::float as age from worker_status where name='events'"
        ).fetchone(),
        "candidates": c.execute(
            "select id,created,source_version,report from candidates where report is not null order by id desc limit 10"
        ).fetchall(),
        "deployments": c.execute(
            "select * from deployments order by version desc limit 10"
        ).fetchall(),
        "days": c.execute("""select served::date as day,count(*) as requests,round(avg(latency_ms)::numeric,2)::float as latency
          from exposures where served>=now()-interval '14 days' group by 1 order by 1""").fetchall(),
    }
