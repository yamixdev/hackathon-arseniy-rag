"""SQLite queue for the single local executor."""

import json
import sqlite3

from pydantic import TypeAdapter

from app.application.errors import InfrastructureError
from app.application.evaluation import RECENT_RUNS, EvaluationRun, RunBusy
from app.application.jobs import Job, MissingJob, ReindexBusy
from app.domain.jobs import JobState
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.revisions import key


class SQLiteJobs:
    """Claim and finalize durable work for a single executor."""

    def __init__(self, db: Database) -> None:
        """Bind durable queue operations to the shared SQLite database."""
        self.db = db

    def schedule(self, task_id: str) -> None:
        """Reject concurrent rebuilds through the database constraint."""
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    "INSERT INTO jobs(id,kind,payload,state) VALUES(?,'reindex','{}','pending')",
                    (task_id,),
                )
        except InfrastructureError as exc:
            if not isinstance(exc.__cause__, sqlite3.IntegrityError):
                raise
            raise ReindexBusy("Переиндексация уже запущена.") from exc

    def pending(self) -> list[str]:
        """Requeue interrupted work once during process startup."""
        with self.db.transaction() as conn:
            conn.execute("UPDATE jobs SET state='retrying' WHERE state='running'")
            return [
                r[0]
                for r in conn.execute(
                    "SELECT id FROM jobs WHERE state IN ('pending','retrying') ORDER BY rowid"
                )
            ]

    def cancel(self, task_id: str) -> bool:
        """Keep cancellation terminal even if a handler subsequently acknowledges work."""
        with self.db.transaction() as conn:
            row = conn.execute(
                "UPDATE jobs SET state='cancelled',finished_at=CURRENT_TIMESTAMP "
                "WHERE id=? AND state IN ('pending','running','retrying') RETURNING kind,payload",
                (task_id,),
            ).fetchone()
            if row and row[0] == "upload":
                payload = json.loads(row[1])
                conn.execute(
                    "UPDATE documents SET status='error' WHERE id=? AND status='indexing'",
                    (key(task_id, payload["corpus_id"]),),
                )
            return row is not None

    def expired(self, seconds: int, active: set[str]) -> list[str]:
        """Requeue claims whose owner disappeared in this single-process executor."""
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT id FROM jobs WHERE state='running' AND updated_at<=datetime('now', ?)",
                (f"-{max(0, seconds)} seconds",),
            ).fetchall()
            ids = [row[0] for row in rows if row[0] not in active]
            conn.executemany("UPDATE jobs SET state='retrying' WHERE id=?", ((i,) for i in ids))
            return ids + [
                row[0] for row in conn.execute("SELECT id FROM jobs WHERE state='pending'")
            ]

    def claim(self, task_id: str) -> Job | None:
        """Atomically acquire one pending task and increment its attempt count."""
        with self.db.transaction() as conn:
            row = conn.execute(
                """UPDATE jobs SET state='running',attempts=attempts+1,updated_at=CURRENT_TIMESTAMP

 WHERE id=?
 AND state IN ('pending','retrying') RETURNING kind,payload,attempts""",
                (task_id,),
            ).fetchone()
            return Job(task_id, row[0], json.loads(row[1]), row[2]) if row else None

    def finish(self, job: Job, error: str | None) -> None:
        """Reconcile the job outcome with an already committed upload."""
        with self.db.transaction() as conn:
            success = error is None
            if job.kind == "upload":
                document = key(job.id, job.payload["corpus_id"])
                row = conn.execute(
                    "SELECT status FROM documents WHERE id=?", (document,)
                ).fetchone()
                success = bool(row and row[0] == "indexed")
                if not success:
                    conn.execute(
                        "UPDATE documents SET status='error' WHERE id=? AND status='indexing'",
                        (document,),
                    )
            conn.execute(
                """UPDATE jobs SET state=?,
 progress=?,
 error_code=?,
 finished_at=CURRENT_TIMESTAMP,
 updated_at=CURRENT_TIMESTAMP
 WHERE id=? AND state<>'cancelled'""",
                (
                    JobState.SUCCEEDED if success else JobState.FAILED,
                    100 if success else 0,
                    None if success else error,
                    job.id,
                ),
            )

    def status(self, task_id: str) -> str:
        """Read the most recent externally visible state."""
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT state FROM jobs WHERE id=? AND kind='reindex'", (task_id,)
            ).fetchone()
        if not row:
            raise MissingJob("Задача переиндексации не найдена.")
        return {"succeeded": "completed", "failed": "error", "cancelled": "error"}.get(
            row[0], "started"
        )


_runs = TypeAdapter(EvaluationRun)


class RunStorage:
    """Keep the latest evaluation checkpoints in insertion order."""

    def __init__(self, db: Database) -> None:
        """Bind retained evaluation checkpoints to the SQLite database."""
        self.db = db

    def load(self) -> list[EvaluationRun]:
        """Read persisted runs in creation order."""
        with self.db.connect() as conn:
            return [
                _runs.validate_json(row[0])
                for row in conn.execute("SELECT payload FROM evaluations ORDER BY rowid")
            ]

    def save(self, run: EvaluationRun) -> None:
        """Checkpoint a run and trim the oldest retained history."""
        with self.db.transaction() as conn:
            if (
                run.state == "running"
                and conn.execute(
                    """SELECT 1
 FROM evaluations
 WHERE json_extract(payload,'$.state')='running'

 AND NOT EXISTS (SELECT 1
 FROM evaluations
 WHERE id=?) LIMIT 1""",
                    (run.id,),
                ).fetchone()
            ):
                raise RunBusy("Другой прогон уже выполняется.")
            conn.execute(
                """INSERT INTO evaluations VALUES(?,?) ON CONFLICT(id)
                DO UPDATE SET payload=excluded.payload""",
                (run.id, _runs.dump_json(run).decode()),
            )
            conn.execute(
                """DELETE
 FROM evaluations
 WHERE json_extract(payload,'$.state')!='running'

 AND rowid NOT IN (SELECT rowid
 FROM evaluations ORDER BY rowid DESC LIMIT ?)""",
                (RECENT_RUNS,),
            )
