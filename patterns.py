"""Check, grade and render a pattern-first DIF domain (draft 0.2.0).

    python patterns.py check patterns.json [--stage N] [--json]
    python patterns.py render patterns.json [-o PATTERNS.md]
    python patterns.py init FOLDER --topic "..." --prefix ABC-
    python patterns.py fingerprint patterns.json PATTERN-ID
    python patterns.py depth patterns.json [ITEM-ID] [--json]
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
BASE_TYPES = ('experimental', 'quasi-experimental', 'observational', 'theoretical')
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
    'effects': 'effect evidence', 'pattern_relationships': 'pattern relationship', 'cases': 'case', 'procedures': 'procedure',
    'instruments': 'instrument',
}
NOT_GRADED = 'not graded'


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


def descriptive(pattern):
    """True for a pattern that states a distinction, not a practice. See PATTERNS.md, section 1."""
    return pattern.get('kind') == 'descriptive'


def marker(pattern):
    """The evidence marker of the arrangement; a descriptive pattern has no arrangement."""
    return pattern['arrangement']['marker'] if 'arrangement' in pattern else 'none'


def effects_on(d, i):
    """The effect evidence on a pattern or causal claim. It never enters a grade."""
    return [e for e in d.get('effects', []) if i in (e['pattern'], e['claim'])]


def open_effect(d, e):
    """True when a study contradicts the claim and no accepted ruling has decided what that means."""
    return e['bearing'] == 'contradicts' and e.get('resolved_by') not in accepted_rulings(d)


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


def counted_as(base, declared):
    """The base type a reading counts as for a claim that declares these base types, or None when it does not count."""
    if base in declared:
        return base
    # A comparison of similar groups is also an observation, so it can confirm a claim declared observational.
    return 'observational' if base == 'quasi-experimental' and 'observational' in declared else None


def claim_strength(d, claim):
    """Grade a causal claim from the propositions that support it.

    hypothesis: no read proposition states the cause and effect.
    strong:     an experimental type, or a domain type that counts as experimental.
    moderate:   quasi-experimental, or observational from 2 or more independent sources.
    weak:       anything else: 1 source, or theoretical only.
    Only the read propositions that state the claim count. Each brings the evidence type of its
    own reading or source, and counts only for a base type the claim declares. A quasi-experimental
    reading of a claim declared observational counts as observational. A core or ruled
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
    units = [(t, counted_as(types.get(t), declared), o) for t, o in units]
    units = [(t, base, o) for t, base, o in units if base]
    empirical = {o for _, base, o in units if base != 'theoretical'}
    caps = type_caps(d)
    grades = ['weak']
    for t, base in {(t, base) for t, base, _ in units}:
        g = 'strong' if base == 'experimental' else \
            'moderate' if base == 'quasi-experimental' or base == 'observational' and len(empirical) >= 2 else 'weak'
        if t in caps and GRADES.index(g) > GRADES.index(caps[t]):
            g = caps[t]
        grades.append(g)
    grade = max(grades, key=GRADES.index)
    return lower(grade, len(claim.get('limited_by', [])) + len(contradictions(d, 'claims', claim['id'])))


def pattern_strength(d, pattern):
    """A pattern is as strong as its weakest necessary claim.

    Each causal claim that limits the pattern, and each actual case that contradicts it and is
    not resolved by a ruling, lowers it by one grade, to no less than weak. A descriptive pattern
    makes no causal claim, so it is not graded.
    """
    if descriptive(pattern):
        return NOT_GRADED
    claims = {c['id']: c for c in d['causal_claims']}
    grades = [claim_strength(d, claims[i]) for i in pattern['rationale'] if i in claims]
    if not grades:
        return 'none'
    steps = len(pattern.get('limited_by', [])) + len(contradictions(d, 'patterns', pattern['id']))
    return lower(min(grades, key=GRADES.index), steps)


def against(d, x):
    """What the domain records against a causal claim or a practice pattern and no ruling has resolved, by identifier.

    For a claim: its limiting propositions, the actual cases that contradict it and the studies that report a
    result against it. For a pattern: the contested claims in its rationale and the actual cases that contradict it.
    """
    if 'cause' in x:
        if claim_strength(d, x) == 'hypothesis':
            return []
        out = x.get('limited_by', []) + contradictions(d, 'claims', x['id']) + \
            [e['id'] for e in d.get('effects', []) if e['claim'] == x['id'] and open_effect(d, e)]
    else:
        if descriptive(x):
            return []
        claims = {c['id']: c for c in d['causal_claims']}
        out = [i for i in x['rationale'] if i in claims and against(d, claims[i])] + contradictions(d, 'patterns', x['id'])
    return list(dict.fromkeys(out))


def origins(d, claim):
    """How many independent sources state a causal claim."""
    props = {p['id']: p for p in d['propositions']}
    sources = {s['id']: s for s in d['sources']}
    return len({sources[s].get('origin', s) for s in (props.get(i, {}).get('source') for i in claim['stated_by']) if s in sources})


