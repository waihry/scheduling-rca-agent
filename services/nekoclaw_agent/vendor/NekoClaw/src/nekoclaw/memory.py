from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .paths import get_data_home


@dataclass(slots=True)
class MemoryEntry:
    id: str
    content: str
    source: str
    path: str | None
    hash: str
    created_at: int

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "content": self.content,
            "source": self.source,
            "path": self.path,
            "hash": self.hash,
            "createdAt": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "MemoryEntry":
        return cls(
            id=str(data["id"]),
            content=str(data["content"]),
            source=str(data["source"]),
            path=str(data["path"]) if data.get("path") else None,
            hash=str(data["hash"]),
            created_at=int(data["createdAt"]),
        )


@dataclass(slots=True)
class MemorySearchResult:
    entry: MemoryEntry
    score: float
    snippet: str


def _extract_query_terms(query: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9\u4e00-\u9fff]+", query.lower())
    return list(dict.fromkeys(tokens))


def _compute_keyword_score(content: str, query_terms: list[str]) -> float:
    if not query_terms:
        return 0.0
    text = content.lower()
    normalized_length = max(len(text), 1)
    matched_terms = 0
    total_tf = 0.0
    for term in query_terms:
        tf = 0
        pos = 0
        while True:
            idx = text.find(term, pos)
            if idx == -1:
                break
            tf += 1
            pos = idx + len(term)
        if tf > 0:
            matched_terms += 1
            k1 = 1.2
            total_tf += tf / (tf + k1)
    if matched_terms == 0:
        return 0.0
    coverage = matched_terms / len(query_terms)
    avg_doc_length = 500
    b = 0.75
    length_penalty = 1 - b + b * (normalized_length / avg_doc_length)
    return (coverage * total_tf) / length_penalty


class MemoryManager:
    def __init__(self, base_dir: str | Path | None = None) -> None:
        if base_dir is None:
            base_dir = get_data_home() / "memory"
        self.base_dir = Path(base_dir)
        self.entries: list[MemoryEntry] = []
        self.loaded = False

    @property
    def index_path(self) -> Path:
        return self.base_dir / "index.json"

    async def load(self) -> None:
        if self.loaded:
            return
        if self.index_path.exists():
            raw = json.loads(self.index_path.read_text(encoding="utf-8"))
            self.entries = [MemoryEntry.from_dict(item) for item in raw]
        else:
            self.entries = []
        self.loaded = True

    async def _save(self) -> None:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(
            json.dumps([entry.to_dict() for entry in self.entries], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _hash_content(self, content: str) -> str:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]

    async def add(self, content: str, source: str = "memory", file_path: str | None = None) -> str:
        await self.load()
        hash_value = self._hash_content(content)
        memory_id = f"mem_{hash_value}"
        for idx, entry in enumerate(self.entries):
            if entry.hash == hash_value:
                self.entries[idx] = MemoryEntry(
                    id=entry.id,
                    content=content,
                    source=source,
                    path=file_path,
                    hash=hash_value,
                    created_at=entry.created_at,
                )
                await self._save()
                return entry.id

        created_at = max((entry.created_at for entry in self.entries), default=0) + 1
        entry = MemoryEntry(
            id=memory_id,
            content=content,
            source=source,
            path=file_path,
            hash=hash_value,
            created_at=created_at,
        )
        self.entries.append(entry)
        await self._save()
        return entry.id

    async def search(self, query: str, limit: int = 5) -> list[MemorySearchResult]:
        await self.load()
        query_terms = _extract_query_terms(query)
        if not query_terms:
            return []
        scored: list[MemorySearchResult] = []
        for entry in self.entries:
            score = _compute_keyword_score(entry.content, query_terms)
            if score > 0:
                scored.append(MemorySearchResult(entry=entry, score=score, snippet=entry.content[:200]))
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:limit]

    async def get_by_id(self, memory_id: str) -> MemoryEntry | None:
        await self.load()
        for entry in self.entries:
            if entry.id == memory_id:
                return entry
        return None

    async def sync_from_files(self) -> int:
        await self.load()
        mem_dir = self.base_dir / "files"
        if not mem_dir.exists():
            return 0
        synced = 0
        for file_path in sorted(mem_dir.glob("*.md")):
            content = file_path.read_text(encoding="utf-8")
            hash_value = self._hash_content(content)
            existing = next((entry for entry in self.entries if entry.path == str(file_path)), None)
            if existing and existing.hash == hash_value:
                continue
            await self.add(content, "memory", str(file_path))
            synced += 1
        return synced

    async def get_all(self) -> list[MemoryEntry]:
        await self.load()
        return list(self.entries)

    async def clear(self) -> None:
        self.entries = []
        self.loaded = True
        await self._save()
