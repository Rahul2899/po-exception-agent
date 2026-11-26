"""Uploaded files to the case folder the pipeline reads. Uploads are data: parsed, never run.

Accepts PDF, PNG/JPG (read by OCR), plain-text email (.txt) and saved email (.eml: the body
text plus its first PDF or image attachment). The file type is checked by name and content.
"""

import email
import email.policy
import hashlib
import json
import re
from datetime import date
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import NamedTuple

ATTACHMENT_MAGIC = {
    ".pdf": b"%PDF",
    ".png": b"\x89PNG",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
}
TEXT_TYPES = (".txt", ".eml")
ALLOWED = (*ATTACHMENT_MAGIC, *TEXT_TYPES)
_MIME_EXT = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg"}
_SAFE = re.compile(r"[^A-Za-z0-9._ -]+")
_TAG = re.compile(r"<[^>]+>")
_DATE = re.compile(r"^(?:date|datum):\s*(.+)$", re.IGNORECASE | re.M)


class IntakeError(ValueError):
    """An upload we refuse; `status` is the HTTP status, the message is plain."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class Upload(NamedTuple):
    name: str
    content: bytes


class Intake(NamedTuple):
    """What one upload becomes: email text, the attachment the pipeline reads, the files kept."""

    email_text: str
    attachment: Upload | None
    files: list[Upload]  # originals (and an attachment taken out of an .eml)
    ignored: list[str]  # further attachments: only the first is read


def safe_name(name: str) -> str:
    """A file name that is safe on disk: no folders, no odd characters, not empty."""
    cleaned = _SAFE.sub("_", Path(name).name).strip(" .")[:100]
    return cleaned or "file"


def _text(content: bytes) -> str:
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def _check(upload: Upload) -> str:
    """The file's extension, after checking that the content is what the name says."""
    ext = Path(upload.name).suffix.lower()
    if ext not in ALLOWED:
        raise IntakeError(415, f"{upload.name}: only PDF, PNG, JPG, TXT and EML files can be read.")
    magic = ATTACHMENT_MAGIC.get(ext)
    if magic and not upload.content.startswith(magic):
        raise IntakeError(415, f"{upload.name} is not a valid {ext[1:].upper()} file.")
    return ext


def _eml_body(message: EmailMessage) -> str:
    part = message.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    body = str(part.get_content())
    return _TAG.sub(" ", body) if part.get_content_type() == "text/html" else body


def parse_eml(content: bytes) -> tuple[str, list[Upload]]:
    """The email as text (headers and body) and its PDF or image attachments."""
    message = email.message_from_bytes(content, policy=email.policy.default)
    if not isinstance(message, EmailMessage):
        raise IntakeError(400, "The .eml file could not be read as an email.")
    head = [
        f"{name}: {message[name]}" for name in ("From", "To", "Subject", "Date") if message[name]
    ]
    attachments = []
    for part in message.iter_attachments():
        ext = _MIME_EXT.get(part.get_content_type())
        if ext and isinstance(payload := part.get_content(), bytes):
            name = part.get_filename() or "attachment"
            name = name if name.lower().endswith(ext) else f"{name}{ext}"
            attachments.append(Upload(name, payload))
    return "\n".join(head) + "\n\n" + _eml_body(message), attachments


def read_upload(uploads: list[Upload], email_text: str) -> Intake:
    """Sort an upload into email text and one attachment; refuse what cannot be read."""
    texts = [email_text.strip()] if email_text.strip() else []
    candidates: list[Upload] = []
    kept: list[Upload] = []
    for upload in uploads:
        ext = _check(upload)
        kept.append(upload)
        if ext == ".eml":
            text, inner = parse_eml(upload.content)
            texts.append(text)
            candidates += [c for c in inner if _check(c)]
        elif ext == ".txt":
            texts.append(_text(upload.content))
        else:
            candidates.append(upload)
    if not texts and not candidates:
        raise IntakeError(400, "Upload a file or paste the email text.")
    attachment = candidates[0] if candidates else None
    if attachment and attachment not in kept:
        kept.append(attachment)
    ignored = [c.name for c in candidates[1:]]
    return Intake("\n\n".join(texts), attachment, kept, ignored)


def content_hash(intake: Intake) -> str:
    """sha256 of what is read (email text and attachment): the same message gives the same hash,
    however it was wrapped."""
    digest = hashlib.sha256(intake.email_text.encode())
    digest.update(intake.attachment.content if intake.attachment else b"")
    return digest.hexdigest()


def email_date(email_text: str) -> date | None:
    """The day in the email's Date header (when the supplier sent it); None if there is none."""
    found = _DATE.search(email_text)
    if found is None:
        return None
    try:
        return parsedate_to_datetime(found[1].strip()).date()
    except (TypeError, ValueError):
        return None


def write_case(intake: Intake, doc_dir: Path, received: date) -> tuple[Path, Path | None]:
    """Write the originals and the case folder; returns (case folder, main file).

    The case folder is named after the content, so the same document gives the same model
    request and comes back from the model cache.
    """
    attachment = intake.attachment
    case_dir = doc_dir / f"upload-{content_hash(intake)[:12]}"
    case_dir.mkdir(parents=True)
    (case_dir / "email.txt").write_text(intake.email_text, encoding="utf-8")
    (case_dir / "meta.json").write_text(json.dumps({"received_on": received.isoformat()}))
    files = doc_dir / "files"
    files.mkdir()
    saved = {}
    for n, upload in enumerate(intake.files):
        path = files / safe_name(upload.name)
        if path.exists():
            path = files / f"{n}-{path.name}"
        path.write_bytes(upload.content)
        saved[upload] = path
    if attachment is None:
        return case_dir, saved[intake.files[0]] if intake.files else None
    ext = Path(attachment.name).suffix.lower()
    (case_dir / f"attachment{ext}").write_bytes(attachment.content)
    return case_dir, saved[attachment]
