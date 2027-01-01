"""Publish a pattern-first DIF domain as a static website with agent files (draft, PF07).

    python patterns.py site patterns.json [--settings site.json] [--out site] [--base-path /repo/]
    python patterns.py release patterns.json VERSION --summary "..." [--settings site.json]

`site` writes a folder that any static host can serve: a page per item, a Markdown and a JSON copy
of each, permanent addresses under /id/, released data under /data/releases/, agent files
(llms.txt, data/index.json, data/search.json), a skill to download and, next to the folder,
functions/mcp.js, a read-only MCP server for hosts that run functions. It refuses to build when
the check reports errors or a released file has changed.

`release` freezes the domain file under a version number in releases/VERSION/ and records its
checksum in releases.lock.json. A released file never changes. See
specification/domain-sites/README.md.
"""
import datetime
import hashlib
import html
import io
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

import jsonschema

import patterns as P

ROOT = Path(__file__).resolve().parent
KIT = ROOT / 'sitekit'
SITE_SCHEMA = json.loads((ROOT / 'schemas' / 'site.schema.json').read_text())
CORE_URL = 'https://domainintelligence.ivanjureta.com/core/'
VERSION_RE = re.compile(r'^(\d+)\.(\d+)\.(\d+)$')
TRAINING_CRAWLERS = ['GPTBot', 'ClaudeBot', 'Google-Extended', 'Applebot-Extended', 'CCBot', 'meta-externalagent',
                     'Bytespider']


# Collections in menu order: (folder, label, singular, how to get the items).
COLLECTIONS = [
    ('patterns', 'Patterns', 'Pattern', lambda d: d['patterns']),
    ('problems', 'Problems', 'Problem', lambda d: d['problems']),
    ('concepts', 'Concepts', 'Concept', lambda d: d['concepts']),
    ('claims', 'Causal claims', 'Causal claim', lambda d: d['causal_claims']),
    ('effects', 'Effect evidence', 'Effect evidence', lambda d: d.get('effects', [])),
    ('propositions', 'Propositions', 'Proposition', lambda d: d['propositions']),
    ('sources', 'Sources', 'Source', lambda d: d['sources']),
    ('pattern-relationships', 'Pattern relationships', 'Pattern relationship', lambda d: d['pattern_relationships']),
    ('cases', 'Cases', 'Case', lambda d: d['cases']),
    ('procedures', 'Procedures', 'Procedure', lambda d: d.get('procedures', [])),
    ('instruments', 'Instruments', 'Instrument', lambda d: d.get('instruments', [])),
    ('rules', 'Rules', 'Rule', lambda d: d['reasoning_tool']['rules']),
    ('review', 'Review', 'Ruling', lambda d: d['review'].get('rulings', [])),
]
LABELS = {c[0]: c[1] for c in COLLECTIONS}
SINGULAR = {c[0]: c[2] for c in COLLECTIONS}
# Collections a domain may leave empty. The site shows them only when the domain or a release has items in them.
OPTIONAL = ('effects', 'procedures', 'instruments')


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def canon(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False)


def shorten(text, n=90):
    text = ' '.join(str(text).split())
    return text if len(text) <= n else text[:n].rsplit(' ', 1)[0] + '…'


def first_sentence(text):
    m = re.match(r'(.+?[.?!])(\s|$)', ' '.join(str(text).split()))
    return shorten(m.group(1) if m else text)


def title_of(coll, x):
    if coll in ('patterns', 'procedures', 'instruments'):
        return x['name']
    if coll == 'effects':
        return shorten(x['result'])
    if coll == 'concepts':
        return x['term']
    if coll == 'claims':
        return shorten(x['effect'])
    if coll == 'sources':
        return x['citation']
    if coll == 'pattern-relationships':
        return f"{x['from']} {x['type']} {x['to']}"
    if coll == 'rules':
        return 'Rule for ' + x['pattern']
    if coll == 'review':
        return shorten(x['text'], 80)
    if coll == 'cases':
        return shorten(x['scenario'], 80)
    return first_sentence(x['statement'])


# ---------------------------------------------------------------- settings and releases

def load_settings(path):
    if not path or not Path(path).exists():
        raise SystemExit(f'No settings file at {path}. Copy templates/dif-domain-template/site.json and state the terms of use.')
    s = json.loads(Path(path).read_text(encoding='utf-8'))
    errors = sorted(jsonschema.Draft202012Validator(SITE_SCHEMA).iter_errors(s), key=lambda e: list(e.path))
    if errors:
        raise SystemExit('site.json: ' + '; '.join(f"{'/'.join(map(str, e.path)) or '(top)'}: {e.message}" for e in errors))
    if not s['terms'].strip():
        raise SystemExit('site.json: state the terms of use in "terms" before building the site.')
    return s


def base_path(value):
    value = (value or '/').strip()
    if not value.startswith('/'):
        value = '/' + value
    return value if value.endswith('/') else value + '/'


def vkey(v):
    return tuple(int(x) for x in VERSION_RE.match(v).groups())


def read_releases(folder, settings):
    """Load each release and check it against the lock. Returns [(entry, bytes, data)], oldest first."""
    lock_path = folder / 'releases.lock.json'
    lock = json.loads(lock_path.read_text()) if lock_path.exists() else {}
    out = []
    for r in sorted(settings.get('releases', []), key=lambda r: vkey(r['version'])):
        f = folder / 'releases' / r['version'] / 'patterns.json'
        if not f.exists():
            raise SystemExit(f"Release {r['version']}: {f} is missing. A released file must never be removed.")
        b = f.read_bytes()
        want = lock.get(r['version'], {}).get('patterns.json')
        if not want:
            raise SystemExit(f"Release {r['version']} is not in releases.lock.json. Use patterns.py release to make a release.")
        if sha256(b) != want:
            raise SystemExit(f"Release {r['version']}: patterns.json has changed since it was released. Restore it; publish changes as a new release.")
        m = f.parent / 'manifest.json'
        if not m.exists() or sha256(m.read_bytes()) != lock[r['version']].get('manifest.json'):
            raise SystemExit(f"Release {r['version']}: manifest.json is missing or has changed since the release.")
        out.append((r, b, json.loads(b)))
    extra = set(lock) - {r['version'] for r, _, _ in out}
    if extra:
        raise SystemExit(f"releases.lock.json lists releases that site.json does not: {', '.join(sorted(extra))}")
    return out


def cmd_release(args):
    domain = Path(args.file).resolve()
    folder = domain.parent
    settings_path = Path(args.settings or folder / 'site.json')
    settings = load_settings(settings_path)
    if not VERSION_RE.match(args.version):
        raise SystemExit('A version has the form MAJOR.MINOR.PATCH, for example 0.1.0')
    previous = read_releases(folder, settings)
    if previous and vkey(args.version) <= vkey(previous[-1][0]['version']):
        raise SystemExit(f"Version {args.version} must be later than {previous[-1][0]['version']}")
    b = domain.read_bytes()
    d = json.loads(b)
    r, _ = P.check(d)
    if r.errors:
        raise SystemExit(f'{len(r.errors)} errors in {args.file}; fix them before releasing (patterns.py check).')
    if previous and previous[-1][1] == b:
        raise SystemExit(f"{args.file} is unchanged since release {previous[-1][0]['version']}")
    target = folder / 'releases' / args.version
    target.mkdir(parents=True, exist_ok=False)
    (target / 'patterns.json').write_bytes(b)
    today = args.date or datetime.date.today().isoformat()
    manifest = {'version': args.version, 'date': today, 'summary': args.summary, 'sha256': sha256(b),
                'dif': d.get('dif'), 'patterns': [{k: x[k] for k in ('id', 'strength', 'contested', 'status')} for x in P.summary(d)]}
    (target / 'manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
    lock_path = folder / 'releases.lock.json'
    lock = json.loads(lock_path.read_text()) if lock_path.exists() else {}
    lock[args.version] = {'patterns.json': sha256(b), 'manifest.json': sha256((target / 'manifest.json').read_bytes())}
    lock_path.write_text(json.dumps(dict(sorted(lock.items(), key=lambda kv: vkey(kv[0]))), indent=2) + '\n')
    settings.setdefault('releases', []).append({'version': args.version, 'date': today, 'summary': args.summary})
    settings_path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + '\n')
    print(f'Released {args.version}: {target / "patterns.json"} ({sha256(b)[:12]}). Commit releases/, releases.lock.json and site.json.')
    return 0


# ---------------------------------------------------------------- the site

