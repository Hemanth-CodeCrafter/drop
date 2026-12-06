"""Pure task-generation rules. No database access: only the materials passed in
the *current* request participate (batch isolation). Existing tasks are consulted
only through `existing_keys`, for duplicate detection."""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations, combinations_with_replacement, product
from collections import Counter
from math import comb, prod
import json

from .errors import DomainError, INVALID_GENERATION_REQUEST
from .naming import join_names, normalize_name

MAX_MATERIALS = 30
MAX_TASKS = 500

SINGLE, GROUP, ROLES = "single", "group", "roles"


@dataclass(frozen=True)
class OperationSpec:
    code: str
    name: str
    pattern: str                      # single | group | roles
    group_size: int = 2               # used when pattern == group
    role_keys: tuple[str, ...] = ()   # ordered, used when pattern == roles
    title_template: str = "{operation} {materials}"  # {operation} {materials} {workstation} + {<role_key>}
    allow_repeated_materials: bool = False


@dataclass(frozen=True)
class DuplicateScope:
    """Which fields (besides the Work Session, implied by the caller's existing keys) make two tasks
    duplicates. APPROVED Phase 2.2 scope: session + gripper allocation + environment + workstation + operation + signature.
    The caller scopes existing keys to the selected session and allocation.
    Completed tasks stay in duplicate detection; a future supervisor regeneration flow is separate."""
    environment: bool = True
    workstation: bool = True
    operation: bool = True


DEFAULT_SCOPE = DuplicateScope()


@dataclass(frozen=True)
class GenerationRequest:
    operation: OperationSpec
    environment_id: str
    workstation_id: str | None
    workstation_name: str = ""
    materials: tuple[str, ...] = ()                       # single / group
    role_materials: dict[str, tuple[str, ...]] = field(default_factory=dict)  # roles


@dataclass(frozen=True)
class PlannedTask:
    operation_code: str
    pattern: str
    materials: tuple[tuple[str | None, str], ...]  # (role_key|None, display name) in canonical order
    signature: str
    title_body: str
    environment_id: str
    workstation_id: str | None

    def key(self, scope: "DuplicateScope" = None) -> tuple:
        scope = scope or DEFAULT_SCOPE
        return (self.environment_id if scope.environment else None,
                self.workstation_id if scope.workstation else None,
                self.operation_code if scope.operation else None,
                self.signature)

    @property
    def dup_key(self) -> tuple:  # key under the provisional default scope
        return self.key(DEFAULT_SCOPE)


@dataclass(frozen=True)
class SkippedTask:
    task: PlannedTask
    reason: str  # ALREADY_EXISTS


@dataclass(frozen=True)
class GenerationResult:
    created: list[PlannedTask]
    skipped: list[SkippedTask]
    collapsed_inputs: list[str]  # repeated material names removed from the request


