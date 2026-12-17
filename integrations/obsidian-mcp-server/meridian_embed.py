"""Local embeddings for the local search index (meridian_index): bge-small-en-v1.5 through fastembed (ONNX), search only.

Optional. Needs the plugin's `embed` extra (fastembed, which brings onnxruntime and numpy) and the model,
which fastembed downloads once into MERIDIAN_MEM_MODEL_DIR (default %LOCALAPPDATA%\\meridian-memory\\models, or
the old cerebro\\models while only that one exists; not the temp folder, which a clean-up can empty). Without either, or with MERIDIAN_MEM_EMBED=0, search
stays lexical and nothing fails. The recall hook passes semantic=False and never gets here.

Vectors are stored per chunk in the index's `vecs` table (float32, unit length), filled for new or changed
chunks at search time; a different model name in the index's meta clears them. A search embeds for at most
EMBED_BUDGET_S and commits every EMBED_GROUP chunks, so a large backlog (a long new episode) never holds a
search up: each search adds what it can, and a document with no vector yet is ranked by BM25 alone.

The fused ranking is reciprocal-rank fusion (k=60) of the BM25 document ranking and the cosine ranking (a
document's best chunk). The cosine side ranks on cosine x weight**VECTOR_WEIGHT_EXPONENT (0.25), then the
weight. The note and date weights were made for BM25 scores, which spread widely, while cosines sit in a
narrow band (about 0.6 to 0.8 with bge-small), so a weight multiplied onto a cosine whole (exponent 1)
decided the ranking alone: entity notes (x1.5) came first for nearly every query and log notes ranked
almost never. The quarter power keeps the weight a nudge. The best cosine chunk of each document is reported back,
for the hit's passage.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

# Settings, new name then old (scripts/meridian_env.py; vault_ops puts scripts/ on the path).
from vault_ops import meridian_env

MODEL_NAME = meridian_env.env_value("MERIDIAN_MEM_EMBED_MODEL") or "BAAI/bge-small-en-v1.5"
# bge's instruction for retrieval queries (passages are embedded as they are).
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
RRF_K = 60
BATCH = 64
# Embedding time a search may spend on chunks that have no vector yet, and how many it embeds between
# commits. The first group always runs, so every search makes progress.
EMBED_BUDGET_S = 1.5
EMBED_GROUP = 16
# The vector side ranks a document on cosine x weight**VECTOR_WEIGHT_EXPONENT. 0 ranks on the cosine
# alone (on a LoCoMo conversation the evidence reached the top 5 for 107-108 questions, against 112); 1
# multiplies the whole weight on (the weight decides). 0.25 keeps 111-112 of them and most of the gain the
# cosine alone gives on a personal vault. Chosen by a weight sweep.
VECTOR_WEIGHT_EXPONENT = 0.25

_EMBEDDER = None
_MATRIX_CACHE: Dict[str, Any] = {}


def model_dir() -> Path:
    env = meridian_env.env_value("MERIDIAN_MEM_MODEL_DIR")
    if env:
        return Path(env)
    return meridian_env.data_dir("models")


def get_embedder():
    """The fastembed model, loaded once per process; None when fastembed is not installed."""
    global _EMBEDDER
    if _EMBEDDER is None:
        try:
            from fastembed import TextEmbedding
        except ImportError:
            return None
        d = model_dir()
        d.mkdir(parents=True, exist_ok=True)
        _EMBEDDER = TextEmbedding(MODEL_NAME, cache_dir=str(d))
    return _EMBEDDER


def _np():
    import numpy
    return numpy


def ensure_vectors(con, emb, budget_s: Optional[float] = None) -> int:
    """Embed the chunks that have no vector yet, EMBED_GROUP at a time, committing each group. With
    `budget_s`, stop starting new groups once that many seconds have gone (the first group always
    runs); without, embed them all. Returns how many were embedded."""
    import meridian_index as ci
    np = _np()
    start = time.monotonic()
    row = con.execute("SELECT value FROM meta WHERE key='embed_model'").fetchone()
    if row is None or row[0] != MODEL_NAME:
        con.execute("BEGIN IMMEDIATE")
        con.execute("DELETE FROM vecs")
        con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('embed_model', ?)", (MODEL_NAME,))
        ci.bump_generation(con)
        con.execute("COMMIT")
    todo = con.execute(
        "SELECT c.rowid, c.path, c.title, c.body FROM chunks c LEFT JOIN vecs v ON v.chunk = c.rowid WHERE v.chunk IS NULL"
    ).fetchall()
    if not todo:
        return 0
    done = 0
    for i in range(0, len(todo), EMBED_GROUP):
        if i and budget_s is not None and time.monotonic() - start >= budget_s:
            break
        group = todo[i:i + EMBED_GROUP]
        texts = [((t + "\n") if t else "") + (b or "") for _, _, t, b in group]
        vecs = []
        for v in emb.embed(texts, batch_size=BATCH):
            a = np.asarray(v, dtype=np.float32)
            n = float(np.linalg.norm(a)) or 1.0
            vecs.append((a / n).astype(np.float32).tobytes())
        con.execute("BEGIN IMMEDIATE")
        try:
            # A chunk dropped by a concurrent refresh meanwhile gets no orphan vector.
            ids = [rid for rid, _, _, _ in group]
            live = {r[0] for r in con.execute(
                f"SELECT rowid FROM chunks WHERE rowid IN ({','.join('?' * len(ids))})", ids)}
            con.executemany("INSERT OR REPLACE INTO vecs(chunk, path, vec) VALUES(?,?,?)",
                            [(rid, path, blob) for (rid, path, _, _), blob in zip(group, vecs) if rid in live])
            ci.bump_generation(con)
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        done += len(vecs)
    return done


def vector_count(vault: Path) -> int:
    import meridian_index as ci
    con = ci._connect(vault)
    try:
        return con.execute("SELECT count(*) FROM vecs").fetchone()[0]
    finally:
        con.close()


def _matrix(con):
    import meridian_index as ci
    np = _np()
    key = (con.execute("PRAGMA database_list").fetchone()[2], ci.generation(con))
    hit = _MATRIX_CACHE.get("m")
    if hit is not None and hit[0] == key:
        return hit[1], hit[2], hit[3]
    rows = con.execute("SELECT path, vec, chunk FROM vecs").fetchall()
    paths = [r[0] for r in rows]
    chunks = [r[2] for r in rows]
    m = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float32).reshape(len(rows), -1) if rows else np.zeros((0, 1), np.float32)
    _MATRIX_CACHE["m"] = (key, paths, m, chunks)
    return paths, m, chunks


def fuse(con, vault: Path, query: str, lex_ranked: List[str], docs: Dict[str, Dict[str, Any]], newest: str,
         days: Set[str], depth: int = 50, semantic: Optional[bool] = None,
         vec_best: Optional[Dict[str, int]] = None,
         scores_out: Optional[Dict[str, float]] = None) -> Optional[List[str]]:
    """The fused document ranking, or None to stay lexical (off, not installed, or semantic=False).
    vec_best, when given, is filled with each document's best cosine chunk (its rowid); scores_out with
    each document's fused score. `newest` is unused (kept for callers)."""
    if semantic is False or meridian_env.env_value("MERIDIAN_MEM_EMBED", "1") == "0":
        return None
    emb = get_embedder()
    if emb is None:
        return None
    import meridian_index as ci
    np = _np()
    ensure_vectors(con, emb, EMBED_BUDGET_S)
    paths, m, chunk_ids = _matrix(con)
    if not paths:
        return None
    q = np.asarray(next(iter(emb.embed([QUERY_PREFIX + query]))), dtype=np.float32)
    q = q / (float(np.linalg.norm(q)) or 1.0)
    sims = m @ q
    best: Dict[str, float] = {}
    best_chunk: Dict[str, int] = {}
    for p, s, cid in zip(paths, sims.tolist(), chunk_ids):
        if p in docs and s > best.get(p, 0.0):
            best[p] = s
            best_chunk[p] = cid
    if vec_best is not None:
        vec_best.update(best_chunk)
    # Key = cosine x weight**VECTOR_WEIGHT_EXPONENT; the full weight orders equal keys (see the docstring).
    factor: Dict[str, float] = {}
    for p in best:
        d = docs[p]
        f = d["weight"]
        if d["kind"] == "episode":
            f *= ci.EPISODE_WEIGHT
        if days and d["date"] in days:
            f *= ci.DATE_BOOST
        factor[p] = max(f, 0.0)  # a negative weight (EPISODE_WEIGHT from the env) would make the power complex
    vec_ranked = sorted(best, key=lambda p: (best[p] * factor[p] ** VECTOR_WEIGHT_EXPONENT, factor[p]),
                        reverse=True)[:depth]
    score: Dict[str, float] = {}
    for r, p in enumerate(lex_ranked[:depth]):
        score[p] = score.get(p, 0.0) + 1.0 / (RRF_K + r)
    for r, p in enumerate(vec_ranked):
        score[p] = score.get(p, 0.0) + 1.0 / (RRF_K + r)
    if scores_out is not None:
        scores_out.update(score)
    return sorted(score, key=lambda p: score[p], reverse=True)
