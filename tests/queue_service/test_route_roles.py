"""Who may make each call, written out. A new route fails here until it says who may call it, and a
change of a line here is a change of what every key of that role can do."""
from __future__ import annotations

import re
import unittest

from queue_service.api import COMPILED_ROUTES, ROUTES
from queue_service.keys import CAN, READER_CAN, ROLES, Caller, allowed

LETTERS = {"A": "approver", "S": "sender", "R": "reader", "W": "worker", "T": "triager", "P": "researcher"}

# A approver, S sender, R reader, W worker, T triager, P researcher (the proposer), `x:tasks` a source key
# that may send tasks, `r:results` a reader key held to results. J is a job's path.
TABLE = """
GET   /v1/whoami                                  ASRWTP r:results x:tasks x:results x:dumps x:signals
GET   /v1/keys                                    A
POST  /v1/keys                                    A
POST  /v1/keys/confirmations                      A
POST  /v1/keys/home-tasks/rotate                  A
POST  /v1/keys/home-tasks/revoke                  A

POST  /v1/jobs                                    SP
GET   /v1/jobs                                    ASRTPW r:results
GET   J                                           ASRTPW r:results
GET   J/research_report                           ASRPW
GET   J/check_order                               ASRW
GET   J/check_report                              ASR
GET   J/transcripts                               ASR
GET   J/transcript                                ASR
GET   J/live                                      ASR
GET   J/plan_assessment                           AR
GET   J/review_packet                             AR
GET   J/preflight                                 AR
GET   J/merge_concerns                            AR
GET   J/final_reports                             AR
GET   J/final_reports/1/0                         AR
POST  J/release                                   AT
POST  J/actions                                   A
POST  J/disposition                               A
POST  J/closure_intents                           A
GET   J/result                                    AR
POST  J/accept                                    A
POST  J/withdraw                                  A
POST  J/merge                                     A
POST  J/send_back                                 A
POST  J/reject                                    A
POST  J/requeue                                   A
POST  J/cancel                                    A
POST  J/approve_plan                              A

POST  /v1/claims                                  W
POST  J/renew                                     W
POST  J/start                                     W
POST  J/report                                    W
POST  J/node_result                               W
PUT   J/result                                    W
POST  /v1/deliveries                              W
POST  /v1/base_looks                              W
POST  J/base_conflicts                            W
POST  J/delivery/renew                            W
POST  J/delivery/report                           W
POST  J/live                                      W
GET   J/assignment                                W
PUT   J/answers/1                                 W
PUT   J/transcript                                W
PUT   J/research_report                           W
PUT   J/check_report                              W
POST  /v1/workers/heartbeat                       W
POST  /v1/workers/about                           W
GET   /v1/settings/worker                         W
POST  /v1/events                                  W
PUT   /v1/films/plan/x                            W
PUT   /v1/films/plan/x/video                      W
POST  /v1/scout_claims                            W
POST  /v1/scout_runs/x/renew                      W
POST  /v1/scout_runs/x/finish                     W
PUT   /v1/scout_runs/x/survey                     W
PUT   /v1/scout_runs/x/sessions/1                 W
PUT   /v1/scout_runs/x/sessions/1/transcript      W
POST  /v1/task_lake/claims                        W
POST  /v1/task_lake/runs/x/renew                  W
POST  /v1/task_lake/runs/x/finish                 W
PUT   /v1/task_lake/runs/x/transcript             W
POST  /v1/discussions/claims                      W
POST  /v1/discussions/turns/x/renew               W
POST  /v1/discussions/turns/x/finish              W
PUT   /v1/discussions/turns/x/transcript          W
POST  /v1/learnings                               W

GET   /v1/workers                                 ASR r:results
GET   /v1/model_calls                             ASR
GET   /v1/model_calls/1                           ASR
GET   /v1/events/stream                           ASR
GET   /v1/trajectory                              ASR
GET   /v1/run_outcomes                            ASR r:results
GET   /v1/attention                               ASR
GET   /v1/notifications                           ASR
GET   /v1/decisions                               ASR
GET   /v1/scouts                                  ASR
GET   /v1/projects                                ASR
GET   /v1/scout_runs                              ASR
GET   /v1/scout_runs/x                            ASR
GET   /v1/scout_runs/x/transcript                 ASR
GET   /v1/scout_tasks                             ASR
GET   /v1/films/plan/x                            ASR
GET   /v1/films/plan/x/video                      ASR
GET   /v1/task_lake                               ASR
GET   /v1/task_lake/decisions                     ASR
GET   /v1/task_lake/runs/x/transcript             ASR
GET   /v1/scout_tasks/1/order                     AR
GET   /v1/trash                                   AR
GET   /v1/discussions                             AR
GET   /v1/discussions/1                           AR
GET   /v1/discussions/turns/x/transcript          AR
GET   /v1/learnings                               AR
GET   /v1/events                                  ASRT
GET   /v1/task_checks                             ART
GET   /v1/triage/mode                             ASRT
GET   /v1/research/watches                        ASRP

GET   /v1/sessions                                A
POST  /v1/fixes                                   A
POST  /v1/workers/preferred                       A
POST  /v1/notifications                           A
POST  /v1/notifications/seen                      A
POST  /v1/trash/1/restore                         A
POST  /v1/trash/empty                             A
POST  /v1/task_checks                             T
POST  /v1/task_checks/next                        W
POST  /v1/task_checks/result                      W
POST  /v1/triage/mode                             A
POST  /v1/research/watches                        A
POST  /v1/research/watches/1/remove               A
POST  /v1/scouts                                  A
POST  /v1/scouts/1/update                         A
POST  /v1/scouts/1/pause                          A
POST  /v1/scouts/1/resume                         A
POST  /v1/scouts/1/remove                         A
POST  /v1/scouts/1/run                            A
POST  /v1/projects/change                         A
POST  /v1/scout_runs/x/cancel                     A
POST  /v1/scout_tasks/1/approve                   A
POST  /v1/scout_tasks/1/dismiss                   A
POST  /v1/task_lake/ideas/1/approve               A
POST  /v1/task_lake/ideas/1/reject                A
POST  /v1/task_lake/ideas/1/redirect              A
POST  /v1/task_lake/ideas/1/retry                 A
POST  /v1/task_lake/1/retry                       A
POST  /v1/task_lake/1/restore                     A
POST  /v1/discussions                             A
POST  /v1/discussions/1/ask                       A
POST  /v1/discussions/1/stop                      A
POST  /v1/discussions/1/close                     A
POST  /v1/discussions/1/details                   A
POST  /v1/discussions/details/1/keep              A
POST  /v1/discussions/details/1/drop              A
POST  /v1/learnings/1/keep                        A
POST  /v1/learnings/1/dismiss                     A
POST  /v1/learnings/1/reopen                      A
GET   /v1/learnings/1/task                        A
POST  /v1/learnings/1/task                        A
GET   /v1/learnings/grouping                      P
POST  /v1/learnings/grouping                      P
POST  /v1/learnings/groups/1/confirm              A
POST  /v1/learnings/groups/1/decline              A

POST  /v1/triage_reports                          T
POST  /v1/background_passes                       TP
POST  /v1/model_calls                             TP
POST  /v1/research_proposals                      P

POST  /v1/sources/x/sync                          x:tasks
POST  /v1/sources/x/tasks/1/withdraw              x:tasks
GET   /v1/sources/x/tasks                         x:tasks x:results
GET   /v1/sources/x/news                          x:tasks x:results
POST  /v1/sources/x/status                        x:tasks x:results
GET   /v1/sources                                 ASRTP
GET   /v1/sources/tasks                           ASRTP
GET   /v1/sources/x/tasks/1                       ASRTP
GET   /v1/sources/x/tasks/1/order                 AT
GET   /v1/sources/x/results                       AR r:results
POST  /v1/sources                                 A
POST  /v1/sources/x/settings                      A
POST  /v1/sources/x/remove                        A
POST  /v1/sources/x/tasks/1/approve               AT
POST  /v1/sources/x/tasks/1/decline               A
POST  /v1/sources/x/tasks/1/finish                A
POST  /v1/sources/x/tasks/1/close_done            A

POST  /v1/scout_signals                           AS x:signals
POST  /v1/task_lake                               S x:dumps
GET   /v1/task_lake/mine                          S x:dumps
POST  /v1/task_lake/1/delete                      AS x:dumps
"""