def _dedupe(names: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """Collapse repeats by normalized name; keep first spelling. Returns (unique sorted, collapsed)."""
    seen: dict[str, str] = {}
    collapsed: list[str] = []
    for raw in names:
        if len(raw) > 200 or "\x00" in raw or any(0xD800 <= ord(c) <= 0xDFFF for c in raw):
            raise DomainError(INVALID_GENERATION_REQUEST, "Invalid material name length or character")
        key = normalize_name(raw)
        if not key:
            raise DomainError(INVALID_GENERATION_REQUEST, "Material names must not be blank")
        if key in seen:
            collapsed.append(raw.strip())
        else:
            seen[key] = " ".join(raw.split())
    ordered = [seen[k] for k in sorted(seen)]  # case-insensitive deterministic order
    return ordered, collapsed


def _signature(pattern: str, items: tuple[tuple[str | None, str], ...]) -> str:
    values = [(r, normalize_name(n)) for r, n in items] if pattern == ROLES else sorted(normalize_name(n) for _, n in items)
    return json.dumps([pattern, values], ensure_ascii=False, separators=(",", ":"))


def _body(op: OperationSpec, items: tuple[tuple[str | None, str], ...], workstation: str) -> str:
    names = [n for _, n in items]
    counts = Counter(names)
    if op.pattern == GROUP and any(q > 1 for q in counts.values()):
        names = [f"{q} × {n}" for n, q in counts.items()]
    fields: dict[str, str] = {
        "operation": op.name,
        "materials": join_names(names),
        "workstation": workstation,
    }
    for role, name in items:
        if role:
            fields[role] = name
    from string import Formatter
    try:
        for _, field, spec, conversion in Formatter().parse(op.title_template):
            if field is not None and (field not in fields or spec or conversion):
                raise ValueError("Unsupported template field")
            if field == "workstation" and not workstation.strip():
                raise ValueError("Workstation required by title template")
        body = " ".join(op.title_template.format(**fields).split())
        # Default titles carry the workstation when supplied; explicit templates
        # retain their exact grammar (including role-based destinations).
        if op.title_template == "{operation} {materials}" and workstation.strip():
            body += " ON THE " + " ".join(workstation.split())
        if not body: raise ValueError("Empty title")
        return body
    except (KeyError, ValueError, IndexError) as exc:
        raise DomainError(INVALID_GENERATION_REQUEST, "Invalid operation title template") from exc


def generate(req: GenerationRequest, existing_keys: frozenset | set = frozenset(),
             scope: DuplicateScope = DEFAULT_SCOPE) -> GenerationResult:
    op = req.operation
    collapsed: list[str] = []
    combos: list[tuple[tuple[str | None, str], ...]] = []

    if op.allow_repeated_materials and (op.pattern != GROUP or op.group_size not in (2, 3)):
        raise DomainError(INVALID_GENERATION_REQUEST, "Repeated materials require two- or three-item combinations")
    if op.pattern in (SINGLE, GROUP):
        names, collapsed = _dedupe(req.materials)
        if len(names) > MAX_MATERIALS:
            raise DomainError(INVALID_GENERATION_REQUEST, f"At most {MAX_MATERIALS} materials per request")
        k = 1 if op.pattern == SINGLE else op.group_size
        if op.pattern == GROUP and k < 2:
            raise DomainError(INVALID_GENERATION_REQUEST, "Group size must be at least 2")
        if not names or (not op.allow_repeated_materials and len(names) < k):
            raise DomainError(INVALID_GENERATION_REQUEST, "Need at least one material" if op.allow_repeated_materials else f"Need at least {k} distinct materials")
        candidate_count = comb(len(names) + k - 1, k) if op.allow_repeated_materials else comb(len(names), k)
        if candidate_count > MAX_TASKS:
            raise DomainError(INVALID_GENERATION_REQUEST, "Too many combinations")
        combine = combinations_with_replacement if op.allow_repeated_materials else combinations
        combos = [tuple((None, n) for n in c) for c in combine(names, k)]
    elif op.pattern == ROLES:
        if not op.role_keys or len(set(op.role_keys)) != len(op.role_keys):
            raise DomainError(INVALID_GENERATION_REQUEST, "Operation declares no roles")
        extra = set(req.role_materials) - set(op.role_keys)
        if extra:
            raise DomainError(INVALID_GENERATION_REQUEST, f"Unknown roles: {sorted(extra)}")
        per_role: list[list[str]] = []
        total = 0
        for rk in op.role_keys:
            names, c = _dedupe(tuple(req.role_materials.get(rk, ())))
            if not names:
                raise DomainError(INVALID_GENERATION_REQUEST, f"Role '{rk}' needs at least one material")
            total += len(names)
            collapsed += c
            per_role.append(names)
        if total > MAX_MATERIALS:
            raise DomainError(INVALID_GENERATION_REQUEST, f"At most {MAX_MATERIALS} materials per request")
        if prod(map(len, per_role)) > 10000:
            raise DomainError(INVALID_GENERATION_REQUEST, "Too many candidate role assignments")
        for assignment in product(*per_role):
            keys = [normalize_name(n) for n in assignment]
            if len(set(keys)) != len(keys):
                continue  # one material may not fill two roles of the same task
            combos.append(tuple(zip(op.role_keys, assignment)))
            if len(combos) > MAX_TASKS:
                raise DomainError(INVALID_GENERATION_REQUEST, "Too many combinations")
    else:
        raise DomainError(INVALID_GENERATION_REQUEST, f"Unknown pattern '{op.pattern}'")

    if len(combos) > MAX_TASKS:
        raise DomainError(INVALID_GENERATION_REQUEST, f"Request would create {len(combos)} tasks (max {MAX_TASKS})")

    created: list[PlannedTask] = []
    skipped: list[SkippedTask] = []
    for items in combos:
        sig = _signature(op.pattern, items)
        pt = PlannedTask(op.code, op.pattern, items, sig, _body(op, items, req.workstation_name).upper(),
                         req.environment_id, req.workstation_id)
        if pt.key(scope) in existing_keys:
            skipped.append(SkippedTask(pt, "ALREADY_EXISTS"))
        else:
            created.append(pt)
    return GenerationResult(created, skipped, collapsed)
