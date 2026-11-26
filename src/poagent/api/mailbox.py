"""The mailbox connector (simulated): every new message in `<mailbox>/inbox/` is read by itself.

A message is one `.eml` file, or one folder with `email.txt` and an optional attachment. It goes
through the same intake as an upload (source "mailbox"), then moves to `processed/`; a message
that cannot be read moves to `failed/` with a `.reason.txt` next to it. Names starting with a
dot or ending in `.part` are still being written (write, then rename) and wait; so does anything
changed within the last poll interval. The same content twice becomes one document.
"""

import shutil
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import structlog

from poagent.api.intake import Intake, IntakeError, Upload, content_hash, read_upload
from poagent.api.worker import Worker
from poagent.config import Config
from poagent.store import Store

log = structlog.get_logger()


def run_every(interval_s: float, job: Callable[[], object], stop: threading.Event) -> None:
    """Run `job` every `interval_s` seconds on a daemon thread until `stop` is set."""

    def loop() -> None:
        while not stop.wait(interval_s):
            job()

    threading.Thread(target=loop, daemon=True, name=getattr(job, "__name__", "job")).start()


def _newest_change(item: Path) -> float:
    """When the item last changed; now if it is just being moved or deleted."""
    try:
        paths = [item, *item.iterdir()] if item.is_dir() else [item]
        return max(p.stat().st_mtime for p in paths)
    except OSError:
        return time.time()


def read_message(item: Path, cap: int) -> Intake:
    """One mailbox item as an intake; IntakeError with a plain reason if it cannot be read."""
    if item.is_dir():
        if not (item / "email.txt").is_file():
            raise IntakeError(400, "The message folder has no email.txt.")
        files = sorted(p for p in item.iterdir() if p.is_file() and not p.name.startswith("."))
    elif item.suffix.lower() == ".eml":
        files = [item]
    else:
        raise IntakeError(415, "Only .eml files and message folders can be read.")
    if sum(p.stat().st_size for p in files) > cap:
        raise IntakeError(413, f"The message is larger than {cap // 1024} KB.")
    intake = read_upload([Upload(p.name, p.read_bytes()) for p in files], "")
    if not intake.email_text.strip() and intake.attachment is None:
        raise IntakeError(400, "The message is empty.")
    return intake


class Mailbox:
    """Watches the inbox folder and hands every new message to the worker."""

    def __init__(self, store: Store, worker: Worker, cfg: Config) -> None:
        root = Path(cfg.autonomy.mailbox_dir)
        self.inbox, self.processed, self.failed = (
            root / "inbox",
            root / "processed",
            root / "failed",
        )
        for folder in (self.inbox, self.processed, self.failed):
            folder.mkdir(parents=True, exist_ok=True)
        self.store, self.worker = store, worker
        self.settle_s = cfg.autonomy.poll_s
        self.cap = cfg.intake.max_upload_kb * 1024
        self.connected = False

    def start(self, stop: threading.Event) -> None:
        """Check the inbox every poll interval on its own thread."""
        self.connected = True
        run_every(self.settle_s, self.poll, stop)

    def poll(self) -> int:
        """Ingest every message that is completely written; returns how many were taken."""
        now = time.time()
        ready = [
            item
            for item in sorted(self.inbox.iterdir())
            if not item.name.startswith(".")
            and not item.name.endswith(".part")
            and now - _newest_change(item) >= self.settle_s
        ]
        for item in ready:
            self.ingest(item)
        return len(ready)

    def ingest(self, item: Path) -> None:
        """Read one message into a document (or a duplicate note, or failed/ with a reason)."""
        try:
            self._take(item)
        except (ValueError, LookupError, OSError) as error:  # IntakeError is a ValueError
            reason = str(error) if isinstance(error, IntakeError) else "It could not be read."
            self._move(item, self.failed, reason)
        except Exception:  # thread boundary: one bad message must not stop the mailbox
            log.exception("mailbox_message_failed", message=item.name)
            self._move(item, self.failed, "It could not be read (an internal error, see the log).")

    def _take(self, item: Path) -> None:
        intake = read_message(item, self.cap)
        digest = content_hash(intake)
        if seen := self.store.message_seen(digest):
            self.store.log(seen, "system", "The same message arrived again; ignored.")
        else:
            subject = next(
                (r[9:] for r in intake.email_text.splitlines() if r.startswith("Subject: ")), ""
            )
            note = f"Received by email: {subject}." if subject else "Received by email."
            doc_id = self.worker.accept(intake, "mailbox", note)
            self.store.remember_message(digest, doc_id, item.name)
        self._move(item, self.processed, None)

    def _move(self, item: Path, folder: Path, reason: str | None) -> None:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        target = folder / f"{stamp}-{item.name}"
        shutil.move(item, target)
        if reason is not None:
            log.warning("mailbox_message_refused", message=item.name, reason=reason)
            target.with_name(target.name + ".reason.txt").write_text(reason + "\n")
