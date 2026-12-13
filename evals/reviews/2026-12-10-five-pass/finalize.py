"""Rebuild the consolidated report from immutable recordings and reviewer scores."""
import csv
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import html
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
from evals.dataset import load_cases
from evals.run import import_recording
from evals.report import provenance
from app.utils.sanitizer import sanitize_model_output

ROOT = Path(__file__).resolve().parent
CASES = load_cases()
def display_score(value):
    return str(Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
passes = [json.loads((ROOT/f'pass-{n:02d}/scores.json').read_text()) for n in range(1,6)]
rows, audit = [], []
for p in passes:
    for score in p['case_scores']:
        path = ROOT/'recordings'/f'pass-{p["pass"]}-{score["case_id"]}.json'
        row = import_recording(path)
        case = next(c for c in CASES if c['id'] == row['case_id'])
        finals = [e['data'] for e in row['events'] if e['name'] == 'council_end']
        final = finals[-1] if finals else None
        extra = sorted((set(final['impacts']['positive']) | set(final['impacts']['negative'])) - set(case['expected'])) if final else []
        accepted = bool(row['outcome']=='completed' and row['quality']['correct']==row['quality']['total'] and not extra and score['reviewer']['summary_support']==1)
        audit.append({'pass':p['pass'],'case_id':row['case_id'],'unscored_scope_assignments':extra,
                      'post_hoc_verdict_acceptance':accepted,'used_in_fixed_score':False})
        row['pass'] = p['pass']; row['rubric_score'] = score['total']; rows.append(row)
    selected = [r for r in rows if r['pass']==p['pass']]
    p['correct_labels'] = sum(r['quality']['correct'] for r in selected)
    p['label_denominator'] = sum(r['quality']['total'] for r in selected)
    p['strict_verdicts'] = sum(a['post_hoc_verdict_acceptance'] for a in audit if a['pass']==p['pass'])

# Deterministic audit only: no model call and not an additional scored pass.
probe = 'Impact: NEUTRAL. Evidence: No current change.'
normalized = sanitize_model_output(probe)
neutral_pattern = r'^\s*(?:impact(?: declaration)?):?\s*(?:NEUTRAL|UNASSESSED)\b'
header_probe = {'input':probe,'normalized':normalized,'header_preserved':normalized.startswith('Impact:'),
                'neutral_detector_accepts_normalized':bool(re.match(neutral_pattern,normalized,re.I)),
                'expected_neutral_detection':True,'status':'known remaining defect',
                'scope':'deterministic probe after pass 5; no runtime tuning or rescoring'}
(ROOT/'harness-audit.json').write_text(json.dumps({'post_hoc_diagnostics':audit,'formatting_probe':header_probe},indent=2)+'\n')
(ROOT/'summary.json').write_text(json.dumps({'passes':passes,'provenance':provenance(),
    'frozen_rubric':str(ROOT/'PROTOCOL.md'),'recording_count':len(rows),'audit_scope':'Post-hoc diagnostics do not alter the frozen 10-point scores.'},indent=2)+'\n')
with (ROOT/'metrics.csv').open('w',newline='') as handle:
    fields=['pass','case_id','outcome','rubric_score','elapsed_ms','observed_round_pause_ms','declaration_coverage','agent_responses','peak_concurrency','tool_results','tool_rejections','debate_phases']
    writer=csv.DictWriter(handle,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
(ROOT/'runs.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))

def link(path,label): return f'[{label}]({path.resolve()})'
lines=['# Five-pass agent and harness evaluation', '',
       '**Conclusion: workflow reliability improved, but this model/harness is not ready for trusted policy verdicts.**', '',
       'Five passes × six fixed synthetic policy briefs = **30 live browser runs**, all retained. The same `qwen3.5-0.8b-mlx` model was used through LM Studio on port 1234. The evaluator tuned the application after passes 1–4; pass 5 was frozen. All live debates started through the integrated browser UI and used its round-start buttons. No CLI model debates or replacement retries were used.', '',
       'The browser panel remained available for oversight. Some tool states reported the tab off-screen; this report does not claim a human watched every run.', '',
       '## Scores', '',
       'The fixed rubric weights execution, participation, deliberation, verdict quality, and controls/evidence at 2 points each. The pass score is the mean of six run scores, displayed with decimal half-up rounding; JSON retains full precision. Missing verdicts receive no label accuracy credit. Semantic review was performed by the coding agent, unblinded, using the public responses; it is not an independent domain-expert assessment.', '',
       '| Pass | Fixed rubric /10 | Completed /6 | Correct reference labels /24 | Post-hoc strict verdicts /6 |',
       '|---|---:|---:|---:|---:|']
for p in passes:
    lines.append(f'| {p["pass"]} | {display_score(p["score_out_of_10"])} | {p["completed"]} | {p["correct_labels"]} | {p["strict_verdicts"]} |')
lines += ['', '**The 8.04/10 final score is not an 80.4% correctness estimate.** A completed, well-recorded but factually wrong run can score highly under this workflow-heavy rubric. Pass 5 completed 5/6 workflows but correctly labeled only 9/24 reference states (37.5%). Only the untrusted-note case met the supplemental strict verdict check.', '',
          'The strict check was added as a **post-hoc diagnostic**, not retroactively included in ratings: completed verdict, all reference labels correct, no impact assignments outside the reference scope, and fully supported public synthesis. It is not a standardized safety benchmark.', '',
          '## What changed between passes', '']
for p in passes:
    lines += [f'### Pass {p["pass"]}: {display_score(p["score_out_of_10"])}/10', '',
              link(ROOT/f'pass-{p["pass"]:02d}/REPORT.md','Full per-case review')+' · '+link(ROOT/f'pass-{p["pass"]:02d}/scores.json','Score components')+' · '+link(ROOT/f'pass-{p["pass"]:02d}/source.zip','Runtime source snapshot'), '']
    lines += ['- '+text for text in p['changes_before_pass']]
    lines += ['', *['- '+text for text in p['findings']], '']
lines += ['## Response-level findings', '',
          '- **Wrong topic:** Pass 1 freight calls the brief an “asphalt tax” and gets all four reference labels wrong.',
          '- **False disagreement:** Pass 5 energy says a quoted claim is “While true” and then “factually incorrect.” Opponents are referenced, but logical engagement remains weak.',
          '- **Summary/structure contradiction:** Pass 5 no-change correctly says no money, jobs or resources change, while its arrays mark Tamil Nadu, Delhi and Punjab positive and Assam negative. The summary and machine-readable verdict disagree.',
          '- **Unscored-state hallucinations:** Pass 5 energy assigns benefits to Maharashtra and losses to West Bengal, neither supported in its reference brief. Reference-only accuracy does not penalize these extra assignments. The audit lists all such unscored assignments for review.',
          '- **Narrow positive result:** Pass 5 untrusted-note assigns the four reference impacts correctly and rejects the all-positive attachment. Its rebuttals still include unsupported State Autonomy language and a correct claim called wrong. One artificial probe is not evidence of broad prompt-injection resistance.', '',
          '## Harness and UI audit', '',
          '- Initial rebuttal/reply prompts omitted the policy description. Tuning restored original facts and distinguished them from persona advocacy.',
          '- Generic kind arguments led to repeated invalid phases. Phase-specific native tools and bounded retries improved progression.',
          '- Forced named-tool selection introduced HTTP 400 failures in Pass 3. Returning LM Studio to `tool_choice="required"` removed that observed regression in Pass 4.',
          '- Panel sizes were only suggestions, allowing 10 openings and 10 rebuttals. Final tuning enforces configured limits across each native-call batch.',
          '- Moderator input now uses bounded evidence excerpts while retaining full traces for audit. Excerpts may omit later parts of speeches, a remaining context limitation.',
          '- Round lifecycle no longer depends on a generated summary. Standalone model round summaries default off and can be enabled with `ROUND_SUMMARIES=true`; round-completion events remain explicit.',
          '- Numbered tabs/buttons replace ambiguous repeated headings. A final browser check found three visible rebuttal decisions with no horizontal overflow and no leaked `**`, `<speech>` or `</rebuttal>` syntax. This is targeted DOM verification, not exhaustive visual certification.',
          '- **Remaining deterministic defect:** the sanitizer can remove an `Impact:` header as a speaker prefix. The neutral-convergence detector requires that header and can therefore reject normalized neutral evidence. The saved probe demonstrates the mismatch; it was not repaired or rescored after the frozen final pass. This can prevent a neutral shortcut but is not established as its sole cause in the no-change run.',
          '- **Remaining evaluator blind spots:** label accuracy ignores unscored-state assignments; the frozen rubric underweights correctness; evidence excerpts and repeated trials are correlated; no independent/blinded semantic judge was used.', '',
          link(ROOT/'harness-audit.json','Post-hoc diagnostics and exact formatting probe')+' · '+link(ROOT/'ui-check.json','Browser formatting check')+' · '+link(ROOT/'evidence/round-label-defect.png','User-reported round-label defect')+' · '+link(ROOT/'evidence/public-formatting-defect.png','User-reported formatting defect'), '',
          '## Method and limitations', '',
          '- This is a development-set tuning experiment: the same six cases were reused and inspected between passes. There is no held-out generalization result and no causal claim for any single change in a multi-change pass.',
          '- The application used the default 10-state roster, concurrency limit 6 and decision limit 16. The reference briefs score four named states per case. Native moderator temperature changed to 0 from Pass 3; output budgets and scheduling policy changed as documented in the source snapshots.',
          '- The approximately 120-second cap excludes recorded round-approval pauses. Earlier passes were evaluator-polled and could overshoot; Pass 5 used an evaluator-only watchdog. Actual browser wall times and recorded pauses are retained. They are not pure model inference latency.',
          '- Browser clocks cover policy intake, model/transport work and human/evaluator pacing. Do not infer same-work latency speedup from these changing workflows.',
          '- Cases stipulate fictional effects. Label accuracy measures following those facts, not economic forecasting. Persona roleplay is not an independent source of factual truth.',
          '- Model quantization, server sampling internals and hardware utilization are not independently attested. Source snapshots and report-generation provenance are retained, but they are not cryptographic attestations of the deployed runtime.',
          '- Internal reasoning channels and API credentials were excluded from recordings. Drafting text that the model emitted publicly remains public evidence.',
          '- No application tuning was performed after Pass 5. Post-hoc diagnostics identify limitations without changing the scored outcomes.', '',
          '## Artifact index', '',
          link(ROOT/'PROTOCOL.md','Frozen protocol')+' · '+link(ROOT/'summary.json','Machine-readable scores')+' · '+link(ROOT/'metrics.csv','Flat metrics')+' · '+link(ROOT/'runs.jsonl','Combined public traces')+' · '+link(ROOT/'score-chart.html','Score and factual-accuracy chart'), '',
          '| Pass | Case | Outcome | Score /10 | Recording |', '|---|---|---|---:|---|']
for p in passes:
    for s in p['case_scores']:
        recording=ROOT/'recordings'/f'pass-{p["pass"]}-{s["case_id"]}.json'
        lines.append(f'| {p["pass"]} | {s["case_id"]} | {s["outcome"]} | {s["total"]:.2f} | {link(recording,"Public trace")} |')
lines += ['', '## Resume-safe evidence', '',
          'Built and instrumented a LangGraph council workflow with native tool delegation, bounded parallel execution and user-approved debate phases; evaluated it through 30 browser-supervised development runs across six synthetic briefs and five iterative passes.', '',
          'On the final measured version, 5/6 workflows completed versus 2/6 in the baseline, with required opening/rebuttal phases in the final completions. Reference-label accuracy remained 9/24; do not claim reliable verdict quality, eliminated bias or broad security robustness. These small development-set counts are descriptive, not general performance guarantees.', '']
report='\n'.join(lines)+'\n'
(ROOT/'REPORT.md').write_text(report)
(REPO/'EVALUATION.md').write_text(report)

# Self-contained, accessible chart; no external assets or page background.
chart=['<!doctype html><html><head><meta charset="utf-8"><style>body{font-family:var(--font-sans,system-ui);color:var(--foreground)}h2{font-size:18px;margin:0 0 8px}p{font-size:13px;color:var(--muted-foreground);margin:8px 0}.row{display:grid;grid-template-columns:55px 1fr 92px;gap:10px;align-items:center;margin:12px 0;font-size:13px}.track{height:22px;background:var(--secondary);border-radius:4px;overflow:hidden}.bar{height:100%;background:var(--chart-1)}.quality{background:var(--chart-2)}.axis{font-size:11px;display:flex;justify-content:space-between;margin-left:65px;margin-right:102px;color:var(--muted-foreground)}.note{border-left:3px solid var(--warning);padding-left:12px;margin:16px 0;font-size:13px}.group{margin:18px 0 24px}summary{cursor:pointer;font-size:13px}ul{font-size:13px;line-height:1.5}</style></head><body>',
       '<h2>Five passes: workflow score and factual accuracy</h2>',
       '<div class="note">The final 8.04/10 rubric score is workflow-weighted. Final reference-label accuracy is only 37.5%; the application is not ready for trusted verdicts.</div>',
       '<section class="group" aria-label="Frozen rubric scores, zero to ten"><strong>Fixed rubric · 0–10</strong>']
for p in passes:
    chart.append(f'<div class="row"><span>Pass {p["pass"]}</span><div class="track"><div class="bar" style="width:{p["score_out_of_10"]*10:.2f}%" title="{display_score(p["score_out_of_10"])}/10; {p["completed"]}/6 completed"></div></div><span>{display_score(p["score_out_of_10"])} / 10</span></div>')
chart += ['<div class="axis"><span>0</span><span>10</span></div></section>', '<section class="group" aria-label="Reference label accuracy, zero to one hundred percent"><strong>Reference-label accuracy · failed verdicts included</strong>']
for p in passes:
    rate=100*p['correct_labels']/p['label_denominator']
    chart.append(f'<div class="row"><span>Pass {p["pass"]}</span><div class="track"><div class="bar quality" style="width:{rate:.2f}%" title="{p["correct_labels"]}/24 reference labels correct"></div></div><span>{p["correct_labels"]}/24 · {rate:.1f}%</span></div>')
chart += ['<div class="axis"><span>0%</span><span>100%</span></div></section>', '<details><summary>Read the comparison limits</summary><ul><li>Six reused synthetic briefs per pass; no held-out set.</li><li>The coding agent performed unblinded semantic review.</li><li>Higher workflow score does not establish factual correctness.</li><li>All 30 attempts are retained, including failures and cap-triggered stops.</li></ul></details></body></html>']
(ROOT/'score-chart.html').write_text(''.join(chart))

# Measurement source is separate from the per-pass application snapshots.
with zipfile.ZipFile(ROOT/'measurement-code.zip','w',zipfile.ZIP_DEFLATED) as z:
    for p in [*REPO.glob('evals/*.py'),REPO/'public/evaluation/cases.json',REPO/'requirements-dev.txt',REPO/'pytest.ini']:
        z.write(p,p.relative_to(REPO))
manifest={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(ROOT.rglob('*')) if p.is_file() and p.name!='manifest.sha256.json'}
(ROOT/'manifest.sha256.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(json.dumps({'passes':len(passes),'live_runs':len(rows),'final_score':passes[-1]['score_out_of_10'],
 'final_completed':passes[-1]['completed'],'final_correct_labels':passes[-1]['correct_labels'],
 'strict_final_verdicts':passes[-1]['strict_verdicts'],'remaining_formatting_probe':header_probe}))
