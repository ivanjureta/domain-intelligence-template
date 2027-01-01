"""Run the improvement loop on a pattern-first DIF domain (see LOOP.md).

    python loop.py plan patterns.json [--today YYYY-MM-DD] [--limit N] [--json]
    python loop.py queue patterns.json [--base REF-OR-FILE] [--view PATH] [--json]
    python loop.py preview patterns.json RULING-ID

plan     lists the work for the next run, highest priority first. Each item comes from
         something the checker found: an error, a gap, a weak or contradicted claim,
         a hypothesis, an unconfirmed reading, a source due for a currency check.
queue    lists what a reviewer should decide, highest risk first: proposed rulings and
         every change since the base version (a file, or a Git ref such as main).
preview  shows which grades would change if a proposed ruling were accepted.

The loop never marks a pattern reviewed and never accepts a ruling. Only a reviewer does.
"""
import argparse
import copy
import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import patterns as pt

DEFAULT_INTERVAL = 90


# Dependencies: which patterns rest on an element.

def dependants(d):
    """Map every identifier to the set of patterns that rest on it."""
    claims = {c['id']: c for c in d['causal_claims']}
    props = {p['id']: p for p in d['propositions']}
    out = {}

    def add(i, p):
        out.setdefault(i, set()).add(p)

    for p in d['patterns']:
        pid = p['id']
        add(pid, pid)
        if 'problem' in p:
            add(p['problem'], pid)
        for i in p.get('concepts', []):
            add(i, pid)
        cl, pp = pt.support(d, p)
        for c in cl:
            add(c['id'], pid)
        for i in p.get('hypotheses', []):
            add(i, pid)
        for i in pp:
            add(i, pid)
            src = props.get(i, {}).get('source')
            if src:
                add(src, pid)
        for i in pp:
            for j in props.get(i, {}).get('derived_from', []):
                add(j, pid)
    for c in d['cases']:
        for x in c['patterns']:
            add(c['id'], x['pattern'])
        for x in c['claims']:
            for pid in out.get(x['claim'], set()):
                add(c['id'], pid)
    for e in d.get('effects', []):
        for pid in {e['pattern']} | out.get(e['claim'], set()):
            add(e['id'], pid)
            add(e['source'], pid)
    for x in d.get('procedures', []):
        for y in x['patterns']:
            add(x['id'], y['pattern'])
            for s in x['sources']:
                add(s['source'], y['pattern'])
    for x in d.get('instruments', []):
        for pid in x.get('patterns', []):
            add(x['id'], pid)
    for r in d['pattern_relationships']:
        add(r['id'], r['from'])
        add(r['id'], r['to'])
    for c in claims.values():
        for i in c['stated_by'] + c['propositions']:
            out.setdefault(i, set())
    return out


def reach(dep, i):
    return sorted(dep.get(i, set()))


# The plan: work for the next run.

TIERS = ['fix-error', 'resolve-contradiction', 'replace-superseded', 'strengthen-weakest', 'state-hypothesis',
         'confirm-reading', 'document-arrangement', 'find-actual-case', 'check-currency', 'run-search', 'close-gap']


