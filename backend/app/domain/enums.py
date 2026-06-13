"""Domain enumerations shared across layers."""

from enum import StrEnum


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    INDEXED = "indexed"
    FAILED = "failed"


class RetrievalMode(StrEnum):
    HYBRID = "hybrid"
    SEMANTIC = "semantic"
    LEXICAL = "lexical"


class ResponseStyle(StrEnum):
    CONCISE = "concise"
    DETAILED = "detailed"


class QueryRunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class AgentName(StrEnum):
    PLANNER = "planner"
    RETRIEVER = "retriever"
    RESEARCHER = "researcher"
    CRITIC = "critic"
    RISK = "risk"
    EVALUATOR = "evaluator"
    FINAL_DECISION = "final_decision"


class AgentRunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class EventType(StrEnum):
    PLANNING_STARTED = "planning_started"
    RETRIEVAL_STARTED = "retrieval_started"
    RETRIEVAL_COMPLETED = "retrieval_completed"
    RERANKING_STARTED = "reranking_started"
    RESEARCH_STARTED = "research_started"
    CRITIC_STARTED = "critic_started"
    RISK_STARTED = "risk_started"
    ANSWER_STARTED = "answer_started"
    EVALUATION_STARTED = "evaluation_started"
    ANSWER_COMPLETED = "answer_completed"
    WORKFLOW_FAILED = "workflow_failed"


class RiskCategory(StrEnum):
    IMPLEMENTATION = "implementation"
    ETHICAL = "ethical"
    PRIVACY = "privacy"
    DATA_QUALITY = "data_quality"
    OPERATIONAL = "operational"
    ACADEMIC = "academic"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class EvidenceSource(StrEnum):
    SEMANTIC = "semantic"
    LEXICAL = "lexical"
    BOTH = "both"
