# Knowledge Notes

This folder contains editable Markdown guidance used by the Health Dynamics app.

## Purpose

- Provide short, knowledge-grounded notes for executive briefing pages.
- Keep interpretation content local, transparent, and easy to revise.
- Avoid dependency on external vector databases or language model APIs.

## Current Design

- `ncd_guidance.md` stores short sections keyed by topic.
- `reporting/executive-narrative-protocol.md` versions the evidence and writing rules for the executive perspective.
- `analytics/knowledge_retrieval.py` uses simple keyword matching to retrieve relevant sections.

## Authoring Style

- Phrase content as population-health education and management attention.
- Do not write diagnosis or treatment instructions.
- Keep sections short and operational.
- Use Markdown headings so retrieval can map topic names to guidance snippets.
