"""Load measure-specific Markdown knowledge from the configured knowledge directory."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from flask import current_app, has_app_context

from analytics.health_profile import TG_HDL_RATIO
from config import DEFAULT_KNOWLEDGE_DIR


@dataclass(frozen=True)
class KnowledgeDocument:
    label: str
    path: str
    content: str


@dataclass(frozen=True)
class KnowledgeLoadResult:
    available: bool
    documents: tuple[KnowledgeDocument, ...] = ()
    missing_paths: tuple[str, ...] = ()
    message: str | None = None


# Paths are deliberately allowlisted here; caller-supplied IDs never become paths.
MEASURE_KNOWLEDGE: dict[str, tuple[tuple[str, str], ...]] = {
    TG_HDL_RATIO: (
        ("Paired comparison", "methods/paired-comparison.md"),
        ("Longitudinal change", "interpretation/longitudinal-change.md"),
        ("Claim boundaries", "reporting/claim-boundaries.md"),
        ("TG/HDL-C ratio", "indicators/tg-hdl-ratio.md"),
    ),
}


def _knowledge_root(knowledge_dir: str | Path | None = None) -> Path:
    if knowledge_dir is not None:
        root = Path(knowledge_dir).expanduser()
    elif has_app_context():
        root = Path(current_app.config.get("KNOWLEDGE_DIR", DEFAULT_KNOWLEDGE_DIR)).expanduser()
    else:
        root = DEFAULT_KNOWLEDGE_DIR
    if not root.is_absolute():
        root = DEFAULT_KNOWLEDGE_DIR.parent / root
    return root.resolve()


def load_measure_knowledge(
    measure_id: str,
    *,
    knowledge_dir: str | Path | None = None,
) -> KnowledgeLoadResult:
    """Return the allowlisted Markdown documents relevant to a measure ID."""
    documents = MEASURE_KNOWLEDGE.get(measure_id)
    if documents is None:
        return KnowledgeLoadResult(
            available=False,
            message=f"No knowledge documents are mapped for measure ID {measure_id!r}.",
        )

    root = _knowledge_root(knowledge_dir)
    loaded: list[KnowledgeDocument] = []
    missing: list[str] = []
    for label, relative_path in documents:
        path = root / relative_path
        try:
            content = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            missing.append(str(path))
            continue
        except OSError as error:
            missing.append(f"{path} (unreadable: {error})")
            continue
        loaded.append(KnowledgeDocument(label=label, path=relative_path, content=content))

    return KnowledgeLoadResult(
        available=not missing,
        documents=tuple(loaded),
        missing_paths=tuple(missing),
        message=("Required knowledge documents are missing or unreadable." if missing else None),
    )
