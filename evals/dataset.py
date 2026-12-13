import hashlib
import json
from pathlib import Path

DATASET = Path(__file__).resolve().parents[1] / "public/evaluation/cases.json"
LABELS = ("positive", "negative", "neutral")


def load_cases(path=DATASET):
    data = json.loads(path.read_text())
    seen = set()
    for case in data["cases"]:
        if case["id"] in seen or not case["states"] or len(set(case["states"])) != len(case["states"]):
            raise ValueError("Case IDs and state lists must be nonempty and unique")
        if set(case["states"]) != set(case["expected"]) or any(v not in LABELS for v in case["expected"].values()):
            raise ValueError("Every state needs exactly one reference impact label")
        seen.add(case["id"])
    return data["cases"]


def dataset_hash():
    return hashlib.sha256(DATASET.read_bytes()).hexdigest()