class Site:
    def __init__(self, d, settings, releases, out, base, functions):
        self.d, self.s, self.releases, self.out, self.base, self.functions = d, settings, releases, out, base, functions
        self.prefix = d['topic']['prefix']
        self.slug = self.prefix.rstrip('-').lower()
        self.excluded = set(settings.get('exclude', []))
        self.excluded |= {c for c, _, _, get in COLLECTIONS if c in OPTIONAL and not any(get(x) for x in [d] + [r[2] for r in releases])}
        self.items = {}   # id -> (collection, item)
        for coll, _, _, get in COLLECTIONS:
            if coll in self.excluded:
                continue
            for x in get(d):
                self.items[x['id']] = (coll, x)
        self.claims = {c['id']: c for c in d['causal_claims']}
        self.grade = {c['id']: P.claim_strength(d, c) for c in d['causal_claims']}
        self.pgrade = {p['id']: P.pattern_strength(d, p) for p in d['patterns']}
        # What readers see: the grade, and whether the claim or pattern is contested.
        self.shown = {x['id']: P.strength_text(d, x) for x in d['causal_claims'] + d['patterns']}
        self.steps = P.source_steps(d)
        self.depth = P.depths(d)
        known = sorted(self.items, key=len, reverse=True)
        self.id_re = re.compile(r'(?<![\w-])(' + '|'.join(map(re.escape, known)) + r')(?![\w-])') if known else None
        self.backlinks = self._backlinks()
        self.latest = releases[-1] if releases else None
        self.unreleased = bool(self.latest) and canon(self.latest[2]) != canon(d)
        self.pages = []    # (path, title) for the sitemap and search
        self.search = []
        self.index = []

    # addresses
    def url(self, path):
        return self.base + path.lstrip('/')

    def item_path(self, i):
        coll, _ = self.items[i]
        return f'{coll}/{i.lower()}/'

    def _backlinks(self):
        refs = {}

        def walk(v, src):
            if isinstance(v, str):
                for m in (self.id_re.finditer(v) if self.id_re else []):
                    if m.group(1) != src:
                        refs.setdefault(m.group(1), set()).add(src)
            elif isinstance(v, dict):
                for k, x in v.items():
                    if k != 'id':
                        walk(x, src)
            elif isinstance(v, list):
                for x in v:
                    walk(x, src)
        for i, (_, x) in self.items.items():
            walk(x, i)
        return refs

    # text
    def html_text(self, text):
        t = html.escape(str(text))
        if not self.id_re:
            return t
        return self.id_re.sub(lambda m: f'<a href="{self.url(self.item_path(m.group(1)))}">{m.group(1)}</a>', t)

    def md_text(self, text):
        t = str(text)
        if not self.id_re:
            return t
        return self.id_re.sub(lambda m: f'[{m.group(1)}]({self.url(self.item_path(m.group(1)))})', t)

    def write(self, path, content):
        f = self.out / path
        f.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            f.write_bytes(content)
        else:
            f.write_text(content, encoding='utf-8')

    # release status of one item
    def release_note(self, coll, x):
        if not self.releases:
            return 'Not yet released.'
        get = dict((c[0], c[3]) for c in COLLECTIONS)[coll]
        notes = []
        last = None
        for r, _, rd in self.releases:
            old = next((y for y in get(rd) if y.get('id') == x['id']), None)
            state = 'absent' if old is None else 'same' if canon(old) == canon(x) else 'different'
            notes.append((r['version'], state))
            last = (r['version'], state)
        v, state = last
        head = {'same': f'Unchanged since release {v}.', 'different': f'Changed after release {v}; the change is not released yet.',
                'absent': f'Added after release {v}; not released yet.'}[state]
        return head

    def depth_cell(self, x):
        """A cell with the short research depth and the key the page sorts it by."""
        a, b, c = P.depth_key(x)
        return f'<span data-sort="{a * 10**6 + (b + 1) * 10**4 + min(c, 9999)}">{P.depth_short(x)}</span>'

    def depth_section(self, i):
        """(HTML, Markdown) of the sources an item rests on, how each was found, and the links not followed."""
        x = self.depth.get(i)
        if not x or 'sources' in self.excluded:
            return '', ''
        head = ['Source', 'Citation', 'How it was found', 'Step', 'Read', 'Links checked']
        gone = 'not recorded'
        rows = [[t['source'], t['citation'] + ('' if t['used'] else ' (opened on the way, not used by this item)'),
                 t['found_by'] or gone, gone if t['step'] is None else str(t['step']), t['access'] or gone,
                 ', '.join(t['links_checked']) or ('none' if x['links_recorded'] else gone)] for t in x['trail']]
        intro = ('The sources this item rests on, and how the research reached them. A source found by a search, or supplied, is step 0. '
                 'A source reached by following a citation link is 1 step further than the source it was reached from.')
        out, md = f'<h2>Sources and research trail</h2><p>{intro}</p>', ['## Sources and research trail', '', intro, '']
        out += table_html(head, [[self.html_text(c) for c in r] for r in rows])
        md += [P.table(head, [[self.md_text(c) for c in r] for r in rows]), '']
        if len(x['by_step']) > 1:
            text = 'Sources opened at each step, and how many of them this item uses: ' + \
                '; '.join(f"step {s['step']}, {s['opened']} opened, {s['used']} used" for s in x['by_step']) + \
                '. When later steps add few used sources, more research may add little.'
            out += f'<p>{text}</p>'
            md += [text, '']
        out += '<h3>Citation links not followed</h3>'
        md += ['### Citation links not followed', '']
        if not x['links_recorded']:
            text = 'Citation links were not recorded for these sources, so how many remain is unknown.'
        elif not x['unfollowed']:
            text = 'None of the links found remains to be followed.' if x['links_found'] else 'The research found no citation links that bear on the scope.'
        else:
            text = 'Further research on this item can start here.'
        out += f'<p>{text}</p>'
        md += [text, '']
        if x['unfollowed']:
            def line(u, ids, name):
                a, b = (ids(u['from']), name) if u['direction'] == 'cites' else (name, ids(u['from']))
                return f'{a} cites {b}' + (f" ({ids(u['note'])})" if u.get('note') else '') + (' (from a source on the way, so it may concern another question)' if u.get('on_the_way') else '')
            safe = lambda u: re.match(r'^https?://', u.get('url', ''))
            out += '<ul>' + ''.join('<li>' + line(u, self.html_text, f'<a href="{html.escape(u["url"])}">{html.escape(u["work"])}</a>'
                                                  if safe(u) else html.escape(u['work'])) + '</li>' for u in x['unfollowed']) + '</ul>'
            md += ['- ' + line(u, self.md_text, f"[{u['work']}]({u['url']})" if safe(u) else u['work']) for u in x['unfollowed']] + ['']
        return out, '\n'.join(md)

    def status_notes(self, coll, x):
        """Notes that keep a reader from taking a candidate for a finding."""
        n = self.grade_notes(coll, x)
        if x['id'] in self.depth:
            # Beside the evidence strength, which is the first note where an item has one, and never part of it.
            n.insert(1 if coll in ('patterns', 'claims') else 0, f"Research depth: {P.depth_text(self.depth[x['id']])}.")
        return n

    def grade_notes(self, coll, x):
        n = []
        if coll == 'patterns':
            g = self.pgrade[x['id']]
            plain = P.descriptive(x)
            weakest = min((i for i in x.get('rationale', []) if i in self.grade), key=lambda i: P.GRADES.index(self.grade[i]), default=None)
            n.append('Descriptive pattern: it states a distinction that records must show, not what actors do about a problem. '
                     'It makes no causal claim, so it has no evidence grade.' if plain else
                     f"Evidence strength: {g}" + (f", set by its weakest claim, {weakest} ({self.grade[weakest]})." if weakest else '.'))
            n += [P.contested_text(self.d, x)] if P.against(self.d, x) else []
            if x['status'] != 'reviewed':
                n.append(f"Status: {x['status']}. The domain owner has not reviewed this pattern." +
                         (' Checked means only that the domain file passes the structure, link and stage checks.' if x['status'] == 'checked' else ''))
            props = {q['id']: q for q in self.d['propositions']}
            sources = {q['id']: q for q in self.d['sources']}
            pp = P.support(self.d, x)[1]
            loose = [i for i in pp if props.get(i, {}).get('locator_checked') is False]
            if loose:
                n.append('Rests in part on propositions whose passage could not be confirmed: ' + ', '.join(loose) + '.')
            cur = sorted({props[i]['source'] for i in pp if i in props and props[i].get('source') in sources and
                          sources[props[i]['source']].get('currency', {}).get('status', 'current') != 'current'})
            if cur:
                n.append('Rests in part on sources that are not current: ' +
                         ', '.join(f"{i} ({sources[i]['currency']['status']})" for i in cur) + '.')
            hyp = [q['id'] for q in x['competency_questions'] if any(props.get(i, {}).get('marker') == 'inferred' for i in q['propositions'])]
            if hyp:
                n.append('The expected answers to ' + ', '.join(hyp) + ' rest in part on inferred propositions, not on readings of sources.')
            if not plain and x['arrangement']['marker'] != 'read':
                n.append(f"The arrangement is {x['arrangement']['marker']}: no source describes all of it.")
            if x.get('hypotheses'):
                n.append('Hypotheses beside the rationale, not part of it: ' + ', '.join(x['hypotheses']) + '.')
            n += self.against(x['id'])
        elif coll == 'claims':
            g = self.grade[x['id']]
            n.append('This claim is a hypothesis: no read proposition states it, so no pattern rests on it.' if g == 'hypothesis'
                     else f'Evidence strength: {g}.')
            n += [P.contested_text(self.d, x)] if P.against(self.d, x) else []
            n += self.against(x['id'])
        elif coll == 'effects':
            n.append('What 1 study reports. It does not change the evidence strength of the claim or the pattern.')
            if x['match'] != 'full':
                n.append({'partial': 'Partial match: the study covers part of what the pattern requires.',
                          'analogue': 'Analogue: the study covers a similar arrangement, not the one the pattern describes.'}[x['match']])
            if P.open_effect(self.d, x):
                n.append(f"The result goes against {x['claim']}. A reviewer has not decided what it means for the claim.")
            if x.get('locator_checked') is False:
                n.append('The passage for this locator could not be confirmed.')
        elif coll == 'procedures':
            n.append('A published procedure, read as a combination of patterns. What it ensures follows from its steps. '
                     'It is not a finding that the procedure leads to good outcomes.')
        elif coll == 'instruments':
            n.append(f"Status on {x['checked_on']}: {P.instrument_status(x).rstrip('.')}. This record says what is in place. It does not say whether it works.")
        elif coll == 'propositions':
            if x['marker'] == 'inferred':
                n.append('Inferred: an interpretation built from other propositions, not a reading of a source.')
            if x.get('locator_checked') is False:
                n.append('The passage for this locator could not be confirmed.')
        elif coll == 'cases':
            if x['kind'] == 'hypothetical':
                n.append('Hypothetical case: written to test the patterns, not an actual case.')
        elif coll in ('sources', 'problems'):
            if x.get('status') == 'dropped':
                n.append('Dropped: ' + x.get('dropped_reason', 'no reason recorded.'))
            if coll == 'sources':
                cur = x.get('currency', {})
                if cur.get('status') and cur['status'] != 'current':
                    n.append(f"Currency, checked {cur.get('checked_on', '')}: {cur['status']}.")
                if x.get('access') and x['access'] != 'full text':
                    n.append(f"Read: {x['access']}, not the full text.")
        elif coll == 'review':
            if x['status'] == 'accepted' and not x.get('rule'):
                n.append('Accepted, with no checker rule: it is applied by hand.')
            elif x['status'] == 'proposed':
                n.append('Proposed: the domain owner has not decided it.')
            else:
                n.append(f"Status: {x['status']}.")
        return n

    def against(self, i):
        es = [e['id'] for e in P.effects_on(self.d, i) if P.open_effect(self.d, e)]
        if not es or 'effects' in self.excluded:
            return []
        return [f"Studies report results against it: {', '.join(es)}. A reviewer has not decided what they mean, and the grade does not reflect them."]

    def effect_rows(self, i):
        es = [] if 'effects' in self.excluded else P.effects_on(self.d, i)
        return [('Effect evidence', [f"{e['id']} ({e['bearing']} {e['claim']}, {e['match']} match): {e['result']}" for e in es])] if es else []

    def rows(self, coll, x):
        """(label, value) pairs; a value is text or a list of texts."""
        d = self.d
        if coll == 'patterns':
            qs = [f"{q['id']}. {q['question']} Expected answer: {q['expected']}" +
                  (f" ({', '.join(q['propositions'])})" if q['propositions'] else '') for q in x['competency_questions']]
            pr = next((y for y in d['problems'] if y['id'] == x.get('problem')), None)
            r = [('Kind', 'Descriptive'), ('Scenario', x['scenario']), ('Requirement', x['requirement']), ('Competency questions', qs)] if P.descriptive(x) else [
                 ('Problem', f"{x['problem']}: {pr['statement']}" if pr else x['problem']), ('Scenario', x['scenario']),
                 ('Arrangement', f"{x['arrangement']['text']} ({x['arrangement']['marker']}; {', '.join(x['arrangement']['propositions'])})"),
                 ('Requirement', x['requirement']), ('Forces', x['forces']), ('Competency questions', qs),
                 ('Rationale', [f"{i} ({self.shown.get(i, '?')}): {self.claims[i]['cause']}. Effect: {self.claims[i]['effect']}"
                                for i in x['rationale'] if i in self.claims])]
            r += self.effect_rows(x['id'])
            if x.get('hypotheses'):
                r.append(('Hypotheses outside the rationale', [f"{i}: {self.claims[i]['cause']}" for i in x['hypotheses'] if i in self.claims]))
            if x.get('limited_by'):
                r.append(('Limited by', x['limited_by']))
            if x.get('concepts'):
                r.append(('Concepts', ', '.join(x['concepts'])))
            rel = [f"{y['id']}: {y['from']} {y['type']} {y['to']}" for y in d['pattern_relationships'] if x['id'] in (y['from'], y['to'])]
            if rel:
                r.append(('Pattern relationships', rel))
            cases = [f"{c['id']} ({c['kind']}): arrangement {p['arrangement']}, {p['score']}" for c in d['cases'] for p in c['patterns'] if p['pattern'] == x['id']]
            if cases:
                r.append(('Cases', cases))
            procs = [] if 'procedures' in self.excluded else [f"{y['id']} ({y['name']}): {z['role']}" for y in d.get('procedures', []) for z in y['patterns'] if z['pattern'] == x['id']]
            if procs:
                r.append(('Procedures that use it', procs))
            shown = [] if 'instruments' in self.excluded else [f"{y['id']} ({y['name']}): {y['status']}" for y in d.get('instruments', []) if x['id'] in y.get('patterns', [])]
            if shown:
                r.append(('Instruments that show it', shown))
            rules = [t['id'] for t in d['reasoning_tool']['rules'] if t['pattern'] == x['id']]
            excl = [e['reason'] for e in d['reasoning_tool']['excluded'] if e['pattern'] == x['id']]
            r.append(('Rule', ', '.join(rules) if rules else 'None: ' + ' '.join(excl) if excl else 'None'))
            return r
        if coll == 'problems':
            r = [('Statement', x['statement']), ('Who faces it', ', '.join(x['faced_by'])),
                 ('Sources', [f"{s['source']}, {s.get('locator', '')}" for s in x['sources']])]
            if x.get('recurs_because'):
                r.append(('Why it recurs', x['recurs_because']))
            pats = [p['id'] for p in d['patterns'] if p.get('problem') == x['id']]
            r += [('Pattern', ', '.join(pats) or 'None'), ('Status', x['status'])]
            return r
        if coll == 'concepts':
            rel = [f"{y['from']} {y['type']} {y['to']}" + (f" ({y['note']})" if y.get('note') else '')
                   for y in d['relationships'] if x['id'] in (y['from'], y['to'])]
            r = [('Term', x['term']), ('Definition', x['definition']), ('Near misses', x['near_misses']),
                 ('Source', f"{x['source']}, {x['locator']}"), ('Wording', x['wording'])]
            if rel:
                r.append(('Concept relationships', rel))
            return r
        if coll == 'claims':
            r = [('Cause', x['cause']), ('Effect', x['effect']), ('Mechanism', x['mechanism']),
                 ('Conditions', x['conditions']), ('Evidence types', ', '.join(x['evidence_types'])),
                 ('Stated by', ', '.join(x['stated_by']) or 'None: this claim is a hypothesis'),
                 ('Other support', ', '.join(x['propositions']) or 'None')] + self.effect_rows(x['id'])
            if x.get('limited_by'):
                r.append(('Limited by', ', '.join(x['limited_by'])))
            if x.get('notes'):
                r.append(('Notes', x['notes']))
            return r
        if coll == 'effects':
            r = [('Source and locator', f"{x['source']}, {x['locator']}"), ('Pattern', x['pattern']), ('Causal claim', x['claim']),
                 ('Match with the pattern', x['match'] + (f". {x['match_note']}" if x.get('match_note') else '')),
                 ('Comparison', x['comparison']), ('Reported result', x['result']),
                 ('What it means for the claim', x['bearing'] + (f", resolved by {x['resolved_by']}" if x.get('resolved_by') else '')),
                 ('Conditions', x['conditions'])]
            for k, label in (('evidence_type', 'Evidence type'), ('notes', 'Notes')):
                if x.get(k):
                    r.append((label, x[k]))
            return r
        if coll == 'procedures':
            return P.procedure_fields(x)
        if coll == 'instruments':
            r = [('Kind', x['kind']), ('Issued by', x['issued_by']), ('Status', P.instrument_status(x)), ('Dates', P.instrument_dates(x)), ('Checked on', x['checked_on'])]
            if x.get('terms'):
                r.append(('Terms', x['terms']))
            r.append(('Read in', ', '.join(x['propositions'])))
            links = P.instrument_links(d, x['id'])
            if links:
                r.append(('Links with other instruments', links))
            if x.get('patterns'):
                r.append(('Patterns it carries out', ', '.join(x['patterns'])))
            if x.get('notes'):
                r.append(('Notes', x['notes']))
            return r
        if coll == 'propositions':
            r = [('Statement', x['statement']), ('Marker', x['marker'])]
            if x['marker'] == 'read':
                r.append(('Source and locator', f"{x['source']}, {x.get('locator', '')}"))
            else:
                r.append(('Derived from', ', '.join(x['derived_from'])))
            if x.get('evidence_type'):
                r.append(('Evidence type', x['evidence_type']))
            if x.get('notes'):
                r.append(('Notes', x['notes']))
            return r
        if coll == 'sources':
            r = [('Reference', x.get('reference', x['citation'])), ('Citation', x['citation']), ('Type', x['type'])]
            if x.get('url'):
                r.append(('Address', x['url']))
            r += [('Opened on', x['opened_on']), ('Evidence type', x.get('evidence_type', 'none recorded'))]
            if x.get('design'):
                r.append(('What makes the compared groups similar', x['design']))
            if x['interest']['interested']:
                r.append(("Author's interest", x['interest'].get('note', 'interested')))
            for k, label in (('origin', 'Origin'), ('access', 'Read')):
                if x.get(k):
                    r.append((label, x[k]))
            if x.get('currency'):
                c = x['currency']
                r.append(('Currency', f"{c.get('status', '')}, checked {c.get('checked_on', '')}" + (f". {c['note']}" if c.get('note') else '')))
            if x.get('notes'):
                r.append(('Notes', x['notes']))
            if x.get('found_by') or x['id'] in self.steps:
                r.append(('How it was found', x.get('found_by', 'not recorded') + (f", step {self.steps[x['id']]}" if x['id'] in self.steps else '')))
            links = [y for y in d.get('citation_links', []) if y['from'] == x['id']]
            if links or x.get('links_checked') or x.get('links_partly_checked'):
                r.append(('Citation links found', [('cites ' if y['direction'] == 'cites' else 'is cited by ') + y['work'] +
                                                   (f" (followed: {y['source']})" if y.get('source') else ' (not followed)') for y in links]))
            read = [p['id'] for p in d['propositions'] if p.get('source') == x['id']]
            r.append(('Propositions read from it', ', '.join(read) or 'None'))
            for k, label in (('effects', 'Effect evidence read from it'), ('procedures', 'Procedures it describes')):
                ids = [] if k in self.excluded else [y['id'] for y in d.get(k, []) if x['id'] in [y.get('source')] + [s['source'] for s in y.get('sources', [])]]
                if ids:
                    r.append((label, ', '.join(ids)))
            return r
        if coll == 'pattern-relationships':
            r = [('From', x['from']), ('Type', x['type']), ('To', x['to'])]
            if x.get('actor'):
                r.append(('Actor', x['actor']))
            r += [('Marker', x.get('marker', '')), ('Derivation', x['derivation']), ('Claims', ', '.join(x['claims'])),
                  ('Cases', ', '.join(x['cases']) or 'None')]
            return r
        if coll == 'cases':
            r = [('Kind', x['kind']), ('Scenario', x['scenario']),
                 ('Patterns', [f"{p['pattern']}: arrangement {p['arrangement']}, {p['score']}" for p in x['patterns']]),
                 ('Claims tested', [f"{c['claim']}: {c['result']}" for c in x['claims']]),
                 ('Expected', x['expected']), ('Observed', x.get('observed', 'Not applicable'))]
            if x.get('propositions'):
                r.append(('Propositions', ', '.join(x['propositions'])))
            if x.get('notes'):
                r.append(('Notes', x['notes']))
            return r
        if coll == 'rules':
            return [('Pattern', x['pattern']), ('Rule', x['rule']), ('Inputs', x['inputs']),
                    ('What a pass does not show', d['reasoning_tool'].get('limits', 'Not stated'))]
        if coll == 'review':
            r = [('Ruling', x['text']), ('Status', x['status']),
                 ('Checker rule', ' '.join(f'{k}: {v}' for k, v in x['rule'].items()) if x.get('rule') else 'None, applied by hand'),
                 ('Affects', ', '.join(x['affects']))]
            if x.get('decided'):
                r.append(('Decided', f"{x['decided']['by']}, {x['decided']['on']}"))
            return r
        return []

    # page shell
    def banner(self):
        if not self.releases:
            return 'No release yet. This site shows the working file of the domain.'
        if self.unreleased:
            return f"This site shows changes made after release {self.latest[0]['version']}. They are not released yet."
        return ''

    def page(self, path, title, main, sidebar='', md=None, collection=None):
        nav = ''.join(f'<li><a href="{self.url(c + "/")}">{LABELS[c]}</a></li>' for c, *_ in COLLECTIONS
                      if c not in self.excluded)
        b = self.banner()
        doc = f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} | {html.escape(self.s['title'])}</title>