def strength_text(d, x):
    """The grade of a claim or pattern as readers see it, such as 'weak, contested'. The grade itself stays the same."""
    grade = claim_strength(d, x) if 'cause' in x else pattern_strength(d, x)
    return grade + (', contested' if against(d, x) else '')


def contested_text(d, x):
    """Why a claim or pattern is contested, in 1 sentence, or '' when it is not."""
    ids = against(d, x)
    if not ids:
        return ''
    if 'cause' in x:
        n = origins(d, x)
        return f"Contested: {plural(n, 'independent source')} {'states' if n == 1 else 'state'} this claim, and the domain records evidence that limits or contradicts it ({', '.join(ids)})."
    return f"Contested: evidence limits or contradicts part of what this pattern rests on ({', '.join(ids)})."


def support(d, pattern):
    """The causal claims and propositions a pattern rests on."""
    claims = {c['id']: c for c in d['causal_claims']}
    cl = [claims[i] for i in pattern.get('rationale', []) + pattern.get('limited_by', []) if i in claims]
    pp = {i for c in cl for i in c['stated_by'] + c['propositions'] + c.get('limited_by', [])}
    pp |= set(pattern.get('arrangement', {}).get('propositions', [])) | {i for q in pattern['competency_questions'] for i in q['propositions']}
    return cl, sorted(pp)


def readings(d):
    """Everything read from a source passage: propositions and effect evidence, by identifier."""
    return {x['id']: x for x in d['propositions'] + d.get('effects', [])}


def unconfirmed(d, pattern):
    """Readings a pattern rests on, or is tested by, that were not checked against the full text of their source."""
    props = readings(d)
    sources = {s['id']: s for s in d['sources']}
    out = []
    for i in support(d, pattern)[1] + [e['id'] for e in effects_on(d, pattern['id'])]:
        q = props.get(i, {})
        s = sources.get(q.get('source'))
        if q.get('marker', 'read') == 'read' and s and (q.get('locator_checked') is False or s.get('access', 'not recorded') != 'full text'):
            out.append(i)
    return out


def fingerprint(d, pattern):
    """A short hash of what a reviewer reviewed: the pattern, its claims, their propositions, its grade and any effect evidence on it."""
    props = {p['id']: p for p in d['propositions']}
    cl, pp = support(d, pattern)
    body = {k: v for k, v in pattern.items() if k not in ('status', 'review')}
    # Effect evidence is added only where there is some, so that earlier fingerprints still match.
    seen = [e for e in d.get('effects', []) if e['pattern'] == pattern['id'] or e['claim'] in {c['id'] for c in cl}]
    blob = json.dumps([body, cl, [props[i] for i in pp if i in props], pattern_strength(d, pattern)] + ([seen] if seen else []),
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode('utf-8')).hexdigest()[:12]


# ---------------------------------------------------------------- research depth
#
# Research depth says how far the research behind an item went. It never enters a grade.

DEPTH_KINDS = ('patterns', 'concepts', 'causal_claims', 'pattern_relationships')
DIRECTIONS = ('cites', 'cited by')


def source_steps(d):
    """Step of each source: 0 when found by search or supplied, else 1 more than the nearest source whose link led to it.

    A source whose step cannot be worked out from the log is left out.
    """
    steps = {s['id']: 0 for s in d['sources'] if s.get('found_by') in ('search', 'supplied')}
    known = {s['id'] for s in d['sources']}
    frontier = list(steps)
    while frontier:
        reached = []
        for x in d.get('citation_links', []):
            if x['from'] in frontier and x.get('source') in known and x['source'] not in steps:
                steps[x['source']] = steps[x['from']] + 1
                reached.append(x['source'])
        frontier = reached
    return steps


def item_sources(d, i):
    """The sources an item rests on, sorted.

    A pattern: the sources of its problem, and of the propositions behind its arrangement, competency
    questions, causal claims and hypotheses, and of the effect evidence on it. A causal claim: the sources of
    its propositions and of the effect evidence on it. A concept: the source of its definition. A pattern relationship: the sources of its claims and of the actual
    cases that apply it. An inferred proposition brings the sources it is derived from.
    """
    props = {p['id']: p for p in d['propositions']}
    claims = {c['id']: c for c in d['causal_claims']}
    found, seen = set(), set()

    def prop(j):
        if j in seen or j not in props:
            return
        seen.add(j)
        if props[j].get('source'):
            found.add(props[j]['source'])
        for k in props[j].get('derived_from', []):
            prop(k)

    def claim(j):
        c = claims.get(j, {})
        for k in c.get('stated_by', []) + c.get('propositions', []) + c.get('limited_by', []):
            prop(k)

    for p in d['patterns']:
        if p['id'] == i:
            found |= {s['source'] for x in d['problems'] if x['id'] == p.get('problem') for s in x['sources']}
            for k in support(d, p)[1]:
                prop(k)
            for k in p.get('hypotheses', []):
                claim(k)
    claim(i)
    found |= {e['source'] for e in effects_on(d, i)}
    found |= {c['source'] for c in d['concepts'] if c['id'] == i}
    for x in d['pattern_relationships']:
        if x['id'] == i:
            for k in x['claims']:
                claim(k)
            for c in d['cases']:
                if c['id'] in x['cases'] and c['kind'] == 'actual':
                    for k in c.get('propositions', []):
                        prop(k)
    return sorted(found & {s['id'] for s in d['sources']})


