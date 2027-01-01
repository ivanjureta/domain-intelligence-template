# Improvement loop for a pattern-first domain, draft

A domain built with the [pattern-first core](PATTERNS.md) always has work left. Some claims are still hypotheses and some readings are unconfirmed. Guidance gets replaced, and new research appears. The improvement loop collects this work for the next run and hands every change to a reviewer, riskiest first.

The loop works like this:

1. Each run starts from the errors, gaps, weak claims, hypotheses, unconfirmed readings and contradictions that [patterns.py](patterns.py) reports.
2. The run also checks whether sources are still current and runs saved searches for new material.
3. The changes go into a review queue ordered by risk. The reviewer sees the riskiest changes first, and can turn a ruling into a rule that the checker applies on every later run.
4. An actual case whose result contradicts a claim lowers that claim's grade until a ruling resolves it.

The loop can add candidate sources, propositions, claims and cases without asking, and it can lower a grade. It needs the reviewer to raise a grade, change a reviewed pattern or change a checker rule. Nothing a run does reaches the main branch until the reviewer merges it.

The loop is a draft from December 21, 2026. It has been run once, by hand, on the [AI model risk example](examples/ai-model-risk.md), and the cycle 1 log records what happened. No run has been scheduled. Nobody has tested whether the loop improves a domain enough to be worth the reviewer's time. That test is [PF06 in the roadmap](https://domainintelligence.ivanjureta.com/roadmap/).

## 1. How a run works

| Step | Who | What happens |
| --- | --- | --- |
| 1. Plan | Agent | `python loop.py plan patterns.json` lists the work, highest priority first. |
| 2. Work | Agent | The agent works down the list for the time it has. It records what it did, and what it found nothing for, in WORK.md. |
| 3. Check | Agent | `python patterns.py check patterns.json` must report no errors. |
| 4. Queue | Agent | `python loop.py queue patterns.json --base main` lists the changes since the reviewed version, highest risk first. |
| 5. Hand over | Agent | The agent commits on a branch and opens a pull request with the queue in its description. It never merges. |
| 6. Decide | Reviewer | The reviewer accepts, rejects or amends each item, then merges what they accept. |
| 7. Record | Agent or reviewer | Each ruling is recorded with who decided and when. An accepted ruling with a rule changes the next check. |

A run that finds nothing to change still records which searches it made and when. An empty search doesn't prove that no new material exists.

## 2. Where the work comes from

`loop.py plan` builds the list from the domain file alone. Items come in the order of the table below. Within a kind, items that more patterns rest on come first.

| Kind | Comes from | What the agent does |
| --- | --- | --- |
| fix-error | A checker error | Fixes it. While there are errors, nothing else is planned. |
| resolve-contradiction | An actual case or a study that contradicts a claim, or a case that contradicts a pattern | Compares the case or study with the claim and proposes a ruling (section 6). |
| replace-superseded | A superseded or withdrawn source that states a claim | Reads the successor and proposes new propositions from it. |
| strengthen-weakest | The weakest claim in a pattern's rationale, when it is weak or moderate | Searches for evidence of the kind that would raise it. When a limiting proposition or a case has lowered the claim to weak, so that it is [contested](PATTERNS.md#contested-claims-and-patterns), compares the evidence on each side and proposes narrower conditions or separate claims. |
| state-hypothesis | A hypothesis listed beside a pattern | Searches for a source that states it. |
| confirm-reading | A proposition read only in passages, from an abstract or preview, or with an unconfirmed locator | Opens the full text and confirms the readings. |
| document-arrangement | An inferred or partly inferred arrangement | Searches for a source that describes the practice. |
| find-actual-case | A relationship applied only by hypothetical cases, or a pattern no actual case scores | Searches for a documented case that reports both the arrangement and the outcome. |
| check-currency | A source never checked, or a source or instrument last checked before the watch interval. Also a proposed instrument whose start date has passed, or one in force or paused whose end date has passed | Checks whether it is current (section 3). |
| run-search | A saved watch search not run within the interval | Runs it and adds new material as candidates. |
| close-gap | A stage gap | Closes it. |

