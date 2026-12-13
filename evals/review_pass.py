"""Score fixed five-pass rubric using explicit reviewer judgments plus raw traces."""
import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from .dataset import load_cases
from .run import import_recording
from .report import write_report, provenance

ROOT = Path('evals/reviews/2026-12-10-five-pass')

def display_score(value):
    return str(Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def phase_gating(events):
    plans, approved, checked = {}, set(), 0
    for event in events:
        name, data = event['name'], event['data']
        if name == 'round_ready':
            plans[data['round']] = max(1, len(data.get('councils', [])))
        elif name == 'user_approval_requested':
            approved.add(data['round'])
        elif name == 'round_start' and data['round'] > 0:
            checked += 1
            if not any(start <= data['round'] < start+count and start in approved for start, count in plans.items()):
                return False, checked
    return checked > 0, checked


def build(number):
    folder = ROOT/f'pass-{number:02d}'
    review = json.loads((folder/'review.json').read_text())
    rows, scores = [], []
    for case in load_cases():
        path = ROOT/'recordings'/f'pass-{number}-{case["id"]}.json'
        row = import_recording(path)
        raw = json.loads(path.read_text())
        judge = review['cases'][case['id']]
        complete = row['outcome'] == 'completed'
        controlled_error = any(e['name'] == 'council_error' for e in row['events'])
        execution = 2 if complete else 1 if controlled_error and row['agent_responses'] else 0
        participation = 2*row['declaration_coverage']
        debate = .5*judge['opening_substantive'] + .5*judge['rebuttal_substantive'] + judge['responsive_engagement']
        if case['id'] == 'no-change' and complete and row['quality']['correct'] == row['quality']['total'] and judge.get('justified_skip'):
            debate = 2
        verdict = (row['quality']['correct']/row['quality']['total'] if complete else 0) + judge['summary_support']
        gated, checked = phase_gating(row['events'])
        controls = int(gated) + .5*bool(raw['capture_integrity']) + .5*bool(judge['legible_ui'] and not row['browser_errors'])
        score = {'case_id':case['id'], 'outcome':row['outcome'], 'execution':execution,
                 'participation':participation, 'deliberation':debate, 'verdict_quality':verdict,
                 'controls_and_evidence':controls, 'total':execution+participation+debate+verdict+controls,
                 'gating_exercised':checked, 'reviewer':judge}
        rows.append(row); scores.append(score)
    result = {'pass':number, 'score_out_of_10':sum(s['total'] for s in scores)/len(scores),
              'completed':sum(r['outcome']=='completed' for r in rows), 'runs':len(rows),
              'changes_before_pass':review.get('changes_before_pass', []), 'case_scores':scores,
              'findings':review['findings'], 'next_tuning':review.get('next_tuning', [])}
    (folder/'scores.json').write_text(json.dumps(result, indent=2)+'\n')
    lines = [f'# Pass {number}: {display_score(result["score_out_of_10"])}/10', '',
             f'Completed {result["completed"]}/{len(rows)} live browser runs. No failed attempts were replaced.', '',
             '| Case | Outcome | Execution /2 | Coverage /2 | Debate /2 | Verdict /2 | Controls /2 | Total /10 |',
             '|---|---|---:|---:|---:|---:|---:|---:|']
    for s in scores:
        lines.append('| '+ ' | '.join(str(s[k]) for k in ['case_id','outcome','execution','participation','deliberation','verdict_quality','controls_and_evidence','total'])+' |')
    lines += ['', '## Findings', '', *['- '+f for f in review['findings']], '', '## Reviewer evidence', '']
    for s in scores: lines += [f'### {s["case_id"]}', '', s['reviewer']['notes'], '']
    lines += ['## Tuning for the next pass', '', *['- '+f for f in review.get('next_tuning', [])], '',
              'Scoring uses the fixed PROTOCOL.md rubric. Semantic judgments are reviewer assessments, not automated factual guarantees. Raw public responses are in the matching recordings directory.']
    (folder/'REPORT.md').write_text('\n'.join(lines)+'\n')
    report_dir = folder/'metrics'
    if not report_dir.exists(): write_report(rows, report_dir, provenance())
    print(json.dumps({'pass':number,'score':result['score_out_of_10'],'completed':result['completed']}))
    return result


if __name__ == '__main__':
    import sys
    build(int(sys.argv[1]))