def research_depth(d, rests_on, steps=None):
    """How far the research behind a set of sources went.

    The trail is the sources, the sources on the citation paths that led to them, and the dead ends:
    dropped sources reached by a link from the trail. The links counted are those that start from a source the item
    rests on. Links that start from another source on the trail are counted apart, because they may concern another question.
    """
    steps = source_steps(d) if steps is None else steps
    sources = {s['id']: s for s in d['sources']}
    links = [x for x in d.get('citation_links', []) if x['from'] in sources]
    trail = {i for i in rests_on if i in sources}
    used = set(trail)
    grew = True
    while grew:
        grew = False
        for x in links:
            to = x.get('source')
            if to not in sources:
                continue
            # Back along a shortest path to a source found by search, then out to dead ends.
            if to in trail and x['from'] not in trail and to in steps and steps.get(x['from']) == steps[to] - 1:
                trail.add(x['from'])
                grew = True
            if x['from'] in trail and to not in trail and sources[to].get('status') == 'dropped':
                trail.add(to)
                grew = True
    mine = [x for x in links if x['from'] in used]
    way = [x for x in links if x['from'] in trail - used]
    followed = [x for x in mine if x.get('source')]
    # A link can lead to a new source, or join 2 sources that a search had already found.
    new = [x for x in followed if sources.get(x['source'], {}).get('found_by') == 'citation']

    def looked(i, k):
        """Whether links in a direction were looked for from a source: 'yes', 'partly' or ''."""
        s = sources[i]
        return 'partly' if k in s.get('links_partly_checked', []) else \
            'yes' if k in s.get('links_checked', []) or any(x['from'] == i and x['direction'] == k for x in mine + way) else ''
    state = {i: [looked(i, k) for k in DIRECTIONS] for i in trail}
    partly = [i for i in trail if 'partly' in state[i]]
    checked = [i for i in trail if 'yes' in state[i] and i not in partly]
    by_step = {}
    for i in trail:
        if i in steps:
            row = by_step.setdefault(steps[i], {'step': steps[i], 'opened': 0, 'used': 0})
            row['opened'] += 1
            row['used'] += i in used
    known = [steps[i] for i in trail if i in steps]
    return {
        'sources': len(used),
        'full_text': sum(sources[i].get('access') == 'full text' for i in used),
        'access_not_recorded': sum(not sources[i].get('access') for i in used),
        'steps': max(known) if known else None,
        'step_not_recorded': sum(i not in steps for i in used),
        'links_recorded': bool(checked or partly),
        'sources_with_links_checked': sum(i in checked for i in used),
        'sources_with_links_partly_checked': sum(i in partly for i in used),
        'links_found': len(mine) if checked or partly else None,
        'links_followed': len(followed) if checked or partly else None,
        'links_followed_to_new_sources': len(new) if checked or partly else None,
        'followed_by_direction': {k: sum(x['direction'] == k for x in followed) for k in DIRECTIONS} if checked or partly else None,
        'links_on_the_way': {'found': len(way), 'followed': sum(bool(x.get('source')) for x in way)} if checked or partly else None,
        'by_step': [by_step[k] for k in sorted(by_step)],
        'trail': [{'source': i, 'citation': sources[i]['citation'], 'used': i in used, 'found_by': sources[i].get('found_by'),
                   'step': steps.get(i), 'access': sources[i].get('access'),
                   'links_checked': [k + (' (partly)' if how == 'partly' else '') for k, how in zip(DIRECTIONS, state[i]) if how]}
                  for i in sorted(trail, key=lambda i: (i not in used, steps.get(i, 99), i))],
        'unfollowed': [{k: x[k] for k in ('from', 'direction', 'work', 'url', 'note') if x.get(k)} | ({'on_the_way': True} if x['from'] not in used else {})
                       for x in mine + way if not x.get('source')],
    }


def plural(n, word):
    return f'{n} {word}' if n == 1 else f'{n} {word}s'


def depth_short(x):
    """Research depth in a table cell, such as '8 sources, 2 steps'."""
    if x['steps'] is None:
        return plural(x['sources'], 'source') + ', steps not recorded'
    return f"{plural(x['sources'], 'source')}, {'at least ' if x['step_not_recorded'] else ''}{plural(x['steps'], 'step')}"


