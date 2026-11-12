"""Shared section parsing for executive brief generation and display."""
import re


def parse_brief_sections(summary_text: str) -> dict:
    sections = {
        "headline": "",
        "executive_summary": "",
        "why_it_matters": "",
        "suggested_next_exploration": [],
    }
    current_key: str | None = None
    buffers: dict[str, list[str]] = {
        "headline": [],
        "executive_summary": [],
        "why_it_matters": [],
        "suggested_next_exploration": [],
    }

    heading_aliases = {
        "headline": ("Headline", "หัวข้อ", "พาดหัว"),
        "executive_summary": ("Executive Summary", "สรุปผู้บริหาร", "บทสรุปผู้บริหาร"),
        "why_it_matters": ("Why It Matters", "เหตุใดจึงสำคัญ", "ความสำคัญ"),
        "suggested_next_exploration": (
            "Suggested Next Exploration",
            "การสำรวจต่อไปที่แนะนำ",
            "ข้อเสนอแนะสำหรับการสำรวจต่อไป",
        ),
    }

    for raw_line in summary_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        heading_line = line.replace("**", "").replace("__", "").strip()
        heading_line = re.sub(r"^#{1,6}\s*", "", heading_line)
        heading_line = re.sub(r"^(?:[-*•]\s+|[0-9๐-๙]+[.)]\s*)", "", heading_line).strip()
        matched_heading = False
        for section_key, aliases in heading_aliases.items():
            alias_pattern = "|".join(re.escape(alias) for alias in aliases)
            match = re.match(rf"^(?:{alias_pattern})(?=\s|[:：-]|$)\s*[:：-]?\s*(.*)$", heading_line, flags=re.IGNORECASE)
            if match is None:
                continue
            current_key = section_key
            inline_content = match.group(1).strip()
            if inline_content:
                buffers[current_key].append(inline_content)
            matched_heading = True
            break
        if matched_heading:
            continue
        if current_key == "suggested_next_exploration":
            buffers[current_key].append(line.removeprefix("-").strip())
        elif current_key is not None:
            buffers[current_key].append(line)

    sections["headline"] = "\n".join(buffers["headline"]).strip()
    sections["executive_summary"] = "\n".join(buffers["executive_summary"]).strip()
    sections["why_it_matters"] = "\n".join(buffers["why_it_matters"]).strip()
    sections["suggested_next_exploration"] = [item for item in buffers["suggested_next_exploration"] if item]
    return sections


def missing_brief_sections(summary_text: str) -> list[str]:
    return [key for key, value in parse_brief_sections(summary_text).items() if not value]