<link rel="stylesheet" href="{self.url('style.css')}">
{f'<link rel="alternate" type="text/markdown" href="{self.url(md)}">' if md else ''}
</head>
<body>
<header class="site"><a class="name" href="{self.url('')}">{html.escape(self.s['title'])}</a>
<nav aria-label="Collections"><ul>{nav}<li><a href="{self.url('search/')}">Search</a></li></ul></nav></header>
{f'<p class="banner">{html.escape(b)}</p>' if b else ''}
<div class="layout"><main{f' data-collection="{collection}"' if collection else ''}>
<h1>{html.escape(title)}</h1>
{main}
</main>{f'<aside>{sidebar}</aside>' if sidebar else ''}</div>
<footer><p>{html.escape(self.s['terms'])}</p>
<p>Owner: {html.escape(self.s['owner'])}{(' · ' + html.escape(self.s['contact'])) if self.s.get('contact') else ''}.
Built with the <a href="https://domainintelligence.ivanjureta.com/">Domain Intelligence Framework</a> ({html.escape(str(self.d.get('dif', '')))}).
<a href="{self.url('how-to-read/')}">How to read this domain</a> · <a href="{self.url('releases/')}">Releases</a> · <a href="{self.url('agents/')}">For agents</a></p></footer>
<script src="{self.url('search.js')}" defer></script>
</body>
</html>
'''
        self.write(path + 'index.html' if path.endswith('/') or path == '' else path, doc)
        self.pages.append((path, title))

    def value_html(self, v):
        if isinstance(v, list):
            return '<ul>' + ''.join(f'<li>{self.html_text(x)}</li>' for x in v) + '</ul>' if v else 'None'
        if isinstance(v, str) and re.match(r'^https?://', v):
            return f'<a href="{html.escape(v)}">{html.escape(v)}</a>'
        return self.html_text(v)

    def value_md(self, v):
        if isinstance(v, list):
            return '\n' + '\n'.join(f'- {self.md_text(x)}' for x in v) if v else 'None'
        return self.md_text(v)

    def item_record(self, coll, x):
        rec = {'id': x['id'], 'collection': coll, 'kind': SINGULAR[coll], 'title': title_of(coll, x),
               'domain': self.d['topic']['name'], 'release': self.release_note(coll, x),
               'latest_release': self.latest[0]['version'] if self.latest else None,
               'addresses': {'html': self.url(self.item_path(x['id'])), 'md': self.url(self.item_path(x['id']).rstrip('/') + '.md'),
                             'json': self.url(self.item_path(x['id']).rstrip('/') + '.json'), 'permanent': self.url(f"id/{x['id']}/")},
               'notes': self.status_notes(coll, x), 'record': x}
        if coll == 'patterns':
            rec['computed'] = {'strength': self.pgrade[x['id']], 'contested_by': P.against(self.d, x), 'claims': {i: self.grade[i] for i in x.get('rationale', []) + x.get('hypotheses', []) if i in self.grade}}
        if coll == 'claims':
            rec['computed'] = {'strength': self.grade[x['id']], 'contested_by': P.against(self.d, x)}
        if x['id'] in self.depth:
            rec['research_depth'] = {'summary': P.depth_text(self.depth[x['id']]), **self.depth[x['id']]}
        return rec

    def item_pages(self):
        for coll, label, singular, get in COLLECTIONS:
            if coll in self.excluded:
                continue
            for x in get(self.d):
                i = x['id']
                path = self.item_path(i)
                title = f"{i}: {title_of(coll, x)}"
                notes = self.status_notes(coll, x)
                rows = self.rows(coll, x)
                main = (''.join(f'<p class="note">{self.html_text(n)}</p>' for n in notes) +
                        '<dl>' + ''.join(f'<dt>{html.escape(k)}</dt><dd>{self.value_html(v)}</dd>' for k, v in rows) + '</dl>')
                trail_html, trail_md = self.depth_section(i)
                main += trail_html
                refs = sorted(self.backlinks.get(i, ()))
                grouped = {}
                for j in refs:
                    grouped.setdefault(self.items[j][0], []).append(j)
                rel = self.release_note(coll, x)
                side = (f'<dl><dt>Kind</dt><dd>{singular}</dd>'
                        + (f'<dt>Status</dt><dd>{html.escape(x.get("status", ""))}</dd>' if x.get('status') else '')
                        + (f'<dt>Evidence strength</dt><dd>{self.shown[i]}</dd>' if coll == 'patterns' else '')
                        + (f'<dt>Evidence strength</dt><dd>{self.shown[i]}</dd>' if coll == 'claims' else '')
                        + (f'<dt>Research depth</dt><dd>{P.depth_short(self.depth[i])}</dd>' if i in self.depth else '')
                        + f'<dt>Release</dt><dd>{html.escape(rel)}</dd>'
                        + f'<dt>Permanent address</dt><dd><a href="{self.url("id/" + i + "/")}">{self.url("id/" + i + "/")}</a></dd>'
                        + f'<dt>Other formats</dt><dd><a href="{self.url(path.rstrip("/") + ".md")}">Markdown</a> · <a href="{self.url(path.rstrip("/") + ".json")}">JSON</a></dd></dl>')
                if grouped:
                    side += '<h2>Mentioned in</h2>' + ''.join(
                        f'<h3>{LABELS[c]}</h3><p>' + ', '.join(self.html_text(j) for j in js) + '</p>' for c, js in grouped.items())
                self.page(path, title, main, side, md=path.rstrip('/') + '.md', collection=coll)
                md = [f'---', f'id: {i}', f'kind: {singular}', f'title: {json.dumps(title_of(coll, x), ensure_ascii=False)}',
                      f'release: {json.dumps(rel)}', f'permanent: {self.url("id/" + i + "/")}', '---', '', f'# {title}', '']
                md += [f'> {self.md_text(n)}' for n in notes] + ([''] if notes else [])
                for k, v in rows:
                    md += [f'**{k}:** {self.value_md(v)}', '']
                if trail_md:
                    md += [trail_md, '']
                if refs:
                    md += ['**Mentioned in:** ' + ', '.join(self.md_text(j) for j in refs), '']
                md_text = '\n'.join(md)
                self.write(path.rstrip('/') + '.md', md_text)
                rec = self.item_record(coll, x)
                self.write(path.rstrip('/') + '.json', json.dumps(rec, indent=2, ensure_ascii=False) + '\n')
                # Permanent addresses: a page that sends the browser on, and copies of the Markdown and JSON.
                target = self.url(path)
                self.write(f'id/{i}/index.html', f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{i}</title>'
                           f'<link rel="canonical" href="{target}"><meta http-equiv="refresh" content="0; url={target}"></head>'
                           f'<body><p><a href="{target}">{i}</a></p></body></html>\n')
                self.write(f'id/{i}.md', md_text)
                self.write(f'id/{i}.json', json.dumps(rec, indent=2, ensure_ascii=False) + '\n')
                self.index.append({k: rec[k] for k in ('id', 'collection', 'kind', 'title')} |
                                  {'status': x.get('status', x.get('marker', x.get('kind', ''))), 'addresses': rec['addresses']} |
                                  ({'research_depth': P.depth_short(self.depth[i])} if i in self.depth else {}))
                text = ' '.join(str(v) if not isinstance(v, list) else ' '.join(v) for _, v in rows)
                self.search.append({'id': i, 'collection': coll, 'title': title, 'url': target, 'text': ' '.join(text.split())})

    def tombstones(self):
        """Items in an earlier release that the domain no longer has keep a page that says so."""
        seen = {}
        for r, _, rd in self.releases:
            for coll, _, _, get in COLLECTIONS:
                for x in get(rd):
                    seen[x['id']] = (coll, r['version'], x)
        for i, (coll, v, x) in seen.items():
            if i in self.items or coll in self.excluded:
                continue
            path = f'{coll}/{i.lower()}/'
            main = (f'<p class="note">{i} was in release {v} and is no longer part of this domain. '
                    f'Its record is in the <a href="{self.url(f"data/releases/{v}/patterns.json")}">data of release {v}</a>.</p>')
            self.page(path, f'{i}: {title_of(coll, x)} (withdrawn)', main)
            self.write(f'id/{i}/index.html', f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="refresh" content="0; url={self.url(path)}"></head><body><a href="{self.url(path)}">{i}</a></body></html>\n')

    def index_pages(self):
        d = self.d
        for coll, label, singular, get in COLLECTIONS:
            if coll in self.excluded:
                continue
            items = get(d)
            head = ['Id', singular, 'Status']
            if coll == 'patterns':
                head = ['Id', 'Pattern', 'Evidence strength', 'Research depth', 'Arrangement', 'Status']
                if any(P.descriptive(x) for x in items):
                    head.insert(2, 'Kind')
            if coll == 'effects':
                head = ['Id', 'Reported result', 'Pattern', 'Causal claim', 'Match', 'Bearing on the claim']
            if coll == 'procedures':
                head = ['Id', 'Procedure', 'Patterns combined']
            if coll == 'claims':
                head = ['Id', 'Effect', 'Evidence strength', 'Research depth', 'Evidence types']
            if coll == 'instruments':
                head = ['Id', 'Instrument', 'Kind', 'Issued by', 'Status']
            if coll in ('concepts', 'pattern-relationships'):
                head = ['Id', singular, 'Research depth', 'Status']
            rows = []
            for x in items:
                link = f'<a href="{self.url(self.item_path(x["id"]))}">{x["id"]}</a>'
                if coll == 'patterns':
                    rows.append([link, html.escape(x['name']), self.shown[x['id']], self.depth_cell(self.depth[x['id']]), P.marker(x), x['status']])
                    if 'Kind' in head:
                        rows[-1].insert(2, x.get('kind', 'practice'))
                elif coll == 'effects':
                    rows.append([link, self.html_text(title_of(coll, x)), self.html_text(x['pattern']), self.html_text(x['claim']), x['match'], x['bearing']])
                elif coll == 'procedures':
                    rows.append([link, html.escape(x['name']), self.html_text(', '.join(dict.fromkeys(y['pattern'] for y in x['patterns'])))])
                elif coll == 'instruments':
                    rows.append([link] + [html.escape(x[k]) for k in ('name', 'kind', 'issued_by', 'status')])
                elif coll == 'claims':
                    rows.append([link, html.escape(shorten(x['effect'])), self.shown[x['id']], self.depth_cell(self.depth[x['id']]), ', '.join(x['evidence_types'])])
                elif coll == 'sources':
                    st = ', '.join(v for v in (x.get('status', 'used'), x.get('currency', {}).get('status'),
                                               f"read: {x['access']}" if x.get('access') else None) if v)
                    rows.append([link, self.html_text(title_of(coll, x)), html.escape(st)])
                    continue
                else:
                    st = x.get('status') or x.get('marker') or x.get('kind') or ''
                    if coll == 'propositions' and x.get('locator_checked') is False:
                        st += ', locator unconfirmed'
                    rows.append([link, self.html_text(title_of(coll, x))] +
                                ([self.depth_cell(self.depth[x['id']])] if x['id'] in self.depth else []) + [html.escape(st)])
            intro = {
                'patterns': 'What actors do about a recurring problem, and when. A pattern is as strong as its weakest causal claim.',
                'problems': 'Recurring situations that 2 or more sources describe.',
                'concepts': 'Terms the patterns need, with near misses and the source of each definition.',
                'claims': 'Why each arrangement works: cause, effect, mechanism and conditions, with the propositions that state them.',
                'effects': 'What studies report about the effect of a pattern, how closely each study matches the pattern, and what the result means for a causal claim. It does not change a grade.',
                'procedures': 'Published procedures, described as combinations of patterns, with what each combination ensures and the parts no pattern describes.',
                'instruments': 'The policies, programmes, rules and standards that exist in this setting, with their status on the day they were checked. A record says what is in place. It does not say whether it works.',
                'propositions': 'Readings of sources, marked read, and interpretations built from them, marked inferred.',
                'sources': 'The research and other evidence that was opened, including sources that were dropped.',
                'pattern-relationships': 'How patterns interact, derived from the effects of their causal claims.',
                'cases': 'Actual and hypothetical cases that apply the patterns and test their claims.',
                'rules': 'Rules derived from pattern requirements, to check records against the patterns.',
                'review': 'Open questions for the reviewer, review decisions and rulings.',
            }[coll]
            if coll == 'patterns' and 'Kind' in head:
                intro += ' A descriptive pattern states a distinction that records must show. It has no arrangement and no grade.'
            if 'Research depth' in head:
                intro += ' Research depth says how far the research on an item went, not how strong its evidence is.'
            main = f'<p>{intro}</p>' + table_html(head, rows)
            md = [f'# {label}', '', intro, '', P.table(head, [[re.sub('<[^>]+>', '', str(c)) for c in r] for r in rows])]
            if coll == 'concepts' and d['relationships']:
                about = 'A relationship has no source of its own, so its research depth covers the sources of the 2 concepts it links.'
                rhead = ['From', 'Type', 'To', 'Research depth']
                of = lambda y: P.research_depth(d, P.item_sources(d, y['from']) + P.item_sources(d, y['to']), self.steps)
                rel = [[self.html_text(y['from']), html.escape(y['type']), self.html_text(y['to']), self.depth_cell(of(y))] for y in d['relationships']]
                main += f'<h2>Relationships between concepts</h2><p>{about}</p>' + table_html(rhead, rel)
                md += ['', '## Relationships between concepts', '', about, '',
                       P.table(rhead, [[y['from'], y['type'], y['to'], P.depth_short(of(y))] for y in d['relationships']])]
            if coll == 'instruments' and d.get('instrument_links'):
                about = 'How 1 instrument changes, limits or replaces another. A link marked inferred is an interpretation. No source states it.'
                lhead = ['From', 'Link', 'To', 'How', 'Marker']
                lrows = [[x[k] for k in ('from', 'type', 'to', 'explanation', 'marker')] for x in d['instrument_links']]
                main += f'<h2>Links between instruments</h2><p>{about}</p>' + table_html(lhead, [[self.html_text(c) for c in r] for r in lrows])
                md += ['', '## Links between instruments', '', about, '', P.table(lhead, lrows)]
            if coll == 'rules':
                tool = d['reasoning_tool']
                if tool['excluded']:
                    main += '<h2>Patterns with no rule</h2><ul>' + ''.join(f'<li>{self.html_text(e["pattern"])}: {self.html_text(e["reason"])}</li>' for e in tool['excluded']) + '</ul>'
                if tool.get('limits'):
                    main += f'<h2>What a pass does not show</h2><p>{self.html_text(tool["limits"])}</p>'
            if coll == 'review':
                rv = d['review']
                main = '<p>Open questions for the reviewer, the items the builder is least sure of, review decisions and rulings.</p>'
                main += '<h2>Open questions</h2>' + self.value_html(rv['open_questions'])
                main += '<h2>Least sure of</h2>' + self.value_html(', '.join(rv['least_sure']) if rv['least_sure'] else [])
                if rv.get('decisions'):
                    main += '<h2>Review decisions</h2>' + self.value_html([f"{x['on']}, {x['by']}: {x['decision']}" for x in rv['decisions']])
                main += '<h2>Rulings</h2>' + table_html(head, rows)
            self.page(f'{coll}/', label, main, md=f'{coll}/index.md', collection=coll)
            self.write(f'{coll}/index.md', '\n'.join(md) + '\n')

    def home(self):
        t = self.d['topic']
        rows = [[f'<a href="{self.url(self.item_path(p["id"]))}">{p["id"]}</a>', html.escape(p['name']), self.shown[p['id']], p['status']]
                for p in self.d['patterns']]
        counts = ''.join(f'<li><a href="{self.url(c + "/")}">{LABELS[c]}</a>: {len(get(self.d))}</li>'
                         for c, _, _, get in COLLECTIONS if c not in self.excluded)
        rel = (f"Latest release: <a href=\"{self.url('releases/')}\">{self.latest[0]['version']}</a>, {self.latest[0]['date']}."
               if self.latest else 'No release yet.')
        main = (f'<p>{html.escape(self.s.get("description", ""))}</p>' if self.s.get('description') else '')
        main += ('<h2>Scope</h2><p><strong>In scope:</strong></p>' + self.value_html(t['in_scope']) +
                 '<p><strong>Out of scope:</strong></p>' + self.value_html(t['out_of_scope']) +
                 (f'<p><strong>Period:</strong> {self.html_text(t["period"])}</p>' if t.get('period') else '') +
                 '<h2>Patterns</h2><p>No pattern here is a finding until its status says reviewed. '
                 f'<a href="{self.url("how-to-read/")}">How to read this domain</a> explains the grades and markers.</p>' +
                 table_html(['Id', 'Pattern', 'Evidence strength', 'Status'], rows) +
                 f'<h2>Collections</h2><ul>{counts}</ul><h2>Releases</h2><p>{rel}</p>')
        self.page('', t['name'], main, md='index.md')
        md = [f"# {t['name']}", '', '## Scope', '', '**In scope:**', ''] + [f'- {x}' for x in t['in_scope']] + \
             ['', '**Out of scope:**', ''] + [f'- {x}' for x in t['out_of_scope']] + \
             ['', '## Patterns', '', P.table(['Id', 'Pattern', 'Evidence strength', 'Status'],
                                            [[f"[{p['id']}]({self.url(self.item_path(p['id']))})", p['name'], self.shown[p['id']], p['status']] for p in self.d['patterns']])]
        self.write('index.md', '\n'.join(md) + '\n')

    def fixed_pages(self):
        read = f'''<p>Each item of this domain carries markers and a status. Read them before you rely on an item. The <a href="{CORE_URL}">pattern-first core</a> defines them.</p>