def plan(d, today=None):
    today = today or date.today()
    r, _ = pt.check(d, 4 if pt.present_stage(d) >= 2 else None)
    dep = dependants(d)
    props = pt.readings(d)
    sources = {s['id']: s for s in d['sources']}
    claims = {c['id']: c for c in d['causal_claims']}
    practice = [p for p in d['patterns'] if not pt.descriptive(p)]
    items = []

    def item(kind, target, action, why):
        items.append(dict(id=f'{kind}:{target}', kind=kind, target=target, action=action, why=why,
                          patterns=reach(dep, target)))

    for e in r.errors:
        target = e.split(':', 1)[0]
        item('fix-error', target, 'Fix the error the checker reports.', e)
    if r.errors:
        return sorted(items, key=key)

    for c in d['causal_claims']:
        for k in pt.contradictions(d, 'claims', c['id']):
            item('resolve-contradiction', c['id'],
                 f'Compare {c["id"]} with case {k}. Propose a ruling that narrows the conditions of the claim, '
                 'records the case as outside them, or accepts the lower grade.',
                 f'Actual case {k} contradicts {c["id"]}, which has lost 1 grade.')
    for p in d['patterns']:
        for k in pt.contradictions(d, 'patterns', p['id']):
            item('resolve-contradiction', p['id'], f'Compare {p["id"]} with case {k} and propose a ruling.',
                 f'Actual case {k} contradicts {p["id"]}' + ('.' if pt.descriptive(p) else ', which has lost 1 grade.'))
    for e in d.get('effects', []):
        if pt.open_effect(d, e):
            item('resolve-contradiction', e['id'],
                 f"Compare {e['claim']} with what {e['source']} reports. Propose a ruling that narrows the conditions of the claim, "
                 'adds a limiting proposition that lowers its grade, or says why the study does not bear on it.',
                 f"{e['id']} reports a result against {e['claim']} ({e['match']} match). The grade has not changed.")

    stating = {}
    for c in d['causal_claims']:
        for i in c['stated_by']:
            stating.setdefault(props.get(i, {}).get('source'), []).append(c['id'])
    for s in d['sources']:
        cur = s.get('currency', {})
        if cur.get('status') in ('superseded', 'withdrawn') and s['id'] in stating:
            item('replace-superseded', s['id'],
                 f"Re-read the propositions from {s['id']} against {cur.get('superseded_by', 'its successor')}; "
                 'propose new propositions read from the current source.',
                 f"{s['id']} is {cur['status']} but states {', '.join(sorted(set(stating[s['id']])))}.")

    grades = {i: pt.claim_strength(d, c) for i, c in claims.items()}
    weakest = {}
    for p in practice:
        g = [grades[i] for i in p['rationale'] if i in grades]
        if not g:
            continue
        low = min(g, key=pt.GRADES.index)
        for i in p['rationale']:
            if grades.get(i) == low and low in ('weak', 'moderate'):
                weakest.setdefault(i, []).append(p['id'])
    for i, ps in weakest.items():
        # Contrary effect evidence has its own item and lowers no grade, so only what lowered this one counts here.
        studies = {e['id'] for e in d.get('effects', [])}
        against = [j for j in pt.against(d, claims[i]) if j not in studies]
        if grades[i] == 'weak' and against:
            item('strengthen-weakest', i, f"Compare the evidence that states {i} with what goes against it ({', '.join(against)}). "
                 'Look for what differs, such as the actors or the conditions, and propose narrower conditions or separate claims.',
                 f"{i} is weak and contested, and is the weakest claim of {', '.join(ps)}. Another observational or quasi-experimental study that states it would not raise the grade.")
            continue
        want = 'observational evidence from a second independent source, or quasi-experimental or experimental evidence' \
            if grades[i] == 'weak' else 'experimental evidence'
        item('strengthen-weakest', i, f'Search for {want} that states {i}.',
             f"{i} is {grades[i]} and is the weakest claim of {', '.join(ps)}.")
    for p in d['patterns']:
        for i in p.get('hypotheses', []):
            if grades.get(i) == 'hypothesis':
                item('state-hypothesis', i, f'Search for a source that states {i}. If one does, propose moving it into the rationale of {p["id"]}.',
                     f'{i} is a hypothesis: no read proposition states it.')

    unread = {}
    for p in d['patterns']:
        for i in pt.unconfirmed(d, p):
            unread.setdefault(props[i]['source'], set()).add(i)
    for sid, ps in unread.items():
        studies = ps & {e['id'] for e in d.get('effects', [])}
        noun = pt.plural(len(ps), 'reading') if studies else f'{len(ps)} propositions'
        access = sources[sid].get('access', 'not recorded')
        item('confirm-reading', sid, f'Open the full text of {sid} and confirm {noun}: {", ".join(sorted(ps))}.',
             f'Access is {access}' + (', and some locators are unconfirmed.' if any(props[i].get('locator_checked') is False for i in ps) else '.'))

    for p in practice:
        if p['arrangement']['marker'] != 'read':
            item('document-arrangement', p['id'], f'Search for a source that describes how actors carry out the arrangement of {p["id"]}.',
                 f"The arrangement is {p['arrangement']['marker']}.")
    actual = {c['id'] for c in d['cases'] if c['kind'] == 'actual'}
    for rel in d['pattern_relationships']:
        if not set(rel['cases']) & actual:
            item('find-actual-case', rel['id'], f"Search for a documented case that applies {rel['from']} and {rel['to']}.",
                 f"Only hypothetical cases apply {rel['id']}." if rel['cases'] else f"No case applies {rel['id']}.")
    scored = {x['pattern'] for c in d['cases'] if c['kind'] == 'actual' for x in c['patterns'] if x['arrangement'] in ('present', 'absent')}
    for p in practice:
        if p['id'] not in scored:
            item('find-actual-case', p['id'], f"Search for a documented case that reports both whether the arrangement of {p['id']} was in place and the outcome, "
                 'such as an audit report or an enforcement action.', f"No actual case records whether the arrangement of {p['id']} was present.")

    watch = d['topic'].get('watch', {})
    days = min([watch.get('interval_days', DEFAULT_INTERVAL)] +
               [x['days'] for x in pt.active_rules(d).get('source-check-interval', [])])
    due = today - timedelta(days=days)
    for s in d['sources']:
        if s.get('status') == 'dropped':
            continue
        cur = s.get('currency')
        if not cur:
            item('check-currency', s['id'], f"Check whether {s['id']} is still current: superseded, amended, withdrawn or not yet in force.",
                 'Its currency has never been checked.')
        elif date.fromisoformat(cur['checked_on']) <= due:
            item('check-currency', s['id'], f"Check whether {s['id']} is still current.", f"Last checked on {cur['checked_on']}, more than {days} days ago.")
        elif cur['status'] == 'not yet in force' and cur.get('in_force_from') and date.fromisoformat(cur['in_force_from']) <= today:
            item('check-currency', s['id'], f"{s['id']} is now in force; check the final text against the propositions read from it.",
                 f"In force from {cur['in_force_from']}.")
    for x in d.get('instruments', []):
        now = today.isoformat()
        start, end = x.get('from'), x.get('until')
        if x['status'] == 'proposed' and start and start < now[:len(start)]:
            why = f'It is recorded as proposed, but was due to start in {start}.'
        elif x['status'] in ('in force', 'paused') and end and end < now[:len(end)]:
            why = f"It is recorded as {x['status']}, but was due to end in {end}."
        elif x['status'] != 'ended' and date.fromisoformat(x['checked_on']) <= due:
            why = f"Last checked on {x['checked_on']}, more than {days} days ago."
        else:
            continue
        item('check-currency', x['id'], f"Check the status, dates and terms of {x['id']}.", why)
    for n, q in enumerate(watch.get('searches', []), 1):
        if not q.get('last_run') or date.fromisoformat(q['last_run']) <= due:
            item('run-search', f'search {n}', f"Run the watch search \"{q['query']}\". Add new material as candidate sources and propositions.",
                 'Never run.' if not q.get('last_run') else f"Last run on {q['last_run']}.")
    for stage, g in r.gaps:
        item('close-gap', g.split(':', 1)[0], f'Close the stage {stage} gap.', g)
    return sorted(items, key=key)


