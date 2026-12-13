import asyncio
import os
import secrets
import time
from contextlib import asynccontextmanager
from typing import Dict, Any, Optional

from fastapi import FastAPI, Request, Response, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse, FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.providers import create_driver, provider_base_url, PROVIDER_REGISTRY
from app.simulation import SimulationState, RoundBarrier, CouncilOrchestrator, SessionRegistry
from app.http.sse_manager import SseManager
from app.auth import KeyVault, SessionGuard, requires_key
from app.auth.store import AuthStore
from app.auth.firebase import verify_firebase_token
import httpx

START_TIME = time.time()

# Shared boot-time singletons
sse_manager = SseManager()
state = SimulationState()
barrier = RoundBarrier()

# Primary LLM driver
driver = create_driver(
    settings.llm_provider,
    model=settings.llm_model,
    api_key=settings.llm_api_key,
    public_url=settings.public_url,
    timeout_ms=settings.llm_timeout_ms,
    stream_idle_timeout_ms=settings.llm_stream_idle_timeout_ms,
)

orchestrator = CouncilOrchestrator(
    config=settings,
    driver=driver,
    sse_manager=sse_manager,
    state=state,
    barrier=barrier,
)

session_registry = SessionRegistry(config=settings, driver=driver)
key_vault = KeyVault(encryption_secret=settings.key_encryption_secret)
auth_store = AuthStore(settings.auth_db_path)
guard = SessionGuard(store=auth_store)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    yield
    # Shutdown: clean up SSE connections and sessions
    session_registry.close_all()
    sse_manager.close_all()
    key_vault.dispose()


app = FastAPI(title="Agentic Council", version="3.0.0", lifespan=lifespan)

# CORS configuration
origins = settings.allowed_origins if settings.allowed_origins else ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def auth_session_middleware(request: Request, call_next):
    path = request.url.path
    guest_token = None
    if request.method == "OPTIONS":
        return await call_next(request)
    if guard.is_protected_path(path):
        auth_res = await guard.authenticate(request)
        if not auth_res.get("ok"):
            return JSONResponse(status_code=auth_res.get("status", 401), content={"ok": False, "error": auth_res.get("error", "Unauthorized")})
        request.state.session_user = auth_res.get("user")
        if request.state.session_user is None:
            guest_token = secrets.token_urlsafe(32)
            user = {"id": "guest_" + secrets.token_hex(16), "username": "guest", "fullName": "Guest"}
            guard.register_session(guest_token, user)
            request.state.session_user = user
    else:
        request.state.session_user = None
        if path in {"/", "/index.html"} and guard.mode in {"open", "optional", "disabled"}:
            auth_res = await guard.authenticate(request)
            request.state.session_user = auth_res.get("user")
            if auth_res.get("ok") and request.state.session_user is None:
                guest_token = secrets.token_urlsafe(32)
                user = {"id": "guest_" + secrets.token_hex(16), "username": "guest", "fullName": "Guest"}
                guard.register_session(guest_token, user)
                request.state.session_user = user
    if (path.rstrip("/") in {"/api/run", "/api/next", "/api/stop", "/api/config"} and request.method != "GET") or path == "/api/trigger":
        session = get_active_session(request)
        async with session.control_lock:
            response = await call_next(request)
    else:
        response = await call_next(request)
    if guest_token:
        _attach_session_cookies(response, guest_token, request.state.session_user)
    return response


def get_active_session(request: Request):
    user = getattr(request.state, "session_user", None)
    return session_registry.resolve(user)


async def resolve_session_config(request: Request) -> Dict[str, Any]:
    user = getattr(request.state, "session_user", None)
    stored = await key_vault.get(user)
    provider = (stored.get("provider") if stored else None) or settings.llm_provider
    model = stored.get("model", "") if stored else settings.llm_model
    api_key = stored.get("apiKey", "") if stored else settings.llm_api_key
    base_url = (stored.get("baseUrl") if stored and stored.get("baseUrl") else None) or provider_base_url(provider) or ""

    session_driver = create_driver(
        provider,
        model=model,
        api_key=api_key,
        base_url=base_url,
        public_url=settings.public_url,
        timeout_ms=settings.llm_timeout_ms,
        stream_idle_timeout_ms=settings.llm_stream_idle_timeout_ms,
    )

    return {
        "provider": provider,
        "model": model,
        "apiKey": api_key,
        "baseUrl": base_url,
        "driver": session_driver,
        "vaultRecord": stored,
    }


