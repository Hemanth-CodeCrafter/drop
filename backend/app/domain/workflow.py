"""Explicit task/attempt state machine and timing maths (pure functions)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .errors import (DomainError, INVALID_STATE_TRANSITION, SESSION_CLOSED, STALE_ATTEMPT,
                     TASK_ALREADY_STARTED, TASK_NOT_STARTABLE, OPERATOR_ALREADY_RUNNING)

PENDING, IN_PROGRESS, COMPLETED, INCOMPLETE, VOIDED, DELETED = (
    "pending", "in_progress", "completed", "incomplete", "voided", "deleted")
# ENGINEERING CHOICE (not an approved business state): task waits for Start of a retake attempt.
RETAKE_READY = "retake_ready"
A_NOT_STARTED, A_RUNNING, A_COMPLETED, A_ABORTED = "not_started", "in_progress", "completed", "aborted"


@dataclass(frozen=True)
class StartOutcome:
    task_state: str
    allocate_task_id: bool   # compatibility flag: always False; Complete assigns ID
    create_attempt: bool     # False when a not-started attempt (retake) already exists


@dataclass(frozen=True)
class AttemptView:
    number: int
    state: str            # in_progress | completed | aborted
    invalid: bool = False


def _need(cond: bool, msg: str) -> None:
    if not cond:
        raise DomainError(INVALID_STATE_TRANSITION, msg)


def _open(session_open: bool) -> None:
    if not session_open:
        raise DomainError(SESSION_CLOSED, "Session is closed")


def start(task: str, session_open: bool, operator_has_running: bool = False) -> StartOutcome:
    """Start a pending task (create attempt, no permanent ID) or start the
    not-started attempt created by a Retake (no new ID, no new attempt)."""
    _open(session_open)
    if task in (IN_PROGRESS, COMPLETED):
        raise DomainError(TASK_ALREADY_STARTED, f"Task is already {task}")
    if task not in (PENDING, RETAKE_READY, INCOMPLETE):
        raise DomainError(TASK_NOT_STARTABLE, f"Cannot start a task that is {task}")
    if operator_has_running:
        raise DomainError(OPERATOR_ALREADY_RUNNING, "Operator already has a running attempt")
    return StartOutcome(IN_PROGRESS, allocate_task_id=False, create_attempt=task != RETAKE_READY)


def start_again(task: str, session_open: bool, operator_has_running: bool = False) -> str:
    """Compatibility alias; use the same authoritative Start transition."""
    _need(task == INCOMPLETE, f"Cannot start again a task that is {task}")
    return start(task, session_open, operator_has_running).task_state


def retake(task: str, session_open: bool, last_attempt: int, expected_last: int) -> str:
    """Creates the NEXT attempt as NOT STARTED: no start timestamp, no timer. Start is still required."""
    _open(session_open)
    _need(task == COMPLETED, f"Cannot retake a task that is {task}")
    if expected_last != last_attempt:
        raise DomainError(STALE_ATTEMPT, "Task changed since you last saw it")
    return RETAKE_READY


def complete(task: str, attempt_state: str) -> tuple[str, str]:
    _need(task == IN_PROGRESS and attempt_state == A_RUNNING, "Only a running attempt can be completed")
    return COMPLETED, A_COMPLETED


def abort(task: str, attempt_state: str, attempts: list[AttemptView], reason: str) -> tuple[str, str]:
    _need(task == IN_PROGRESS and attempt_state == A_RUNNING, "Only a running attempt can be aborted")
    if not reason.strip():
        raise DomainError(INVALID_STATE_TRANSITION, "Abort requires a reason")
    return (COMPLETED if effective_attempt(attempts) else INCOMPLETE), A_ABORTED


def delete(task: str) -> str:
    _need(task in (PENDING, INCOMPLETE), "Only uncompleted available tasks can be deleted")
    return DELETED


def void(task: str, any_running: bool, reason: str) -> str:
    _need(task in (COMPLETED, INCOMPLETE), f"Cannot void a task that is {task}")
    _need(not any_running, "Cannot void while an attempt is running")
    if not reason.strip():
        raise DomainError(INVALID_STATE_TRANSITION, "Void requires a reason")
    return VOIDED


def effective_attempt(attempts: list[AttemptView]) -> AttemptView | None:
    """Highest-numbered completed attempt that is not invalidated (derived, never stored)."""
    ok = [a for a in attempts if a.state == A_COMPLETED and not a.invalid]
    return max(ok, key=lambda a: a.number) if ok else None


def next_attempt_number(attempts: list[AttemptView]) -> int:
    return max((a.number for a in attempts), default=0) + 1


def elapsed_seconds(start: datetime, end: datetime) -> float:
    if end < start:
        raise ValueError("end before start")
    return (end - start).total_seconds()


def remaining_seconds(allocated: int, start: datetime, server_now: datetime) -> float:
    """Negative means overrun. The caller must pass SERVER time, never the browser clock."""
    return allocated - (server_now - start).total_seconds()