<h2>Read, inferred and hypothesis</h2>
<ul><li><strong>Read:</strong> a proposition taken from a passage of a source that was opened. It names the source and a locator.</li>
<li><strong>Inferred:</strong> an interpretation built from other propositions. It names them and has no source of its own.</li>
<li><strong>Hypothesis:</strong> a causal claim that no read proposition states. It sits beside a pattern's rationale, never in it.</li></ul>
<h2>Evidence strength</h2>
<p>Each causal claim is graded from the kind of evidence that states it, not from how many sources mention it. A pattern is as strong as its weakest claim. A claim or case that limits or contradicts a pattern lowers its grade.</p>
<ul><li><strong>Strong:</strong> experimental evidence, or a type that counts as experimental.</li>
<li><strong>Moderate:</strong> quasi-experimental evidence, which compares similar groups without random assignment, or observational evidence from 2 or more independent sources.</li>
<li><strong>Weak:</strong> anything else, such as 1 observational source or guidance only.</li></ul>
<p><strong>Contested</strong> beside a grade means that the domain records evidence that limits or contradicts the claim. Weak alone means little evidence. Weak and contested means that the evidence conflicts or holds only in part.</p>
<h2>Descriptive patterns, effect evidence and procedures</h2>
<ul><li><strong>Descriptive pattern:</strong> a distinction that records must show, such as unknown versus not recorded. It makes no causal claim, so it is not graded.</li>
<li><strong>Effect evidence:</strong> what 1 study reports about the effect of a pattern. It does not change a grade. A result against a claim stays marked until a reviewer decides what it means.</li>
<li><strong>Procedure:</strong> published steps, read as a combination of patterns. What it ensures follows from the steps and is not a finding about outcomes.</li></ul>
<h2>Instruments</h2>
<p>An instrument is a policy, programme, rule or standard that exists in the setting the domain describes. Its record gives its status on the day it was checked and its links with others. It does not say whether the instrument works.</p>
<h2>Research depth</h2>
<p>Research depth says how far the research behind an item went. It does not change the evidence strength: deep research can still find weak evidence.</p>
<ul><li><strong>Sources:</strong> how many sources the item rests on, and how many were read in full.</li>
<li><strong>Steps:</strong> how many citation links away from the search results the research went. Sources found by a search, or supplied, are step 0.</li>
<li><strong>Links followed:</strong> how many of the citation links found in the item's own sources were followed, and how many of those led to a new source. It counts only the links the research found and logged, not all the literature.</li>
<li><strong>Not recorded:</strong> the research did not log this. It does not mean 0.</li></ul>
<h2>Status</h2>
<ul><li><strong>Candidate:</strong> written, not yet through every check.</li>
<li><strong>Checked:</strong> the whole domain file passes every check. A check tests structure and links; it cannot tell whether a pattern is sound.</li>
<li><strong>Reviewed:</strong> the domain owner has reviewed the pattern.</li></ul>
<h2>Cases</h2>
<p>An actual case is documented by a source. A hypothetical case was written to test the patterns. Neither proves a pattern.</p>
<h2>Releases</h2>
<p>A release freezes the domain under a version number. Released files never change. A release does not mean the patterns were reviewed.</p>'''
        self.page('how-to-read/', 'How to read this domain', read, md='how-to-read/index.md')
        self.write('how-to-read/index.md', '# How to read this domain\n\n' + to_md(read))
        rows = []
        for r, b, rd in reversed(self.releases):
            v = r['version']
            rows.append([v, r['date'], html.escape(r['summary']), sha256(b)[:12],
                         f'<a href="{self.url(f"data/releases/{v}/patterns.json")}">patterns.json</a> · <a href="{self.url(f"data/releases/{v}/manifest.json")}">manifest</a>'])
        main = ('<p>A release freezes the domain file under a version number. The files of a release never change. '
                'Item pages show the working file; each one says whether it has changed since the latest release.</p>' +
                (table_html(['Version', 'Date', 'Summary', 'SHA-256', 'Data'], rows) if rows else '<p>No release yet.</p>'))
        self.page('releases/', 'Releases', main, md='releases/index.md')
        self.write('releases/index.md', '# Releases\n\n' + to_md(main))
        skill = f'agents/{self.slug}-domain-skill.zip'
        main = f'''<p>An AI agent can use this domain in 3 ways. All 3 serve the same content.</p>
