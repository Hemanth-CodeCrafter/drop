"""Table-driven authorization policy (pure). The API layer must call authorize() for every command.
Approved: operator starts in an assigned session; the performing operator completes/aborts their own
attempt; supervisor/admin act more broadly. PROVISIONAL rows are marked and live in this one table."""
from __future__ import annotations

from .errors import DomainError, UNAUTHORIZED_ACTION

OPERATOR, SUPERVISOR, ADMIN = "operator", "supervisor", "administrator"
ROLES = (OPERATOR, SUPERVISOR, ADMIN)

# action -> (roles allowed, operator must be assigned to session, operator must own the attempt)
_RULES: dict[str, tuple[frozenset[str], bool, bool]] = {
    "allocate_equipment": (frozenset(ROLES), True, False), # approved equipment entry
    "pick":             (frozenset(ROLES), True, False),
    "leave":            (frozenset(ROLES), False, False), # selection ownership checked in service
    "start":            (frozenset(ROLES), True, False),                       # approved
    "start_again":      (frozenset(ROLES), True, False),                       # provisional
    "retake":           (frozenset(ROLES), True, False),                       # provisional
    "finish":           (frozenset(ROLES), False, True),
    "complete":         (frozenset(ROLES), False, True),                       # approved
    "abort":            (frozenset(ROLES), False, True),                       # approved
    "generate":         (frozenset(ROLES), True, False),                       # provisional: not yet decided
    "delete_pending":   (frozenset(ROLES), True, False),                       # provisional
    "void":             (frozenset({SUPERVISOR, ADMIN}), False, False),        # recommended
    "correct_attempt":  (frozenset(ROLES), False, True),                       # Phase 3G: own attempt for operator
    "recover_selection": (frozenset({SUPERVISOR, ADMIN}), False, False),       # Phase 3G: session scope checked in service
    "reopen_session":   (frozenset({SUPERVISOR, ADMIN}), False, False),        # approved (explicit, audited)
    "open_session":     (frozenset({SUPERVISOR, ADMIN}), False, False),        # provisional
    "close_session":    (frozenset({SUPERVISOR, ADMIN}), False, False),        # provisional
    "manage_catalogue": (frozenset({SUPERVISOR, ADMIN}), False, False),        # recommended
    "manage_users":     (frozenset({ADMIN}), False, False),                    # recommended
    "view_reports":     (frozenset({SUPERVISOR, ADMIN}), False, False),        # provisional
}


def authorize(action: str, role: str, *, is_active: bool = True, assigned_to_session: bool = False,
              is_attempt_performer: bool = False) -> None:
    if action not in _RULES:
        raise DomainError(UNAUTHORIZED_ACTION, f"Unknown action '{action}'")
    roles, need_assigned, need_owner = _RULES[action]
    if not is_active or role not in roles:
        raise DomainError(UNAUTHORIZED_ACTION, f"'{role}' may not {action}")
    if role == OPERATOR:
        if need_assigned and not assigned_to_session:
            raise DomainError(UNAUTHORIZED_ACTION, "Not assigned to this session")
        if need_owner and not is_attempt_performer:
            raise DomainError(UNAUTHORIZED_ACTION, "Not your attempt")