def key(x):
    return (TIERS.index(x['kind']), -len(x['patterns']), x['target'])


# The review queue: what the reviewer decides.

def accept(d, ruling_id):
    after = copy.deepcopy(d)
    x = next(x for x in after['review'].get('rulings', []) if x['id'] == ruling_id)
    x['status'] = 'accepted'
    x.setdefault('decided', {'by': 'preview', 'on': date.today().isoformat()})
    return after


def preview(d, ruling_id):
    """Grades that change if the ruling were accepted."""
    return grade_changes(d, accept(d, ruling_id))


def effects(d, ruling_id):
    """Everything that changes if the ruling were accepted: grades, findings and patterns that could not be reviewed."""
    after = accept(d, ruling_id)
    out = [f'{i} {a} to {b}' for i, (a, b) in sorted(grade_changes(d, after).items())]
    before, _ = pt.check(d, 4)
    now, _ = pt.check(after, 4)
    new = [e for e in now.errors if e not in before.errors]
    demoted = [e.split(':')[0] for e in new if e.endswith('a pattern is checked only when every stage check passes')]
    if demoted:
        out.append('would return from checked to candidate: ' + ', '.join(demoted))
    out += [f'new error: {e}' for e in new if e.split(':')[0] not in demoted]
    out += [f'new gap: {g}' for _, g in now.gaps if g not in [x for _, x in before.gaps]]
    out += [f'new warning: {w}' for w in now.warnings if w not in before.warnings]
    kinds = {x['id']: (x.get('rule') or {}).get('kind') for x in d['review'].get('rulings', [])}
    if kinds.get(ruling_id) == 'review-needs-full-text':
        blocked = [p['id'] for p in d['patterns'] if pt.unconfirmed(d, p)]
        if blocked:
            out.append('could not be marked reviewed until their readings are confirmed: ' + ', '.join(blocked))
    return out