<h2>Files an agent can fetch</h2>
<ul><li><a href="{self.url('llms.txt')}">llms.txt</a>: an index of the domain for agents</li>
<li><a href="{self.url('llms-full.txt')}">llms-full.txt</a>: every pattern with its rationale, and every definition, in 1 file</li>
<li><a href="{self.url('data/index.json')}">data/index.json</a>: every identifier with its title, status and addresses</li>
<li><a href="{self.url('data/research-depth.json')}">data/research-depth.json</a>: how far the research on each pattern, concept, causal claim and pattern relationship went, thinnest first, with the citation links not yet followed</li>
<li><a href="{self.url('data/search.json')}">data/search.json</a>: search records</li>
<li><a href="{self.url('data/domain.json')}">data/domain.json</a>: the working domain file</li>
<li><a href="{self.url('data/releases/index.json')}">data/releases/index.json</a>: the releases and their checksums</li></ul>
<p>Each item has a Markdown copy and a JSON record beside its page, and a permanent address: <code>{self.url('id/<identifier>/')}</code>, <code>.md</code> or <code>.json</code>.</p>
<h2>A skill to download</h2>
<p><a href="{self.url(skill)}">{self.slug}-domain-skill.zip</a> holds the domain file, a reading view and instructions for reasoning from the domain. Add it to an agent that reads skills. It needs no hosting.</p>
<h2>An MCP server</h2>
<p>Where this site's host runs functions, a read-only Model Context Protocol (MCP) server answers at <code>{self.url('mcp')}</code>, with the tools search, get_item, read_page, list_releases, explain_pattern and find_patterns. On a host that serves only static files, such as GitHub Pages, the server is not available; use the files or the skill.</p>
<h2>Terms of use</h2><p>{html.escape(self.s['terms'])}</p>'''
        self.page('agents/', 'For agents', main, md='agents/index.md')
        self.write('agents/index.md', '# For agents\n\n' + to_md(main))
        main = ('<form role="search" onsubmit="return false"><label for="q">Search this domain</label> '
                '<input id="q" type="search" autocomplete="off"></form><ol id="results"></ol>'
                f'<noscript><p>Search needs JavaScript. The <a href="{self.url("data/search.json")}">search records</a> list every item.</p></noscript>')
        self.page('search/', 'Search', main)
        self.page('404.html', 'Page not found', f'<p>No page has this address. Try the <a href="{self.url("search/")}">search</a> or the <a href="{self.url("")}">home page</a>.</p>')

    def explain(self):
        """What explain_pattern and find_patterns return, worked out at build time."""
        d = self.d
        props = {p['id']: p for p in d['propositions']}
        sources = {s['id']: s for s in d['sources']}
        problems = {p['id']: p for p in d['problems']}
        out = {}
        for p in d['patterns']:
            def claim(i):
                c = self.claims[i]
                return {'id': i, 'strength': self.grade[i], 'contested_by': P.against(d, c), 'cause': c['cause'], 'effect': c['effect'], 'mechanism': c['mechanism'],
                        'conditions': c['conditions'],
                        'stated_by': [{'id': j, 'statement': props[j]['statement'], 'source': props[j].get('source'),
                                       'citation': sources.get(props[j].get('source'), {}).get('citation'), 'locator': props[j].get('locator')}
                                      for j in c['stated_by'] if j in props]}
            out[p['id']] = {
                'id': p['id'], 'name': p['name'], 'kind': p.get('kind', 'practice'), 'strength': self.pgrade[p['id']], 'contested_by': P.against(d, p), 'status': p['status'],
                'research_depth': {'summary': P.depth_text(self.depth[p['id']]), **self.depth[p['id']]},
                'problem': problems.get(p.get('problem'), {}).get('statement'), 'scenario': p['scenario'],
                'arrangement': p.get('arrangement'), 'requirement': p['requirement'], 'forces': p.get('forces', []),
                'rationale': [claim(i) for i in p.get('rationale', []) if i in self.claims],
                'hypotheses': [claim(i) for i in p.get('hypotheses', []) if i in self.claims],
                'limited_by': [claim(i) for i in p.get('limited_by', []) if i in self.claims],
                'cases': [{'id': c['id'], 'kind': c['kind'], **x} for c in d['cases'] for x in c['patterns'] if x['pattern'] == p['id']],
                'contradicting_cases': [c['id'] for c in d['cases'] if c['kind'] == 'actual' and
                                        any(x['claim'] in p.get('rationale', []) and x['result'] in P.CONTRADICTS for x in c['claims'])],
                'effects': [] if 'effects' in self.excluded else P.effects_on(d, p['id']),
                'procedures': [] if 'procedures' in self.excluded else
                              [{'id': y['id'], 'name': y['name'], 'role': z['role']} for y in d.get('procedures', []) for z in y['patterns'] if z['pattern'] == p['id']],
                'instruments': [] if 'instruments' in self.excluded else
                               [{k: y.get(k) for k in ('id', 'name', 'kind', 'issued_by', 'status', 'checked_on', 'terms')} for y in d.get('instruments', []) if p['id'] in y.get('patterns', [])],
                'rules': [t for t in d['reasoning_tool']['rules'] if t['pattern'] == p['id']],
                'relationships': [r for r in d['pattern_relationships'] if p['id'] in (r['from'], r['to'])],
                'notes': self.status_notes('patterns', p),
                'address': self.url(self.item_path(p['id'])),
                'words': sorted(words(' '.join([p['name'], p['scenario'], problems.get(p.get('problem'), {}).get('statement', ''), p['requirement']]))),
            }
        return out

    def abs(self, path):
        """An absolute address where the site's host is known, for files agents read outside a browser."""
        return (self.s['base_url'].rstrip('/') if self.s.get('base_url') else '') + self.url(path)

    def agent_files(self, explain):
        d, t = self.d, self.d['topic']
        latest = self.latest[0]['version'] if self.latest else None
        lines = [f"# {self.s['title']}", '', f"> {t['name']}. A pattern-first domain built with the Domain Intelligence Framework (DIF). "
                 'Patterns are candidates unless their status is reviewed; each states its evidence strength.', '',
                 f'Terms: {self.s["terms"]}', '', '## Start here', '',
                 f"- [Home]({self.abs('index.md')}): scope and the list of patterns",
                 f"- [How to read this domain]({self.abs('how-to-read/index.md')}): markers, grades and status",
                 f"- [All patterns and definitions in 1 file]({self.abs('llms-full.txt')})",
                 f"- [Identifiers and addresses]({self.abs('data/index.json')})",
                 f"- [Research depth]({self.abs('data/research-depth.json')}): how far the research on each item went, thinnest first, with the citation links not yet followed",
                 f"- [Search records]({self.abs('data/search.json')})",
                 f"- [Releases]({self.abs('data/releases/index.json')})" + (f', latest {latest}' if latest else ', none yet'),
                 '', '## Collections', '']
        lines += [f"- [{LABELS[c]}]({self.abs(c + '/index.md')}): {len(get(d))} items" for c, _, _, get in COLLECTIONS if c not in self.excluded]
        lines += ['', '## Patterns', ''] + [f"- [{p['id']}]({self.abs(self.item_path(p['id']).rstrip('/') + '.md')}): {p['name']} ({'descriptive, ' if P.descriptive(p) else 'evidence '}{self.shown[p['id']]}, {p['status']}; research depth {P.depth_short(self.depth[p['id']])})" for p in d['patterns']]
        self.write('llms.txt', '\n'.join(lines) + '\n')
        full = [f"# {t['name']}", '', f'Terms: {self.s["terms"]}', '']
        for p in d['patterns']:
            e = explain[p['id']]
            full += [f"## {p['id']}: {p['name']}", '', f"Evidence strength: {self.shown[p['id']]}. Status: {e['status']}.", '',
                     *(['Kind: descriptive.', ''] if P.descriptive(p) else [f"Problem: {e['problem']}", '']), f"Scenario: {p['scenario']}", '',
                     *([] if P.descriptive(p) else [f"Arrangement ({p['arrangement']['marker']}): {p['arrangement']['text']}", '']),
                     f"Requirement: {p['requirement']}"]
            if not P.descriptive(p):
                full += ['', 'Forces:'] + [f'- {x}' for x in p['forces']] + ['', 'Rationale:']
            full += [f"- {c['id']} ({self.shown[c['id']]}): {c['cause']}. Effect: {c['effect']}. Mechanism: {c['mechanism']}. Conditions: {c['conditions']}." for c in e['rationale']]
            if e['hypotheses']:
                full += ['', 'Hypotheses, outside the rationale:'] + [f"- {c['id']}: {c['cause']}. Effect: {c['effect']}." for c in e['hypotheses']]
            if e['effects']:
                full += ['', 'Effect evidence:'] + [f"- {x['id']} ({x['bearing']} {x['claim']}, {x['match']} match): {x['result']} Conditions: {x['conditions']}" for x in e['effects']]
            full += ['', 'Competency questions:'] + [f"- {q['id']}. {q['question']} Expected answer: {q['expected']}" +
                                                     (f" ({', '.join(q['propositions'])})" if q['propositions'] else '') for q in p['competency_questions']]
            if e['notes']:
                full += ['', 'Notes:'] + [f'- {n}' for n in e['notes']]
            full += ['']
        if 'procedures' not in self.excluded and d.get('procedures'):
            full += ['## Procedures', '']
            for x in d['procedures']:
                full += [f"### {x['id']}: {x['name']}", ''] + [f'{k}: {v}' for k, v in P.procedure_rows(x)] + ['']
        if 'instruments' not in self.excluded and d.get('instruments'):
            full += ['## Instruments', '', 'What is in place in this setting. It does not say whether it works.', '']
            full += [f"- {x['id']} {x['name']} ({x['kind']}, {x['issued_by']}). Status on {x['checked_on']}: {P.instrument_status(x).rstrip('.')}." + (f" Terms: {x['terms']}" if x.get('terms') else '') for x in d['instruments']]
            if d.get('instrument_links'):
                full += ['', 'Links between instruments:'] + [f"- {x['from']} {x['type']} {x['to']} ({x['marker']}): {x['explanation']}" for x in d['instrument_links']]
            full += ['']
        if 'concepts' not in self.excluded:
            full += ['## Concepts', ''] + [f"- {c['id']} {c['term']}: {c['definition']}" for c in d['concepts']]
        self.write('llms-full.txt', '\n'.join(full) + '\n')
        self.write('data/index.json', json.dumps({'domain': t['name'], 'prefix': self.prefix, 'dif': d.get('dif'), 'latest_release': latest,
                                                  'unreleased_changes': self.unreleased, 'terms': self.s['terms'], 'items': self.index}, indent=2, ensure_ascii=False) + '\n')
        shown = [i for i in sorted(self.depth, key=lambda i: P.depth_key(self.depth[i])) if i in self.items]
        hide = ('trail', 'unfollowed') if 'sources' in self.excluded else ()
        self.write('data/research-depth.json', json.dumps(
            {'domain': t['name'], 'note': 'How far the research on each item went, thinnest first. It is not a measure of evidence strength. null means not recorded.',
             'items': [{'id': i, 'collection': self.items[i][0], 'title': title_of(*self.items[i]), 'summary': P.depth_text(self.depth[i]),
                        **{k: v for k, v in self.depth[i].items() if k not in hide}} for i in shown]}, indent=2, ensure_ascii=False) + '\n')
        self.write('data/search.json', json.dumps(self.search, ensure_ascii=False) + '\n')
        self.write('data/explain.json', json.dumps(explain, ensure_ascii=False) + '\n')
        self.write('data/domain.json', json.dumps(d, indent=2, ensure_ascii=False) + '\n')
        rels = []
        for r, b, rd in self.releases:
            v = r['version']
            src = self.folder / 'releases' / v
            self.write(f'data/releases/{v}/patterns.json', b)
            self.write(f'data/releases/{v}/manifest.json', (src / 'manifest.json').read_bytes())
            rels.append({'version': v, 'date': r['date'], 'summary': r['summary'], 'sha256': sha256(b),
                         'patterns': self.url(f'data/releases/{v}/patterns.json')})
        if self.releases:
            r, b, _ = self.releases[-1]
            self.write('data/releases/latest/patterns.json', b)
            self.write('data/releases/latest/manifest.json', (self.folder / 'releases' / r['version'] / 'manifest.json').read_bytes())
        self.write('data/releases/index.json', json.dumps({'latest': latest, 'releases': rels}, indent=2, ensure_ascii=False) + '\n')
        robots = [f"# {self.s['title']}. {self.s['terms']}",
                  '# Content-Signal follows the Content Signals Policy (https://contentsignals.org/).', '']
        for ua in TRAINING_CRAWLERS:
            robots += [f'User-agent: {ua}', 'Disallow: /', '']
        robots += ['User-agent: *', 'Content-Signal: search=yes, ai-input=yes, ai-train=no', 'Allow: /', '']
        if self.s.get('base_url'):
            robots += [f"Sitemap: {self.s['base_url'].rstrip('/')}{self.url('sitemap.xml')}", '']
            locs = ''.join(f"<url><loc>{html.escape(self.s['base_url'].rstrip('/') + self.url(p))}</loc></url>"
                           for p, _ in self.pages if not p.endswith('.html'))
            self.write('sitemap.xml', f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{locs}</urlset>\n')
        self.write('robots.txt', '\n'.join(robots))

    def skill(self, explain):
        """An Agent Skill that carries the whole domain, for agents with no access to the site."""
        name = f'{self.slug}-domain'
        t = self.d['topic']
        latest = self.latest[0]['version'] if self.latest else 'unreleased'
        body = f'''---