def depth_text(x):
    """Research depth in 1 line: sources, full text, steps and links followed."""
    n = x['sources']
    out = [plural(n, 'source')]
    if n and x['access_not_recorded'] == n:
        out.append('full-text reading not recorded')
    elif n:
        out.append(f"{x['full_text']} read in full" +
                   (f" ({x['access_not_recorded']} not recorded)" if x['access_not_recorded'] else ''))
    if x['steps'] is None and not x['links_recorded']:
        out.append('steps and citation links not recorded')
        return ', '.join(out)
    out.append('steps not recorded' if x['steps'] is None else depth_short(x).split(', ', 1)[1])
    if not x['links_recorded']:
        out.append('citation links not recorded')
        return ', '.join(out)
    full, part = x['sources_with_links_checked'], x['sources_with_links_partly_checked']
    if not full + part:
        out.append('citation links not checked')
        return ', '.join(out)
    a, b = x['links_followed_to_new_sources'], x['links_followed'] - x['links_followed_to_new_sources']
    out.append((f"{x['links_followed']} of {plural(x['links_found'], 'citation link')} followed" +
                (f" ({a} to new sources, {b} to sources already found)" if b else '')) if x['links_found'] else 'no citation links found')
    if full < n:
        out.append(f"links checked for {full} of {plural(n, 'source')}" + (f' and partly for {part}' if part else ''))
    return ', '.join(out)


def depth_key(x):
    """Sort key, thinnest research first."""
    return (x['sources'], -1 if x['steps'] is None else x['steps'], x['links_followed'] or 0)


def depths(d):
    """Research depth of every pattern, concept, causal claim and pattern relationship."""
    steps = source_steps(d)
    return {x['id']: research_depth(d, item_sources(d, x['id']), steps) for k in DEPTH_KINDS for x in d[k]}


