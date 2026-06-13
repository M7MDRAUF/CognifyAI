"""Upload validation and filename sanitization (SDD section 18).

Content signatures are checked with stdlib only: PDF by magic bytes,
DOCX/XLSX by ZIP structure, and text formats by UTF-8 decodability,
so a renamed binary cannot masquerade as a supported document.
"""

import io
import re
import zipfile
from dataclasses import dataclass

from app.core.errors import FileTooLargeError, InvalidFileTypeError

ALLOWED_EXTENSIONS = frozenset({"pdf", "txt", "md", "docx", "csv", "xlsx"})

_ALLOWED_MIME_BY_EXTENSION: dict[str, frozenset[str]] = {
    "pdf": frozenset({"application/pdf"}),
    "txt": frozenset({"text/plain"}),
    "md": frozenset({"text/markdown", "text/plain", "text/x-markdown"}),
    "docx": frozenset({"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}),
    "csv": frozenset({"text/csv", "application/csv", "application/vnd.ms-excel"}),
    "xlsx": frozenset({"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}),
}

_WINDOWS_RESERVED_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)

_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]+")
_MAX_BASENAME_LENGTH = 80


@dataclass(frozen=True)
class ValidatedUpload:
    extension: str
    sanitized_filename: str


def sanitize_filename(original_filename: str) -> str:
    """Return a safe basename: no path segments, no control or special chars."""
    # Take only the final path component regardless of separator style.
    basename = re.split(r"[\\/]", original_filename)[-1]
    basename = basename.strip().strip(".")
    stem, dot, extension = basename.rpartition(".")
    if dot == "":
        stem, extension = basename, ""
    stem = _UNSAFE_CHARS.sub("-", stem).strip("-_.")[:_MAX_BASENAME_LENGTH]
    extension = _UNSAFE_CHARS.sub("", extension).lower()[:10]
    if stem == "" or stem.lower() in _WINDOWS_RESERVED_NAMES:
        stem = "file"
    return f"{stem}.{extension}" if extension else stem


def _has_zip_signature(content: bytes) -> bool:
    return content.startswith(b"PK\x03\x04")


def _zip_member_prefixes(content: bytes) -> set[str]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            return {name.split("/")[0] for name in archive.namelist()}
    except zipfile.BadZipFile:
        return set()


def _is_valid_text(content: bytes) -> bool:
    if b"\x00" in content:
        return False
    try:
        content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False
    return True


def _content_matches_extension(extension: str, content: bytes) -> bool:
    if extension == "pdf":
        return content.startswith(b"%PDF-")
    if extension == "docx":
        return _has_zip_signature(content) and "word" in _zip_member_prefixes(content)
    if extension == "xlsx":
        return _has_zip_signature(content) and "xl" in _zip_member_prefixes(content)
    return _is_valid_text(content)


def validate_upload(
    original_filename: str,
    declared_mime_type: str,
    content: bytes,
    *,
    max_file_size_bytes: int,
) -> ValidatedUpload:
    """Validate extension, declared MIME type, size, and content signature."""
    sanitized = sanitize_filename(original_filename)
    _, dot, extension = sanitized.rpartition(".")
    if dot == "" or extension not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise InvalidFileTypeError(
            f"Unsupported file type for '{original_filename}'. Allowed types: {allowed}."
        )
    declared = declared_mime_type.split(";", maxsplit=1)[0].strip().lower()
    if declared not in _ALLOWED_MIME_BY_EXTENSION[extension]:
        raise InvalidFileTypeError(
            f"Declared content type '{declared}' does not match the .{extension} extension."
        )
    if len(content) == 0:
        raise InvalidFileTypeError("Uploaded file is empty.")
    if len(content) > max_file_size_bytes:
        limit_mb = max_file_size_bytes // (1024 * 1024)
        raise FileTooLargeError(f"File exceeds the {limit_mb} MB per-file limit.")
    if not _content_matches_extension(extension, content):
        raise InvalidFileTypeError(f"File content does not look like a valid .{extension} file.")
    return ValidatedUpload(extension=extension, sanitized_filename=sanitized)