# ── Health Endpoints ──────────────────────────────────────────────────────────

@app.get("/health")
@app.get("/health/")
@app.get("/api/health")
@app.get("/api/health/")
async def health_check():
    return {
        "ok": True,
        "status": "healthy",
        "uptimeSeconds": round(time.time() - START_TIME),
        "authConfigured": True,
        "version": "3.0.0",
    }


# ── SSE Stream Endpoint ───────────────────────────────────────────────────────

@app.get("/api/stream")
async def stream_events(request: Request):
    session = get_active_session(request)
    sess_cfg = await resolve_session_config(request)
    q: asyncio.Queue = asyncio.Queue(maxsize=256)
    session.sse_manager.add_client(q)

    # Initial connection status frame
    import json
    init_payload = {
        "message": "Connected to council stream.",
        "provider": sess_cfg["provider"],
        "model": sess_cfg["model"],
        "connection": "connected",
    }
    await q.put(f"event: status\ndata: {json.dumps(init_payload)}\n\n")

    latest = session.orchestrator.get_latest_story()
    if latest:
        await q.put(f"event: topic\ndata: {json.dumps({'title': latest.get('title') or ''})}\n\n")
        feed_payload = dict(latest)
        feed_payload["running"] = session.orchestrator.is_council_running()
        await q.put(f"event: feed\ndata: {json.dumps(feed_payload)}\n\n")

    if session.orchestrator.pending_round:
        await q.put(f"event: round_ready\ndata: {json.dumps(session.orchestrator.pending_round)}\n\n")

    async def event_generator():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    # Wait up to 15 seconds for a frame, else yield ping keepalive
                    frame = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield frame
                    if frame.startswith("event: server_shutdown\n"):
                        break
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            session.sse_manager.remove_client(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── Policy & Simulation Endpoints ─────────────────────────────────────────────

@app.get("/api/policy")
async def get_policy(request: Request):
    session = get_active_session(request)
    story = session.orchestrator.get_latest_story()
    return {"story": story or None}


@app.get("/api/history")
async def get_history(request: Request):
    session = get_active_session(request)
    return {"ok": True, "history": session.state.get_history()}


@app.post("/api/history")
async def upsert_history(request: Request):
    session = get_active_session(request)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body"})
    if not isinstance(body, dict) or not body.get("id"):
        return JSONResponse(status_code=400, content={"ok": False, "error": "History entry id is required"})
    entry_id = str(body["id"])
    existing = next((item for item in session.state.get_history() if item.get("id") == entry_id), None)
    if existing:
        updated = session.state.update_history_entry(entry_id, **{k: v for k, v in body.items() if k != "id"})
        return {"ok": True, "entry": updated}
    created = session.state.add_history_entry(body)
    return {"ok": True, "entry": created}


@app.delete("/api/history/{entry_id}")
async def delete_history_item(request: Request, entry_id: str):
    session = get_active_session(request)
    removed = session.state.delete_history_entry(entry_id)
    return {"ok": True, "removed": removed}


@app.post("/api/stop")
async def stop_simulation(request: Request):
    session = get_active_session(request)
    candidates = [session]

    was_running = False
    for sess in candidates:
        had_task = bool(sess.current_task and not sess.current_task.done())
        sess_running = sess.orchestrator.is_council_running() or had_task
        if not sess_running:
            continue
        was_running = True
        sess.orchestrator.cancel()
        if sess.orchestrator.barrier:
            sess.orchestrator.barrier.reset()
        if sess.current_task and not sess.current_task.done():
            sess.current_task.cancel()
            try:
                await asyncio.wait_for(sess.current_task, timeout=2.0)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                pass
            sess.current_task = None

        sess.orchestrator.state.release()
        sess.orchestrator.set_story(None)

        for item in sess.state.get_history():
            if item.get("status") == "running":
                sess.state.update_history_entry(item["id"], status="stopped")
                break

        sess.sse_manager.broadcast("council_stopped", {"message": "Simulation stopped by user."})

    return {"ok": True, "stopped": was_running}


@app.get("/api/trigger")
async def manual_trigger(request: Request, title: str = "Manual council trigger"):
    session = get_active_session(request)
    if _is_session_busy(session):
        return JSONResponse(status_code=409, content={"ok": False, "running": True, "error": "A council run is already in progress."})

    sess_cfg = await resolve_session_config(request)
    story = {
        "title": title,
        "source": "Manual",
        "url": "",
        "publishedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "description": "Manual trigger from query parameter.",
    }
    session.orchestrator.reset_cancel()
    session.orchestrator.set_story(story)
    session.sse_manager.broadcast("topic", {"title": story["title"]})
    session.sse_manager.broadcast("feed", story)

    task = asyncio.create_task(session.orchestrator.run_council(story, driver=sess_cfg["driver"]))
    session.current_task = task
    return {"ok": True, "story": story}


@app.post("/api/round/begin")
async def begin_round(request: Request):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body"})
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Request body must be a JSON object"})
    round_num = body.get("round")
    session = get_active_session(request)
    result = session.orchestrator.mark_round_begun(round_num)
    if not result.get("ok"):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid round number"})
    return {"ok": True, "round": result.get("round")}


def _is_session_busy(sess) -> bool:
    if not sess:
        return False
    had_task = bool(getattr(sess, "current_task", None) and not sess.current_task.done())
    return bool(sess.orchestrator.is_council_running() or had_task)


@app.post("/api/next")
@app.post("/api/run")
async def next_policy(request: Request, query: str = ""):
    session = get_active_session(request)
    if _is_session_busy(session) and not (session.orchestrator.barrier and session.orchestrator.barrier.round_begin_waiters):
        return JSONResponse(status_code=409, content={"ok": False, "running": True, "error": "A council run is already in progress."})
    sess_cfg = await resolve_session_config(request)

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

    provider = str(body.get("provider") if body.get("provider") is not None else sess_cfg.get("provider", "")).strip().lower()
    api_key = str(body.get("apiKey") if body.get("apiKey") is not None else (sess_cfg.get("apiKey", "") if provider == sess_cfg["provider"] else "")).strip()
    model = str(body.get("model") if body.get("model") is not None else sess_cfg.get("model", "")).strip()
    body_base_url = body.get("baseUrl") if isinstance(body, dict) else None
    if body_base_url is not None and str(body_base_url).strip():
        base_url = str(body_base_url).strip()
    elif provider != sess_cfg.get("provider", ""):
        base_url = provider_base_url(provider) or ""
    else:
        base_url = sess_cfg.get("baseUrl") or provider_base_url(provider) or ""

    if body.get("apiKey") is None and base_url.rstrip("/") != sess_cfg["baseUrl"].rstrip("/"):
        api_key = ""

    if not provider:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Provider has not been selected."})

    if provider not in PROVIDER_REGISTRY:
        return JSONResponse(status_code=400, content={"ok": False, "error": f"Unsupported provider '{provider}'."})

    if not model:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Model has not been selected."})

    if requires_key({"provider": provider}) and not api_key:
        return JSONResponse(status_code=400, content={"ok": False, "error": "API key has not been entered."})

    active_sess = session if _is_session_busy(session) else None
    if active_sess:
        # If the previous council was waiting at a barrier for user input, cancel active task, reset and allow the new simulation to proceed
        if active_sess.orchestrator.barrier and active_sess.orchestrator.barrier.round_begin_waiters:
            active_sess.orchestrator.cancel()
            if hasattr(active_sess, "current_task") and active_sess.current_task and not active_sess.current_task.done():
                active_sess.current_task.cancel()
                try:
                    await asyncio.wait_for(active_sess.current_task, timeout=2.0)
                except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                    pass
                active_sess.current_task = None
            active_sess.orchestrator.barrier.reset()
            active_sess.orchestrator.state.release()
        else:
            return JSONResponse(status_code=409, content={"ok": False, "running": True, "error": "A council run is already in progress. Let it finish before starting another."})

    user = getattr(request.state, "session_user", None)
    await key_vault.put(user, {"provider": provider, "model": model, "apiKey": api_key, "baseUrl": base_url})

    # Build active run driver
    run_driver = create_driver(
        provider,
        model=model,
        api_key=api_key,
        base_url=base_url,
        public_url=settings.public_url,
        timeout_ms=settings.llm_timeout_ms,
        stream_idle_timeout_ms=settings.llm_stream_idle_timeout_ms,
    )

    run_id = "sim_" + secrets.token_hex(16)
    session.state.add_history_entry({
        "id": run_id,
        "title": policy_query[:80],
        "summary": policy_query,
        "query": policy_query,
        "source": "Policy Submission",
        "publishedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "running",
    })

    session.orchestrator.reset_cancel()

    async def _run_flow():
        try:
            session.sse_manager.broadcast("policy_summarizing", {"id": run_id, "query": policy_query, "policy": policy_query})
            story = await session.orchestrator.summarise_policy(policy_query, driver=run_driver)
            if session.orchestrator.is_cancelled:
                raise asyncio.CancelledError()
            if story:
                story["id"] = run_id
                session.state.update_history_entry(
                    run_id,
                    title=story.get("title") or policy_query[:80],
                    summary=story.get("summary") or story.get("title") or policy_query,
                    source=story.get("source") or "Policy Submission",
                    publishedAt=story.get("publishedAt") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                )
                succeeded = await session.orchestrator.run_council(story, driver=run_driver)
                session.state.update_history_entry(run_id, status="completed" if succeeded else "failed")
            else:
                session.state.update_history_entry(run_id, status="failed")
                session.sse_manager.broadcast("council_error", {"message": "Policy summarization failed. Please retry."})
        except asyncio.CancelledError:
            session.state.update_history_entry(run_id, status="stopped")
        except Exception as exc:
            if session.orchestrator.is_cancelled:
                session.state.update_history_entry(run_id, status="stopped")
                return
            if session.orchestrator.barrier:
                session.orchestrator.barrier.reset()
            session.orchestrator.state.release()
            session.state.update_history_entry(run_id, status="failed")
            session.sse_manager.broadcast("council_error", {"message": "Simulation failed. Check settings and retry."})

    task = asyncio.create_task(_run_flow())
    session.current_task = task
    return {"ok": True, "started": True}


# ── Configuration & Models Endpoints ──────────────────────────────────────────

@app.get("/api/config")
async def get_config(request: Request):
    session = get_active_session(request)
    sess_cfg = await resolve_session_config(request)
    vault_rec = sess_cfg.get("vaultRecord") or {}

    return {
        "ok": True,
        "provider": sess_cfg["provider"],
        "model": sess_cfg["model"],
        "baseUrl": sess_cfg["baseUrl"],
        "hasApiKey": bool(sess_cfg["apiKey"]),
        "maskedKey": vault_rec.get("maskedKey", ""),
        "persisted": bool(vault_rec.get("persisted", False)),
        "requiresKey": requires_key({"provider": sess_cfg["provider"]}),
        "running": _is_session_busy(session),
        "showReasoning": session.orchestrator.config.show_reasoning,
    }


@app.post("/api/config")
async def post_config(request: Request):
    session = get_active_session(request)
    if _is_session_busy(session):
        return JSONResponse(status_code=409, content={"ok": False, "running": True, "error": "A council run is already in progress."})

    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body"})
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Request body must be a JSON object"})

    if "showReasoning" in body and not isinstance(body["showReasoning"], bool):
        return JSONResponse(status_code=400, content={"ok": False, "error": "showReasoning must be a boolean"})

    sess_cfg = await resolve_session_config(request)
    provider = str(body.get("provider") or sess_cfg["provider"]).strip().lower()
    if provider not in PROVIDER_REGISTRY:
        return JSONResponse(status_code=400, content={"ok": False, "error": f"Unsupported provider '{provider}'."})

    model = str(body.get("model") if body.get("model") is not None else sess_cfg["model"]).strip()
    api_key = str(body.get("apiKey") if body.get("apiKey") is not None else (sess_cfg["apiKey"] if provider == sess_cfg["provider"] else "")).strip()
    body_base_url = body.get("baseUrl")
    if body_base_url is not None and str(body_base_url).strip():
        base_url = str(body_base_url).strip()
    elif provider != sess_cfg["provider"]:
        base_url = provider_base_url(provider) or ""
    else:
        base_url = sess_cfg.get("baseUrl") or provider_base_url(provider) or ""

    if body.get("apiKey") is None and base_url.rstrip("/") != sess_cfg["baseUrl"].rstrip("/"):
        api_key = ""

    user = getattr(request.state, "session_user", None)
    saved = await key_vault.put(user, {"provider": provider, "model": model, "apiKey": api_key, "baseUrl": base_url})
    if "showReasoning" in body:
        session.orchestrator.config.show_reasoning = body["showReasoning"]

    session.sse_manager.broadcast("status", {"model": model, "provider": provider})

    return {
        "ok": True,
        "provider": provider,
        "model": model,
        "baseUrl": base_url,
        "hasApiKey": bool(api_key),
        "persisted": saved.get("persisted", False),
        "showReasoning": session.orchestrator.config.show_reasoning,
    }


@app.get("/api/models")
async def get_models(request: Request, provider: Optional[str] = None):
    sess_cfg = await resolve_session_config(request)
    target_provider = (provider or sess_cfg["provider"]).strip().lower()

    if target_provider not in PROVIDER_REGISTRY:
        return JSONResponse(status_code=400, content={"ok": False, "error": f"Unsupported provider '{target_provider}'."})

    api_key = request.headers.get("x-api-key") or (sess_cfg["apiKey"] if target_provider == sess_cfg["provider"] else "") or ""
    query_base_url = request.query_params.get("baseUrl")
    if query_base_url and query_base_url.strip():
        custom_base_url = query_base_url.strip()
    elif target_provider != sess_cfg["provider"]:
        custom_base_url = provider_base_url(target_provider) or ""
    else:
        custom_base_url = sess_cfg.get("baseUrl") or provider_base_url(target_provider) or ""
    if not request.headers.get("x-api-key") and custom_base_url.rstrip("/") != sess_cfg["baseUrl"].rstrip("/"):
        api_key = ""
    temp_driver = create_driver(target_provider, api_key=api_key, base_url=custom_base_url)
    res = await temp_driver.fetch_models(api_key=api_key, base_url=custom_base_url)
    return res


# ── Auth Endpoints ────────────────────────────────────────────────────────────

@app.get("/api/auth/firebase-config")
async def get_firebase_config():
    proj_id = settings.firebase_project_id
    return {
        "apiKey": settings.firebase_web_api_key,
        "authDomain": f"{proj_id}.firebaseapp.com",
        "projectId": proj_id,
        "storageBucket": f"{proj_id}.appspot.com",
        "messagingSenderId": "109599031175",
    }


@app.post("/api/auth/signup")
@app.post("/api/auth/signup/")
async def signup(request: Request):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body"})
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Request body must be a JSON object"})
    full_name = str(body.get("fullName") or "").strip()
    email = str(body.get("email") or "").strip()
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    confirm_password = str(body.get("confirmPassword") or "")

    if not all([full_name, email, username, password, confirm_password]):
        return JSONResponse(status_code=400, content={"ok": False, "error": "All fields are required"})
    if len(password) < 6:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Password must be at least 6 characters"})
    if password != confirm_password:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Passwords do not match"})

    try:
        await asyncio.to_thread(auth_store.create_user, username, email, full_name, password)
    except ValueError as exc:
        return JSONResponse(status_code=409, content={"ok": False, "error": str(exc)})
    return JSONResponse(status_code=201, content={"ok": True, "message": "Account created successfully"})


def _attach_session_cookies(response: Response, token: str, user: Dict[str, Any]):
    from app.auth.session import SESSION_COOKIE, SIGNED_SESSION_COOKIE, SESSION_MAX_AGE_SECONDS
    response.set_cookie(key=SESSION_COOKIE, value=token, path="/", max_age=SESSION_MAX_AGE_SECONDS,
                        httponly=True, secure=settings.public_url.startswith("https://"), samesite="lax")
    response.delete_cookie(key=SIGNED_SESSION_COOKIE, path="/")


@app.post("/api/auth/login")
@app.post("/api/auth/login/")
async def login(request: Request):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body"})
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Request body must be a JSON object"})
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")

    if not username or not password:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Username and password are required"})

    user = await asyncio.to_thread(auth_store.authenticate, username, password)
    if not user:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Invalid username or password"})
    session_token = secrets.token_urlsafe(32)
    guard.register_session(session_token, user)
    response = JSONResponse(status_code=200, content={"ok": True, "user": user, "idToken": session_token})
    _attach_session_cookies(response, session_token, user)
    return response


@app.post("/api/auth/google")
async def google_auth(request: Request):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid JSON body"})
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Request body must be a JSON object"})
    id_token = str(body.get("idToken") or "").strip()
    if not id_token:
        return JSONResponse(status_code=400, content={"ok": False, "error": "idToken is required"})

    if not settings.firebase_web_api_key:
        return JSONResponse(status_code=503, content={"ok": False, "error": "Google sign-in is not configured"})
    try:
        user = await verify_firebase_token(id_token, settings.firebase_web_api_key)
    except ValueError:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Invalid Google authentication token"})
    except httpx.HTTPError:
        return JSONResponse(status_code=503, content={"ok": False, "error": "Google sign-in is temporarily unavailable"})
    session_token = secrets.token_urlsafe(32)
    guard.register_session(session_token, user)
    response = JSONResponse(status_code=200, content={"ok": True, "user": user, "idToken": session_token})
    _attach_session_cookies(response, session_token, user)
    return response


@app.get("/api/auth/me")
async def get_me(request: Request):
    user = getattr(request.state, "session_user", None)
    if not user:
        from app.auth.session import extract_id_token
        auth_res = await guard.authenticate(request)
        if auth_res.get("ok") and auth_res.get("user"):
            user = auth_res.get("user")
    if not user:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Not authenticated"})
    return {"ok": True, "user": user}


@app.delete("/api/auth/keys")
async def delete_keys(request: Request):
    user = getattr(request.state, "session_user", None)
    removed = await key_vault.delete(user)
    return {"ok": True, "removed": removed}


# ── Static Frontend Serving ───────────────────────────────────────────────────

PUBLIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "public")

