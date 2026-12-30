"""Another try each day for given-up jobs that nothing else starts again. A file has its Retry,
and the regular check repeats Drive syncs and Google Groups."""

import logging
from datetime import timedelta

from sqlalchemy.orm import Session

from engine.queues import get_queue
from engine.queues.runner import MAX_TRIES
from engine.repositories import JobRepository

log = logging.getLogger(__name__)

# These never end: files must really be gone, and the graph must not miss a card.
_ENDLESS = [
    "delete_project_files_job",
    "delete_source_files_job",
    "graph_card_job",
    "rebuild_graph_job",
]
# These cost model requests, so they end after a week.
_REPEATED = [
    "summarize_job",
    "index_file_notes_job",
    "connect_document_job",
    "compare_sections_job",
]


def retry_failed_jobs(session: Session) -> int:
    jobs = JobRepository(session)
    due = jobs.lock_failed(_ENDLESS, failed_before=timedelta(days=1))
    due += jobs.lock_failed(
        _REPEATED, failed_before=timedelta(days=1), created_within=timedelta(days=7)
    )
    for job in due:
        get_queue().try_again(session, job, tries=MAX_TRIES - 1)
    jobs.forget_failed(older_than=timedelta(days=30), except_tasks=_ENDLESS)
    session.commit()
    if due:
        log.info("trying %d failed jobs again", len(due))
    return len(due)
