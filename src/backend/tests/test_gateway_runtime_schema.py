from app.models.agent_test import AgentTestRun
from app.models.approval import ApprovalRequest
from app.models.artifact import Artifact, AuditLog
from app.models.checkpoint import AgentCheckpoint
from app.models.context import DomainContext, RetrievalDocument
from app.models.run import AgentRun
from app.models.session import Session


def test_gateway_runtime_tables_use_distinct_prefixed_names():
    assert Session.__tablename__ == "gateway_sessions"
    assert AgentRun.__tablename__ == "gateway_agent_runs"
    assert AgentCheckpoint.__tablename__ == "gateway_agent_checkpoints"
    assert ApprovalRequest.__tablename__ == "gateway_approval_requests"
    assert Artifact.__tablename__ == "gateway_artifacts"
    assert AuditLog.__tablename__ == "gateway_audit_logs"
    assert DomainContext.__tablename__ == "gateway_domain_contexts"
    assert RetrievalDocument.__tablename__ == "gateway_retrieval_documents"


def test_gateway_runtime_foreign_keys_follow_prefixed_tables():
    assert AgentRun.session_id.property.columns[0].foreign_keys
    assert {fk.target_fullname for fk in AgentRun.session_id.property.columns[0].foreign_keys} == {
        "gateway_sessions.id"
    }
    assert {fk.target_fullname for fk in AgentRun.parent_run_id.property.columns[0].foreign_keys} == {
        "gateway_agent_runs.id"
    }
    assert {fk.target_fullname for fk in AgentCheckpoint.run_id.property.columns[0].foreign_keys} == {
        "gateway_agent_runs.id"
    }
    assert {fk.target_fullname for fk in ApprovalRequest.run_id.property.columns[0].foreign_keys} == {
        "gateway_agent_runs.id"
    }
    assert {fk.target_fullname for fk in Artifact.session_id.property.columns[0].foreign_keys} == {
        "gateway_sessions.id"
    }
    assert {fk.target_fullname for fk in AgentTestRun.target_agent_run_root_id.property.columns[0].foreign_keys} == {
        "gateway_agent_runs.id"
    }