def grades(d):
    out = {c['id']: pt.claim_strength(d, c) for c in d['causal_claims']}
    out.update({p['id']: pt.pattern_strength(d, p) for p in d['patterns']})
    return out


def grade_changes(before, after):
    a, b = grades(before), grades(after)
    return {i: (a.get(i, 'new'), b[i]) for i in b if a.get(i) != b[i]}


def rises(change):
    old, new = change
    return old != 'new' and new in pt.GRADES and old in pt.GRADES and pt.GRADES.index(new) > pt.GRADES.index(old)


def doubt(d, ids):
    """1, plus 1 if any reading involved is unconfirmed or partial, plus 1 if it rests on 1 origin or an interested source."""
    props = pt.readings(d)
    sources = {s['id']: s for s in d['sources']}
    claims = {c['id']: c for c in d['causal_claims']}
    patterns = {p['id']: p for p in d['patterns']}
    instruments = {x['id']: x for x in d.get('instruments', [])}
    pp, cl = set(), set()
    for i in ids:
        if i in patterns:
            c, q = pt.support(d, patterns[i])
            cl |= {x['id'] for x in c}
            pp |= set(q)
        elif i in claims:
            cl.add(i)
        elif i in props:
            pp.add(i)
        elif i in instruments:
            pp |= set(instruments[i]['propositions'])
        elif i in sources:
            pp |= {k for k, p in props.items() if p.get('source') == i}
    for i in cl:
        pp |= set(claims[i]['stated_by'] + claims[i]['propositions'])
    read = [props[i] for i in pp if i in props and props[i].get('marker', 'read') == 'read' and props[i].get('source') in sources]
    partial = any(p.get('locator_checked') is False or sources[p['source']].get('access', 'not recorded') != 'full text' for p in read)
    single = any(len({sources[props[j]['source']].get('origin', props[j]['source'])
                      for j in claims[i]['stated_by'] if props.get(j, {}).get('source') in sources}) == 1 for i in cl)
    interested = any(sources[p['source']]['interest']['interested'] for p in read)
    return 1 + partial + (single or interested)


SECTIONS = [('patterns', 'pattern'), ('causal_claims', 'causal claim'), ('propositions', 'proposition'),
            ('sources', 'source'), ('cases', 'case'), ('concepts', 'concept'), ('problems', 'problem'),
            ('pattern_relationships', 'pattern relationship'), ('effects', 'effect evidence'), ('procedures', 'procedure'),
            ('instruments', 'instrument')]