name: {name}
description: Reason from the {t['name']} domain, a set of patterns with their evidence. Use when a question concerns {shorten(t['name'], 120).lower()}.
---

# {t['name']}

This skill holds a pattern-first domain built with the Domain Intelligence Framework (DIF), release {latest}. The domain file is `domain/patterns.json`; `domain/PATTERNS-VIEW.md` is a reading view of it, and `reference/PATTERNS.md` defines its elements. Terms of use: {self.s['terms']}

When a question falls within the domain's scope:

1. Find the patterns whose scenario and problem fit the situation. `domain/explain.json` gives each pattern with its rationale traced to claims, propositions and sources.
2. Answer with the pattern's arrangement, requirement and forces. Cite identifiers such as {self.d['patterns'][0]['id'] if self.d['patterns'] else self.prefix + 'P1'}{f", with their permanent addresses under {self.s['base_url'].rstrip('/')}{self.url('id/')}" if self.s.get('base_url') else ''}.
3. Give the reasons: the causal claims in the rationale, their evidence strength, what contests them (`contested_by`), and the propositions and sources that state them.
4. Say what limits the pattern, which hypotheses sit beside it, and which actual cases or studies contradict it. Effect evidence (`effects`) does not change a grade, so report it separately. A descriptive pattern has no causal claims and no grade: use its requirement and concepts.
5. When the user asks which items need more research, use `research_depth` in `domain/explain.json`: sources, steps and citation links not followed. Keep it apart from evidence strength. "Not recorded" does not mean 0.
6. When the user asks what policies, programmes or rules exist, use `instruments` and `instrument_links` in the domain file. Give each status with the date it was checked. An instrument in force is not evidence that it works.
7. When the user has records, apply the rules of the reasoning tool by hand, and say what a pass does not show.
8. Never present a candidate or checked pattern as reviewed, an inferred proposition as read, a hypothesis as a claim, or a hypothetical case as an actual one.

