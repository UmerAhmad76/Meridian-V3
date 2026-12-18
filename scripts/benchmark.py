"""Run against a local disposable dataset. Requests record real exposures."""

import argparse
import secrets
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter

import httpx
import numpy as np


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--requests", type=int, default=100)
    p.add_argument("--clients", type=int, default=4)
    args = p.parse_args()
    with httpx.Client(
        base_url="http://127.0.0.1:8000", timeout=30, trust_env=False
    ) as http:
        http.headers["X-Meridian"] = "1"
        http.post(
            "/api/auth/register",
            json={
                "name": "Load test",
                "email": uuid.uuid4().hex + "@example.org",
                "password": secrets.token_urlsafe(24),
            },
        ).raise_for_status()
        initial = http.post("/api/recommend").raise_for_status().json()
        if not initial["items"]:
            raise ValueError("Seed catalog first")
        http.post(
            "/api/events",
            json={
                "eid": str(uuid.uuid4()),
                "kind": "click",
                "rid": initial["rid"],
                "item": initial["items"][0]["id"],
            },
        ).raise_for_status()
        for _ in range(30):
            if http.get("/api/history").raise_for_status().json()[0]["processed"]:
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("Start the worker before benchmarking")
        http.post("/api/recommend").raise_for_status()

        def one(i):
            t = perf_counter()
            data = http.post("/api/recommend").raise_for_status().json()
            if not data["items"]:
                raise ValueError("Seed catalog first")
            return (perf_counter() - t) * 1000

        with ThreadPoolExecutor(args.clients) as pool:
            t = perf_counter()
            times = list(pool.map(one, range(args.requests)))
            duration = perf_counter() - t
            print(
                "requests/s",
                round(len(times) / duration, 2),
                "p50/p95/p99 ms",
                np.percentile(times, [50, 95, 99]).round(2),
            )


if __name__ == "__main__":
    main()