EVERYONE = {LETTERS[letter]: Caller(LETTERS[letter], LETTERS[letter]) for letter in LETTERS}
EVERYONE.update({"x:" + one: Caller("x", "source", source="x", can=(one,)) for one in CAN})
EVERYONE["r:results"] = Caller("r", "reader", can=READER_CAN)


def rows():
    for line in TABLE.split("\n"):
        if line.strip():
            method, path, letters, *sources = [part for part in re.split(r"\s+", line.strip())]
            if ":" in letters:
                letters, sources = "", [letters] + sources
            yield method, re.sub(r"^J", "/v1/jobs/jb_0123456789ab", path), {LETTERS[one] for one in letters} | set(sources)


class RouteRoleTests(unittest.TestCase):
    def test_every_call_lets_in_exactly_who_the_table_says(self):
        met = set()
        for method, path, expected in rows():
            found = [(number, roles) for number, (its_method, pattern, roles, _) in enumerate(COMPILED_ROUTES)
                     if its_method == method and pattern.match(path)]
            with self.subTest(call=method + " " + path):
                self.assertTrue(found, "no such route")
                number, roles = found[0]
                self.assertEqual({who for who, caller in EVERYONE.items() if allowed(caller, roles)}, expected)
                met.add(number)
        missing = [" ".join(ROUTES[number][:2]) for number in range(len(ROUTES)) if number not in met]
        self.assertEqual(missing, [], "write down who may call these")

    def test_the_letters_are_all_the_roles(self):
        self.assertEqual(set(LETTERS.values()) | {"source"}, set(ROLES))

    def test_a_source_key_with_no_rights_gets_nowhere_but_to_its_own_name(self):
        nobody = Caller("x", "source", source="x")
        self.assertEqual([name for _, _, roles, name in ROUTES if allowed(nobody, roles)], ["whoami"])


if __name__ == "__main__":
    unittest.main()