def present_stage(d):
    if d['pattern_relationships'] or d['cases'] or d['reasoning_tool']['rules'] or d['reasoning_tool']['excluded'] or d.get('procedures'):
        return 4
    if d['propositions'] or d['causal_claims'] or d['concepts'] or d.get('effects') or d.get('instruments') or d.get('instrument_links'):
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
            r.error('topic', f"{t['name']} is a base evidence type; do not declare it" +
                    (' (new since January 2027: remove the declaration, then see PATTERNS.md, section 4, for how it is graded)'
                     if t['name'] == 'quasi-experimental' else ''))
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
    cited = {s['source'] for x in d.get('procedures', []) for s in x['sources']}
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
        quasi = [t] + [p.get('evidence_type') for p in d['propositions'] if p.get('source') == s['id']]
        if s.get('status') != 'dropped' and not s.get('design') and any(types.get(x) == 'quasi-experimental' for x in quasi):
            r.warn(s['id'], 'counts as quasi-experimental but has no design: say what makes the groups it compares similar, or type it as observational')
        both = sorted(set(s.get('links_checked', [])) & set(s.get('links_partly_checked', [])))
        if both:
            r.error(s['id'], f"{', '.join(both)} is listed in both links_checked and links_partly_checked")
        cur = s.get('currency', {})
        if cur.get('status') == 'superseded' and cur.get('superseded_by', '').strip() == '':
            r.error(s['id'], 'a superseded source names what superseded it in superseded_by')
    # The research log. It never affects a grade, so an incomplete log is a warning.
    links = d.get('citation_links', [])
    logged = set()
    for x in links:
        where = f"citation link from {x['from']}"
        refs(where, [x['from']] + ([x['source']] if x.get('source') else []), 'source')
        if x.get('source') == x['from']:
            r.error(where, 'links the source to itself')
        for end in {('source', x.get('source')), ('work', x['work'].strip().casefold())}:
            if end[1] and (x['from'], x['direction'], end) in logged:
                r.error(where, f"{x['work']} is logged more than once as {x['direction']}")
                break
            logged.add((x['from'], x['direction'], end))
    steps = source_steps(d)
    for s in d['sources']:
        if s.get('found_by') == 'citation':
            if not any(x.get('source') == s['id'] for x in links):
                r.error(s['id'], 'was found by citation, but no citation link leads to it')
            elif s['id'] not in steps:
                r.warn(s['id'], 'its step is unknown: the citation links to it do not start from a source found by search or supplied')
    unlogged = [s['id'] for s in d['sources'] if not s.get('found_by')]
    if unlogged and (links or len(unlogged) < len(d['sources'])):
        r.warn('sources', 'research depth is incomplete, because found_by is missing for ' + ', '.join(unlogged))
    active = [p for p in d['problems'] if p['status'] == 'active']
    if not active:
        r.gap(1, 'topic', 'no recurring problem is recorded')

    # Stage 2: patterns.
    if stage >= 2:
        answered = {p.get('problem') for p in d['patterns']}
        for pr in active:
            if pr['id'] not in answered:
                r.gap(2, pr['id'], 'no pattern answers this problem')
    for p in d['patterns']:
        if descriptive(p):
            r.warn(p['id'], 'is descriptive, so it is not graded: confirm that it states a distinction, and not what actors do about a problem')
        else:
            refs(p['id'], [p['problem']], 'problem')
            refs(p['id'], p['arrangement']['propositions'], 'proposition')
        refs(p['id'], p.get('rationale', []) + p.get('limited_by', []) + p.get('hypotheses', []), 'causal claim')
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
        mark = marker(p)
        read = [i for i in p.get('arrangement', {}).get('propositions', []) if props.get(i, {}).get('marker') == 'read']
        if mark in ('read', 'partly inferred') and stage >= 3 and not read:
            r.error(p['id'], f'the arrangement is marked {mark} but cites no read proposition')
        if mark in ('inferred', 'partly inferred'):
            r.warn(p['id'], f'the arrangement is {mark}: the problem is documented, the response is not fully documented')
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
                    r.error(p['id'], f"{i} was not checked against the full text of {readings(d)[i]['source']}, so the pattern cannot be reviewed")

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
        if descriptive(p):
            if stage >= 3:
                if not p.get('concepts'):
                    r.gap(3, p['id'], 'is descriptive but names no concept that defines the distinction')
                if not item_sources(d, p['id']):
                    r.gap(3, p['id'], 'is descriptive but none of its expected answers rests on a read proposition')
            continue
        for i in p['rationale']:
            if i in hypotheses:
                r.error(p['id'], f'{i} is a hypothesis: no read proposition states it, so it cannot be part of the rationale')
        for i in p.get('hypotheses', []):
            if i in claims and i not in hypotheses:
                r.warn(p['id'], f'{i} is listed as a hypothesis but a read proposition now states it')
        if stage >= 3 and not [i for i in p['rationale'] if i in claims and i not in hypotheses]:
            r.gap(3, p['id'], 'has no causal claim in its rationale')
    for e in d.get('effects', []):
        refs(e['id'], [e['source']], 'source')
        refs(e['id'], [e['pattern']], 'pattern')
        refs(e['id'], [e['claim']], 'causal claim')
        cited.add(e['source'])
        p = patterns.get(e['pattern'])
        if p and descriptive(p):
            r.error(e['id'], f"{p['id']} is descriptive, so it has no effect for a study to report")
        elif p and e['claim'] not in p['rationale'] + p.get('limited_by', []) + p.get('hypotheses', []):
            r.error(e['id'], f"{p['id']} does not list {e['claim']} in rationale, limited_by or hypotheses")
        if e.get('evidence_type') and e['evidence_type'] not in types:
            r.error(e['id'], f"evidence type {e['evidence_type']} is neither a base type nor declared in topic.evidence_types")
        if e.get('locator_checked') is False:
            r.warn(e['id'], 'the locator could not be confirmed in the source as opened')
        if e.get('resolved_by') and e['resolved_by'] not in ok_rulings:
            r.error(e['id'], f"{e['resolved_by']} is not an accepted ruling, so it cannot resolve a contradiction")
        if open_effect(d, e):
            r.warn(e['id'], f"reports a result against {e['claim']} ({e['match']} match). The grade does not change until a reviewer decides what it means")
        if e['bearing'] == 'supports' and e['claim'] in hypotheses:
            r.warn(e['id'], f"supports the hypothesis {e['claim']}; if the source states the cause and the effect, add a read proposition to stated_by")
    check_instruments(d, r, refs, stage)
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
                r.warn(c['id'], f"contradicts {x['pattern']}, which " + ('is not graded; a ruling must resolve it'
                       if descriptive(patterns.get(x['pattern'], {})) else 'loses 1 grade until a ruling resolves it'))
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
        plain = [i for i in (pr['from'], pr['to']) if descriptive(patterns.get(i, {}))]
        if plain and pr['type'] not in ('requires', 'refines'):
            r.error(pr['id'], f"{plain[0]} is descriptive and has no effects, so its relationships are requires or refines")
        if not pr['claims'] and not plain:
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
    for x in d.get('procedures', []):
        refs(x['id'], [s['source'] for s in x['sources']], 'source')
        parts = {y['pattern'] for y in x['patterns']}
        refs(x['id'], sorted(parts), 'pattern')
        for i in sorted({i for y in x['steps'] + x['ensures'] for i in y.get('patterns', [])} - parts):
            r.error(x['id'], f'{i} is named in a step or in ensures, but not in the patterns the procedure combines')
        if stage >= 4 and not parts:
            r.gap(4, x['id'], 'names no pattern, so it is not described as a combination of patterns')
        if stage >= 4 and not x['ensures']:
            r.gap(4, x['id'], 'does not say what the combination ensures')
        for y in x['ensures']:
            if not y['patterns']:
                r.error(x['id'], f"names no pattern that this depends on: {y['text']}")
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