If the question falls outside the scope, say so. The scope is in the domain file under `topic`.
'''
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            def add(path, data):
                info = zipfile.ZipInfo(f'{name}/{path}', date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, data)
            add('SKILL.md', body)
            add('domain/patterns.json', json.dumps(self.d, indent=2, ensure_ascii=False) + '\n')
            add('domain/PATTERNS-VIEW.md', P.render(self.d))
            add('domain/explain.json', json.dumps(explain, indent=2, ensure_ascii=False) + '\n')
            add('reference/PATTERNS.md', (ROOT / 'PATTERNS.md').read_text(encoding='utf-8'))
        self.write(f'agents/{self.slug}-domain-skill.zip', buf.getvalue())

    def mcp(self):
        if not self.functions:
            return
        src = (KIT / 'mcp.js').read_text(encoding='utf-8')
        src = src.replace('__SERVER_NAME__', json.dumps(f'{self.slug}-domain')).replace('__TITLE__', json.dumps(self.s['title']))
        src = src.replace('__TERMS__', json.dumps(self.s['terms'])).replace('__BASE__', json.dumps(self.base))
        self.functions.mkdir(parents=True, exist_ok=True)
        (self.functions / 'mcp.js').write_text(src, encoding='utf-8')

    def check_links(self):
        """Every internal link in every page points to a file the build wrote."""
        bad = []
        href = re.compile(r'(?:href|src)="([^"#?]+)')
        for f in self.out.rglob('*.html'):
            for m in href.finditer(f.read_text(encoding='utf-8')):
                u = html.unescape(m.group(1))
                if not u.startswith(self.base) or u.endswith('/mcp'):
                    continue
                rel = u[len(self.base):]
                target = self.out / rel
                if not (target.is_file() or (target / 'index.html').is_file()):
                    bad.append(f'{f.relative_to(self.out)} -> {u}')
        if bad:
            raise SystemExit(f'{len(bad)} broken internal links, for example: ' + '; '.join(bad[:5]))

    def build(self):
        if self.out.exists():
            shutil.rmtree(self.out)
        self.out.mkdir(parents=True)
        shutil.copyfile(KIT / 'style.css', self.out / 'style.css')
        self.write('search.js', (KIT / 'search.js').read_text(encoding='utf-8').replace('__BASE__', json.dumps(self.base)))
        self.item_pages()
        self.tombstones()
        self.index_pages()
        self.home()
        self.fixed_pages()
        explain = self.explain()
        self.agent_files(explain)
        self.skill(explain)
        self.mcp()
        self.check_links()
        return len([p for p in self.pages])


def to_md(fragment):
    """A plain Markdown copy of a short HTML fragment written by this module."""
    t = re.sub(r'<h2>(.*?)</h2>', r'\n## \1\n\n', fragment)
    t = re.sub(r'<li>(.*?)</li>', r'- \1\n', t)
    t = re.sub(r'<a href="([^"]+)">(.*?)</a>', r'[\2](\1)', t)
    t = re.sub(r'</?strong>', '**', t)
    t = re.sub(r'</?code>', '`', t)
    t = re.sub(r'</p>|</ul>|</tr>', '\n\n', t)
    t = re.sub(r'</t[dh]>', ' | ', t)
    t = html.unescape(re.sub(r'<[^>]+>', '', t))
    return re.sub(r'\n{3,}', '\n\n', t).strip() + '\n'


def table_html(head, rows):
    """A table in a scrolling region. Tables of WIDE_COLUMNS or more columns get a minimum width
    per column on narrow screens, so they scroll sideways instead of breaking cell text into many
    lines. The column with the most text gets a wider minimum. The region can take keyboard focus,
    so it can be scrolled without a mouse."""
    wide = len(head) >= WIDE_COLUMNS
    text_col = None
    if wide and rows:
        lengths = [sum(len(re.sub('<[^>]+>', '', str(r[c]))) for r in rows) for c in range(len(head))]
        text_col = max(range(len(head)), key=lengths.__getitem__)
    cls = lambda c: ' class="text"' if c == text_col else ''
    label = html.escape(re.sub('<[^>]+>', '', ', '.join(map(str, head))))
    tclass = ' class="wide"' if wide else ''
    return (f'<div class="table" role="region" tabindex="0" aria-label="Table: {label}">'
            f'<table{tclass}><thead><tr>' +
            ''.join(f'<th scope="col"{cls(c)}>{h}</th>' for c, h in enumerate(head)) + '</tr></thead><tbody>' +
            ''.join('<tr>' + ''.join(f'<td{cls(c)}>{x}</td>' for c, x in enumerate(r)) + '</tr>' for r in rows) + '</tbody></table></div>')


WIDE_COLUMNS = 4
STOP = set('a an and are as at be by for from has have in is it its of on or that the their them they this to was were when which who with'.split())


def words(text):
    return {w for w in re.findall(r'[a-z0-9]+', text.lower()) if w not in STOP and len(w) > 2}


def cmd_site(args):
    domain = Path(args.file).resolve()
    folder = domain.parent
    settings = load_settings(args.settings or folder / 'site.json')
    if args.base_url:
        settings['base_url'] = args.base_url.rstrip('/')
    d = P.load(domain)
    r, _ = P.check(d)
    if r.errors:
        raise SystemExit(f'{len(r.errors)} errors in {args.file}; the site is built only from a file with no errors (patterns.py check).')
    excluded = set(settings.get('exclude', []))
    if 'patterns' in excluded:
        raise SystemExit('site.json: the patterns collection cannot be left out.')
    releases = read_releases(folder, settings)
    out = Path(args.out).resolve() if args.out else folder / 'site'
    functions = None if args.no_functions else (Path(args.functions).resolve() if args.functions else out.parent / 'functions')
    site = Site(d, settings, releases, out, base_path(args.base_path or settings.get('base_path')), functions)
    site.folder = folder
    n = site.build()
    print(f'Wrote {n} pages to {out}' + (f' and the MCP server to {functions / "mcp.js"}' if functions else '') + '.')
    if site.unreleased:
        print(f"The domain file has changed since release {releases[-1][0]['version']}; the site says so.")
    return 0


def add_commands(sub):
    s = sub.add_parser('site', help='write a static website, agent files, a skill and an MCP server for the domain')
    s.add_argument('file')
    s.add_argument('--settings', help='site settings; default: site.json beside the domain file')
    s.add_argument('--out', help='output folder; default: site/ beside the domain file')
    s.add_argument('--base-path', help='path the site is served under, such as /my-domain/ on GitHub Pages; default: base_path in site.json, or /')
    s.add_argument('--base-url', help='scheme and host the site is served from, such as https://owner.github.io; default: base_url in site.json')
    s.add_argument('--functions', help='folder for functions/mcp.js; default: functions/ beside the output folder')
    s.add_argument('--no-functions', action='store_true', help='do not write the MCP server')
    s.set_defaults(run=cmd_site)
    r = sub.add_parser('release', help='freeze the domain file under a version number')
    r.add_argument('file')
    r.add_argument('version')
    r.add_argument('--summary', required=True, help='1 line on what changed since the last release')
    r.add_argument('--settings', help='site settings; default: site.json beside the domain file')
    r.add_argument('--date', help='release date, YYYY-MM-DD; default: today')
    r.set_defaults(run=cmd_release)
