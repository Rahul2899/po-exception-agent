"""The live feed (simulated, "demo"): drops the next supplier email into the mailbox inbox.
The pool is the dev stream in received order (a realistic mix, most of it clean) with one demo
case mixed in about every `feed.demo_every` messages for variety. Never test (held out) and never
golden (the frozen check set): the pool is built from the dev and demo folders only. Each message
is an .eml made from the case's email.txt and attachment; truth.json is never read. After the
agent asks a supplier, that supplier's next message for the same order (if the pool has one) is
delivered `feed.reply_after` messages later, as the reply.
"""

import json
import os
import re
import threading
from collections import deque
from datetime import date
from email.message import EmailMessage
from pathlib import Path

from poagent.api.intake import Upload, content_hash, read_upload
from poagent.api.mailbox import run_every
from poagent.config import Config
from poagent.config import Feed as FeedConfig
from poagent.store import Store

POOL_SPLITS = ("demo", "dev")  # never "test" or "golden"
_HEADER = re.compile(r"^(From|To|Cc|Subject|Date): (.+)$")
_ATTACHMENTS = {".pdf": ("application", "pdf"), ".png": ("image", "png")}


def _received(case: Path) -> date:
    meta = case / "meta.json"
    if not meta.is_file():
        return date.min
    return date.fromisoformat(json.loads(meta.read_text())["received_on"])


def _cases(root: Path, split: str) -> list[Path]:
    return sorted(p for p in (root / "cases" / split).iterdir() if p.is_dir())


def dev_stream(root: Path) -> list[Path]:
    """The dev cases in the order they were received."""
    return sorted(_cases(root, "dev"), key=lambda c: (_received(c), c.name))


def interleave(stream: list[Path], extra: list[Path], every: int) -> list[Path]:
    """The stream with one extra case as every `every`-th item; extras left over go last."""
    mixed: list[Path] = []
    extras = deque(extra)
    for case in stream:
        mixed.append(case)
        if extras and len(mixed) % every == every - 1:
            mixed.append(extras.popleft())
    return mixed + list(extras)


def seed_cases(root: Path, cfg: FeedConfig) -> list[Path]:
    """'This morning so far': the start of the dev stream with the chosen demo cases spread in."""
    demo = [root / "cases" / "demo" / name for name in cfg.seed_demo]
    dev = dev_stream(root)[: cfg.seed_documents - len(demo)]
    return interleave(dev, demo, cfg.seed_documents // len(demo) if demo else 1)


def pool_cases(root: Path, seeded: set[str], every: int) -> list[Path]:
    """The dev stream not seeded (by name), one unseeded demo case as about every `every`-th."""
    dev = [c for c in dev_stream(root) if c.name not in seeded]
    demo = [c for c in _cases(root, "demo") if c.name not in seeded]
    return interleave(dev, demo, every)


def message_bytes(case: Path) -> bytes:
    """The case's email as an .eml: the header lines at the top of email.txt become headers, the
    rest is the body, and attachment.pdf or .png is attached."""
    rows = case.joinpath("email.txt").read_text(encoding="utf-8").splitlines()
    message = EmailMessage()
    count = 0
    while count < len(rows) and (found := _HEADER.match(rows[count])):
        message[found[1]] = found[2]
        count += 1
    message.set_content("\n".join(rows[count:]).strip("\n") + "\n")
    for ext, (kind, sub) in _ATTACHMENTS.items():
        if (case / f"attachment{ext}").is_file():
            content = (case / f"attachment{ext}").read_bytes()
            message.add_attachment(content, maintype=kind, subtype=sub, filename=f"attachment{ext}")
    return message.as_bytes()


def _order_of(case: Path) -> str | None:
    po = case / "po.json"
    return str(json.loads(po.read_text())["po_number"]) if po.is_file() else None


class Feed:
    """Delivers one message per tick while running; replies to queries come first when due."""

    def __init__(self, store: Store, cfg: Config, pool: list[Path], *, running: bool) -> None:
        self.store, self.cfg, self.pool = store, cfg, pool
        self.inbox = Path(cfg.autonomy.mailbox_dir) / "inbox"
        self.running = running
        self._lock = threading.Lock()
        self.restart()

    def restart(self) -> None:
        """Start the pool from the beginning (after a reset)."""
        with self._lock:
            self.pending = deque(self.pool)
            self.replies: list[tuple[int, Path]] = []  # (tick it is due, case)
            self.delivered = 0

    def start(self, stop: threading.Event) -> None:
        """Tick every `feed.interval_s` on its own thread."""
        run_every(self.cfg.feed.interval_s, self.tick, stop)

    def supplier_asked(self, po_number: str) -> None:
        """The agent asked a supplier about an order: its next message for that order replies."""
        with self._lock:
            reply = next((c for c in self.pending if _order_of(c) == po_number), None)
            if reply is None:
                return
            self.pending.remove(reply)
            self.replies.append((self.delivered + self.cfg.feed.reply_after, reply))

    def tick(self) -> Path | None:
        """Deliver the next message, unless paused or the readers are still busy."""
        if not self.running or len(self.store.ids("processing")) >= self.cfg.app.workers:
            return None
        return self.deliver_next()

    def deliver_next(self) -> Path | None:
        """Write the next message not yet in the mailbox; None when the pool is used up."""
        while (case := self._next_case()) is not None:
            content = message_bytes(case)
            digest = content_hash(read_upload([Upload("m.eml", content)], ""))
            if self.store.message_seen(digest):
                continue  # delivered before this server started
            self.inbox.mkdir(parents=True, exist_ok=True)
            part = self.inbox / f".{digest[:12]}.eml.part"
            part.write_bytes(content)
            target = self.inbox / f"mail-{digest[:12]}.eml"  # no case id: the name is shown
            os.replace(part, target)  # the mailbox never sees half a message
            return target
        return None

    def _next_case(self) -> Path | None:
        with self._lock:
            due = next((r for r in self.replies if r[0] <= self.delivered), None)
            if due is not None:
                self.replies.remove(due)
            elif self.pending:
                due = (0, self.pending.popleft())
            if due is None:
                return None
            self.delivered += 1
            return due[1]