def check_instruments(d, r, refs, stage):
    """Instruments and the links between them (PATTERNS.md, section 16). They never affect a grade."""
    props = {p['id']: p for p in d['propositions']}
    has = lambda ids: any(props.get(i, {}).get('marker') == 'read' for i in ids)
    status = {x['id']: x['status'] for x in d.get('instruments', [])}
    for x in d.get('instruments', []):
        refs(x['id'], x['propositions'], 'proposition')
        refs(x['id'], x.get('patterns', []), 'pattern')
        if stage >= 3 and not has(x['propositions']):
            r.gap(3, x['id'], 'rests on no read proposition')
        # Dates can be a year or a month, so compare only as far as both go.
        a, b = x.get('from', ''), x.get('until', '')
        n = min(len(a), len(b))
        if n and a[:n] > b[:n]:
            r.error(x['id'], f'ends ({b}) before it starts ({a})')
    seen = set()
    for x in d.get('instrument_links', []):
        where = f"{x['from']} {x['type']} {x['to']}"
        refs(where, [x['from'], x['to']], 'instrument')
        refs(where, x['propositions'], 'proposition')
        if x['from'] == x['to']:
            r.error(where, 'links the instrument to itself')
        if (x['from'], x['type'], x['to']) in seen:
            r.error(where, 'is listed more than once')
        seen.add((x['from'], x['type'], x['to']))
        if x['marker'] == 'read' and not has(x['propositions']):
            r.error(where, 'is marked read but cites no read proposition')
        if x['type'] == 'replaces' and status.get(x['from']) == status.get(x['to']) == 'in force':
            r.warn(where, 'both are recorded as in force; check the status of the one that was replaced')


def instrument_links(d, i):
    """The links from and to an instrument, as text."""
    return [f"{x['from']} {x['type']} {x['to']} ({x['marker']}): {x['explanation']}" +
            (f" ({', '.join(x['propositions'])})" if x['propositions'] else '') for x in d.get('instrument_links', []) if i in (x['from'], x['to'])]


def instrument_dates(x):
    """When an instrument applies, such as 'from 2024-04 until 2027'."""
    return ' '.join(f'{k} {x[k]}' for k in ('from', 'until') if x.get(k)) or 'not recorded'


def instrument_status(x):
    return x['status'] + (f". {x['status_note']}" if x.get('status_note') else '')


def summary(d):
    rows = []
    depth = depths(d)
    claims = {c['id']: c for c in d['causal_claims']}
    for p in d['patterns']:
        rows.append(dict(
            id=p['id'], name=p['name'], kind=p.get('kind', 'practice'), strength=pattern_strength(d, p), contested=bool(against(d, p)),
            arrangement=marker(p), status=p['status'], research_depth=depth_text(depth[p['id']]),
            claims={i: claim_strength(d, claims[i]) for i in p.get('rationale', []) + p.get('hypotheses', []) if i in claims},
            contested_claims=[i for i in p.get('rationale', []) if i in claims and against(d, claims[i])]))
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
                if x['kind'] == 'descriptive':
                    print(f"  {x['id']} {x['strength']} (descriptive; {x['status']})")
                    continue
                graded = ', '.join(f'{k} {v}' + (' and contested' if k in x['contested_claims'] else '') for k, v in x['claims'].items())
                print(f"  {x['id']} {x['strength']}{', contested' if x['contested'] else ''} (arrangement {x['arrangement']}; {x['status']}): {graded}")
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
    known = {x['id'] for k in KINDS for x in d.get(k, [])} | {x['id'] for x in d['reasoning_tool']['rules']} | \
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


def procedure_rows(x):
    """(label, text) pairs of a procedure, for the reading view and the site."""
    return [[k, v if isinstance(v, str) else ' '.join(v) or 'None'] for k, v in procedure_fields(x)]


def procedure_fields(x):
    rows = [('Summary', x['summary'])] if x.get('summary') else []
    rows += [('Sources', ', '.join(f"{s['source']}, {s['locator']}" for s in x['sources'])),
             ('Steps', [f"Step {n}. {s['who']}: {s['action']}" + (f" ({', '.join(s['patterns'])})" if s.get('patterns') else '') for n, s in enumerate(x['steps'], 1)]),
             ('Patterns combined', [f"{y['pattern']}: {y['role']}" for y in x['patterns']]),
             ('What the combination ensures', [f"{y['text'].rstrip('.')} (depends on {', '.join(y['patterns'])})." for y in x['ensures']]),
             ('Parts no pattern describes', x['missing'])]
    for k, label in (('limits', 'Limits of this description'), ('notes', 'Notes')):
        if x.get(k):
            rows.append((label, x[k]))
    return rows


