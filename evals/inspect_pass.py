"""Print compact transcripts, verdicts, and moderator actions for an eval pass."""
import json
import sys
from pathlib import Path


def inspect_pass(pass_name: str):
    traces_dir = Path("evals") / "results" / pass_name / "traces"
    for p in sorted(traces_dir.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        m = d["metrics"]
        print("=" * 88)
        print(
            f"CASE: {d['case']['id']} | latency={d['latency_sec']}s | auto={m['auto_score_10']}/10 | "
            f"acc={m['impact_accuracy']:.2f} | f1={m['macro_f1']:.2f} | phases={m['phases_completed']} | "
            f"short_verdict={m['short_verdict_achieved']}"
        )
        print("EXPECTED:", d["case"]["expected"])
        print("VERDICT:", json.dumps(d["verdict"], ensure_ascii=False))
        for e in d["transcript"]:
            print(f"  [{e.get('kind')}] {e.get('state')}: {e.get('message')}")


if __name__ == "__main__":
    inspect_pass(sys.argv[1])