[Research depth](PATTERNS.md#13-research-depth) isn't in this list, because thin research isn't an error. When a user wants an item researched further, follow [the agent instructions for researching 1 item further](AGENTS.md#research-1-item-further).

After checker errors, contradictions and superseded sources come first, because they can make other work wrong. Checking that sources are current comes before adding new material.

## 3. Source watching

Each source can record:

- **access:** how much of it was read: full text, passages, abstract or preview;
- **evidence_type:** the kind of evidence it provides, such as guidance or observational. A proposition can record its own type when it differs, such as a rule read directly from a policy;
- **currency:** when it was last checked and its state: current, superseded, not yet in force, withdrawn or revision pending. Where it applies, record the successor and the date it comes into force;
- **status:** used or dropped. A source that was opened but not used is kept as dropped, with the reason, so the search stays visible.

The topic's `watch` section sets the interval between checks, 90 days by default. It also lists saved searches, with the date each was last run and what it found.

When a run finds that a source has changed:

- **Superseded or withdrawn:** the checker warns while propositions read from it state claims, and the next plan asks for them to be re-read against the successor. A ruling can stop superseded sources from counting towards grades.
- **Not yet in force:** the source keeps counting as guidance. When its date passes, the next plan asks for the final text to be checked.
- **A newer edition:** for a survey or report, the older edition still describes its own period. Add the new edition as a source and propose new propositions from it.
- **New material:** add it as a candidate source with propositions marked read. It enters the review queue like any other change.

## 4. Rulings become checker rules

A ruling is recorded in the domain's review section. It has an identifier with the code R, the text of the decision, the items it affects and a status: proposed, accepted or rejected. Once it is decided, it also records who decided and when. An agent can propose a ruling. Only the reviewer accepts or rejects one.

A ruling can carry a checker rule. When the ruling is accepted, `patterns.py check` applies the rule on every later run. A ruling without a rule is listed as applied by hand, so it stays visible.

| Rule | What the checker does |
| --- | --- |
| count-stated-by-only | Core default since the owner's ruling AIMR-R1, so the rule changes nothing: only the propositions that state a claim count towards the number of independent sources. |
| count-only-evidence-sources | Core default since the owner's ruling AIMR-R2, so the rule changes nothing: each proposition brings the evidence type of its own reading or source, and counts only for a type the claim declares. |
| cap-evidence-type | A claim graded through the named evidence type gets no higher than the named grade. |
| superseded-sources-do-not-count | Propositions read from a superseded source do not count towards grades. |
| relationships-need-actual-case | Only an actual case closes the stage 4 gap for a pattern relationship. |
| review-needs-full-text | A pattern cannot be marked reviewed while any reading it rests on was not checked against the full text. |
| min-problem-sources | Sets how many sources a problem needs to show it recurs. |
| source-check-interval | Sets the number of days between currency checks. |

`python loop.py preview patterns.json RULING-ID` shows what would change if a proposed ruling were accepted: grades, new gaps, new errors and patterns that could no longer be reviewed. The review queue shows the same effects next to each proposed ruling, so the reviewer decides with the consequences in view.

These rules cover the rulings met so far. If none of them expresses a ruling, it is applied by hand until a framework maintainer adds a rule to DIF for it.

## 5. The review queue

`python loop.py queue patterns.json --base main` compares the domain with its reviewed version, given as a Git reference or a file. It lists each changed element once, with a risk score, the patterns that rest on it and the decision it needs. Proposed rulings are listed even without a reviewed version to compare with.

Risk is consequence times doubt, each scored 1 to 3.

| Consequence | When |
| --- | --- |
| 3 | The change raises a grade, changes a pattern's rationale, arrangement, requirement or limits, changes a pattern's kind, changes a reviewed pattern, adds, changes or removes a study result against a claim, changes the topic's evidence types or scope, or is a proposed ruling |
| 2 | A new pattern, claim, case, effect evidence, procedure, instrument or link between instruments; a change to any of these except a pattern; a changed proposition that states a claim; a lower grade; a source found superseded |
| 1 | Any other change to a source, proposition or concept |

| Doubt | Starts at 1, and adds 1 for each of these |
| --- | --- |
| Reading | A reading involved was not checked against the full text, or its locator is unconfirmed |
| Origin | A claim involved is stated by 1 origin only, or a source involved is interested |

For a proposed ruling, doubt is 2 when accepting it would change anything in the domain now, and 1 otherwise.

Items with risk 3 or more are listed as decisions. Lower-risk changes are listed after them, and they stand unless the reviewer objects. None of them raises a grade, because a raised grade always has consequence 3 and so risk 3 or more. The author's open questions come last.

The scores only rank items, so that the reviewer knows where to look first. They don't estimate how likely an error is or how large it would be.

## 6. Cases that push back

An actual case whose result contradicts a claim, or fails it, lowers the claim by 1 grade. An actual case that contradicts a pattern lowers the pattern by 1 grade. The lower grade stays until an accepted ruling resolves the contradiction, for example by narrowing the conditions of the claim or recording the case as outside them. The case then names the ruling in `resolved_by`.

A run can lower a grade without approval, because that only reduces confidence. Restoring the grade raises it again, so it needs approval.

A hypothetical case never lowers a grade. It was written to apply a pattern, so it says nothing about what happened.

A study that contradicts a claim is recorded as [effect evidence](PATTERNS.md#14-effect-evidence). It doesn't lower the grade by itself, because the study may match the pattern only in part. The plan asks for a ruling, and the queue lists the study as a decision for the reviewer. The checker keeps warning until the record names an accepted ruling in `resolved_by`.

## 7. What only the reviewer does

- Decide what a study that contradicts a claim means for its grade.
- Accept or reject a ruling. The ruling then records who decided and when.
- Mark a pattern reviewed. The pattern's review record holds the pattern's fingerprint, from `python patterns.py fingerprint patterns.json PATTERN-ID`. The fingerprint covers the pattern, its causal claims, the propositions they rest on, its grade and any effect evidence on it. If any of these changes later, including through a new ruling, the checker reports an error until the pattern is set back to candidate or reviewed again.
- Merge the pull request. Merging approves the changes it holds.

The checker can't tell who edited a file. The domain relies on the pull request, the fingerprint and the queue, which lists every grade increase as a decision.

## 8. Scheduled runs

A scheduled run would carry out steps 1 to 5 of section 1 on a fixed interval and open a pull request for the reviewer. It needs the domain owner's approval before it is set up. It should be allowed to:

- create a branch, commit and open a pull request;
- add candidate material and propose rulings;
- run the saved watch searches.

It should not merge, accept rulings, mark patterns reviewed, change a reviewed pattern without flagging it, or publish anything.

A prompt for a scheduled run can be as short as: "Run one cycle of the DIF improvement loop on DOMAIN, following LOOP.md and AGENTS.md. Work the top items of the plan for up to N searches. Open a pull request with the review queue. Do not merge."

## 9. Limits

- The loop adds review work. The agent evaluation for research question 15 (RQ15) found that DIF maintenance took 1.5 to 1.7 times longer than plain Markdown for the same accuracy. If a run produces more changes than the reviewer can read, the domain doesn't improve. So far, only the queue's threshold and order limit this.
- The plan sees only the domain file. It can't tell which gaps matter most to the domain's users, or whether a search is likely to find anything.
- Source watching depends on the searches. A source changed in a way no saved search finds goes unnoticed until its interval passes.
- The checker still can't verify a reading. It checks structure, links and grades. The reviewer still has to judge whether a proposition reads its source correctly. A domain can adopt the [review-needs-full-text rule](#4-rulings-become-checker-rules) to require full-text reading before review.
- The risk score is coarse. It is built from 2 scales of 3 points each, set from 1 cycle.
- It has been run once, by the agent that designed it.
