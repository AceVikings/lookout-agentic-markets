"""Keep each agent's private OpenCode history on the persistent worker volume."""

from contextlib import closing, contextmanager
from fcntl import LOCK_EX, LOCK_NB, flock
from hashlib import sha256
import json
from pathlib import Path
from shutil import rmtree
import sqlite3
from tempfile import TemporaryDirectory


def agent_directory(root: Path, agent_id: str) -> Path:
    return (root / sha256(agent_id.encode()).hexdigest()).resolve()


@contextmanager
def agent_session_directory(root: Path, agent_id: str, history_epoch: str):
    directory = agent_directory(root, agent_id)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / "lock").open("a") as lock:
        flock(lock, LOCK_EX | LOCK_NB)
        workspace = directory / "session"
        marker = directory / "history-epoch"
        current = marker.read_text(encoding="utf-8") if marker.exists() else None
        if current != history_epoch:
            if workspace.exists():
                rmtree(workspace)
            marker.write_text(history_epoch, encoding="utf-8")
        workspace.mkdir(mode=0o700, exist_ok=True)
        yield workspace


def discard_agent_session(root: Path, agent_id: str) -> None:
    directory = agent_directory(root, agent_id)
    if not directory.exists():
        return
    with (directory / "lock").open("a") as lock:
        flock(lock, LOCK_EX | LOCK_NB)
        if (directory / "session").exists():
            rmtree(directory / "session")
        (directory / "history-epoch").unlink(missing_ok=True)


@contextmanager
def paid_session_snapshot(root: Path, agent_id: str, history_epoch: str):
    """Copy the local session database without writing to the seller's active session."""
    directory = agent_directory(root, agent_id)
    source = directory / "session"
    marker = source / "session-id"
    database = source / "data" / "opencode" / "opencode.db"
    epoch = directory / "history-epoch"
    if not (marker.is_file() and database.is_file() and epoch.is_file()):
        yield None
        return

    with TemporaryDirectory(prefix="lookout-paid-session-") as folder:
        workspace = Path(folder)
        snapshot = workspace / "data" / "opencode" / "opencode.db"
        snapshot.parent.mkdir(mode=0o700, parents=True)
        parent_id = None
        with (directory / "lock").open("a") as lock:
            flock(lock, LOCK_EX | LOCK_NB)
            if epoch.is_file() and epoch.read_text(encoding="utf-8") == history_epoch and marker.is_file() and database.is_file():
                candidate = marker.read_text(encoding="utf-8").strip()
                try:
                    with (closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as src,
                          closing(sqlite3.connect(snapshot)) as dest):
                        src.backup(dest)
                        if dest.execute("SELECT 1 FROM session WHERE id = ?", (candidate,)).fetchone():
                            parent_id = candidate
                            first = dest.execute("SELECT id FROM message WHERE session_id = ? ORDER BY id LIMIT 1",
                                                 (parent_id,)).fetchone()
                            dest.execute("UPDATE session SET title = ? WHERE id = ?", ("Lookout paid research", parent_id))
                            dest.commit()
                except sqlite3.Error as exc:
                    raise ValueError("The private OpenCode session could not be copied for this question.") from exc
                if parent_id:
                    (workspace / "paid-parent.json").write_text(
                        json.dumps({"session": parent_id, "first_message": first[0] if first else None}), encoding="utf-8"
                    )
        yield workspace if parent_id else None
