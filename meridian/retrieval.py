"""Process-local FAISS snapshot with committed PostgreSQL deltas."""

from threading import RLock

import faiss
import numpy as np

from meridian.model import D

lock = RLock()
cache = {}


def nearest(c, version, q):
    faiss.omp_set_num_threads(1)
    with lock:
        state = c.execute(
            "select current_schema() as ns, revision from search_clock"
        ).fetchone()
        key = (c.info.dbname, state["ns"], version)
        revision = state["revision"]
        if key not in cache:
            cache.clear()
            cache[key] = (-1, faiss.IndexIDMap2(faiss.IndexFlatIP(D)), {}, {})
        last, index, ids, vectors = cache[key]
        if revision != last:
            rows = c.execute(
                "select id,vector_id,embedding,active from catalog where revision>%s and revision<=%s",
                (last, revision),
                binary=True,
            ).fetchall()
            if last >= 0 and rows:
                index.remove_ids(
                    np.array([r["vector_id"] for r in rows], dtype="int64")
                )
            active = [r for r in rows if r["active"]]
            if active:
                index.add_with_ids(
                    np.asarray([r["embedding"] for r in active], dtype="float32"),
                    np.asarray([r["vector_id"] for r in active], dtype="int64"),
                )
                ids.update({r["vector_id"]: r["id"] for r in active})
            for r in rows:
                if r["active"]:
                    vectors[r["id"]] = np.asarray(r["embedding"], dtype=np.float32)
                else:
                    vectors.pop(r["id"], None)
                    ids.pop(r["vector_id"], None)
            cache[key] = (revision, index, ids, vectors)
        if q is None:
            return [], vectors
        _, found = index.search(np.asarray([q], dtype="float32"), 160)
        return [ids[int(i)] for i in found[0] if i >= 0], vectors
