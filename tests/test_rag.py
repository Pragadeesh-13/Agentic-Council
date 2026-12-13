from types import SimpleNamespace
import pytest

from app.http.sse_manager import SseManager
from app.knowledge.chunker import load_state_chunks
from app.knowledge.retriever import StateKnowledgeRetriever
from app.providers import create_driver
from app.simulation.orchestrator import CouncilOrchestrator


class RecordingSse(SseManager):
    def __init__(self):
        super().__init__()
        self.events = []

    def broadcast(self, event: str, data):
        self.events.append((event, data))
        super().broadcast(event, data)


def test_state_markdown_dossiers_chunk_count():
    chunks = load_state_chunks()
    assert len(chunks) == 60
    states = {c["state"] for c in chunks}
    assert len(states) == 10
    for s in ("Tamil Nadu", "Delhi", "Kerala", "Assam", "Punjab", "Karnataka", "Maharashtra", "Uttar Pradesh", "West Bengal", "Gujarat"):
        assert s in states


@pytest.mark.asyncio
async def test_lexical_fallback_when_embeddings_unreachable():
    retriever = StateKnowledgeRetriever(
        embedding_base_url="http://127.0.0.1:1/v1",
        embedding_model="nonexistent",
        timeout_sec=0.3,
    )
    hits = await retriever.retrieve_for_state(
        "Punjab",
        "Statutory Minimum Support Price (MSP) guarantee across 23 crops and rural cold-chain storage",
        top_k=2,
    )
    assert len(hits) == 2
    assert all(h["state"] == "Punjab" for h in hits)
    assert all(h["mode"] == "lexical_fallback" for h in hits)
    assert any("Agriculture" in h["section"] or "Fiscal" in h["section"] for h in hits)


@pytest.mark.asyncio
async def test_langgraph_mock_emits_rag_retrieval_events():
    sse = RecordingSse()
    cfg = SimpleNamespace(
        council_states=["Tamil Nadu", "Gujarat", "Punjab", "Assam"],
        panel_size=3,
        rebuttal_size=2,
        moderator_max_steps=16,
        council_concurrency=4,
        user_round_control=False,
        round_summaries=False,
        llm_stream=True,
        show_reasoning=False,
        rag_enabled=True,
    )
    orch = CouncilOrchestrator(cfg, create_driver("mock"), sse, enable_barrier=False)
    story = {
        "title": "Semiconductor Tariff Act",
        "description": "25% import tariff on PCBs and Rs 76,000 crore semiconductor fab subsidies.",
    }
    ok = await orch.run_council(story)
    assert ok is True
    agent_rag = [d for n, d in sse.events if n == "agent_rag_retrieval"]
    mod_rag = [d for n, d in sse.events if n == "moderator_rag_retrieval"]
    assert len(agent_rag) >= 4
    assert all(ev["tool"] == "retrieve_state_dossier" and len(ev["chunks"]) == 2 for ev in agent_rag)
    assert len(mod_rag) >= 1
    assert len(mod_rag[0]["chunks"]) == 5
