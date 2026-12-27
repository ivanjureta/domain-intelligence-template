# DIF pattern-first core, draft 0.2.0

With the Domain Intelligence Framework (DIF), you or an AI agent working for you can turn research on a topic into a connected set of patterns. A pattern says what actors do about a problem that keeps coming up. It is stated and justified with concepts, propositions and causal claims. Cases test it, and a reasoning tool checks whether records follow it.

This document defines the core, and the [agent instructions](AGENTS.md) give the procedure for building a domain. The validator, [patterns.py](patterns.py), checks a domain file against the [schema](schemas/patterns.schema.json) and the rules below. For a complete domain in this format, see the [cell culture media example](examples/cell-culture-media.json) or its [reading view](examples/cell-culture-media.md). The [improvement loop](LOOP.md) describes how to keep a domain current and improve it through review.

**Status.** Draft. The core comes from 3 domains: the [Decision Governance pattern catalogue](https://decisiongovernance.ivanjureta.com/patterns/), a transfer test on the [cell culture media market](examples/cell-culture-media.md) done on December 20, 2026, and the [AI model risk example](examples/ai-model-risk.md), which an agent built from the [agent instructions](AGENTS.md) on December 20 and 21, 2026. No second reviewer has tested it, and it hasn't been compared with other methods. Earlier DIF records, such as the [0.1.0 exchange contract](https://domainintelligence.ivanjureta.com/revision-layer/), are now an [optional revision layer](https://domainintelligence.ivanjureta.com/revision-layer/).

## 1. Elements

The core has 12 elements. The pattern is the central one, and the others are there to state, justify, test or apply patterns.

| Element | What it records | Main fields |
| --- | --- | --- |
| Topic and scope | What the domain covers and leaves out | Name, in scope, out of scope, period, identifier prefix, added evidence types |
| Source | A piece of research or other evidence that was opened | Author-year citation, type, URL, date opened, author's interest, origin, evidence type, access, currency, how it was found, used or dropped |
| Problem | A recurring situation that sources describe | Statement, who faces it, sources with locators, active or dropped |
| Pattern | What actors do about a problem, and when | Problem, scenario, arrangement, requirement, forces, competency questions, rationale, status |
| Concept | A term needed to state a pattern precisely | Term, definition, near misses, source and locator, source or coined wording |
| Relationship | A typed link between 2 concepts | From, type, to |
| Proposition | A reading of a source, or an inference from readings | Statement, marker (read or inferred), source and locator, or the propositions it is derived from |
| Causal claim | Why the arrangement works | Cause, effect, mechanism, conditions, evidence types, propositions that state it, other support, limits |
| Pattern relationship | How 2 patterns interact | Type, actor, derivation, causal claims, cases |
| Case | A scenario that applies 1 or more patterns | Actual or hypothetical, arrangement presence, score, claims tested, expected and observed results |
| Reasoning tool | Rules derived from pattern requirements | Rule, inputs, patterns with no rule and why |
| Status and review | Where each pattern stands and what a reviewer should look at | Candidate, checked or reviewed; open questions; items least sure of; review decisions; rulings |

A domain can also hold a research log: the citation links between its sources and other works. [Research depth](#13-research-depth) is computed from it.

Each identifier starts with the topic prefix, such as `CCM-`, and then a short code: S (source), PR (problem), P (pattern), K (concept), PP (proposition), CC (causal claim), REL (pattern relationship), C (case), T (rule) and R (ruling). The validator checks only that identifiers are unique and use the prefix, so a domain may use other codes.

### Pattern fields

- **Scenario:** when the pattern applies.
- **Arrangement:** what actors do. It carries its own evidence marker (section 4).
- **Requirement:** what must hold for the arrangement to count as present. A rule in the reasoning tool tests the requirement.
- **Forces:** the competing effects the arrangement trades off. For example, more review improves accuracy but slows decisions.
- **Competency questions:** at least 2 questions that the domain should be able to answer, each with an expected answer and the propositions that give it. If the pattern's name already gives the answer, the question tests nothing.
- **Rationale:** the causal claims that justify the arrangement. Hypotheses can be listed beside the rationale but not in it.
- **Limited by:** causal claims that restrict where the pattern applies.

## 2. How the elements connect

The main chain runs from sources to patterns. Sources support propositions, propositions state or support causal claims, and causal claims justify the patterns that answer a problem. Concepts make the terms in a pattern precise.

The other elements build on patterns. Pattern relationships come from how the effects of causal claims interact. Cases apply patterns and test the causal claims behind them. Rules in the reasoning tool come from pattern requirements.

Together, the causal claims form a causal map of the domain. A pattern marks a place on that map where someone can act.

## 3. Read, inferred and hypothesis

Every proposition is marked:

- **Read:** taken from a passage of a source that was opened. It needs the source and a locator, such as a page, section or passage. Set `locator_checked` to false when the passage could not be confirmed, for example because text extraction lost a table column.
- **Inferred:** an interpretation built from other propositions. It names them in `derived_from` and has no source of its own.

A causal claim lists in `stated_by` the read propositions whose sources state the cause and the effect. Other propositions that bear on it go in `propositions`. A claim with no read proposition in `stated_by` is a **hypothesis**. A hypothesis stays outside every pattern's rationale until a source states it. Record it in the pattern's `hypotheses` so readers can see it.

## 4. Evidence strength

Each causal claim gets a grade for evidence strength, and each pattern gets one from its claims. The grade depends on the kind of evidence behind a claim. It doesn't depend on how many sources mention the pattern.

| Grade | A causal claim has this grade when |
| --- | --- |
| Strong | Its evidence is experimental, or of a type that counts as experimental and has no lower cap |
| Moderate | Its evidence is observational and comes from 2 or more independent sources |
| Weak | Anything else: 1 source, or theoretical evidence only |
| Hypothesis | No read proposition states it |

Only the read propositions in `stated_by` count, and each brings the evidence type of its own reading or, failing that, of its source. A reading counts only for a base type the claim declares, so it can confirm the claim's declared type but never raise it. Record an evidence type for every source; a proposition with none counts towards no grade. These defaults come from the owner's rulings [AIMR-R1 to AIMR-R4](examples/ai-model-risk.md#status-and-review) and apply to every domain.

Then:

1. **Each unresolved limiting proposition lowers a claim by 1 grade,** to no lower than weak. A limiting proposition is one that restricts or competes with the claim, such as evidence that demand also fell when a claim explains a fall in orders by destocking.
2. **A pattern is as strong as its weakest necessary claim.** Every claim in the rationale is necessary, so 1 weak claim makes the whole pattern weak.
3. **Each causal claim that limits a pattern lowers it by 1 grade,** to no lower than weak. A claim in `limited_by` restricts where the arrangement works, so the evidence for it covers less ground.
4. **Independence is judged by origin.** Sources with the same `origin`, such as 2 reports from 1 survey, count as 1 source.
5. **Every domain has 3 core evidence types, and may add others.** Guidance (frameworks, regulation and policy that prescribe an arrangement) counts as theoretical: it shows what is expected, not that the arrangement works. A legal ruling counts as observational: it shows how the law was applied in 1 case. Regulatory-structural evidence, where the cause is a rule read directly, counts as experimental but gives at most moderate: the rule shows who decides, not that the arrangement works. Each added type states which base type it counts as. A domain cannot change what a core type counts as.
6. **An author's interest is recorded, not penalized.** A source whose author sells or promotes the arrangement it describes is marked `interested`, with a note. It counts towards evidence strength like any other source. The note lets readers weigh it.
7. **An actual case that contradicts a claim lowers it by 1 grade,** to no lower than weak, and one that contradicts a pattern lowers the pattern by 1 grade. The lower grade stays until an accepted ruling resolves the contradiction. See [the improvement loop](LOOP.md#6-cases-that-push-back).
8. **Accepted rulings can narrow what counts further.** For example, a ruling can cap the grade an evidence type can give, or stop superseded sources from counting. The [rules a ruling can carry](LOOP.md#4-rulings-become-checker-rules) are listed in the loop.

The grade describes the evidence for why the arrangement works. It doesn't say how widespread the pattern is, or whether following it gives good outcomes in every setting.

## 5. Evidence for the arrangement and for the problem

Sources describe problems and mechanisms more often than they describe what people do about them. In markets, for example, the practice may be written into contracts that aren't public. The core therefore records the 2 kinds of evidence separately:

- The problem needs sources: at least 2 to show it recurs.
- The arrangement has its own marker: read, partly inferred or inferred, with the propositions it rests on.

A pattern whose problem is documented and whose arrangement is inferred still counts as a candidate, provided the arrangement is marked inferred. The validator reports it as a warning for the reviewer.

## 6. Cases

A case is actual when a source documents it, and hypothetical otherwise. An actual case has an observed result and the propositions that document it. A hypothetical case has no observed result.

For each pattern a case applies, record whether the arrangement was present, absent or unknown. A hypothetical case stipulates it. Sources often report an outcome without saying whether the practice was in place. **A case where the arrangement is unknown cannot score the pattern.** It can still test a causal claim. An actual case whose result contradicts a claim or a pattern lowers its grade by 1 until a ruling resolves it (section 4, rule 7). A hypothetical case never lowers a grade.

## 7. Pattern relationships

| Type | Meaning |
| --- | --- |
| requires | Pattern A works only if pattern B is in place |
| conflicts with | Pattern A undermines the mechanism of pattern B |
| refines | Pattern A is a narrower form of pattern B |
| composes with | The effects of A and B reinforce each other |
| creates the problem of | Pattern A, applied widely, causes the problem that pattern B answers |

Each relationship names the causal claims whose effects produce it, in `claims`, and explains how in `derivation`. A conflict can be between actors rather than within 1, such as a buyer's practice that weakens a supplier's position. Name the actor in `actor`. A relationship that rests on a hypothesis is marked hypothetical. At least 1 case should apply both patterns.

## 8. Reasoning tool

A rule tests whether a domain's records meet a pattern's requirement. For example, "every medium entering a production bioreactor has a barrier treatment". A checker can apply the rules, as the [Verifiable Decision Governance (VDG) checker on the Decision Governance site](https://decisiongovernance.ivanjureta.com/specification/) does for decision procedures.

A rule tells you whether the records are in line with the pattern. It can't tell you whether following the pattern produces the intended outcome, because that is a causal question and needs evidence. If a pattern's requirement can't be checked from records, it gets no rule, and the tool records why. The tool also states what a pass doesn't show.

## 9. Status and review

Every pattern is a **candidate** when written. It becomes **checked** only when the file passes every stage check with no errors. It becomes **reviewed** when a named person has reviewed it. The pattern then carries a review record with a name, a date and the pattern's fingerprint. The fingerprint is a code computed from the pattern and what it rests on, by `python patterns.py fingerprint FILE PATTERN-ID`. If the pattern, its claims, their propositions or its grade change after the review, the fingerprint no longer matches. The checker then reports an error until the pattern is reviewed again or set back to candidate.

The review section lists open questions and the items the author is least sure of, so a reviewer can start there. Each review decision is recorded with its date, its reviewer and the items it affects. **Rulings** are decisions the checker can apply. Each has a status and the items it affects. An accepted ruling also records who decided and when, and it can carry a checker rule. See [the improvement loop](LOOP.md#4-rulings-become-checker-rules).

### Review rules

The owner set these rules on December 20, 2026, while reviewing the cell culture media example and this core. They apply to all pattern work:

1. An inferred causal claim stays a hypothesis until a source states it.
2. A pattern counts when its problem is documented and its response is inferred, if the response is marked inferred.
3. Use a source's own wording for a concept, rather than a coined term. A coined term needs a reason and appears as a warning.
4. Publications by interested authors, such as suppliers, count towards evidence strength. Their interest is noted.
5. A causal claim that limits a pattern lowers the pattern by 1 grade.

## 10. Stage checks

The [agent instructions](AGENTS.md) build a domain in 4 stages. Run `python patterns.py check FILE` after each stage. The command checks through the latest stage that has content, or through the stage you give with `--stage`.

| Stage | Builds | The check passes when |
| --- | --- | --- |
| 1 | Scope, sources, recurring problems | Every active problem cites 2 or more sources with locators; every source is cited |
| 2 | Patterns | Every active problem has a pattern; every pattern has 2 or more competency questions whose answers are not in its name |
| 3 | Concepts, propositions, causal claims | Every competency question cites propositions; every claim cites a read proposition; every pattern has a rationale with no hypothesis in it; every concept is used |
| 4 | Pattern relationships, cases, reasoning tool | Every relationship is applied by a case; every pattern has a rule or a reason for none |

The command reports 3 kinds of finding:

- **Errors** break the schema, a link or a review rule. Exit code 1.
- **Gaps** are unmet stage checks. Exit code 2.
- **Warnings** point a reviewer at something, such as an inferred arrangement or an unconfirmed locator. They do not change the exit code.

It also grades every causal claim and pattern. `python patterns.py render FILE -o FILE.md` writes a Markdown reading view in which every identifier links to its definition.

After the 4 stages, 2 commands from [the improvement loop](LOOP.md) take over. `python loop.py plan FILE` lists the work for the next run. `python loop.py queue FILE --base main` lists what the reviewer must decide.

## 11. Where the core applies, and its limits

- The core suits topics where research describes recurring problems and the practices used to deal with them. Decision governance, a regulated market and managing risk from AI models in organizations are the 3 tested so far.
- The evidence grades are coarse. They separate kinds of evidence but don't weigh study quality or effect size.
- The validator checks structure, links and coverage. It can't tell whether a proposition reads its source correctly, or whether a proposition in `stated_by` really states the claim. A reviewer must check both against the sources.
- The 4 stages have been run twice, on 2 topics, each time by 1 AI agent. Nobody has tested whether 2 agents would produce the same patterns from the same topic and research.

## 12. Relation to the revision layer

The core has no version history, source-correction tracing or maintenance planning. Those are in the [optional revision layer](https://domainintelligence.ivanjureta.com/revision-layer/), which uses its own exchange format. Whether a pattern-first domain needs them should be tested when a second agent or a reviewer revises its patterns.

## 13. Research depth

Research depth says how far the research behind an item went, so you can see where more research may be worthwhile. It never changes the grade for [evidence strength](#4-evidence-strength), because deep research can still find weak evidence.

### The research log

The agent logs 3 things while it researches:

- **How each source was found,** in `found_by`: by a search, supplied by the user, or by following a citation link from another source.
- **Where it looked for citation links,** in the source's `links_checked`: works the source cites (`cites`), works that cite it (`cited by`), or both. An empty search is logged too, so that "none found" isn't confused with "not checked".
- **Each citation link it found,** in the domain's `citation_links`. A link names the source it starts from, its direction and the work at the other end. Log a link when the work's title or abstract bears on the scope, whether or not you follow it. A link counts as followed when it names the source record of the work. A work that was opened but not used has a source record with status dropped.

### What is computed

| Part | What it says |
| --- | --- |
| Sources | How many sources the item rests on, and how many were read in full |
| Steps | How far the research went from its starting points. A source found by search or supplied is step 0. A source reached by a citation link is 1 step further than the nearest source that led to it. |
| Links followed | How many of the citation links found were followed |
| Links checked | For how many of the item's sources the agent looked for links |

A pattern rests on the sources of its problem, arrangement, competency questions, causal claims and hypotheses. A causal claim rests on the sources of its propositions, and a concept on the source of its definition. A pattern relationship rests on the sources of its claims and of the actual cases that apply it. Links and steps also cover the sources on the way to these, and the dead ends: dropped sources that a link led to.

Run `python patterns.py depth FILE` to list the items, thinnest research first. Add an identifier to see 1 item's sources and the links not followed. A domain website shows the same numbers.

### How to read it

- Few sources and 0 steps mean the agent only searched.
- Many steps with few links followed mean it followed a narrow trail.
- When later steps add few sources that the item uses, more research may add little.

### Limits

- It measures effort. A pattern with many sources can still be unsound.
- It counts only the links the agent found and logged. The literature may hold more.
- "Not recorded" doesn't mean 0. A domain built before the research log existed shows its sources only.
- Guidance, regulation and rulings often have no citation index. Log the references in their text by hand.
- A link from a source that several items share counts for each of them.
