import itertools, random, unittest
from datetime import datetime, timedelta, timezone

from app.domain import generation as g, workflow as w
from app.domain.errors import DomainError
from app.domain.naming import normalize_name
from app.domain.timeslot import time_slot
from app.domain.policy import authorize
from app.domain.shifts import ShiftDef, resolve_session, validate_shifts
from datetime import time, date
from app.domain.titles import display_title

SORT = g.OperationSpec("SORT", "Sorting", g.SINGLE, title_template="{operation} {materials} on {workstation}")
PAIR = g.OperationSpec("STACK", "Stacking", g.GROUP, 2, title_template="{operation} {materials} on {workstation}")
POUR = g.OperationSpec("POUR", "Pouring", g.ROLES, role_keys=("source", "destination"),
                       title_template="Pouring water from {source} to {destination}")


def req(op, mats=(), roles=None, ws="Conveyor Belt"):
    return g.GenerationRequest(op, "env1", "ws1", ws, tuple(mats), {k: tuple(v) for k, v in (roles or {}).items()})


def bodies(res):
    return [t.title_body for t in res.created]


class Generation(unittest.TestCase):
    def test_single(self):
        self.assertEqual(bodies(g.generate(req(SORT, "ABC"))),
                         [f"SORTING {x} ON CONVEYOR BELT" for x in "ABC"])

    def test_pairs_unordered_no_self(self):
        r = g.generate(req(PAIR, "ABC"))
        self.assertEqual(bodies(r), ["STACKING A AND B ON CONVEYOR BELT", "STACKING A AND C ON CONVEYOR BELT",
                                     "STACKING B AND C ON CONVEYOR BELT"])

    def test_pair_count_and_uniqueness_random(self):
        rnd = random.Random(7)
        for _ in range(200):
            n = rnd.randint(2, 20)
            names = [f"item{i}" for i in range(n)]
            rnd.shuffle(names)
            r = g.generate(req(PAIR, names))
            self.assertEqual(len(r.created), n * (n - 1) // 2)
            self.assertEqual(len({t.signature for t in r.created}), len(r.created))
            for t in r.created:
                self.assertEqual(len({normalize_name(m) for _, m in t.materials}), 2)

    def test_order_independent(self):
        a = g.generate(req(PAIR, ["B", "A", "C"]))
        b = g.generate(req(PAIR, ["C", "B", "A"]))
        self.assertEqual({t.signature for t in a.created}, {t.signature for t in b.created})

    def test_batch_isolation(self):
        first = g.generate(req(PAIR, "ABC"))
        existing = {t.dup_key for t in first.created}
        second = g.generate(req(PAIR, "DE"), existing)
        self.assertEqual(bodies(second), ["STACKING D AND E ON CONVEYOR BELT"])  # no A+D etc.
        merged = g.generate(req(PAIR, "ABCDE"), existing)
        self.assertEqual(len(merged.created), 7)   # 10 pairs - 3 already generated
        self.assertEqual(len(merged.skipped), 3)

    def test_repeated_materials_collapsed_case_insensitive(self):
        r = g.generate(req(SORT, ["Cup", "cup ", "CUP", "Pot"]))
        self.assertEqual(len(r.created), 2)
        self.assertEqual(len(r.collapsed_inputs), 2)

    def test_too_few_and_blank_and_cap(self):
        for bad in (req(PAIR, ["A"]), req(PAIR, ["A", " "]), req(SORT, [f"m{i}" for i in range(31)])):
            with self.assertRaises(DomainError) as c:
                g.generate(bad)
            self.assertEqual(c.exception.code, "INVALID_GENERATION_REQUEST")

    def test_roles_order_matters_and_no_permutation(self):
        r = g.generate(req(POUR, roles={"source": ["Cup"], "destination": ["Kettle"]}))
        self.assertEqual(bodies(r), ["POURING WATER FROM CUP TO KETTLE"])
        rev = g.generate(req(POUR, roles={"source": ["Kettle"], "destination": ["Cup"]}))
        self.assertNotEqual(r.created[0].signature, rev.created[0].signature)

    def test_roles_cross_product_excludes_same_material_in_two_roles(self):
        r = g.generate(req(POUR, roles={"source": ["Cup", "Can"], "destination": ["Kettle", "cup"]}))
        pairs = {(t.materials[0][1], t.materials[1][1]) for t in r.created}
        self.assertEqual(pairs, {("Cup", "Kettle"), ("Can", "Kettle"), ("Can", "cup")})

    def test_duplicates_scoped_by_workstation(self):
        a = g.generate(req(SORT, "A"))
        other_ws = g.GenerationRequest(SORT, "env1", "ws2", "Table", ("A",))
        r = g.generate(other_ws, {t.dup_key for t in a.created})
        self.assertEqual(len(r.created), 1)

    def test_scope_is_configurable(self):
        first = g.generate(req(SORT, "A"))
        other_ws = g.GenerationRequest(SORT, "env1", "ws2", "Table", ("A",))
        ex = {t.key(g.DuplicateScope(workstation=False)) for t in first.created}
        r = g.generate(other_ws, ex, g.DuplicateScope(workstation=False))
        self.assertEqual((len(r.created), len(r.skipped)), (0, 1))

    def test_deterministic(self):
        self.assertEqual(g.generate(req(PAIR, "CBA")), g.generate(req(PAIR, "ABC")))


class Titles(unittest.TestCase):
    def test_display(self):
        self.assertEqual(display_title("Sorting Biscuits", None, None), "Sorting Biscuits")
        self.assertEqual(display_title("Sorting Biscuits", "G", 1), "G-01 Sorting Biscuits")
        with self.assertRaises(ValueError):
            display_title("x", "G", None)


class Slots(unittest.TestCase):
    def test_slots(self):
        ist = timezone(timedelta(hours=5, minutes=30))
        self.assertEqual(time_slot(datetime(2026, 11, 7, 11, 45, tzinfo=ist)), "11AM-12PM")
        self.assertEqual(time_slot(datetime(2026, 11, 7, 23, 59, tzinfo=ist)), "11PM-12AM")
        self.assertEqual(time_slot(datetime(2026, 11, 7, 0, 5, tzinfo=ist)), "12AM-1AM")
        # UTC instant converts to IST slot: 06:15 UTC = 11:45 IST
        self.assertEqual(time_slot(datetime(2026, 11, 30, 6, 15, tzinfo=timezone.utc)), "11AM-12PM")
        with self.assertRaises(ValueError):
            time_slot(datetime(2026, 1, 1, 1))


class Workflow(unittest.TestCase):
    def code(self, fn, *a):
        with self.assertRaises(DomainError) as c:
            fn(*a)
        return c.exception.code

    def test_first_start_creates_attempt_without_permanent_id(self):
        o = w.start(w.PENDING, True)
        self.assertEqual((o.task_state, o.allocate_task_id, o.create_attempt), (w.IN_PROGRESS, False, True))

    def test_retake_creates_not_started_attempt_not_running(self):
        t, a = w.complete(w.IN_PROGRESS, w.A_RUNNING)
        self.assertEqual((t, a), (w.COMPLETED, w.A_COMPLETED))
        self.assertEqual(w.retake(t, True, 1, 1), w.RETAKE_READY)   # NOT in_progress
        # Start is still required, and it must NOT allocate an ID or create another attempt
        o = w.start(w.RETAKE_READY, True)
        self.assertEqual((o.task_state, o.allocate_task_id, o.create_attempt), (w.IN_PROGRESS, False, False))
        # a not-started attempt cannot be completed or aborted
        self.assertEqual(self.code(w.complete, w.RETAKE_READY, w.A_NOT_STARTED), "INVALID_STATE_TRANSITION")
        self.assertEqual(self.code(w.abort, w.RETAKE_READY, w.A_NOT_STARTED, [], "x"), "INVALID_STATE_TRANSITION")
        # retake is not repeatable until the pending retake is resolved
        self.assertEqual(self.code(w.retake, w.RETAKE_READY, True, 2, 2), "INVALID_STATE_TRANSITION")

    def test_cancel_retake_not_exposed(self):
        self.assertFalse(hasattr(w, "cancel_retake"))

    def test_impossible_transitions(self):
        self.assertEqual(self.code(w.complete, w.PENDING, w.A_RUNNING), "INVALID_STATE_TRANSITION")
        self.assertEqual(self.code(w.complete, w.COMPLETED, w.A_COMPLETED), "INVALID_STATE_TRANSITION")
        self.assertEqual(self.code(w.start, w.COMPLETED, True), "TASK_ALREADY_STARTED")
        self.assertEqual(self.code(w.start, w.IN_PROGRESS, True), "TASK_ALREADY_STARTED")
        self.assertEqual(self.code(w.start, w.DELETED, True), "TASK_NOT_STARTABLE")
        self.assertEqual(self.code(w.start, w.VOIDED, True), "TASK_NOT_STARTABLE")
        self.assertEqual(self.code(w.delete, w.IN_PROGRESS), "INVALID_STATE_TRANSITION")
        self.assertEqual(self.code(w.delete, w.RETAKE_READY), "INVALID_STATE_TRANSITION")
        self.assertEqual(self.code(w.retake, w.IN_PROGRESS, True, 1, 1), "INVALID_STATE_TRANSITION")

    def test_one_running_attempt_per_operator(self):
        self.assertEqual(self.code(w.start, w.PENDING, True, True), "OPERATOR_ALREADY_RUNNING")
        self.assertEqual(self.code(w.start, w.RETAKE_READY, True, True), "OPERATOR_ALREADY_RUNNING")
        self.assertEqual(self.code(w.start_again, w.INCOMPLETE, True, True), "OPERATOR_ALREADY_RUNNING")

    def test_closed_session_blocks_commands(self):
        for fn, args in ((w.start, (w.PENDING, False)), (w.start, (w.RETAKE_READY, False)),
                         (w.start_again, (w.INCOMPLETE, False)), (w.retake, (w.COMPLETED, False, 1, 1))):
            self.assertEqual(self.code(fn, *args), "SESSION_CLOSED")

    def test_stale_expected_attempt_rejected(self):
        self.assertEqual(self.code(w.retake, w.COMPLETED, True, 2, 1), "STALE_ATTEMPT")

    def test_abort_paths(self):
        first = [w.AttemptView(1, w.A_RUNNING)]
        self.assertEqual(w.abort(w.IN_PROGRESS, w.A_RUNNING, first, "mistake"), (w.INCOMPLETE, w.A_ABORTED))
        after_done = [w.AttemptView(1, w.A_COMPLETED), w.AttemptView(2, w.A_RUNNING)]
        self.assertEqual(w.abort(w.IN_PROGRESS, w.A_RUNNING, after_done, "x")[0], w.COMPLETED)
        self.assertEqual(w.start_again(w.INCOMPLETE, True), w.IN_PROGRESS)
        self.assertEqual(self.code(w.abort, w.IN_PROGRESS, w.A_RUNNING, first, "  "), "INVALID_STATE_TRANSITION")

    def test_void_rules(self):
        self.assertEqual(w.void(w.COMPLETED, False, "bad data"), w.VOIDED)
        self.assertEqual(self.code(w.void, w.PENDING, False, "x"), "INVALID_STATE_TRANSITION")
        self.assertEqual(self.code(w.void, w.RETAKE_READY, False, "x"), "INVALID_STATE_TRANSITION")
        self.assertEqual(self.code(w.void, w.COMPLETED, True, "x"), "INVALID_STATE_TRANSITION")
        self.assertEqual(self.code(w.void, w.COMPLETED, False, ""), "INVALID_STATE_TRANSITION")

    def test_effective_attempt_ignores_unstarted_aborted_invalid(self):
        at = [w.AttemptView(1, w.A_COMPLETED), w.AttemptView(2, w.A_COMPLETED, invalid=True),
              w.AttemptView(3, w.A_ABORTED), w.AttemptView(4, w.A_NOT_STARTED)]
        self.assertEqual(w.effective_attempt(at).number, 1)
        self.assertIsNone(w.effective_attempt([w.AttemptView(1, w.A_ABORTED)]))
        self.assertEqual(w.next_attempt_number(at), 5)

    def test_every_non_terminal_state_has_an_exit(self):
        for s in (w.PENDING, w.INCOMPLETE, w.COMPLETED, w.RETAKE_READY):
            exits = 0
            for fn, args in ((w.start, (s, True)), (w.start_again, (s, True)), (w.delete, (s,)),
                             (w.void, (s, False, "r")), (w.retake, (s, True, 1, 1))):
                try:
                    fn(*args); exits += 1
                except DomainError:
                    pass
            self.assertGreater(exits, 0, s)

    def test_timing(self):
        t0 = datetime(2026, 11, 7, 6, 0, tzinfo=timezone.utc)
        self.assertEqual(w.elapsed_seconds(t0, t0 + timedelta(seconds=137)), 137)
        self.assertEqual(w.remaining_seconds(180, t0, t0 + timedelta(seconds=60)), 120)
        self.assertEqual(w.remaining_seconds(180, t0, t0 + timedelta(seconds=200)), -20)
        with self.assertRaises(ValueError):
            w.elapsed_seconds(t0, t0 - timedelta(seconds=1))


class Policy(unittest.TestCase):
    def denied(self, *a, **k):
        with self.assertRaises(DomainError) as c:
            authorize(*a, **k)
        self.assertEqual(c.exception.code, "UNAUTHORIZED_ACTION")

    def test_operator_start_needs_assignment(self):
        authorize("start", "operator", assigned_to_session=True)
        self.denied("start", "operator")
        authorize("start", "supervisor")

    def test_complete_abort_only_own_attempt_for_operator(self):
        for act in ("complete", "abort"):
            authorize(act, "operator", is_attempt_performer=True)
            self.denied(act, "operator", assigned_to_session=True)
            authorize(act, "supervisor")

    def test_privileged_actions(self):
        for act in ("void", "reopen_session", "recover_selection", "manage_users"):
            self.denied(act, "operator", assigned_to_session=True, is_attempt_performer=True)
        self.denied("manage_users", "supervisor")
        authorize("manage_users", "administrator")

    def test_inactive_and_unknown(self):
        self.denied("start", "administrator", is_active=False)
        self.denied("delete_everything", "administrator")


SHIFTS = [ShiftDef("S0", time(2), time(8)), ShiftDef("S1", time(8), time(14)),
          ShiftDef("S2", time(14), time(20)), ShiftDef("S3", time(20), time(2))]
IST_TZ = timezone(timedelta(hours=5, minutes=30))


class Shifts(unittest.TestCase):
    def at(self, d, h, m):
        return resolve_session(datetime(2026, 11, d, h, m, tzinfo=IST_TZ), SHIFTS)

    def test_valid_set(self):
        validate_shifts(SHIFTS)
        with self.assertRaises(ValueError):
            validate_shifts([ShiftDef("a", time(8), time(14)), ShiftDef("b", time(12), time(18))])

    def test_boundaries(self):
        self.assertEqual(self.at(7, 8, 0)[0].name, "S1")
        self.assertEqual(self.at(7, 7, 59)[0].name, "S0")
        self.assertEqual(self.at(7, 20, 0)[0].name, "S3")

    def test_midnight_crossing_session_date(self):
        self.assertEqual(self.at(7, 23, 30), (SHIFTS[3], date(2026, 11, 7)))
        self.assertEqual(self.at(8, 1, 30), (SHIFTS[3], date(2026, 11, 7)))   # after midnight, same session
        self.assertEqual(self.at(8, 2, 0)[1], date(2026, 11, 8))               # next shift starts new date

    def test_every_minute_resolves_exactly_one_shift(self):
        for m in range(0, 1440, 7):
            self.assertIsNotNone(self.at(7, m // 60, m % 60))


if __name__ == "__main__":
    unittest.main()
