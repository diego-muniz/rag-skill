from __future__ import annotations

import re
import unicodedata


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z0-9]+", "-", text.lower())
    return text.strip("-")


def path_slug(path: str) -> str:
    cleaned = re.sub(r"[{}]", "", path)
    return slugify(cleaned.replace("/", "-").replace("_", "-"))


# Filesystems cap a single name at 255 bytes. Leave room for the method prefix, the
# extension, and the suffixes ensure_unique appends to break collisions.
MAX_STEM = 100


def clamp_stem(stem: str) -> str:
    """Shorten a filename stem to something every filesystem accepts.

    Mercado Livre's titles run past 255 characters, which is not a valid filename
    anywhere — the build died with "File name too long" partway through writing.
    """
    if len(stem) <= MAX_STEM:
        return stem
    return stem[:MAX_STEM].rstrip("-")


def endpoint_filename(method: str, path: str, version_suffix: str | None = None) -> str:
    suffix = f"--{version_suffix}" if version_suffix else ""
    return f"{method.upper()}-{clamp_stem(path_slug(path))}{suffix}.md"


_YAML_AMBIGUOUS = {"true", "false", "yes", "no", "on", "off", "null", "~", ""}


def _fm_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    s = str(value)
    needs_quoting = (
        re.search(r"[:#\[\]{}'\"\\]|[\n\r\t]|^\s|\s$|^/", s)
        or s.lower() in _YAML_AMBIGUOUS
        or re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", s)
    )
    if needs_quoting:
        # Newlines must be escaped, not emitted raw: OpenAI's spec has multi-line
        # operation summaries, and a raw newline ends the field — silently swallowing
        # every key written after it, sourceUrl included.
        escaped = (s.replace("\\", "\\\\").replace('"', '\\"')
                   .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t"))
        return '"' + escaped + '"'
    return s


def front_matter(fields: dict) -> str:
    lines = [f"{k}: {_fm_value(v)}" for k, v in fields.items()]
    return "---\n" + "\n".join(lines) + "\n---\n"


def set_front_matter_field(text: str, key: str, value: str, first: bool = False) -> str:
    m = re.match(r"^---\n(.*?)\n---(\n|$)", text, re.S)
    if not m:
        return front_matter({key: value}) + text
    block = m.group(1)
    line = f"{key}: {_fm_value(value)}"
    pattern = re.compile(rf"^{re.escape(key)}:.*$", re.M)
    if pattern.search(block):
        block = pattern.sub(line, block)
    elif first:
        block = line + "\n" + block
    else:
        block = block + "\n" + line
    return f"---\n{block}\n---\n" + text[m.end():]  # normalizes trailing newline after ---
