"""Local schema/runbook retrieval. No external embedding API."""

import re
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer


def retrieve(q, docs, n=5, embed=False):
    if not docs:
        return []
    keys = sorted(docs)

    def clean(t):
        return re.sub(r"[_\.]+", " ", t.lower())

    texts = [clean(q)] + [clean(k + " " + docs[k]) for k in keys]
    tf = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5)).fit_transform(texts)
    score = (tf[1:] @ tf[0].T).toarray().ravel()
    if embed:
        import httpx

        r = httpx.post(
            "http://127.0.0.1:11434/api/embed",
            json={
                "model": "nomic-embed-text",
                "input": [
                    ("search_query: " if i == 0 else "search_document: ") + t
                    for i, t in enumerate(texts)
                ],
            },
            trust_env=False,
            timeout=270,
        )
        r.raise_for_status()
        v = np.array(r.json()["embeddings"])
        v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
        score = 0.55 * score + 0.45 * (v[1:] @ v[0])
    return [keys[i] for i in np.argsort(-score, kind="stable")[:n]]


def runbooks(folder=None):
    folder = Path(folder or Path(__file__).resolve().parents[1] / "runbooks")
    return {
        p.name: p.read_text(encoding="utf8")[:1800]
        for p in sorted(folder.glob("*.md"))[:50]
        if not p.is_symlink() and re.fullmatch(r"[\w-]+\.md", p.name)
    }