if os.path.isdir(PUBLIC_DIR):
    @app.get("/")
    @app.get("/index.html")
    async def serve_index(request: Request):
        if settings.auth_mode == "required":
            auth_res = await guard.authenticate(request)
            if not auth_res.get("ok") or not auth_res.get("user"):
                return RedirectResponse(url="/login.html", status_code=302)
        return FileResponse(os.path.join(PUBLIC_DIR, "index.html"))

    @app.get("/login.html")
    async def serve_login(request: Request):
        if settings.auth_mode == "required":
            auth_res = await guard.authenticate(request)
            if auth_res.get("ok") and auth_res.get("user"):
                return RedirectResponse(url="/", status_code=302)
        return FileResponse(os.path.join(PUBLIC_DIR, "login.html"))

    @app.get("/signup.html")
    async def serve_signup(request: Request):
        if settings.auth_mode == "required":
            auth_res = await guard.authenticate(request)
            if auth_res.get("ok") and auth_res.get("user"):
                return RedirectResponse(url="/", status_code=302)
        return FileResponse(os.path.join(PUBLIC_DIR, "signup.html"))

    @app.get("/logout")
    async def logout(request: Request):
        from app.auth.session import extract_id_token, SESSION_COOKIE, SIGNED_SESSION_COOKIE
        token = extract_id_token(request)
        if token:
            guard.revoke_session(token)
        response = RedirectResponse(url="/login.html", status_code=302)
        response.delete_cookie(key=SESSION_COOKIE, path="/")
        response.delete_cookie(key=SIGNED_SESSION_COOKIE, path="/")
        return response

    app.mount("/", StaticFiles(directory=PUBLIC_DIR, html=True), name="public")
