# Improvement loop for a pattern-first domain, draft

A domain built with the [pattern-first core](PATTERNS.md) is never finished. Claims stay hypotheses, readings stay unconfirmed, guidance is replaced and new research appears. The improvement loop turns these into work for the next run. It hands every change to a reviewer, in order of risk.

The loop has 4 parts:

1. **Work from the checker's findings.** Each run starts from what [patterns.py](patterns.py) reports: errors, gaps, weak claims, hypotheses, unconfirmed readings and contradictions.
2. **Source watching.** Each run checks whether sources are still current and runs saved searches for new material.
3. **A review queue ordered by risk.** The reviewer sees the riskiest changes first. A reviewer's ruling can become a rule the checker applies on every later run.
4. **Cases that push back.** An actual case whose result contradicts a claim lowers that claim's grade until a ruling resolves it.

The loop expands a domain without asking: it adds candidate sources, propositions, claims and cases. It can also lower a grade. Without the reviewer, it can't raise a grade, change a reviewed pattern or change a checker rule. Nothing a run does reaches the main branch until the reviewer merges it.

**Status.** Draft, from December 21, 2026. It has been run once, by hand, on the [AI model risk example](examples/ai-model-risk.md). The cycle 1 log records that first cycle. No run has been scheduled. Nobody has tested whether the loop improves a domain more than it costs the reviewer. That test is [PF06 in the roadmap](https://domainintelligence.ivanjureta.com/roadmap/).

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

A run that finds nothing to change still records what it looked for. A search that finds no new material is not evidence that none exists. So the log says which searches were run and when.

## 2. Where the work comes from

`loop.py plan` builds the list from the domain file alone. Items come in the order of the table below. Within a kind, items that more patterns rest on come first.

| Kind | Comes from | What the agent does |
| --- | --- | --- |
| fix-error | A checker error | Fixes it. While there are errors, nothing else is planned. |
| resolve-contradiction | An actual case that contradicts a claim or pattern | Compares the case with the claim and proposes a ruling (section 6). |
| replace-superseded | A superseded or withdrawn source that states a claim | Reads the successor and proposes new propositions from it. |
| strengthen-weakest | The weakest claim in a pattern's rationale, when it is weak or moderate | Searches for evidence of the kind that would raise it. |
| state-hypothesis | A hypothesis listed beside a pattern | Searches for a source that states it. |
| confirm-reading | A proposition read only in passages, from an abstract or preview, or with an unconfirmed locator | Opens the full text and confirms the readings. |
| document-arrangement | An inferred or partly inferred arrangement | Searches for a source that describes the practice. |
| find-actual-case | A relationship applied only by hypothetical cases, or a pattern no actual case scores | Searches for a documented case that reports both the arrangement and the outcome. |
| check-currency | A source never checked, or last checked before the watch interval | Checks whether it is current (section 3). |
| run-search | A saved watch search not run within the interval | Runs it and adds new material as candidates. |
| close-gap | A stage gap | Closes it. |

[Research depth](PATTERNS.md#13-research-depth) isn't in this list, because thin research isn't an error. When a user wants an item researched further, follow [the agent instructions for researching 1 item further](AGENTS.md#research-1-item-further).

The order puts correctness before currency and currency before growth. A contradiction or a superseded source can make other work wrong, so it comes first.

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

A ruling can carry a **checker rule**. When the ruling is accepted, `patterns.py check` applies the rule on every later run. A ruling without a rule is listed as applied by hand, so it stays visible.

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

The rules cover the rulings met so far. A ruling that no rule expresses stays applied by hand until a framework maintainer adds a rule for it. Adding a rule is a change to DIF, not to the domain.

## 5. The review queue

`python loop.py queue patterns.json --base main` compares the domain with its reviewed version, given as a Git reference or a file. It lists each changed element once, with a risk score, the patterns that rest on it and the decision it needs. Proposed rulings are listed even without a reviewed version to compare with.

**Risk is consequence times doubt.** Both are scored 1 to 3.

| Consequence | When |
| --- | --- |
| 3 | The change raises a grade, changes a pattern's rationale, arrangement, requirement or limits, changes a reviewed pattern, changes the topic's evidence types or scope, or is a proposed ruling |
| 2 | A new pattern, claim or case; a changed claim or case; a changed proposition that states a claim; a lower grade; a source found superseded |
| 1 | Any other change to a source, proposition or concept |

| Doubt | Starts at 1, and adds 1 for each of these |
| --- | --- |
| Reading | A reading involved was not checked against the full text, or its locator is unconfirmed |
| Origin | A claim involved is stated by 1 origin only, or a source involved is interested |

For a proposed ruling, doubt is 2 when accepting it would change anything in the domain now, and 1 otherwise.

Items with risk 3 or more are listed as decisions. Lower-risk changes are listed after them, and they stand unless the reviewer objects. None of them raises a grade, because a raised grade always has consequence 3 and so risk 3 or more. The author's open questions come last.

The scores are ordinal: they rank items but don't measure them. They order the reviewer's attention. They don't measure the probability or size of an error.

## 6. Cases that push back

An actual case whose result contradicts a claim, or fails it, lowers the claim by 1 grade. An actual case that contradicts a pattern lowers the pattern by 1 grade. The lower grade stays until an accepted ruling resolves the contradiction, for example by narrowing the conditions of the claim or recording the case as outside them. The case then names the ruling in `resolved_by`.

Lowering a grade needs no approval, because it only reduces confidence. Restoring the grade needs approval, because it raises a grade.

A hypothetical case never lowers a grade. It was written to apply a pattern, not to test it against what happened.

## 7. What only the reviewer does

- **Accept or reject a ruling.** The ruling then records who decided and when.
- **Mark a pattern reviewed.** The pattern's review record holds the pattern's fingerprint, from `python patterns.py fingerprint patterns.json PATTERN-ID`. The fingerprint covers the pattern, its causal claims, the propositions they rest on and its grade. If any of these changes later, including through a new ruling, the checker reports an error until the pattern is set back to candidate or reviewed again.
- **Merge.** Merging the pull request is the approval of the changes it holds.

The checker can't tell who edited a file. The safeguards are the pull request, the fingerprint and the queue, which puts every grade increase first.

## 8. Scheduled runs

A scheduled run would carry out steps 1 to 5 of section 1 on a fixed interval and open a pull request for the reviewer. It needs the domain owner's approval before it is set up. It should be allowed to:

- create a branch, commit and open a pull request;
- add candidate material and propose rulings;
- run the saved watch searches.

It should not merge, accept rulings, mark patterns reviewed, change a reviewed pattern without flagging it, or publish anything.

A prompt for a scheduled run can be as short as: "Run one cycle of the DIF improvement loop on DOMAIN, following LOOP.md and AGENTS.md. Work the top items of the plan for up to N searches. Open a pull request with the review queue. Do not merge."

## 9. Limits

- **The loop adds review work.** The agent evaluation for research question 15 (RQ15) found that DIF maintenance took 1.5 to 1.7 times longer than plain Markdown for the same accuracy. A loop that produces more changes than the reviewer can read doesn't improve the domain. The queue's threshold and order are the only controls so far.
- **The plan sees only the domain file.** It can't tell which gaps matter most to the domain's users, or whether a search is likely to find anything.
- **Source watching depends on the searches.** A source changed in a way no saved search finds goes unnoticed until its interval passes.
- **The checker still can't verify a reading.** It checks structure, links and grades. Whether a proposition reads its source correctly is still the reviewer's work. The [review-needs-full-text rule](#4-rulings-become-checker-rules) makes that explicit.
- **The risk score is coarse.** It is built from 2 scales of 3 points each, set from 1 cycle.
- **1 cycle, 1 agent.** The loop has been run once, by the agent that designed it.
