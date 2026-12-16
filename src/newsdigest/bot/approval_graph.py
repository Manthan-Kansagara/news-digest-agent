"""LangGraph HITL approval workflow using interrupt() and persistent ApprovalCheckpoint rows."""

from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import select
from sqlalchemy.orm import Session

from newsdigest.db.models import ApprovalCheckpoint, Digest, Source


class ApprovalState(TypedDict):
    """State passed through the HITL approval graph."""

    kind: str
    target_id: int
    user_id: int
    approved: bool | None
    final_status: str


def _approval_gate_node(state: ApprovalState) -> dict[str, Any]:
    """Pause execution via LangGraph interrupt() until a human approves or rejects."""
    decision = interrupt(
        {
            "kind": state["kind"],
            "target_id": state["target_id"],
            "user_id": state["user_id"],
        }
    )
    approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
    return {
        "approved": approved,
        "final_status": "approved" if approved else "rejected",
    }


_checkpointer = MemorySaver()


def _build_approval_graph() -> Any:
    workflow = StateGraph(ApprovalState)
    workflow.add_node("approval_gate", _approval_gate_node)
    workflow.add_edge(START, "approval_gate")
    workflow.add_edge("approval_gate", END)
    return workflow.compile(checkpointer=_checkpointer)


_approval_graph = _build_approval_graph()


def make_thread_id(kind: str, user_id: int, target_id: int) -> str:
    """Return a deterministic LangGraph thread_id for a pending approval."""
    return f"hitl:{kind}:{user_id}:{target_id}"


def start_pending_approval(
    session: Session,
    user_id: int,
    kind: str,
    target_id: int,
) -> ApprovalCheckpoint:
    """Create/interrupt a LangGraph HITL thread and persist its checkpoint record."""
    thread_id = make_thread_id(kind, user_id, target_id)
    config = {"configurable": {"thread_id": thread_id}}
    _approval_graph.invoke(
        {
            "kind": kind,
            "target_id": target_id,
            "user_id": user_id,
            "approved": None,
            "final_status": "pending",
        },
        config=config,
    )

    existing = session.scalar(
        select(ApprovalCheckpoint).where(ApprovalCheckpoint.thread_id == thread_id)
    )
    if existing is None:
        checkpoint = ApprovalCheckpoint(
            thread_id=thread_id,
            user_id=user_id,
            kind=kind,
            target_id=target_id,
            status="pending",
            state_json={"kind": kind, "target_id": target_id, "user_id": user_id},
        )
        session.add(checkpoint)
        session.flush()
        return checkpoint

    existing.status = "pending"
    session.flush()
    return existing


def resume_approval(
    session: Session,
    user_id: int,
    kind: str,
    target_id: int,
    approved: bool,
) -> str:
    """Resume the interrupted LangGraph thread and apply the final decision to the DB."""
    thread_id = make_thread_id(kind, user_id, target_id)
    config = {"configurable": {"thread_id": thread_id}}

    snapshot = _approval_graph.get_state(config)
    if not snapshot.next:
        # Re-hydrate interrupted graph state if process restarted since initial interrupt()
        _approval_graph.invoke(
            {
                "kind": kind,
                "target_id": target_id,
                "user_id": user_id,
                "approved": None,
                "final_status": "pending",
            },
            config=config,
        )

    result: ApprovalState = _approval_graph.invoke(
        Command(resume={"approved": approved}),
        config=config,
    )
    final_status = result["final_status"]

    checkpoint = session.scalar(
        select(ApprovalCheckpoint).where(ApprovalCheckpoint.thread_id == thread_id)
    )
    if checkpoint is not None:
        checkpoint.status = final_status
        checkpoint.state_json = {
            "kind": kind,
            "target_id": target_id,
            "user_id": user_id,
            "approved": approved,
            "final_status": final_status,
        }

    if kind == "source":
        source = session.scalar(
            select(Source).where(Source.id == target_id, Source.user_id == user_id)
        )
        if source is not None:
            source.status = "active" if approved else "rejected"
    elif kind == "digest":
        digest = session.scalar(
            select(Digest).where(Digest.id == target_id, Digest.user_id == user_id)
        )
        if digest is not None and not approved:
            digest.status = "rejected"

    session.flush()
    return final_status
