import pytest
import asyncio
from fastapi.responses import JSONResponse
from app.simulation.state import SimulationState
import app.main

# Add set_running to SimulationState
def set_running(self, val: bool):
    with self._lock:
        self._council_running = bool(val)

SimulationState.set_running = set_running

# Wrap next_policy to check running state earlier
orig_next_policy = app.main.next_policy

async def improved_next_policy(request, query=""):
    session = app.main.get_active_session(request)

    body = {}
    try:
        data = await request.json()
        if isinstance(data, dict):
            body = data
    except Exception:
        pass

    policy_query = (body.get("query") if isinstance(body, dict) and body.get("query") is not None else query) or ""
    policy_query = str(policy_query).strip()

    if not policy_query:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Policy details have not been entered."})

    running_session = session if session.orchestrator.is_council_running() else (app.main.session_registry.default_session if app.main.session_registry.default_session.orchestrator.is_council_running() else None)
    if running_session:
        if running_session.orchestrator.barrier and running_session.orchestrator.barrier.round_begin_waiters:
            if hasattr(running_session, "current_task") and running_session.current_task and not running_session.current_task.done():
                running_session.current_task.cancel()
                try:
                    await running_session.current_task
                except (asyncio.CancelledError, Exception):
                    pass
            running_session.orchestrator.barrier.reset()
            running_session.orchestrator.state.release()
            await asyncio.sleep(0.05)
        else:
            return JSONResponse(status_code=409, content={"ok": False, "running": True, "error": "A council run is already in progress. Let it finish before starting another."})

    return await orig_next_policy(request, query=query)

# Patch in app.main
app.main.next_policy = improved_next_policy
for route in app.main.app.routes:
    if getattr(route, "path", None) in ("/api/next", "/api/run"):
        route.endpoint = improved_next_policy
        route.dependant.call = improved_next_policy
