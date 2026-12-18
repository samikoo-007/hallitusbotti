"""External source URL registry for RAG citations."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.config import settings
from src.rag import RetrievedChunk


@dataclass(frozen=True)
class SourceLink:
    source_file: str
    title: str
    url: str
    chapter: str
    score: float
    source_type: str
    section: str = ""

    @property
    def label(self) -> str:
        if self.source_type == "law" and self.section:
            return f"{self.title}, {self.section}"
        return self.title

    @property
    def href(self) -> str:
        return self.url

    def to_dict(self) -> dict[str, str | float]:
        return {
            "source_file": self.source_file,
            "title": self.title,
            "url": self.href,
            "chapter": self.chapter,
            "label": self.label,
            "score": round(self.score, 4),
            "source_type": self.source_type,
        }


class SourceRegistry:
    def __init__(
        self,
        guide_path: Path | None = None,
        law_path: Path | None = None,
    ) -> None:
        self.guide_path = guide_path or settings.sources_registry_path
        self.law_path = law_path or settings.law_registry_path
        self._guide_entries: dict[str, dict[str, Any]] = {}
        self._law_entries: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        self._guide_entries = self._read_registry(self.guide_path)
        self._law_entries = self._read_registry(self.law_path)

    @staticmethod
    def _read_registry(path: Path) -> dict[str, dict[str, Any]]:
        if not path.is_file():
            return {}
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {
            key: value
            for key, value in raw.items()
            if not key.startswith("_") and isinstance(value, dict)
        }

    @staticmethod
    def _is_linkable(entry: dict[str, Any]) -> bool:
        linkable = entry.get("linkable", True)
        if isinstance(linkable, bool):
            return linkable
        if isinstance(linkable, str):
            return linkable.strip().lower() not in {"false", "0", "no", "off"}
        return bool(linkable)

    def _entry_for(self, source_file: str) -> tuple[dict[str, Any], str]:
        if source_file in self._law_entries:
            return self._law_entries[source_file], "law"
        return self._guide_entries.get(source_file, {}), "guide"

    def is_internal(self, source_file: str) -> bool:
        """Sisäinen lähde: linkable: false tai kokonaan lähdeluettelon ulkopuolella (omat aineistot).

        Näitä ei lähetetä pilvimallille. Julkiseksi lähde merkitään lisäämällä se luetteloon.
        """
        if source_file not in self._guide_entries and source_file not in self._law_entries:
            return True
        entry, _ = self._entry_for(source_file)
        return not self._is_linkable(entry)

    def resolve(self, source_file: str) -> tuple[str, str, str]:
        entry, source_type = self._entry_for(source_file)
        title = entry.get("title") or Path(source_file).stem.replace("_", " ")
        if not self._is_linkable(entry):
            return title, "", source_type
        url = entry.get("url", "")
        if not isinstance(url, str):
            return title, "", source_type
        return title, url.strip(), source_type

    def build_links(self, chunks: list[RetrievedChunk]) -> list[SourceLink]:
        best_by_source: dict[str, SourceLink] = {}

        for chunk in chunks:
            title, registry_url, registry_type = self.resolve(chunk.source_file)
            source_type = chunk.source_type or registry_type

            if source_type == "law":
                url = chunk.finlex_section_url or registry_url
            else:
                url = registry_url

            if not url:
                continue

            section = chunk.section if source_type == "law" else ""
            candidate = SourceLink(
                source_file=chunk.source_file,
                title=title,
                url=url,
                chapter=chunk.chapter,
                score=chunk.score,
                source_type=source_type,
                section=section,
            )
            existing = best_by_source.get(chunk.source_file)
            if existing is None or candidate.score > existing.score:
                best_by_source[chunk.source_file] = candidate

        return sorted(best_by_source.values(), key=lambda item: item.score, reverse=True)

    def to_event_items(self, chunks: list[RetrievedChunk]) -> list[dict[str, str | float]]:
        return [link.to_dict() for link in self.build_links(chunks)]
