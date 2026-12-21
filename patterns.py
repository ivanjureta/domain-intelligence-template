"""Check, grade and render a pattern-first DIF domain (draft 0.2.0).

    python patterns.py check patterns.json [--stage N] [--json]
    python patterns.py render patterns.json [-o PATTERNS.md]
    python patterns.py init FOLDER --topic "..." --prefix ABC-
    python patterns.py fingerprint patterns.json PATTERN-ID
    python patterns.py site patterns.json [--settings site.json] [--out site] [--base-path /repo/]
    python patterns.py release patterns.json VERSION --summary "..."

Accepted rulings in review.rulings change what the checker does. See LOOP.md.

A check reports three kinds of finding:
  errors    the file breaks the schema, a link or a review rule; exit code 1
  gaps      a stage check in PATTERNS.md is not yet met; exit code 2
  warnings  something a reviewer should look at; no effect on the exit code
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parent
SCHEMA = json.loads((ROOT / 'schemas' / 'patterns.schema.json').read_text())
BASE_TYPES = ('experimental', 'observational', 'theoretical')
# Evidence types every domain has, from the owner's rulings on the AI model risk example
# (AIMR-R2 to AIMR-R4): name -> (base type it counts as, highest grade it can give, or None).
CORE_TYPES = {
    'guidance': ('theoretical', None),
    'legal-ruling': ('observational', None),
    'regulatory-structural': ('experimental', 'moderate'),
}
GRADES = ('hypothesis', 'weak', 'moderate', 'strong')
CONTRADICTS = ('contradicts', 'fails')
RULE_PARAMS = {
    'count-stated-by-only': (), 'count-only-evidence-sources': (), 'cap-evidence-type': ('type', 'grade'),
    'superseded-sources-do-not-count': (), 'relationships-need-actual-case': (), 'review-needs-full-text': (),
    'min-problem-sources': ('count',), 'source-check-interval': ('days',),
}
KINDS = {
    'sources': 'source', 'problems': 'problem', 'patterns': 'pattern', 'concepts': 'concept',
    'propositions': 'proposition', 'causal_claims': 'causal claim',
    'pattern_relationships': 'pattern relationship', 'cases': 'case',
}


class Report:
    def __init__(self):
        self.errors, self.gaps, self.warnings = [], [], []

    def error(self, where, text):
        self.errors.append(f'{where}: {text}')

    def gap(self, stage, where, text):
        self.gaps.append((stage, f'{where}: {text}'))

    def warn(self, where, text):
        self.warnings.append(f'{where}: {text}')


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def index(d, r):
    ids = {}
    for key, kind in KINDS.items():
        for item in d.get(key, []):
            if item['id'] in ids:
                r.error(item['id'], 'identifier is used more than once')
            ids[item['id']] = kind
    for rule in d['reasoning_tool']['rules']:
        if rule['id'] in ids:
            r.error(rule['id'], 'identifier is used more than once')
        ids[rule['id']] = 'rule'
    for ruling in d['review'].get('rulings', []):
        if ruling['id'] in ids:
            r.error(ruling['id'], 'identifier is used more than once')
        ids[ruling['id']] = 'ruling'
    prefix = d['topic']['prefix']
    for i in ids:
        if not i.startswith(prefix):
            r.error(i, f'identifier does not use the topic prefix {prefix}')
    return ids


def evidence_types(d):
    """Base, core and domain evidence types, each mapped to the base type it counts as.

    A domain cannot change what a core type counts as; check() reports a declaration that tries.
    """
    extra = {t['name']: t['counts_as'] for t in d['topic'].get('evidence_types', [])}
    core = {t: base for t, (base, _) in CORE_TYPES.items()}
    return {**extra, **{t: t for t in BASE_TYPES}, **core}


def type_caps(d):
    """The highest grade each evidence type can give: core caps, then caps from accepted rulings."""
    caps = {t: [cap] for t, (_, cap) in CORE_TYPES.items() if cap}
    for rule in active_rules(d).get('cap-evidence-type', []):
        # An incomplete rule is reported by check(); it caps nothing until it names a type and a grade.
        if 'type' in rule and 'grade' in rule:
            caps.setdefault(rule['type'], []).append(rule['grade'])
    return {t: min(g, key=GRADES.index) for t, g in caps.items()}


def lower(grade, steps=1):
    return GRADES[max(1, GRADES.index(grade) - steps)] if grade != 'hypothesis' else grade


def active_rules(d):
    """Checker rules from accepted rulings, by kind. See LOOP.md, section 4."""
    out = {}
    for x in d['review'].get('rulings', []):
        if x['status'] == 'accepted' and x.get('rule'):
            out.setdefault(x['rule']['kind'], []).append(x['rule'])
    return out


def accepted_rulings(d):
    return {x['id'] for x in d['review'].get('rulings', []) if x['status'] == 'accepted'}


def contradictions(d, key, target):
    """Actual cases whose result contradicts a claim or pattern, not resolved by an accepted ruling."""
    field, results = ('claim', CONTRADICTS) if key == 'claims' else ('pattern', ('contradicts',))
    result = 'result' if key == 'claims' else 'score'
    ok = accepted_rulings(d)
    return [c['id'] for c in d['cases'] if c['kind'] == 'actual'
            for x in c[key] if x[field] == target and x[result] in results and x.get('resolved_by') not in ok]


def claim_strength(d, claim):
    """Grade a causal claim from the propositions that support it.

    hypothesis: no read proposition states the cause and effect.
    strong:     an experimental type, or a domain type that counts as experimental.
    moderate:   observational, from 2 or more independent sources.
    weak:       anything else: 1 source, or theoretical only.
    Only the read propositions that state the claim count. Each brings the evidence type of its
    own reading or source, and counts only for a base type the claim declares. A core or ruled
    cap limits the grade a type can give. Each unresolved limiting proposition, and each actual
    case that contradicts the claim and is not resolved by a ruling, lowers the grade by one,
    to no less than weak. Accepted rulings can narrow what counts further (LOOP.md, section 4).
    """
    props = {p['id']: p for p in d['propositions']}
    sources = {s['id']: s for s in d['sources']}
    types = evidence_types(d)
    rules = active_rules(d)
    stated = [props[i] for i in claim['stated_by'] if i in props and props[i]['marker'] == 'read']
    if not stated:
        return 'hypothesis'
    # Only stating propositions count (AIMR-R1, a core default); supporting ones do not.
    counted = [p for p in stated if p.get('source') in sources]
    if 'superseded-sources-do-not-count' in rules:
        counted = [p for p in counted if sources[p['source']].get('currency', {}).get('status') != 'superseded']
    # Each proposition brings the evidence type of its own reading or source (AIMR-R2, a core default),
    # not the type declared for the claim. A proposition with neither counts towards no grade.
    units = [(p.get('evidence_type') or sources[p['source']].get('evidence_type'),
              sources[p['source']].get('origin', p['source'])) for p in counted]
    # A reading counts only for a base type the claim declares, so it can confirm the declared type, never raise it.
    declared = {types.get(t) for t in claim['evidence_types']}
    units = [(t, o) for t, o in units if t in types and types[t] in declared]
    empirical = {o for t, o in units if types.get(t) in ('experimental', 'observational')}
    caps = type_caps(d)
    grades = ['weak']
    for t in {t for t, _ in units}:
        base = types.get(t)
        g = 'strong' if base == 'experimental' else 'moderate' if base == 'observational' and len(empirical) >= 2 else 'weak'
        if t in caps and GRADES.index(g) > GRADES.index(caps[t]):
            g = caps[t]
        grades.append(g)
    grade = max(grades, key=GRADES.index)
    return lower(grade, len(claim.get('limited_by', [])) + len(contradictions(d, 'claims', claim['id'])))


def pattern_strength(d, pattern):
    """A pattern is as strong as its weakest necessary claim.

    Each causal claim that limits the pattern, and each actual case that contradicts it and is
    not resolved by a ruling, lowers it by one grade, to no less than weak.
    """
    claims = {c['id']: c for c in d['causal_claims']}
    grades = [claim_strength(d, claims[i]) for i in pattern['rationale'] if i in claims]
    if not grades:
        return 'none'
    steps = len(pattern.get('limited_by', [])) + len(contradictions(d, 'patterns', pattern['id']))
    return lower(min(grades, key=GRADES.index), steps)


def support(d, pattern):
    """The causal claims and propositions a pattern rests on."""
    claims = {c['id']: c for c in d['causal_claims']}
    cl = [claims[i] for i in pattern['rationale'] + pattern.get('limited_by', []) if i in claims]
    pp = {i for c in cl for i in c['stated_by'] + c['propositions'] + c.get('limited_by', [])}
    pp |= set(pattern['arrangement']['propositions']) | {i for q in pattern['competency_questions'] for i in q['propositions']}
    return cl, sorted(pp)


def unconfirmed(d, pattern):
    """Read propositions a pattern rests on that were not checked against the full text of their source."""
    props = {p['id']: p for p in d['propositions']}
    sources = {s['id']: s for s in d['sources']}
    out = []
    for i in support(d, pattern)[1]:
        q = props.get(i, {})
        s = sources.get(q.get('source'))
        if q.get('marker') == 'read' and s and (q.get('locator_checked') is False or s.get('access', 'not recorded') != 'full text'):
            out.append(i)
    return out


def fingerprint(d, pattern):
    """A short hash of what a reviewer reviewed: the pattern, its claims, their propositions and its grade."""
    props = {p['id']: p for p in d['propositions']}
    cl, pp = support(d, pattern)
    body = {k: v for k, v in pattern.items() if k not in ('status', 'review')}
    blob = json.dumps([body, cl, [props[i] for i in pp if i in props], pattern_strength(d, pattern)],
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode('utf-8')).hexdigest()[:12]


def present_stage(d):
    if d['pattern_relationships'] or d['cases'] or d['reasoning_tool']['rules'] or d['reasoning_tool']['excluded']:
        return 4
    if d['propositions'] or d['causal_claims'] or d['concepts']:
        return 3
    if d['patterns']:
        return 2
    return 1


def check(d, stage=None):
    r = Report()
    try:
        jsonschema.validate(d, SCHEMA)
    except jsonschema.ValidationError as e:
        r.error('/'.join(map(str, e.absolute_path)) or 'file', e.message)
        return r, stage or 1
    stage = stage or present_stage(d)
    ids = index(d, r)
    types = evidence_types(d)
    props = {p['id']: p for p in d['propositions']}
    claims = {c['id']: c for c in d['causal_claims']}
    patterns = {p['id']: p for p in d['patterns']}
    for t in d['topic'].get('evidence_types', []):
        if t['name'] in BASE_TYPES:
            r.error('topic', f"{t['name']} is a base evidence type; do not declare it")
        elif t['name'] in CORE_TYPES and t['counts_as'] != CORE_TYPES[t['name']][0]:
            r.error('topic', f"{t['name']} is a core evidence type that counts as {CORE_TYPES[t['name']][0]}; "
                             f"a domain cannot make it count as {t['counts_as']}")

    def refs(where, values, kind):
        for v in values:
            if ids.get(v) != kind:
                r.error(where, f'{v} is not a {kind}' if v in ids else f'{v} does not exist')

    rules = active_rules(d)
    ok_rulings = accepted_rulings(d)
    recur = max([2] + [x['count'] for x in rules.get('min-problem-sources', []) if 'count' in x])
    sources = {s['id']: s for s in d['sources']}
    dropped = {s['id'] for s in d['sources'] if s.get('status') == 'dropped'}

    # Stage 1: sources and recurring problems.
    if not d['sources']:
        r.gap(1, 'topic', 'no sources have been opened')
    cited = set()
    for pr in d['problems']:
        refs(pr['id'], [s['source'] for s in pr['sources']], 'source')
        cited |= {s['source'] for s in pr['sources']}
        if pr['status'] == 'dropped':
            if not pr.get('dropped_reason', '').strip():
                r.error(pr['id'], 'a dropped problem needs dropped_reason')
            continue
        if not pr['sources']:
            r.gap(1, pr['id'], 'cites no opened source with a locator')
        elif len({s['source'] for s in pr['sources']}) < recur:
            r.gap(1, pr['id'], f'is described by fewer than {recur} sources, so it is not shown to recur')
    for s in d['sources']:
        if s['interest']['interested'] and not s['interest'].get('note', '').strip():
            r.error(s['id'], 'an interested source needs a note on its author\'s interest')
        if s.get('status') == 'dropped' and not s.get('dropped_reason', '').strip():
            r.error(s['id'], 'a dropped source needs dropped_reason')
        t = s.get('evidence_type')
        if t and t not in types:
            r.error(s['id'], f'evidence type {t} is neither a base type nor declared in topic.evidence_types')
        if not t and s.get('status') != 'dropped':
            r.warn(s['id'], 'has no evidence_type, so its propositions do not count towards any grade')
        cur = s.get('currency', {})
        if cur.get('status') == 'superseded' and cur.get('superseded_by', '').strip() == '':
            r.error(s['id'], 'a superseded source names what superseded it in superseded_by')
    active = [p for p in d['problems'] if p['status'] == 'active']
    if not active:
        r.gap(1, 'topic', 'no recurring problem is recorded')

    # Stage 2: patterns.
    if stage >= 2:
        answered = {p['problem'] for p in d['patterns']}
        for pr in active:
            if pr['id'] not in answered:
                r.gap(2, pr['id'], 'no pattern answers this problem')
    for p in d['patterns']:
        refs(p['id'], [p['problem']], 'problem')
        refs(p['id'], p['arrangement']['propositions'], 'proposition')
        refs(p['id'], p['rationale'] + p.get('limited_by', []) + p.get('hypotheses', []), 'causal claim')
        refs(p['id'], p.get('concepts', []), 'concept')
        if len(p['competency_questions']) < 2:
            r.gap(2, p['id'], 'needs at least 2 competency questions')
        for q in p['competency_questions']:
            where = f"{p['id']} {q['id']}"
            refs(where, q['propositions'], 'proposition')
            if q['expected'].strip().casefold() in p['name'].casefold():
                r.gap(2, where, 'the expected answer is already in the pattern name')
            if stage >= 3 and not q['propositions']:
                r.gap(3, where, 'the expected answer cites no proposition')
        marker = p['arrangement']['marker']
        read = [i for i in p['arrangement']['propositions'] if props.get(i, {}).get('marker') == 'read']
        if marker in ('read', 'partly inferred') and stage >= 3 and not read:
            r.error(p['id'], f'the arrangement is marked {marker} but cites no read proposition')
        if marker != 'read':
            r.warn(p['id'], f'the arrangement is {marker}: the problem is documented, the response is not fully documented')
        if p['status'] == 'reviewed' and 'review' not in p:
            r.error(p['id'], 'a reviewed pattern needs a review record (by, on)')
        elif p['status'] == 'reviewed':
            fp = p['review'].get('fingerprint')
            if not fp:
                r.error(p['id'], 'a reviewed pattern records the fingerprint the reviewer saw (python patterns.py fingerprint)')
            elif fp != fingerprint(d, p):
                r.error(p['id'], f"changed since its review on {p['review']['on']}: set it to candidate, or have it reviewed again")
            if 'review-needs-full-text' in rules:
                for i in unconfirmed(d, p):
                    r.error(p['id'], f"{i} was not checked against the full text of {props[i]['source']}, so the pattern cannot be reviewed")

    # Stage 3: concepts, propositions and causal claims.
    for c in d['concepts']:
        refs(c['id'], [c['source']], 'source')
        cited.add(c['source'])
        if c['wording'] == 'coined':
            if not c.get('coined_reason', '').strip():
                r.error(c['id'], 'a coined term needs coined_reason')
            r.warn(c['id'], f"'{c['term']}' is coined; prefer the source's own wording")
    used = {i for p in d['patterns'] for i in p.get('concepts', [])}
    for rel in d['relationships']:
        refs(f"{rel['from']} {rel['type']} {rel['to']}", [rel['from'], rel['to']], 'concept')
        used |= {rel['from'], rel['to']}
    if stage >= 3:
        for c in d['concepts']:
            if c['id'] not in used:
                r.gap(3, c['id'], 'no pattern or relationship uses this concept')
    for p in d['propositions']:
        if p['marker'] == 'read':
            if not p.get('source') or not p.get('locator', '').strip():
                r.error(p['id'], 'a read proposition needs a source and a locator')
            else:
                refs(p['id'], [p['source']], 'source')
                cited.add(p['source'])
            if p.get('derived_from'):
                r.error(p['id'], 'a read proposition is taken from its source, not derived')
            if p.get('locator_checked') is False:
                r.warn(p['id'], 'the locator could not be confirmed in the source as opened')
            if p.get('evidence_type') and p['evidence_type'] not in types:
                r.error(p['id'], f"evidence type {p['evidence_type']} is neither a base type nor declared in topic.evidence_types")
        else:
            if not p.get('derived_from'):
                r.error(p['id'], 'an inferred proposition needs derived_from')
            refs(p['id'], p.get('derived_from', []), 'proposition')
    for c in d['causal_claims']:
        refs(c['id'], c['stated_by'] + c['propositions'] + c.get('limited_by', []), 'proposition')
        for t in c['evidence_types']:
            if t not in types:
                r.error(c['id'], f'evidence type {t} is neither a base type nor declared in topic.evidence_types')
        for i in c['stated_by']:
            if props.get(i, {}).get('marker') == 'inferred':
                r.error(c['id'], f'{i} is inferred, so it cannot state the claim; list it under propositions')
        if not any(props.get(i, {}).get('marker') == 'read' for i in c['stated_by'] + c['propositions']):
            r.gap(3, c['id'], 'cites no read proposition')
    hypotheses = {i for i, c in claims.items() if claim_strength(d, c) == 'hypothesis'}
    for p in d['patterns']:
        for i in p['rationale']:
            if i in hypotheses:
                r.error(p['id'], f'{i} is a hypothesis: no read proposition states it, so it cannot be part of the rationale')
        for i in p.get('hypotheses', []):
            if i in claims and i not in hypotheses:
                r.warn(p['id'], f'{i} is listed as a hypothesis but a read proposition now states it')
        if stage >= 3 and not [i for i in p['rationale'] if i in claims and i not in hypotheses]:
            r.gap(3, p['id'], 'has no causal claim in its rationale')
    if stage >= 3:
        for s in d['sources']:
            if s['id'] not in cited and s['id'] not in dropped:
                r.gap(3, s['id'], 'no problem, proposition or concept cites this source; use it or drop it')
    elif stage >= 1:
        for s in d['sources']:
            if s['id'] not in cited and s.get('status') != 'dropped':
                r.gap(1, s['id'], 'no problem cites this source; use it or drop it')

    for i in sorted(dropped & cited):
        r.error(i, 'the source is dropped but still cited')
    stating = {props[i].get('source') for c in d['causal_claims'] for i in c['stated_by'] if i in props}
    for s in d['sources']:
        cur = s.get('currency', {})
        if cur.get('status') in ('superseded', 'withdrawn') and s['id'] in stating:
            r.warn(s['id'], f"is {cur['status']}" + (f" by {cur['superseded_by']}" if cur.get('superseded_by') else '') +
                   ' but propositions read from it state causal claims; re-read them against the current source')

    # Stage 4: pattern relationships, cases and the reasoning tool.
    exercised = set()
    for c in d['cases']:
        refs(c['id'], [x['pattern'] for x in c['patterns']], 'pattern')
        refs(c['id'], [x['claim'] for x in c['claims']], 'causal claim')
        refs(c['id'], c.get('propositions', []), 'proposition')
        if c['kind'] == 'actual':
            if not c.get('observed', '').strip():
                r.error(c['id'], 'an actual case needs an observed result')
            if not c.get('propositions'):
                r.error(c['id'], 'an actual case needs the propositions that document it')
        elif c.get('observed', '').strip():
            r.error(c['id'], 'a hypothetical case has no observed result')
        for x in c['patterns']:
            if x['arrangement'] == 'stipulated' and c['kind'] == 'actual':
                r.error(c['id'], f"{x['pattern']}: only a hypothetical case can stipulate the arrangement")
            if x['arrangement'] == 'unknown' and x['score'] != 'not scored':
                r.error(c['id'], f"{x['pattern']}: the arrangement is unknown, so the case cannot score the pattern")
            if c['kind'] == 'actual' and x['score'] == 'contradicts' and x.get('resolved_by') not in ok_rulings:
                r.warn(c['id'], f"contradicts {x['pattern']}, which loses 1 grade until a ruling resolves it")
        for x in c['claims']:
            if c['kind'] == 'actual' and x['result'] in CONTRADICTS and x.get('resolved_by') not in ok_rulings:
                r.warn(c['id'], f"contradicts {x['claim']}, which loses 1 grade until a ruling resolves it")
        for x in c['patterns'] + c['claims']:
            if x.get('resolved_by') and x['resolved_by'] not in ok_rulings:
                r.error(c['id'], f"{x['resolved_by']} is not an accepted ruling, so it cannot resolve a contradiction")
    for pr in d['pattern_relationships']:
        refs(pr['id'], [pr['from'], pr['to']], 'pattern')
        refs(pr['id'], pr['claims'], 'causal claim')
        refs(pr['id'], pr['cases'], 'case')
        if not pr['claims']:
            r.error(pr['id'], 'a pattern relationship names the causal claims whose effects produce it')
        if pr['type'] == 'conflicts with' and pr['from'] == pr['to'] and not pr.get('actor'):
            r.error(pr['id'], 'a pattern that conflicts with itself must name the actor')
        for k in pr['cases']:
            case = next((c for c in d['cases'] if c['id'] == k), None)
            if case and not {pr['from'], pr['to']} <= {x['pattern'] for x in case['patterns']}:
                r.error(pr['id'], f'{k} does not apply both patterns')
        applied = pr['cases']
        if 'relationships-need-actual-case' in rules:
            applied = [k for k in applied if next((c for c in d['cases'] if c['id'] == k), {}).get('kind') == 'actual']
        if applied:
            exercised.add(pr['id'])
        elif stage >= 4:
            r.gap(4, pr['id'], 'no actual case exercises this relationship' if pr['cases'] else 'no case exercises this relationship')
        if any(i in hypotheses for i in pr['claims']) and pr.get('marker') != 'hypothetical':
            r.error(pr['id'], 'rests on a hypothesis, so mark it hypothetical')
    tool = d['reasoning_tool']
    for rule in tool['rules']:
        refs(rule['id'], [rule['pattern']], 'pattern')
    for x in tool['excluded']:
        refs('reasoning_tool', [x['pattern']], 'pattern')
    covered = {x['pattern'] for x in tool['rules'] + tool['excluded']}
    if stage >= 4:
        for p in d['patterns']:
            if p['id'] not in covered:
                r.gap(4, p['id'], 'has no rule and no recorded reason for having none')
        if not d['cases']:
            r.gap(4, 'cases', 'no case applies any pattern')

    # Status and review.
    for i in d['review']['least_sure'] + [a for x in d['review'].get('decisions', []) for a in x.get('affects', [])]:
        if i not in ids:
            r.error('review', f'{i} does not exist')
    for x in d['review'].get('rulings', []):
        for a in x['affects']:
            if a not in ids:
                r.error(x['id'], f'{a} does not exist')
        if x['status'] != 'proposed' and 'decided' not in x:
            r.error(x['id'], f"an {x['status']} ruling records who decided and when (decided: by, on)")
        rule = x.get('rule')
        if rule:
            for k in RULE_PARAMS[rule['kind']]:
                if k not in rule:
                    r.error(x['id'], f"rule {rule['kind']} needs {k}")
            if rule['kind'] == 'cap-evidence-type' and rule.get('type') not in types:
                r.error(x['id'], f"{rule.get('type')} is not an evidence type of this domain")
        elif x['status'] == 'accepted':
            r.warn(x['id'], 'is accepted but has no checker rule, so it is applied by hand')
    if any(p['status'] == 'checked' for p in d['patterns']):
        # Checked status needs every stage, whatever stage this report covers.
        full = r if stage == 4 else check({**d, 'patterns': [{**p, 'status': 'candidate'} for p in d['patterns']]}, 4)[0]
        if full.gaps or full.errors or r.errors:
            for p in d['patterns']:
                if p['status'] == 'checked':
                    r.error(p['id'], 'a pattern is checked only when every stage check passes')
    return r, stage


def summary(d):
    rows = []
    claims = {c['id']: c for c in d['causal_claims']}
    for p in d['patterns']:
        rows.append(dict(
            id=p['id'], name=p['name'], strength=pattern_strength(d, p),
            arrangement=p['arrangement']['marker'], status=p['status'],
            claims={i: claim_strength(d, claims[i]) for i in p['rationale'] + p.get('hypotheses', []) if i in claims}))
    return rows


def cmd_check(args):
    d = load(args.file)
    r, stage = check(d, args.stage)
    rows = summary(d) if not r.errors else []
    if args.json:
        print(json.dumps(dict(stage=stage, errors=r.errors, gaps=[dict(stage=s, text=t) for s, t in r.gaps],
                              warnings=r.warnings, patterns=rows), indent=2, ensure_ascii=False))
    else:
        print(f'Checked {args.file} through stage {stage}.')
        for title, items in (('Errors', r.errors), ('Gaps', [f'stage {s}: {t}' for s, t in r.gaps]),
                             ('Warnings', r.warnings)):
            print(f'\n{title}: {len(items)}')
            for i in items:
                print(f'  - {i}')
        if rows:
            print('\nPatterns:')
            for x in rows:
                graded = ', '.join(f'{k} {v}' for k, v in x['claims'].items())
                print(f"  {x['id']} {x['strength']} (arrangement {x['arrangement']}; {x['status']}): {graded}")
    return 1 if r.errors else 2 if r.gaps else 0


def cell(text):
    return str(text).replace('|', '\\|').replace('\n', ' ')


def table(head, rows):
    out = ['| ' + ' | '.join(head) + ' |', '| ' + ' | '.join('---' for _ in head) + ' |']
    out += ['| ' + ' | '.join(cell(c) for c in row) + ' |' for row in rows]
    return '\n'.join(out)


def anchor(i):
    return f'\x00{i}\x00'


def linked(d, text):
    """Link every identifier to its definition; anchor(i) marks the definition."""
    known = {x['id'] for k in KINDS for x in d[k]} | {x['id'] for x in d['reasoning_tool']['rules']} | \
        {x['id'] for x in d['review'].get('rulings', [])}
    pattern = re.compile(r'(?<![\w-])(' + '|'.join(sorted(map(re.escape, known), key=len, reverse=True)) + r')(?![\w-])')
    lines = []
    for line in text.split('\n'):
        if not line.startswith('#'):
            parts = line.split('\x00')
            # Even parts are ordinary text; odd parts are anchors.
            line = ''.join(pattern.sub(lambda m: f'[{m.group(1)}](#{m.group(1).lower()})', x) if n % 2 == 0
                           else f'<a id="{x.lower()}"></a>{x}' for n, x in enumerate(parts))
        else:
            line = re.sub('\x00([^\x00]+)\x00', lambda m: f'<a id="{m.group(1).lower()}"></a>{m.group(1)}', line)
        lines.append(line)
    return '\n'.join(lines)


def render(d):
    """A Markdown reading view. The JSON file stays authoritative."""
    return linked(d, draft(d))


def draft(d):
    claims = {c['id']: c for c in d['causal_claims']}
    t = d['topic']
    out = [f"# {t['name']}", '', 'Generated by `python patterns.py render`. Edit the JSON file, not this view.', '',
           '## Topic and scope', '', '**In scope:** ' + '; '.join(t['in_scope']), '',
           '**Out of scope:** ' + '; '.join(t['out_of_scope'])]
    if t.get('period'):
        out += ['', f"**Period:** {t['period']}"]
    out += ['', '## Patterns', '', table(['Id', 'Pattern', 'Problem', 'Evidence strength', 'Arrangement', 'Status'],
            [[p['id'], p['name'], p['problem'], pattern_strength(d, p), p['arrangement']['marker'], p['status']]
             for p in d['patterns']])]
    for p in d['patterns']:
        qs = ' '.join(f"{q['id']}. {q['question']} Expected: {q['expected']}" +
                      (f" ({', '.join(q['propositions'])})" if q['propositions'] else '') for q in p['competency_questions'])
        rows = [['Problem', p['problem']], ['Scenario', p['scenario']],
                ['Arrangement', f"{p['arrangement']['text']} ({p['arrangement']['marker']})"],
                ['Requirement', p['requirement']], ['Forces', ' '.join(p['forces'])], ['Competency questions', qs],
                ['Rationale', ', '.join(f'{i} ({claim_strength(d, claims[i])})' for i in p['rationale'] if i in claims)]]
        if p.get('hypotheses'):
            rows.append(['Hypotheses outside the rationale', ', '.join(p['hypotheses'])])
        if p.get('limited_by'):
            rows.append(['Limited by', ', '.join(p['limited_by'])])
        rows.append(['Evidence strength', pattern_strength(d, p)])
        out += ['', f"### {anchor(p['id'])}: {p['name']}", '', table(['Field', 'Content'], rows)]
    out += ['', '## Recurring problems', '', table(['Id', 'Problem', 'Who faces it', 'Sources', 'Status'],
            [[anchor(x['id']), x['statement'], ', '.join(x['faced_by']), ', '.join(s['source'] for s in x['sources']),
              x['status'] + (f" ({x['dropped_reason']})" if x['status'] == 'dropped' else '')] for x in d['problems']])]
    out += ['', '## Causal claims', '', table(['Id', 'Cause', 'Effect', 'Mechanism', 'Conditions', 'Evidence', 'Strength', 'Stated by', 'Other support', 'Limited by'],
            [[anchor(c['id']), c['cause'], c['effect'], c['mechanism'], c['conditions'], ', '.join(c['evidence_types']),
              claim_strength(d, c), ', '.join(c['stated_by']) or 'none', ', '.join(c['propositions']),
              ', '.join(c.get('limited_by', []))] for c in d['causal_claims']])]
    out += ['', '## Concepts', '', table(['Id', 'Term', 'Definition', 'Near misses', 'Source', 'Wording'],
            [[anchor(c['id']), c['term'], c['definition'], '; '.join(c['near_misses']), f"{c['source']}, {c['locator']}", c['wording']]
             for c in d['concepts']])]
    if d['relationships']:
        out += ['', 'Relationships between concepts:', ''] + [f"- {x['from']} {x['type']} {x['to']}" + (f" ({x['note']})" if x.get('note') else '') for x in d['relationships']]
    out += ['', '## Propositions', '', table(['Id', 'Proposition', 'Source and locator', 'Marker'],
            [[anchor(p['id']), p['statement'], f"{p['source']}, {p.get('locator', '')}" if p['marker'] == 'read' else 'From ' + ', '.join(p['derived_from']),
              p['marker'] + (' (locator unconfirmed)' if p.get('locator_checked') is False else '')] for p in d['propositions']])]
    out += ['', '## Pattern relationships', '', table(['Id', 'Pattern A', 'Type', 'Pattern B', 'Actor', 'Derivation', 'Claims', 'Cases'],
            [[anchor(x['id']), x['from'], x['type'], x['to'], x.get('actor', ''), x['derivation'], ', '.join(x['claims']), ', '.join(x['cases']) or 'none']
             for x in d['pattern_relationships']])]
    out += ['', '## Cases', '', table(['Id', 'Kind', 'Scenario', 'Patterns (arrangement, score)', 'Expected', 'Observed', 'Claims tested'],
            [[anchor(c['id']), c['kind'], c['scenario'], '; '.join(f"{x['pattern']} ({x['arrangement']}, {x['score']})" for x in c['patterns']),
              c['expected'], c.get('observed', 'not applicable'), '; '.join(f"{x['claim']} {x['result']}" for x in c['claims'])]
             for c in d['cases']])]
    tool = d['reasoning_tool']
    out += ['', '## Reasoning tool', ''] + [f"- {anchor(x['id'])} (from {x['pattern']}): {x['rule']}" for x in tool['rules']]
    out += [f"- {x['pattern']} has no rule: {x['reason']}" for x in tool['excluded']]
    if tool.get('limits'):
        out += ['', tool['limits']]
    out += ['', '## Status and review', '']
    out += [f'- Open question: {q}' for q in d['review']['open_questions']]
    if d['review']['least_sure']:
        out += ['- Least sure: ' + ', '.join(d['review']['least_sure'])]
    out += [f"- Decision, {x['on']}, {x['by']}: {x['decision']}" for x in d['review'].get('decisions', [])]
    if d['review'].get('rulings'):
        out += ['', 'Rulings. An accepted ruling with a rule changes what the checker does; see LOOP.md.', '',
                table(['Id', 'Status', 'Ruling', 'Checker rule', 'Affects', 'Decided'],
                      [[anchor(x['id']), x['status'], x['text'],
                        ' '.join(f'{k}: {v}' for k, v in x['rule'].items()) if x.get('rule') else 'none, applied by hand',
                        ', '.join(x['affects']), f"{x['decided']['by']}, {x['decided']['on']}" if x.get('decided') else 'not yet']
                       for x in d['review']['rulings']])]
    out += ['', '## References', '']
    for s in sorted(d['sources'], key=lambda s: s.get('reference', s['citation']).casefold()):
        cur = s.get('currency')
        out.append(f"- {anchor(s['id'])} {s.get('reference', s['citation'])}" +
                   (f" [{s['citation']}]({s['url']})" if s.get('url') else '') +
                   (f" Author's interest: {s['interest']['note']}" if s['interest']['interested'] else '') +
                   (f" Read: {s['access']}." if s.get('access') else '') +
                   (f" Currency, checked {cur['checked_on']}: {cur['status']}" + (f" ({cur['note']})" if cur.get('note') else '') + '.' if cur else '') +
                   (f" Dropped: {s['dropped_reason']}" if s.get('status') == 'dropped' else ''))
    return '\n'.join(out) + '\n'


def cmd_render(args):
    text = render(load(args.file))
    if args.output:
        Path(args.output).write_text(text, encoding='utf-8')
    else:
        sys.stdout.write(text)
    return 0


def blank(topic, prefix):
    return {'dif': '0.2.0-draft',
            'topic': {'name': topic, 'in_scope': ['To be stated in stage 1'], 'out_of_scope': ['To be stated in stage 1'], 'prefix': prefix},
            'sources': [], 'problems': [], 'patterns': [], 'concepts': [], 'relationships': [], 'propositions': [],
            'causal_claims': [], 'pattern_relationships': [], 'cases': [], 'reasoning_tool': {'rules': [], 'excluded': []},
            'review': {'open_questions': [], 'least_sure': []}}


# The framework files init copies into a new domain.
INIT_FILES = ('PATTERNS.md', 'AGENTS.md', 'LOOP.md', 'patterns.py', 'loop.py', 'schemas/patterns.schema.json', 'requirements.txt',
              'sitegen.py', 'schemas/site.schema.json', 'sitekit/style.css', 'sitekit/search.js', 'sitekit/mcp.js')


def framework_version():
    """The DIF version and commit these files come from, as framework.ref beside this script or Git records it."""
    ref = ROOT / 'framework.ref'
    commit, dirty = None, False
    if ref.is_file():
        text = ref.read_text(encoding='utf-8')
        try:
            data = json.loads(text)
            commit, dirty = data.get('commit'), bool(data.get('dirty'))
        except ValueError:
            m = re.search(r'\b[0-9a-f]{40}\b', text)
            commit, dirty = (m.group(0) if m else None), 'uncommitted' in text
    else:
        try:
            commit = subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True, stderr=subprocess.DEVNULL).strip()
            dirty = bool(subprocess.check_output(['git', '-C', str(ROOT), 'status', '--porcelain', '--', *INIT_FILES], text=True).strip())
        except (OSError, subprocess.CalledProcessError):
            pass
    core = blank('', '')['dif']
    return f'DIF {core}, commit {commit or "unknown"}' + (' with uncommitted changes' if dirty else '')


def cmd_init(args):
    folder = Path(args.folder).resolve()
    if not args.topic.strip():
        raise SystemExit('A topic is required')
    folder.mkdir(parents=True, exist_ok=False)
    for name in INIT_FILES:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, folder / name)
    (folder / 'patterns.json').write_text(json.dumps(blank(args.topic, args.prefix), indent=2, ensure_ascii=False) + '\n')
    version = framework_version()
    (folder / 'framework.ref').write_text(version + '\n')
    (folder / 'WORK.md').write_text(f'# Work log: {args.topic}\n\nBuilt with {version}, as [framework.ref](framework.ref) records. '
                                    'The checker and core files in this folder come from that version.\n\n'
                                    'Record each stage: what was done, the check result and the next step.\n')
    (folder / 'README.md').write_text(
        f'# {args.topic}\n\nA pattern-first domain built with the Domain Intelligence Framework (DIF). '
        'The data is in [patterns.json](patterns.json); [PATTERNS.md](PATTERNS.md) defines it and '
        '[AGENTS.md](AGENTS.md) gives the procedure. Run `python patterns.py check patterns.json` after each stage.\n')
    (folder / '.gitignore').write_text('.venv/\n__pycache__/\nprivate/\n')
    try:
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(folder)], check=True)
    except (OSError, subprocess.CalledProcessError):
        print('Git is unavailable; the folder was created without a repository.', file=sys.stderr)
    print(f'Created {folder}. Next: stage 1 in AGENTS.md.')
    return 0


def cmd_fingerprint(args):
    d = load(args.file)
    p = next((p for p in d['patterns'] if p['id'] == args.pattern), None)
    if not p:
        raise SystemExit(f'{args.pattern} is not a pattern in {args.file}')
    print(fingerprint(d, p))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='command', required=True)
    c = sub.add_parser('check', help='check structure, links and stage checks; grade evidence strength')
    c.add_argument('file')
    c.add_argument('--stage', type=int, choices=(1, 2, 3, 4), help='stage to check through; default: the latest stage with content')
    c.add_argument('--json', action='store_true')
    c.set_defaults(run=cmd_check)
    v = sub.add_parser('render', help='write a Markdown reading view')
    v.add_argument('file')
    v.add_argument('-o', '--output')
    v.set_defaults(run=cmd_render)
    i = sub.add_parser('init', help='create a new pattern-first domain folder')
    i.add_argument('folder')
    i.add_argument('--topic', required=True)
    i.add_argument('--prefix', required=True, help='identifier prefix, for example CCM-')
    i.set_defaults(run=cmd_init)
    f = sub.add_parser('fingerprint', help='print the fingerprint a reviewer records when marking a pattern reviewed')
    f.add_argument('file')
    f.add_argument('pattern')
    f.set_defaults(run=cmd_fingerprint)
    import sitegen  # imported here because sitegen imports this module
    sitegen.add_commands(sub)
    args = ap.parse_args(argv)
    return args.run(args)


if __name__ == '__main__':
    sys.exit(main())
