"""HTTP boundary for the portable outline."""

from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from . import bridge, core, proposals, capture
from .peer import PeerAccessMiddleware

Horizon = Literal["today", "week", "next", "later"]


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: Literal["toggle", "add", "rename", "remove"]
    index: int | None = Field(default=None, ge=0)
    text: str = Field(default="", max_length=4000)
    done: bool = False


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str | None = Field(default=None, min_length=1)
    topic_id: str | None = Field(default=None, min_length=1)
    title: str | None = Field(default=None, min_length=1, max_length=500)
    status: Literal["backlog", "ready", "in_progress", "blocked", "review", "rejected", "cancelled", "done"] | None = (
        None
    )
    checklist: Check | None = None
    horizon: Horizon | None = None
    position: int | None = Field(default=None, ge=0)
    focused: bool | None = None
    focus_revision: int | None = Field(default=None, ge=0)


def validate(body, create):
    if create:
        from .batches import validate_item, without_empty
        # The page sends null for a field the operator left empty (topic, date, project).
        return validate_item(without_empty(body))
    try:
        parsed = Change(**body)
    except ValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not body or any((v is None for v in body.values())):
        raise HTTPException(422, "Indica un cambio.")
    if parsed.title is not None and (not parsed.title.strip()):
        raise HTTPException(422, "Escribe un título.")
    if create:
        if not {"title", "horizon"} <= set(body) or set(body) - {"title", "horizon", "project_id", "topic_id"}:
            raise HTTPException(422, "Crear requiere título y horizonte.")
    else:
        if "project_id" in body:
            raise HTTPException(422, "El proyecto se elige al crear.")
        if "topic_id" in body:
            raise HTTPException(422, "El topic no se cambia aquí.")
        kinds = [
            bool(set(body) & {"title", "checklist"} or ("status" in body and body["status"] != "done")),
            bool(set(body) & {"horizon", "position"}),
            body.get("status") == "done",
            bool(set(body) & {"focused", "focus_revision"}),
        ]
        if sum(kinds) != 1 or ("focused" in body) != ("focus_revision" in body):
            raise HTTPException(422, "Envía un solo tipo de cambio.")
    return parsed.model_dump(exclude_unset=True)


def install(app, can_write, renew_session=None):
    # Installed last, so preflights and auth failures pass through this boundary.
    app.add_middleware(PeerAccessMiddleware)
    router = APIRouter()
    web = Path(__file__).parent / "web"

    @router.get("/m")
    def page():
        return FileResponse(web / "index.html", headers={"Cache-Control": "no-cache"})

    @router.get("/m/{asset}")
    def asset(asset: str):
        if asset not in ("outline.js", "outline.css"):
            raise HTTPException(404)
        return FileResponse(web / asset, headers={"Cache-Control": "public, max-age=3600"})

    @router.get("/api/v1/outline")
    def snapshot(request: Request, include_starred: bool = False, calendar: bool = False):
        body, _ = bridge.read(can_write(request), include_starred=include_starred, calendar=calendar)
        raw, etag = core.encode(body)
        headers = {"ETag": etag, "Cache-Control": "private, no-cache", "Vary": "Cookie, Authorization"}
        response = (
            Response(status_code=304, headers=headers)
            if request.headers.get("if-none-match") == etag
            else Response(raw, media_type="application/json", headers=headers)
        )
        if renew_session is not None:
            renew_session(request, response)
        return response

    @router.get("/api/v1/outline/tasks/{task_id}")
    def details(task_id: str):
        return bridge.details(task_id)

    @router.get("/api/v1/outline/later")
    def later(cursor: int = 0, limit: int = 50, q: str = "", version: str | None = None, calendar: bool = False):
        if cursor < 0 or not 1 <= limit <= 100:
            raise HTTPException(422, "Página inválida.")
        _, rows = bridge.read(calendar=calendar)
        revision = core.encode(rows)[1]
        if version is not None and version != revision:
            raise HTTPException(409, "La lista cambió. Actualiza para continuar.")
        rows = [r for r in rows if q.casefold() in r["title"].casefold()]
        end = cursor + limit
        return {"rows": rows[cursor:end], "cursor": end if end < len(rows) else None, "count": len(rows), "version": revision}

    def write(request, body, task_id=None):
        if not can_write(request):
            raise HTTPException(401, "Inicia sesión para editar")
        key = request.headers.get('idempotency-key')
        if key is not None and (not 1 <= len(key) <= 200 or any(not 33 <= ord(c) <= 126 for c in key)):
            raise HTTPException(422, "Clave de captura inválida.")
        return bridge.mutate(
            request,
            task_id,
            validate(body, task_id is None),
            request.headers.get("idempotency-key"),
            request.headers.get("if-match"),
            create=task_id is None,
        )

    @router.post("/api/v1/outline/tasks")
    def create(request: Request, body: dict):
        return write(request, body)

    @router.patch("/api/v1/outline/tasks/{task_id}")
    def patch(task_id: str, request: Request, body: dict):
        return write(request, body, task_id)

    @router.post('/api/v1/outline/capture/similar')
    def capture_similar(request: Request, body: dict):
        supplied = request.headers.get('authorization', '')
        token = supplied[7:].strip() if supplied.startswith('Bearer ') else ''
        if (getattr(request.state, 'agent_member', None)
                or proposals.member_for_token(bridge.agent_token_path(), token)):
            raise HTTPException(403, 'Solo el operador puede capturar tareas.')
        if not can_write(request):
            raise HTTPException(401, 'Inicia sesión para capturar tareas.')
        try:
            text, limit = capture.similar_request(body)
        except (ValueError, TypeError) as error:
            raise HTTPException(422, str(error)) from None
        rows, projects = bridge.capture_corpus()
        return capture.similar(text, rows, projects, limit)

    @router.post('/api/v1/outline/capture')
    def capture_text(request: Request, body: dict):
        supplied = request.headers.get('authorization', '')
        token = supplied[7:].strip() if supplied.startswith('Bearer ') else ''
        if (getattr(request.state, 'agent_member', None)
                or proposals.member_for_token(bridge.agent_token_path(), token)):
            raise HTTPException(403, 'Solo el operador puede capturar tareas.')
        if not can_write(request):
            raise HTTPException(401, 'Inicia sesión para capturar tareas.')
        try:
            parsed = capture.request_model(body)
        except (ValueError, TypeError):
            import sys
            error = sys.exc_info()[1]
            raise HTTPException(422, str(error) if isinstance(error, ValueError)
                                else 'Formato de captura inválido.') from None
        if parsed.get('own_context') is not None or len(parsed['contexts']) == 1:
            parsed = capture.enrich_own(parsed, *bridge.capture_corpus())
        return capture.propose(parsed)

    app.include_router(router)
    proposals.install(app)
    from . import batches
    batches.install(app, can_write)
