"""Shared ARAM bench-session detection (ARAM-007).

Backend bench automation and the sidebar's ARAM highlights must agree on what
counts as an ARAM-style draft with a shared bench.
"""
from core.constants import QUEUE_ARAM, QUEUE_ARURF

QUEUE_ARAM_MAYHEM = 2400

#: Queues that draft from a shared ARAM bench: ARAM, ARAM: Mayhem, ARURF.
ARAM_BENCH_QUEUES = frozenset({QUEUE_ARAM, QUEUE_ARAM_MAYHEM, QUEUE_ARURF})


def is_aram_bench_session(session, queue_id=None):
    """True when the champ-select session is an ARAM-style bench draft.

    The session's own benchEnabled flag wins when set; otherwise the queue id
    (explicit, then the session's queueId / gameConfig.queueId) is checked
    against the ARAM variant queues.
    """
    session = session if isinstance(session, dict) else {}
    if session.get("benchEnabled") is True:
        return True
    qid = queue_id or session.get("queueId") or (session.get("gameConfig") or {}).get("queueId")
    try:
        return int(qid) in ARAM_BENCH_QUEUES
    except (TypeError, ValueError):
        return False
