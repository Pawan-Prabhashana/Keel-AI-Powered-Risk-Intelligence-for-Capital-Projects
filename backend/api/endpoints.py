"""API endpoints for the equipment schedule agent."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from config.settings import get_database_connection_string
from managers.chatbot_manager import ChatbotManager
from managers.scheduler import WorkflowScheduler
from services.memory_service import MemoryService

# Create router
router = APIRouter()

# Initialize managers
def get_chatbot_manager():
    """Gets the chatbot manager."""
    connection_string = get_database_connection_string()
    return ChatbotManager(connection_string)

def get_workflow_scheduler():
    """Gets the workflow scheduler."""
    connection_string = get_database_connection_string()
    return WorkflowScheduler(connection_string)

def get_memory_service():
    """Gets the memory service."""
    connection_string = get_database_connection_string()
    return MemoryService(connection_string)

# API Models
class ChatMessage(BaseModel):
    """Model for chat messages."""
    session_id: str
    message: str

class WorkflowResponse(BaseModel):
    """Model for workflow responses."""
    status: str
    report: str = None
    error: str = None
    workflow_run_id: str = None

class ChatResponse(BaseModel):
    """Model for chat responses."""
    status: str
    response: str = None
    error: str = None
    conversation_id: str = None

class FeedbackRequest(BaseModel):
    """Model for a human's decision on a finding."""
    decision: str  # approved | overridden | dismissed
    reviewer_note: Optional[str] = None
    corrected_is_material: Optional[int] = None

VALID_DECISIONS = ("approved", "overridden", "dismissed")

# Endpoint for a human to review a finding. Recording feedback also updates
# what the system has learned about that shipment/domain, so the response
# carries the adjustment profile now in force.
@router.post("/api/findings/{finding_id}/feedback")
async def submit_feedback(
    finding_id: int,
    feedback: FeedbackRequest,
    memory: MemoryService = Depends(get_memory_service)
):
    """Records a reviewer's decision and returns the updated finding state."""
    if feedback.decision not in VALID_DECISIONS:
        raise HTTPException(
            status_code=400,
            detail=f"decision must be one of {VALID_DECISIONS}"
        )
    if feedback.corrected_is_material not in (None, 0, 1):
        raise HTTPException(
            status_code=400,
            detail="corrected_is_material must be 0, 1 or omitted"
        )

    result = memory.record_feedback(
        finding_id=finding_id,
        decision=feedback.decision,
        reviewer_note=feedback.reviewer_note,
        corrected_is_material=feedback.corrected_is_material,
    )
    if result is None:
        raise HTTPException(status_code=404, detail=f"Finding {finding_id} not found")

    return {"status": "success", **result}

# Endpoint for the approval queue the reviewer works through
@router.get("/api/escalations")
async def get_escalations(
    latest_run_only: bool = True,
    limit: int = 50,
    memory: MemoryService = Depends(get_memory_service)
):
    """Gets the findings awaiting a human decision, most urgent first."""
    return {"escalations": memory.get_open_escalations(
        latest_run_only=latest_run_only, limit=limit
    )}

# Endpoint for the "why did this escalate?" panel
@router.get("/api/findings/{finding_id}/reasoning")
async def get_finding_reasoning(
    finding_id: int,
    memory: MemoryService = Depends(get_memory_service)
):
    """Gets a finding with its escalation decision and full reasoning chain."""
    panel = memory.get_escalation_with_reasoning(finding_id)
    if panel is None:
        raise HTTPException(status_code=404, detail=f"Finding {finding_id} not found")
    return panel

# Endpoint showing what the system has learned from human feedback
@router.get("/api/learning/summary")
async def get_learning_summary(memory: MemoryService = Depends(get_memory_service)):
    """Gets every active feedback-derived adjustment profile."""
    return memory.get_learning_summary()

# Endpoint for the portfolio screen: latest (or given) pass, its correlation
# clusters, open escalations and headline counts, in one call.
@router.get("/api/portfolio")
async def get_portfolio(
    run_id: Optional[int] = None,
    memory: MemoryService = Depends(get_memory_service)
):
    """Gets the portfolio view for the latest pass, or a specific run_id."""
    return memory.get_portfolio_view(run_id=run_id)

# Endpoint for the activity/audit trail: every monitor_run, newest first.
@router.get("/api/runs")
async def get_runs(
    limit: int = 50,
    memory: MemoryService = Depends(get_memory_service)
):
    """Gets recent monitor runs with their finding counts."""
    return {"runs": memory.list_runs(limit=limit)}

# Endpoint to trigger workflow immediately
@router.post("/workflow/run", response_model=WorkflowResponse)
async def run_workflow(scheduler: WorkflowScheduler = Depends(get_workflow_scheduler)):
    """Triggers the workflow to run immediately."""
    result = scheduler.run_now()
    return result

# Endpoint to get status of most recent workflow
@router.get("/workflow/status")
async def get_workflow_status():
    """Gets the status of the most recent workflow."""
    # Here you would implement logic to get the status from the database
    return {"message": "Not implemented yet"}

# REST endpoint for chat (alternative to WebSocket)
@router.post("/chat", response_model=ChatResponse)
async def chat_endpoint(message: ChatMessage, chatbot: ChatbotManager = Depends(get_chatbot_manager)):
    """REST endpoint for chat."""
    response = await chatbot.process_message(message.session_id, message.message)
    return response

# Endpoint to get risk summary
@router.get("/risks/summary")
async def get_risk_summary():
    """Gets a summary of current schedule risks."""
    connection_string = get_database_connection_string()
    from plugins.schedule_plugin import EquipmentSchedulePlugin
    schedule_plugin = EquipmentSchedulePlugin(connection_string)
    
    result = schedule_plugin.get_risk_summary()
    return result

# Endpoint to get schedule comparison data
@router.get("/schedule/comparison")
async def get_schedule_comparison():
    """Gets schedule comparison data (planned vs. forecast dates, variance, route, supplier)."""
    import json as _json

    connection_string = get_database_connection_string()
    from plugins.schedule_plugin import EquipmentSchedulePlugin
    schedule_plugin = EquipmentSchedulePlugin(connection_string)

    result = schedule_plugin.get_schedule_comparison_data()
    return _json.loads(result)
