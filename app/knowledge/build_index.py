"""CLI script to index state Markdown dossiers into persistent ChromaDB."""
import argparse
import shutil
from pathlib import Path

import chromadb
import httpx

from app.knowledge.chunker import load_state_chunks
from app.knowledge.retriever import CHROMA_DIR, COLLECTION_NAME, _normalize_embeddings_url


def build_index(
    base_url: str = "http://localhost:1234/v1",
    model: str = "text-embedding-nomic-embed-text-v1.5",
    api_key: str = "lm-studio",
    chroma_dir: Path = CHROMA_DIR,
) -> int:
    chunks = load_state_chunks()
    if not chunks:
        raise RuntimeError("No state Markdown chunks found in app/knowledge/states/")

    endpoint = _normalize_embeddings_url(base_url)
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}

    print(f"Embedding {len(chunks)} chunks via {endpoint} (model={model})...")
    with httpx.Client(timeout=60.0) as client:
        res = client.post(
            endpoint,
            headers=headers,
            json={"model": model, "input": [c["text"] for c in chunks]},
        )
        res.raise_for_status()
        data = sorted(res.json()["data"], key=lambda item: item["index"])
        embeddings = [item["embedding"] for item in data]

    if chroma_dir.exists():
        shutil.rmtree(chroma_dir)
    chroma_dir.mkdir(parents=True, exist_ok=True)

    db = chromadb.PersistentClient(path=str(chroma_dir))
    col = db.create_collection(name=COLLECTION_NAME, metadata={"hnsw:space": "cosine"})
    col.add(
        ids=[c["id"] for c in chunks],
        documents=[c["text"] for c in chunks],
        metadatas=[{"state": c["state"], "section": c["section"], "source": c["source"]} for c in chunks],
        embeddings=embeddings,
    )
    print(f"Indexed {col.count()} state dossier chunks into {chroma_dir} (dim={len(embeddings[0])}).")
    return col.count()


def main():
    parser = argparse.ArgumentParser(description="Build persistent ChromaDB index for state dossiers")
    parser.add_argument("--base-url", default="http://localhost:1234/v1")
    parser.add_argument("--model", default="text-embedding-nomic-embed-text-v1.5")
    parser.add_argument("--api-key", default="lm-studio")
    args = parser.parse_args()
    build_index(base_url=args.base_url, model=args.model, api_key=args.api_key)


if __name__ == "__main__":
    main()