def draft(d):
    claims = {c['id']: c for c in d['causal_claims']}
    depth = depths(d)
    t = d['topic']
    out = [f"# {t['name']}", '', 'Generated by `python patterns.py render`. Edit the JSON file, not this view.', '',
           '## Topic and scope', '', '**In scope:**', '', *[f'- {x}' for x in t['in_scope']], '',
           '**Out of scope:**', '', *[f'- {x}' for x in t['out_of_scope']]]
    if t.get('period'):
        out += ['', f"**Period:** {t['period']}"]
    out += ['', '## Patterns', '', table(['Id', 'Pattern', 'Problem', 'Evidence strength', 'Research depth', 'Arrangement', 'Status'],
            [[p['id'], p['name'], p.get('problem', 'none: descriptive'), strength_text(d, p), depth_short(depth[p['id']]), marker(p), p['status']]
             for p in d['patterns']])]
    for p in d['patterns']:
        qs = ' '.join(f"{q['id']}. {q['question']} Expected: {q['expected']}" +
                      (f" ({', '.join(q['propositions'])})" if q['propositions'] else '') for q in p['competency_questions'])
        if descriptive(p):
            rows = [['Kind', 'Descriptive: a distinction that records must show'], ['Scenario', p['scenario']],
                    ['Requirement', p['requirement']], ['Competency questions', qs]]
        else:
            rows = [['Problem', p['problem']], ['Scenario', p['scenario']],
                    ['Arrangement', f"{p['arrangement']['text']} ({p['arrangement']['marker']})"],
                    ['Requirement', p['requirement']], ['Forces', ' '.join(p['forces'])], ['Competency questions', qs],
                    ['Rationale', ', '.join(f'{i} ({strength_text(d, claims[i])})' for i in p['rationale'] if i in claims)]]
        if p.get('hypotheses'):
            rows.append(['Hypotheses outside the rationale', ', '.join(p['hypotheses'])])
        if p.get('limited_by'):
            rows.append(['Limited by', ', '.join(p['limited_by'])])
        if effects_on(d, p['id']):
            rows.append(['Effect evidence', ', '.join(f"{e['id']} ({e['bearing']}, {e['match']} match)" for e in effects_on(d, p['id']))])
        rows.append(['Evidence strength', strength_text(d, p) + (f'. {contested_text(d, p)}' if against(d, p) else '')])
        used = [x['id'] for x in d.get('instruments', []) if p['id'] in x.get('patterns', [])]
        if used:
            rows.append(['Instruments that show it', ', '.join(used)])
        rows.append(['Research depth', depth_text(depth[p['id']])])
        out += ['', f"### {anchor(p['id'])}: {p['name']}", '', table(['Field', 'Content'], rows)]
    out += ['', '## Recurring problems', '', table(['Id', 'Problem', 'Who faces it', 'Sources', 'Status'],
            [[anchor(x['id']), x['statement'], ', '.join(x['faced_by']), ', '.join(s['source'] for s in x['sources']),
              x['status'] + (f" ({x['dropped_reason']})" if x['status'] == 'dropped' else '')] for x in d['problems']])]
    if d.get('instruments'):
        out += ['', '## Instruments', '', 'The policies, programmes, rules and standards that exist in this setting. A record says what is in place. It does not say whether it works.', '',
                table(['Id', 'Instrument', 'Kind', 'Issued by', 'Status', 'Dates', 'Terms', 'Checked on', 'Read in', 'Patterns'],
                      [[anchor(x['id']), x['name'], x['kind'], x['issued_by'], instrument_status(x), instrument_dates(x), x.get('terms', ''), x['checked_on'],
                        ', '.join(x['propositions']), ', '.join(x.get('patterns', []))] for x in d['instruments']])]
    if d.get('instrument_links'):
        out += ['', 'Links between instruments:', '', table(['From', 'Link', 'To', 'How', 'Marker', 'Read in'],
                [[x['from'], x['type'], x['to'], x['explanation'], x['marker'], ', '.join(x['propositions'])] for x in d['instrument_links']])]
    out += ['', '## Causal claims', '', table(['Id', 'Cause', 'Effect', 'Mechanism', 'Conditions', 'Evidence', 'Strength', 'Stated by', 'Other support', 'Limited by'],
            [[anchor(c['id']), c['cause'], c['effect'], c['mechanism'], c['conditions'], ', '.join(c['evidence_types']),
              strength_text(d, c), ', '.join(c['stated_by']) or 'none', ', '.join(c['propositions']),
              ', '.join(c.get('limited_by', []))] for c in d['causal_claims']])]
    if d.get('effects'):
        out += ['', '## Effect evidence', '', 'What studies report about the effect of a pattern. It does not change a grade.', '',
                table(['Id', 'Source and locator', 'Pattern', 'Claim', 'Match', 'Comparison', 'Result', 'Bearing on the claim', 'Conditions'],
                      [[anchor(e['id']), f"{e['source']}, {e['locator']}" + (' (locator unconfirmed)' if e.get('locator_checked') is False else ''), e['pattern'], e['claim'],
                        e['match'] + (f" ({e['match_note']})" if e.get('match_note') else ''), e['comparison'], e['result'],
                        e['bearing'] + (f" (resolved by {e['resolved_by']})" if e.get('resolved_by') else ''), e['conditions']] for e in d['effects']])]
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
    if d.get('procedures'):
        out += ['', '## Procedures', '', 'Published procedures, described as combinations of patterns.']
    for x in d.get('procedures', []):
        out += ['', f"### {anchor(x['id'])}: {x['name']}", '', table(['Field', 'Content'], procedure_rows(x))]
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
    if d.get('citation_links'):
        out += ['', '## Citation links', '', 'The research log: works that a source cites, or that cite it. Research depth is computed from it.', '',
                table(['From', 'Direction', 'Work', 'Followed'],
                      [[x['from'], x['direction'], x['work'], x.get('source') or 'no' + (f" ({x['note']})" if x.get('note') else '')]
                       for x in d['citation_links']])]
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
            'causal_claims': [], 'effects': [], 'pattern_relationships': [], 'cases': [], 'procedures': [], 'instruments': [], 'instrument_links': [], 'reasoning_tool': {'rules': [], 'excluded': []},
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