def queue(d, base=None):
    dep = dependants(d)
    entries = []

    def entry(target, change, consequence, dbt, decide, patterns=None):
        patterns = reach(dep, target) if patterns is None else patterns
        entries.append(dict(target=target, change=change, consequence=consequence, doubt=dbt,
                            risk=consequence * dbt, patterns=patterns, decide=decide))

    for x in d['review'].get('rulings', []):
        if x['status'] != 'proposed':
            continue
        if x.get('rule'):
            ch = preview(d, x['id'])
            eff = effects(d, x['id'])
            moved = sorted(i for i in ch if any(p['id'] == i for p in d['patterns']))
            text = f"Proposed ruling, checker rule {x['rule']['kind']}. " + (
                'If accepted: ' + '; '.join(eff) + '.' if eff else 'If accepted, nothing in this domain changes now.')
            entry(x['id'], text, 3, 2 if eff else 1, 'Accept, reject or amend the ruling: ' + x['text'], moved or sorted(x['affects']))
        else:
            entry(x['id'], 'Proposed ruling with no checker rule; it would be applied by hand.', 3, 2,
                  'Accept, reject or amend the ruling: ' + x['text'], sorted(x['affects']))

    if base is not None:
        if base['topic'] != d['topic']:
            fields = sorted(k for k in set(base['topic']) | set(d['topic']) if base['topic'].get(k) != d['topic'].get(k))
            heavy = bool({'evidence_types', 'in_scope', 'out_of_scope'} & set(fields))
            entry('topic', 'Changed: ' + ', '.join(fields) + '.', 3 if heavy else 1, 1,
                  'Check the change to the topic' + (': evidence types and scope decide how every claim is graded.' if heavy else '.'),
                  [p['id'] for p in d['patterns']] if heavy else [])
        changes = grade_changes(base, d)
        reviewed = {p['id'] for p in base['patterns'] if p['status'] == 'reviewed'}
        for section, kind in SECTIONS:
            old = {x['id']: x for x in base.get(section, [])}
            new = {x['id']: x for x in d.get(section, [])}
            for i in sorted(set(old) | set(new)):
                if i in new and old.get(i) == new[i] and i not in changes:
                    continue
                against = section == 'effects' and 'contradicts' in (old.get(i, {}).get('bearing'), new.get(i, {}).get('bearing'))
                if i not in new:
                    entry(i, f'The {kind} was removed.' + (' It reported a result against a claim.' if against else ''), 3 if i in reviewed or against else 2, 1, f'Confirm that {i} should be removed.',
                          reach(dependants(base), i))
                    continue
                parts, consequence = [], 1
                if i not in old:
                    parts.append(f'New {kind}.')
                    consequence = 2 if section in ('patterns', 'causal_claims', 'cases', 'effects', 'procedures', 'instruments') else 1
                else:
                    fields = sorted(k for k in set(old[i]) | set(new[i]) if old[i].get(k) != new[i].get(k))
                    if fields:
                        parts.append('Changed: ' + ', '.join(fields) + '.')
                    if section in ('causal_claims', 'cases', 'effects', 'procedures', 'instruments') and fields:
                        consequence = 2
                    if section == 'patterns' and set(fields) & {'kind', 'rationale', 'arrangement', 'requirement', 'limited_by'}:
                        consequence = 3
                    if section == 'propositions' and any(i in c['stated_by'] for c in d['causal_claims']):
                        consequence = 2
                    if section == 'sources' and new[i].get('currency', {}).get('status') in ('superseded', 'withdrawn') \
                            and old[i].get('currency') != new[i].get('currency'):
                        consequence = 2
                if against:
                    parts.append(f"It {'reports' if new[i]['bearing'] == 'contradicts' else 'no longer reports'} a result against {new[i]['claim']}.")
                    consequence = 3
                if i in changes:
                    a, b = changes[i]
                    if a != 'new':
                        parts.append(f'Grade {a} to {b}.')
                        consequence = max(consequence, 3 if rises(changes[i]) else 2)
                if i in reviewed:
                    consequence = 3
                if consequence == 3 and rises(changes.get(i, ('', ''))):
                    decide = f'Approve the higher grade of {i}, or ask for the change to be reverted.'
                elif against:
                    decide = f"Decide what {i} means for {new[i]['claim']}: lower its grade, narrow its conditions, or leave it as it is."
                elif consequence == 3:
                    decide = f'Approve the change to {i}.'
                elif i not in old:
                    decide = f'Accept {i} as a candidate, or ask for it to be dropped.'
                else:
                    decide = f'Note the change to {i}; it lowers confidence or adds detail, so it needs no approval to stand.' \
                        if i in changes and not rises(changes[i]) else f'Check the change to {i}.'
                entry(i, ' '.join(parts), consequence, doubt(d, [i]), decide)
        # Links between instruments have no identifier, so each is listed under the instrument it starts from.
        key3 = lambda x: (x['from'], x['type'], x['to'])
        old = {key3(x): x for x in base.get('instrument_links', [])}
        new = {key3(x): x for x in d.get('instrument_links', [])}
        for k in sorted(set(old) | set(new)):
            if old.get(k) != new.get(k):
                what = 'New link' if k not in old else 'Removed link' if k not in new else 'Changed link'
                entry(k[0], f"{what}: {' '.join(k)}.", 2, doubt(d, (new.get(k) or old[k])['propositions']), 'Check the link between the instruments.')
        # The reasoning tool: a changed rule can change what a pass or fail concludes without changing any grade.
        old_tool, new_tool = base['reasoning_tool'], d['reasoning_tool']
        old = {x['id']: x for x in old_tool['rules']}
        new = {x['id']: x for x in new_tool['rules']}
        for i in sorted(set(old) | set(new)):
            if old.get(i) == new.get(i):
                continue
            if i not in new:
                entry(i, 'The rule was removed.', 2, 1, f'Confirm that {i} should be removed.', [old[i]['pattern']])
            elif i not in old:
                entry(i, 'New rule.', 2, 1, f'Accept {i}, or ask for it to be dropped.', [new[i]['pattern']])
            else:
                fields = sorted(k for k in set(old[i]) | set(new[i]) if old[i].get(k) != new[i].get(k))
                entry(i, 'Changed: ' + ', '.join(fields) + '.', 2, 1, f'Check the change to rule {i}.', [new[i]['pattern']])
        for key, label in (('excluded', 'patterns with no rule'), ('limits', 'statement of what a pass does not show')):
            if old_tool.get(key) != new_tool.get(key):
                ps = sorted({x['pattern'] for x in old_tool.get('excluded', []) + new_tool.get('excluded', [])}) if key == 'excluded' else []
                entry('reasoning tool', f'Changed: {label}.', 2, 1, f'Check the change to the {label}.', ps)
    return sorted(entries, key=lambda x: (-x['risk'], -x['consequence'], -len(x['patterns']), x['target']))


