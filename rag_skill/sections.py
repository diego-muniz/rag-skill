from __future__ import annotations

import re

from pydantic import BaseModel

from rag_skill.textutil import slugify

_PAGE_RE = re.compile(r"^<!-- page:(\d+) -->$")
_H_RE = re.compile(r"^(#{1,2})\s+(.+)$")


class MdSection(BaseModel):
    title: str
    level: int
    section: str
    content: str
    page_start: int | None = None


def split_markdown_sections(md: str) -> list[MdSection]:
    sections: list[MdSection] = []
    current: MdSection | None = None
    current_h1_slug = "root"
    preamble: list[str] = []
    pending_page: int | None = None

    def close() -> None:
        nonlocal current
        if current is not None:
            current.content = current.content.strip() + "\n"
            sections.append(current)
            current = None

    for line in md.splitlines():
        page_m = _PAGE_RE.match(line.strip())
        if page_m:
            pending_page = int(page_m.group(1))
            continue
        h_m = _H_RE.match(line)
        if h_m:
            close()
            level = len(h_m.group(1))
            title = h_m.group(2).strip()
            if level == 1:
                current_h1_slug = slugify(title) or "root"
            current = MdSection(title=title, level=level, section=current_h1_slug,
                                content=line + "\n", page_start=pending_page)
            pending_page = None
            continue
        if current is not None:
            current.content += line + "\n"
        else:
            preamble.append(line)
    close()

    pre_text = "\n".join(preamble).strip()
    if len(pre_text) >= 200:
        sections.insert(0, MdSection(title="Overview", level=1, section="overview",
                                     content="# Overview\n\n" + pre_text + "\n"))
    return sections