# The answers to the starting questions in AGENTS.md. The domain template's WORK.md holds the same section.
STARTING_BRIEF = """## Starting brief

The agent records the answers to the [starting questions](AGENTS.md#starting-questions) here. Status is "from the user" or "provisional".

| Question | Answer | Status |
| --- | --- | --- |
| Use | Not recorded | |
| Scope | Not recorded | |
| Sources | Not recorded | |
| Depth | Not recorded | |

"""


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
                                    'The checker and core files in this folder come from that version.\n\n' + STARTING_BRIEF + '## Stages\n\n'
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
    print(f'Created {folder}. Next: record the starting brief in WORK.md, then stage 1 in AGENTS.md.')
    return 0


def cmd_fingerprint(args):
    d = load(args.file)
    p = next((p for p in d['patterns'] if p['id'] == args.pattern), None)
    if not p:
        raise SystemExit(f'{args.pattern} is not a pattern in {args.file}')
    print(fingerprint(d, p))
    return 0


def cmd_depth(args):
    d = load(args.file)
    r, _ = check(d)
    if r.errors:
        raise SystemExit(f'{len(r.errors)} errors in {args.file}; fix them first (patterns.py check).')
    all_depths = depths(d)
    if args.item:
        if args.item not in all_depths:
            raise SystemExit(f'{args.item} is not a pattern, concept, causal claim or pattern relationship in {args.file}')
        x = all_depths[args.item]
        if args.json:
            print(json.dumps({'id': args.item, **x}, indent=2, ensure_ascii=False))
            return 0
        print(f'{args.item}: {depth_text(x)}\n')
        print(table(['Source', 'Citation', 'Found by', 'Step', 'Read', 'Links checked', 'Used by the item'],
                    [[t['source'], t['citation'], t['found_by'] or 'not recorded', 'not recorded' if t['step'] is None else t['step'],
                      t['access'] or 'not recorded', ', '.join(t['links_checked']) or 'no', 'yes' if t['used'] else 'no'] for t in x['trail']]))
        way = x['links_on_the_way']
        if way and way['found']:
            print(f"\nLinks from sources on the way, which the item does not rest on: {way['found']} found, {way['followed']} followed.")
        print(f"\nLinks not followed: {len(x['unfollowed'])}")
        for u in x['unfollowed']:
            print(f"  - {u['from']} {u['direction']} {u['work']}" + (f" ({u['note']})" if u.get('note') else '') + (' [from a source on the way]' if u.get('on_the_way') else ''))
        return 0
    order = sorted(all_depths, key=lambda i: depth_key(all_depths[i]))
    if args.json:
        print(json.dumps([{'id': i, **all_depths[i]} for i in order], indent=2, ensure_ascii=False))
        return 0
    print('Research depth, thinnest first. It measures how far the research went, not how strong the evidence is.')
    for key in DEPTH_KINDS:
        rows = [i for i in order if any(x['id'] == i for x in d[key])]
        if rows:
            print(f"\n{KINDS[key].capitalize()}s:")
            for i in rows:
                print(f'  {i} {depth_text(all_depths[i])}')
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
    i.add_argument('--prefix', required=True, help='identifier prefix, for example ABC-')
    i.set_defaults(run=cmd_init)
    f = sub.add_parser('fingerprint', help='print the fingerprint a reviewer records when marking a pattern reviewed')
    f.add_argument('file')
    f.add_argument('pattern')
    f.set_defaults(run=cmd_fingerprint)
    h = sub.add_parser('depth', help='show how far the research behind each item went, thinnest first')
    h.add_argument('file')
    h.add_argument('item', nargs='?', help='1 item, to see its sources and the links not followed')
    h.add_argument('--json', action='store_true')
    h.set_defaults(run=cmd_depth)
    import sitegen  # imported here because sitegen imports this module
    sitegen.add_commands(sub)
    args = ap.parse_args(argv)
    return args.run(args)


if __name__ == '__main__':
    sys.exit(main())
