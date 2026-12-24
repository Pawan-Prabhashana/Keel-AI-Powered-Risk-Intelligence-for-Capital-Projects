"""Chat with the assistant over server-sent events."""

import json
import logging
import uuid
from typing import Any, AsyncIterator, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from api.deps import metered, settings
from config.settings import Settings
from repositories import AssistantRepo

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/assistant", tags=["assistant"])


class Question(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: Optional[uuid.UUID] = None


def _repo(config: Settings = Depends(settings)) -> AssistantRepo:
    return AssistantRepo(str(config.db_path))


@router.get("/conversations")
def list_conversations(repo: AssistantRepo = Depends(_repo)) -> Dict[str, Any]:
    return {"conversations": repo.conversations()}


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: uuid.UUID,
                     repo: AssistantRepo = Depends(_repo)) -> Dict[str, Any]:
    messages = repo.messages(str(conversation_id))
    if not messages:
        raise HTTPException(404, "No such conversation.")
    return {"id": str(conversation_id), "messages": messages}


@router.post("", dependencies=[Depends(metered)])
async def ask(body: Question, request: Request, config: Settings = Depends(settings),
              repo: AssistantRepo = Depends(_repo)) -> StreamingResponse:
    """A read-only demo still answers, without a model and without keeping the chat."""
    assistant = request.app.state.assistant
    conversation_id = str(body.conversation_id or uuid.uuid4())
    history = await run_in_threadpool(repo.messages, conversation_id)

    async def events() -> AsyncIterator[str]:
        def frame(event: Dict[str, Any]) -> str:
            return f"data: {json.dumps(event)}\n\n"

        yield frame({"type": "start", "conversation_id": conversation_id})
        try:
            async for event in assistant.stream(body.message, history):
                if event["type"] == "done" and not config.read_only:
                    # Stored only once complete, so a dropped connection never
                    # leaves half an exchange in the history.
                    await run_in_threadpool(repo.save, conversation_id, body.message, event)
                yield frame(event)
        except Exception:
            logger.exception("Assistant stream failed")
            yield frame({"type": "error", "message": "Something went wrong on the server."})

    return StreamingResponse(events(), media_type="text/event-stream", headers={
        # no-transform stops proxies from compressing, and so buffering, the stream.
        "Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})