def load_base(base, path):
    p = Path(base)
    if p.is_file():
        return pt.load(p)
    file = Path(path).resolve()
    top = subprocess.run(['git', '-C', str(file.parent), 'rev-parse', '--show-toplevel'],
                         capture_output=True, text=True, check=True).stdout.strip()
    rel = file.relative_to(top).as_posix()
    out = subprocess.run(['git', '-C', top, 'show', f'{base}:{rel}'], capture_output=True, text=True)
    if out.returncode:
        raise SystemExit(f'Cannot read {rel} at {base}: {out.stderr.strip()}')
    return json.loads(out.stdout)


def link(i, view, d):
    if not view or not i.startswith(d['topic']['prefix']):
        return i
    return f'[{i}]({view}#{i.lower()})'


def links(text, view, d):
    if not view:
        return text
    return pt.re.sub(r'(?<![\w#\[-])(' + pt.re.escape(d['topic']['prefix']) + r'[A-Z]+[0-9]+)(?![\w\]-])',
                     lambda m: link(m.group(1), view, d), text)


def cmd_plan(args):
    d = pt.load(args.file)
    items = plan(d, date.fromisoformat(args.today) if args.today else None)
    if args.limit:
        items = items[:args.limit]
    if args.json:
        print(json.dumps(items, indent=2, ensure_ascii=False))
        return 0
    print(f'Plan for the next run on {args.file}: {len(items)} items, highest priority first.\n')
    print(pt.table(['#', 'Kind', 'Target', 'Action', 'Why', 'Patterns'],
                   [[n, x['kind'], links(x['target'], args.view, d), links(x['action'], args.view, d), links(x['why'], args.view, d),
                     ', '.join(link(p, args.view, d) for p in x['patterns'])] for n, x in enumerate(items, 1)]))
    return 0


