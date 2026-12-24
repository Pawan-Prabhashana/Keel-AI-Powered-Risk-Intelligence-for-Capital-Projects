"""Repository layer for Keel's agent-memory tables.

Plain parameterised SQL over `utils.db.connect()` - one repository per
aggregate. Repositories open and close their own connection per call, or
borrow one passed as `conn=`:

    from repositories import FindingsRepo

    findings = FindingsRepo()                 # uses the default keel.db
    findings = FindingsRepo("/tmp/test.db")   # points at another file
    findings = FindingsRepo(conn=conn)        # reuses a caller's connection
"""

from repositories.assistant_repo import AssistantRepo
from repositories.correlation_repo import CAUSE_TYPES, CorrelationRepo
from repositories.feedback_repo import DECISIONS, FeedbackRepo
from repositories.findings_repo import FINDING_STATUSES, RISK_DOMAINS, FindingsRepo
from repositories.forecast_repo import ForecastRepo, PlanRepo
from repositories.portfolio_repo import PortfolioRepo
from repositories.reasoning_repo import ReasoningRepo
from repositories.runs_repo import RUN_STATUSES, RunsRepo

__all__ = [
    "AssistantRepo",
    "FindingsRepo",
    "RunsRepo",
    "ReasoningRepo",
    "FeedbackRepo",
    "CorrelationRepo",
    "PortfolioRepo",
    "ForecastRepo",
    "PlanRepo",
    "RISK_DOMAINS",
    "FINDING_STATUSES",
    "RUN_STATUSES",
    "DECISIONS",
    "CAUSE_TYPES",
]
