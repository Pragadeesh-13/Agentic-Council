"""Hybrid ChromaDB + OpenAI-compatible embeddings retriever with lexical fallback."""
import asyncio
import logging
import math
import os
import re
from collections import Counter
from pathlib import Path
from typing import List, Dict, Any, Optional

import httpx

from app.knowledge.chunker import load_state_chunks

logger = logging.getLogger("knowledge:rag")

CHROMA_DIR = Path(__file__).resolve().parent / "chroma_db"
COLLECTION_NAME = "state_dossiers"
TOKEN_RE = re.compile(r"[a-z0-9]{2,}")


def _normalize_embeddings_url(base_url: str) -> str:
    cleaned = re.sub(r"\s+", "", base_url or "").rstrip("/")
    if cleaned.lower().endswith("/v1"):
        cleaned = cleaned[:-3].rstrip("/")
    return f"{cleaned}/v1/embeddings"


def _tokenize(text: str) -> List[str]:
    return TOKEN_RE.findall((text or "").lower())


class StateKnowledgeRetriever:
    def __init__(
        self,
        chroma_dir: Path = CHROMA_DIR,
        embedding_base_url: Optional[str] = None,
        embedding_model: Optional[str] = None,
        api_key: str = "",
        timeout_sec: float = 5.0,
    ):
        self.chroma_dir = Path(chroma_dir)
        self.embedding_base_url = (
            embedding_base_url
            or os.getenv("EMBEDDING_BASE_URL")
            or "http://localhost:1234/v1"
        )
        self.embedding_model = (
            embedding_model
            or os.getenv("EMBEDDING_MODEL")
            or "text-embedding-nomic-embed-text-v1.5"
        )
        self.api_key = api_key or os.getenv("EMBEDDING_API_KEY") or "lm-studio"
        self.timeout_sec = timeout_sec

        self._chunks = load_state_chunks()
        self._idf = self._build_idf(self._chunks)
        self._collection = None
        self._chroma_init_attempted = False

    @staticmethod
    def _build_idf(chunks: List[Dict[str, str]]) -> Dict[str, float]:
        n = max(1, len(chunks))
        df: Counter = Counter()
        for c in chunks:
            df.update(set(_tokenize(c["text"])))
        return {tok: math.log((n + 1) / (freq + 1)) + 1.0 for tok, freq in df.items()}

    def _get_collection(self):
        if self._chroma_init_attempted:
            return self._collection
        self._chroma_init_attempted = True
        if not self.chroma_dir.exists():
            return None
        try:
            import chromadb
            client = chromadb.PersistentClient(path=str(self.chroma_dir))
            col = client.get_collection(name=COLLECTION_NAME)
            if col.count() > 0:
                self._collection = col
        except Exception as exc:
            logger.warning(f"ChromaDB collection unavailable; using lexical fallback: {exc}")
            self._collection = None
        return self._collection

    async def _embed_query(self, text: str) -> Optional[List[float]]:
        if not self.embedding_base_url or not self.embedding_model:
            return None
        endpoint = _normalize_embeddings_url(self.embedding_base_url)
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {"model": self.embedding_model, "input": text[:3000]}
        try:
            async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                res = await client.post(endpoint, headers=headers, json=payload)
                res.raise_for_status()
                data = res.json().get("data") or []
                if data and isinstance(data[0].get("embedding"), list):
                    return data[0]["embedding"]
        except Exception as exc:
            logger.debug(f"Embedding endpoint unavailable ({endpoint}); falling back to lexical: {exc}")
        return None

    def _lexical_search(
        self,
        query: str,
        allowed_states: Optional[List[str]],
        top_k: int,
    ) -> List[Dict[str, Any]]:
        candidates = [
            c for c in self._chunks
            if not allowed_states or c["state"] in allowed_states
        ]
        if not candidates:
            return []
        q_counts = Counter(_tokenize(query))
        q_vec = {t: cnt * self._idf.get(t, 1.0) for t, cnt in q_counts.items()}
        q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

        scored = []
        for c in candidates:
            d_counts = Counter(_tokenize(c["text"]))
            dot = sum(q_vec[t] * (d_counts[t] * self._idf.get(t, 1.0)) for t in q_vec if t in d_counts)
            d_norm = math.sqrt(sum((cnt * self._idf.get(t, 1.0)) ** 2 for t, cnt in d_counts.items())) or 1.0
            sim = dot / (q_norm * d_norm)
            scored.append((sim, c))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            {
                "id": c["id"],
                "state": c["state"],
                "section": c["section"],
                "source": c["source"],
                "text": c["text"],
                "score": round(float(sim), 4),
                "mode": "lexical_fallback",
            }
            for sim, c in scored[:top_k]
        ]

    async def _chroma_search(
        self,
        query: str,
        where: Optional[Dict[str, Any]],
        top_k: int,
    ) -> Optional[List[Dict[str, Any]]]:
        col = self._get_collection()
        if col is None:
            return None
        embedding = await self._embed_query(query)
        if embedding is None:
            return None

        def _query_sync():
            return col.query(
                query_embeddings=[embedding],
                n_results=top_k,
                where=where,
                include=["documents", "metadatas", "distances"],
            )

        try:
            res = await asyncio.to_thread(_query_sync)
            ids = (res.get("ids") or [[]])[0]
            docs = (res.get("documents") or [[]])[0]
            metas = (res.get("metadatas") or [[]])[0]
            dists = (res.get("distances") or [[]])[0]
            out = []
            for cid, doc, meta, dist in zip(ids, docs, metas, dists):
                # Chroma cosine distance = 1 - cosine_similarity
                score = round(max(0.0, 1.0 - float(dist)), 4)
                out.append({
                    "id": cid,
                    "state": meta.get("state", ""),
                    "section": meta.get("section", ""),
                    "source": meta.get("source", ""),
                    "text": doc,
                    "score": score,
                    "mode": "chromadb_embedding",
                })
            return out
        except Exception as exc:
            logger.warning(f"ChromaDB query failed; using lexical fallback: {exc}")
            return None

    async def retrieve_for_state(
        self,
        state: str,
        query: str,
        top_k: int = 2,
    ) -> List[Dict[str, Any]]:
        hits = await self._chroma_search(query, where={"state": state}, top_k=top_k)
        if hits:
            return hits
        return self._lexical_search(query, allowed_states=[state], top_k=top_k)

    async def retrieve_across_states(
        self,
        states: List[str],
        query: str,
        top_k: int = 5,
    ) -> List[Dict[str, Any]]:
        where = {"state": {"$in": list(states)}} if states else None
        hits = await self._chroma_search(query, where=where, top_k=top_k)
        if hits:
            return hits
        return self._lexical_search(query, allowed_states=states, top_k=top_k)


_DEFAULT_RETRIEVER: Optional[StateKnowledgeRetriever] = None


def get_retriever(config: Any = None) -> StateKnowledgeRetriever:
    global _DEFAULT_RETRIEVER
    if _DEFAULT_RETRIEVER is None:
        _DEFAULT_RETRIEVER = StateKnowledgeRetriever(
            embedding_base_url=getattr(config, "embedding_base_url", None) if config else None,
            embedding_model=getattr(config, "embedding_model", None) if config else None,
        )
    return _DEFAULT_RETRIEVER