def cmd_queue(args):
    d = pt.load(args.file)
    base = load_base(args.base, args.file) if args.base else None
    entries = queue(d, base)
    if args.json:
        print(json.dumps(entries, indent=2, ensure_ascii=False))
        return 0
    high = [x for x in entries if x['risk'] >= args.threshold]
    low = [x for x in entries if x['risk'] < args.threshold]
    print(f'Review queue for {args.file}' + (f' since {args.base}' if args.base else '') +
          f': {len(high)} items to decide, highest risk first, and {len(low)} lower-risk changes. '
          'Risk is consequence times doubt (LOOP.md, section 5).\n')
    print(pt.table(['#', 'Item', 'Change', 'Risk', 'Patterns affected', 'Decision'],
                   [[n, link(x['target'], args.view, d), links(x['change'], args.view, d),
                     f"{x['risk']} ({x['consequence']}×{x['doubt']})",
                     ', '.join(link(p, args.view, d) for p in x['patterns']) or 'none', links(x['decide'], args.view, d)]
                    for n, x in enumerate(high, 1)]))
    if low:
        print(f'\nLower-risk changes (risk below {args.threshold}). They raise no grade and stand unless you object:\n')
        for x in low:
            print(f"- {link(x['target'], args.view, d)}: {links(x['change'], args.view, d)}")
    if d['review']['open_questions']:
        print('\nOpen questions from the author:\n')
        for n, q in enumerate(d['review']['open_questions'], 1):
            print(f'{n}. {links(q, args.view, d)}')
    return 0


def cmd_preview(args):
    d = pt.load(args.file)
    if not effects(d, args.ruling):
        print(f'Accepting {args.ruling} changes nothing in this domain now.')
    for line in effects(d, args.ruling):
        print(line)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='command', required=True)
    p = sub.add_parser('plan', help='list the work for the next run')
    p.add_argument('file')
    p.add_argument('--today', help='date to check source currency against; default: today')
    p.add_argument('--limit', type=int)
    p.add_argument('--view', help='reading view to link identifiers to, for example ai-model-risk.md')
    p.add_argument('--json', action='store_true')
    p.set_defaults(run=cmd_plan)
    q = sub.add_parser('queue', help='list what the reviewer decides, highest risk first')
    q.add_argument('file')
    q.add_argument('--base', help='the reviewed version: a file, or a Git ref such as main')
    q.add_argument('--view', help='reading view to link identifiers to')
    q.add_argument('--threshold', type=int, default=3, help='lowest risk listed as a decision; default 3')
    q.add_argument('--json', action='store_true')
    q.set_defaults(run=cmd_queue)
    v = sub.add_parser('preview', help='show which grades change if a proposed ruling is accepted')
    v.add_argument('file')
    v.add_argument('ruling')
    v.set_defaults(run=cmd_preview)
    args = ap.parse_args(argv)
    return args.run(args)


if __name__ == '__main__':
    sys.exit(main())
