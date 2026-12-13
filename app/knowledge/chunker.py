"""Section-aware Markdown chunker for state knowledge dossiers."""
import re
from pathlib import Path
from typing import List, Dict

STATES_DIR = Path(__file__).resolve().parent / "states"

SLUG_TO_STATE = {
    "tamil_nadu": "Tamil Nadu",
    "delhi": "Delhi",
    "kerala": "Kerala",
    "assam": "Assam",
    "punjab": "Punjab",
    "karnataka": "Karnataka",
    "maharashtra": "Maharashtra",
    "uttar_pradesh": "Uttar Pradesh",
    "west_bengal": "West Bengal",
    "gujarat": "Gujarat",
}


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def load_state_chunks(states_dir: Path = STATES_DIR) -> List[Dict[str, str]]:
    chunks: List[Dict[str, str]] = []
    if not states_dir.exists():
        return chunks

    for md_path in sorted(states_dir.glob("*.md")):
        slug = md_path.stem.lower()
        state_name = SLUG_TO_STATE.get(slug) or md_path.stem.replace("_", " ").title()
        raw = md_path.read_text(encoding="utf-8")
        parts = re.split(r"(?m)^##\s+(.+?)\s*$", raw)
        # parts[0] is title preamble; then pairs of (section_title, section_body)
        for i in range(1, len(parts) - 1, 2):
            section = parts[i].strip()
            body = re.sub(r"\s+", " ", parts[i + 1]).strip()
            if not section or not body:
                continue
            chunks.append({
                "id": f"{slug}__{_slugify(section)}",
                "state": state_name,
                "section": section,
                "source": f"app/knowledge/states/{md_path.name}",
                "text": f"{state_name} — {section}: {body}",
            })
    return chunks
