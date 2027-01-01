# DIF pattern-first core, draft 0.2.0

With the Domain Intelligence Framework (DIF), you or an AI agent working for you can turn research on a topic into a connected set of patterns. A pattern says what actors do about a problem that keeps coming up. It is stated and justified with concepts, propositions and causal claims. Cases test it, and a reasoning tool checks whether records follow it.

The [agent instructions](AGENTS.md) give the procedure for building a domain. The validator, [patterns.py](patterns.py), checks a domain file against the [schema](schemas/patterns.schema.json) and the rules below. For a complete domain in this format, see the [BC innovation policy example](examples/bc-innovation-policy.json) or its [reading view](examples/bc-innovation-policy.md). The [improvement loop](LOOP.md) describes how to keep a domain current and improve it through review.

The core is a draft. It comes from the [Decision Governance pattern catalogue](https://decisiongovernance.ivanjureta.com/patterns/) and an early transfer test on a regulated market, done on December 20, 2026, which is no longer published. An agent then built the [AI model risk example](examples/ai-model-risk.md) from the [agent instructions](AGENTS.md) on December 20 and 21, 2026. The [BC innovation policy example](examples/bc-innovation-policy.md), built on January 1, 2027, was the first domain to need [instruments](#16-instruments), the grade for quasi-experimental studies and the label "contested". They were added the same day. No second reviewer has tested the core, and it hasn't been compared with other methods. Descriptive patterns, [effect evidence](#14-effect-evidence) and [procedures](#15-procedures) were also added on January 1, 2027. They come from the Decision Governance catalogue, and no other domain has used them yet. Earlier DIF records, such as the [0.1.0 exchange contract](https://domainintelligence.ivanjureta.com/revision-layer/), are now an [optional revision layer](https://domainintelligence.ivanjureta.com/revision-layer/).

## 1. Elements

The core has 15 elements. The pattern is the central one, and the others are there to state, justify, test or apply patterns.

| Element | What it records | Main fields |
| --- | --- | --- |
| Topic and scope | What the domain covers and leaves out | Name, in scope, out of scope, period, identifier prefix, added evidence types |
| Source | A piece of research or other evidence that was opened | Author-year citation, type, URL, date opened, author's interest, origin, evidence type, design, access, currency, how it was found, used or dropped |
| Problem | A recurring situation that sources describe | Statement, who faces it, sources with locators, active or dropped |
| Pattern | What actors do about a problem, and when, or a distinction that records must show | Kind, problem, scenario, arrangement, requirement, forces, competency questions, rationale, status |
| Concept | A term needed to state a pattern precisely | Term, definition, near misses, source and locator, source or coined wording |
| Relationship | A typed link between 2 concepts | From, type, to |
| Proposition | A reading of a source, or an inference from readings | Statement, marker (read or inferred), source and locator, or the propositions it is derived from |
| Causal claim | Why the arrangement works | Cause, effect, mechanism, conditions, evidence types, propositions that state it, other support, limits |
| Effect evidence | What 1 study reports about the effect of a pattern | Source and locator, pattern, causal claim, match, comparison, result, bearing on the claim, conditions |
| Pattern relationship | How 2 patterns interact | Type, actor, derivation, causal claims, cases |
| Case | A scenario that applies 1 or more patterns | Actual or hypothetical, arrangement presence, score, claims tested, expected and observed results |
| Procedure | Published steps, described as a combination of patterns | Sources, steps and who takes them, patterns and their roles, what the combination ensures, missing parts |
| Instrument | A policy, programme, rule or standard that exists in the topic's setting | Name, kind, who issues it, status, dates, date checked, terms, propositions, patterns, links with other instruments |
| Reasoning tool | Rules derived from pattern requirements | Rule, inputs, patterns with no rule and why |
| Status and review | Where each pattern stands and what a reviewer should look at | Candidate, checked or reviewed; open questions; items least sure of; review decisions; rulings |

A domain doesn't need effect evidence, procedures or instruments. Record them when the sources hold them and the user needs them.

A domain can also hold a research log: the citation links between its sources and other works. [Research depth](#13-research-depth) is computed from it.

Each identifier starts with the topic prefix, such as `BCIP-`, and then a short code: S (source), PR (problem), P (pattern), K (concept), PP (proposition), CC (causal claim), E (effect evidence), REL (pattern relationship), C (case), PD (procedure), IN (instrument), T (rule) and R (ruling). The validator checks only that identifiers are unique and use the prefix, so a domain may use other codes.

### The 2 kinds of pattern

| Kind | What it states | Example |
| --- | --- | --- |
| Practice | What actors do about a problem, and why it works | Reviewers record their scores separately, and the scores are released together |
| Descriptive | A distinction that records must show | A cost recorded as unknown differs from a cost that was never recorded |

A pattern is a practice pattern unless its `kind` is `descriptive`.

A descriptive pattern has a scenario, a requirement, competency questions, concepts and a status. It has no problem, arrangement, forces or causal claims, so it gets no evidence grade. It names at least 1 concept that defines the distinction, and its expected answers rest on read propositions.

Use the descriptive kind only when the pattern says how to describe a situation. If it says what someone should do and expects an effect, it is a practice pattern, even when its evidence is weak. The checker flags every descriptive pattern so that a reviewer can confirm the choice.

### Pattern fields

These fields apply to practice patterns. A descriptive pattern uses only the scenario, requirement and competency questions.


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

Effect evidence links a study to a practice pattern and to the causal claim its result bears on. A procedure combines patterns. An instrument is a policy, programme or rule in place. It can carry out a pattern's arrangement.

Together, the causal claims form a causal map of the domain. A pattern marks a place on that map where someone can act.

## 3. Read, inferred and hypothesis

Every proposition is marked:

- **Read:** taken from a passage of a source that was opened. It needs the source and a locator, such as a page, section or passage. Set `locator_checked` to false when the passage could not be confirmed, for example because text extraction lost a table column.
- **Inferred:** an interpretation built from other propositions. It names them in `derived_from` and has no source of its own.

A causal claim lists in `stated_by` the read propositions whose sources state the cause and the effect. Other propositions that bear on it go in `propositions`. A claim with no read proposition in `stated_by` is a **hypothesis**. A hypothesis stays outside every pattern's rationale until a source states it. Record it in the pattern's `hypotheses` so readers can see it.

## 4. Evidence strength

Each causal claim gets a grade for evidence strength, and each pattern gets one from its claims. The grade depends on the kind of evidence behind a claim, so a pattern that many sources mention can still be weak.

| Grade | A causal claim has this grade when |
| --- | --- |
| Strong | Its evidence is experimental, or of a type that counts as experimental and has no lower cap |
| Moderate | Its evidence is quasi-experimental, or is observational and comes from 2 or more independent sources |
| Weak | Anything else: 1 observational source, or theoretical evidence only |
| Hypothesis | No read proposition states it |

Only the read propositions in `stated_by` count, and each brings the evidence type of its own reading or, failing that, of its source. A reading counts only for a base type the claim declares, so it can confirm the claim's declared type but never raise it. Record an evidence type for every source; a proposition with none counts towards no grade. These defaults come from the owner's rulings [AIMR-R1 to AIMR-R4](examples/ai-model-risk.md#status-and-review) and apply to every domain.

There are 4 base types of evidence:

| Base type | What the study does |
| --- | --- |
| Experimental | Assigns people or organizations at random to get the arrangement or not |
| Quasi-experimental | Compares similar groups without random assignment, where a rule, a threshold or timing decides who gets the arrangement |
| Observational | Describes or compares cases with no such design. Adding control variables or matching on known characteristics doesn't change this. |
| Theoretical | Argues from reasoning, a model or guidance, with no observed result |

Regression discontinuity, a rule that works like chance (an instrumental variable) and difference-in-differences with a comparison group are quasi-experimental designs. Record in the source's `design` what makes the groups similar, such as "firms just above and below the size limit". If you can't say, type the source as observational. The checker warns when a quasi-experimental source has no `design`.

1 quasi-experimental study gives moderate, and more of them still give moderate. Unlike an observational comparison, the design gives a reason to think that the groups would have had similar results without the arrangement. Unlike random assignment, it can't rule out other differences between them. The order follows 2 scales used to assess public programmes:

- The evidence levels in United States education law rate random assignment as strong, quasi-experimental studies as moderate and correlational studies as promising. Each level needs 1 or more well-designed studies (California Department of Education n.d.).
- The Maryland Scientific Methods Scale puts random assignment at level 5, designs that work like chance at level 4, difference-in-differences at level 3 and comparisons with control variables at level 2 (What Works Centre for Local Economic Growth n.d.).

DIF puts levels 3 and 4 together, so the grade doesn't separate a stronger design from a weaker one. A reviewer can read the difference in `design`. To be stricter in 1 domain, [cap the type](LOOP.md#4-rulings-become-checker-rules) with an accepted ruling.

A study that finds no measurable effect doesn't show that there is none. State the claim as the study reports it.

A quasi-experimental reading also counts for a claim that declares only observational evidence, as an observational source.

Then:

1. Each unresolved limiting proposition lowers a claim by 1 grade, to no lower than weak. A limiting proposition is one that restricts or competes with the claim, such as evidence that demand also fell when a claim explains a fall in orders by destocking.
2. A pattern is as strong as its weakest necessary claim. Every claim in the rationale is necessary, so 1 weak claim makes the whole pattern weak.
3. Each causal claim that limits a pattern lowers it by 1 grade, to no lower than weak. A claim in `limited_by` restricts where the arrangement works, so the evidence for it covers less ground.
4. Independence is judged by origin. Sources with the same `origin`, such as 2 reports from 1 survey, count as 1 source.
5. Every domain has 3 core evidence types, and may add others. Guidance (frameworks, regulation and policy that prescribe an arrangement) counts as theoretical, because it shows only what is expected. A legal ruling counts as observational, because it shows how the law was applied in 1 case. Regulatory-structural evidence, where the cause is a rule read directly, counts as experimental but gives at most moderate. The rule shows who decides, and leaves open whether the arrangement works. Each added type states which base type it counts as. A domain cannot change what a core type counts as.
6. An author's interest is recorded but doesn't lower a grade. A source whose author sells or promotes the arrangement it describes is marked `interested`, with a note. It counts towards evidence strength like any other source. The note lets readers weigh it.
7. An actual case that contradicts a claim lowers it by 1 grade, to no lower than weak, and one that contradicts a pattern lowers the pattern by 1 grade. The lower grade stays until an accepted ruling resolves the contradiction. See [the improvement loop](LOOP.md#6-cases-that-push-back).
8. Accepted rulings can narrow what counts further. For example, a ruling can cap the grade an evidence type can give, or stop superseded sources from counting. The [rules a ruling can carry](LOOP.md#4-rulings-become-checker-rules) are listed in the loop.

Descriptive patterns aren't graded. [Effect evidence](#14-effect-evidence) never changes a grade by itself.

The grade describes the evidence for why the arrangement works. It doesn't say how widespread the pattern is, or whether following it gives good outcomes in every setting.

### Contested claims and patterns

A weak grade can mean that there is little evidence, or that the evidence conflicts. To keep these apart, the checker, the reading view and the website add "contested" beside the grade:

- A **claim** is contested when it has an unresolved limiting proposition, an unresolved actual case that contradicts it, or a study recorded as [effect evidence](#14-effect-evidence) that contradicts it.
- A **pattern** is contested when a claim in its rationale is, or when an unresolved actual case contradicts it.

The label names what goes against the claim and how many independent sources state it. It doesn't change the grade: the rules above have already lowered it where they apply. A hypothesis isn't labelled, because it has no grade to contest. A claim in a pattern's `limited_by` doesn't make the pattern contested, because it says where the pattern applies.

When a limiting proposition or a case has lowered a claim to weak, 1 more study on the same side rarely helps. Look for what differs between the studies, such as the size of the firms, and propose narrower conditions or separate claims.

## 5. Evidence for the arrangement and for the problem

Sources describe problems and mechanisms more often than they describe what people do about them. In markets, for example, the practice may be written into contracts that aren't public. The core therefore records the 2 kinds of evidence separately:

- The problem needs sources: at least 2 to show it recurs.
- The arrangement has its own marker: read, partly inferred or inferred, with the propositions it rests on.

A pattern whose problem is documented and whose arrangement is inferred still counts as a candidate, provided the arrangement is marked inferred. The validator reports it as a warning for the reviewer.

## 6. Cases

A case is actual when a source documents it, and hypothetical otherwise. An actual case has an observed result and the propositions that document it. A hypothetical case has no observed result.

For each pattern a case applies, record whether the arrangement was present, absent or unknown. A hypothetical case stipulates it. Sources often report an outcome without saying whether the practice was in place. For a descriptive pattern, record whether its requirement was met. A case where the arrangement is unknown can't score the pattern. It can still test a causal claim. An actual case whose result contradicts a claim or a pattern lowers its grade by 1 until a ruling resolves it (section 4, rule 7). A hypothetical case never lowers a grade.

## 7. Pattern relationships

| Type | Meaning |
| --- | --- |
| requires | Pattern A works only if pattern B is in place |
| conflicts with | Pattern A undermines the mechanism of pattern B |
| refines | Pattern A is a narrower form of pattern B |
| composes with | The effects of A and B reinforce each other |
| creates the problem of | Pattern A, applied widely, causes the problem that pattern B answers |

Each relationship names the causal claims whose effects produce it, in `claims`, and explains how in `derivation`. A conflict can be between actors rather than within 1, such as a buyer's practice that weakens a supplier's position. Name the actor in `actor`. A relationship that rests on a hypothesis is marked hypothetical. At least 1 case should apply both patterns.

A descriptive pattern has no effects, so its relationships are `requires` or `refines`, and they can leave `claims` empty. For example, a pattern for approving costs can require the pattern that separates unknown costs from unrecorded ones.

## 8. Reasoning tool

A rule tests whether a domain's records meet a pattern's requirement. For example, "every medium entering a production bioreactor has a barrier treatment". A checker can apply the rules, as the [Verifiable Decision Governance (VDG) checker on the Decision Governance site](https://decisiongovernance.ivanjureta.com/specification/) does for decision procedures.

A rule tells you whether the records are in line with the pattern. It can't tell you whether following the pattern produces the intended outcome, because that is a causal question and needs evidence. If a pattern's requirement can't be checked from records, it gets no rule, and the tool records why. The tool also states what a pass doesn't show.

## 9. Status and review

Every pattern is a **candidate** when written. It becomes **checked** only when the file passes every stage check with no errors. It becomes **reviewed** when a named person has reviewed it. The pattern then carries a review record with a name, a date and the pattern's fingerprint. The fingerprint is a code computed from the pattern and what it rests on, by `python patterns.py fingerprint FILE PATTERN-ID`. If the pattern, its claims, their propositions, its grade or the effect evidence on it change after the review, the fingerprint no longer matches. The checker then reports an error until the pattern is reviewed again or set back to candidate.

The review section lists open questions and the items the author is least sure of, so a reviewer can start there. Each review decision is recorded with its date, its reviewer and the items it affects. **Rulings** are decisions the checker can apply. Each has a status and the items it affects. An accepted ruling also records who decided and when, and it can carry a checker rule. See [the improvement loop](LOOP.md#4-rulings-become-checker-rules).

### Review rules

The owner set these rules on December 20, 2026, while reviewing an early test domain and this core. They apply to all pattern work:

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
| 3 | Concepts, propositions, causal claims | Every competency question cites propositions; every claim cites a read proposition; every pattern has a rationale with no hypothesis in it; every concept is used; every descriptive pattern names a concept and rests on a read proposition; every instrument rests on a read proposition |
| 4 | Pattern relationships, cases, procedures, reasoning tool | Every relationship is applied by a case; every pattern has a rule or a reason for none; every procedure names its patterns and what they ensure |

The command reports 3 kinds of finding:

- **Errors** break the schema, a link or a review rule. Exit code 1.
- **Gaps** are unmet stage checks. Exit code 2.
- **Warnings** point a reviewer at something, such as an inferred arrangement or an unconfirmed locator. They do not change the exit code.

It also grades every causal claim and pattern. `python patterns.py render FILE -o FILE.md` writes a Markdown reading view in which every identifier links to its definition.

After the 4 stages, 2 commands from [the improvement loop](LOOP.md) take over. `python loop.py plan FILE` lists the work for the next run. `python loop.py queue FILE --base main` lists what the reviewer must decide.

## 11. Where the core applies, and its limits

- The core suits topics where research describes recurring problems and the practices used to deal with them. Decision governance, a regulated market, managing risk from AI models in organizations and innovation policy are the 4 tried so far.
- The evidence grades are coarse. They separate kinds of evidence but don't weigh study quality or effect size.
- The validator checks structure, links and coverage. It can't tell whether a proposition reads its source correctly, or whether a proposition in `stated_by` really states the claim. A reviewer must check both against the sources.
- The 4 stages have been run 3 times, on 3 topics, each time by 1 AI agent. Nobody has tested whether 2 agents would produce the same patterns from the same topic and research.

## 12. Relation to the revision layer

The core has no version history, source-correction tracing or maintenance planning. Those are in the [optional revision layer](https://domainintelligence.ivanjureta.com/revision-layer/), which uses its own exchange format. Whether a pattern-first domain needs them should be tested when a second agent or a reviewer revises its patterns.

## 13. Research depth

Research depth says how far the research behind an item went, so you can see where more research may be worthwhile. It never changes the grade for [evidence strength](#4-evidence-strength), because deep research can still find weak evidence.

### The research log

The agent logs 3 things while it researches:

- How each source was found, in `found_by`: by a search, supplied by the user, or by following a citation link from another source.
- Where it looked for citation links, in the source's `links_checked`: works the source cites (`cites`), works that cite it (`cited by`), or both. An empty search is logged too, so that "none found" isn't confused with "not checked". If you could see only some of the links in a direction, such as part of a reference list, record the direction in `links_partly_checked` instead.
- Each citation link it found, in the domain's `citation_links`. A link names the source it starts from, its direction and the work at the other end. Log a link when the work's title or abstract bears on the scope, whether or not you follow it. A link counts as followed when it names the source record of the work. A work that was opened but not used has a source record with status dropped.

### What is computed

| Part | What it says |
| --- | --- |
| Sources | How many sources the item rests on, and how many were read in full |
| Steps | How far the research went from its starting points. A source found by search or supplied is step 0. A source reached by a citation link is 1 step further than the nearest source that led to it. |
| Links followed | How many of the citation links found in the item's own sources were followed. Where it applies, the count is split into links that led to a new source and links to a source already found by a search or supplied. |
| Links on the way | The same count for sources that led to the item's sources but that the item doesn't rest on. It is kept apart, because these links may concern another question. |
| Links checked | For how many of the item's sources the agent looked for links, in full or partly |

A pattern rests on the sources of its problem, arrangement, competency questions, causal claims, hypotheses and effect evidence. A causal claim rests on the sources of its propositions and effect evidence, and a concept on the source of its definition. A pattern relationship rests on the sources of its claims and of the actual cases that apply it. Steps also cover the sources on the way to these, and the dead ends: dropped sources that a link led to.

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
- A link from a source that several items share counts for each of them, even when it bears on only 1.

## 14. Effect evidence

A causal claim says why an arrangement should work. Effect evidence records what a study found when the arrangement, or something like it, was in place. Each record holds 1 result from 1 study. It sits in the domain's `effects`.

### Fields

| Field | What to record |
| --- | --- |
| Source and locator | The study and the passage that reports the result |
| Pattern and claim | The practice pattern, and the causal claim the result bears on. The pattern must list the claim. |
| Match | How closely what was studied fits the pattern's requirement: `full` for all of it, `partial` for part of it, `analogue` for a similar arrangement in another form or setting. For partial and analogue, say what differs in `match_note`. |
| Comparison | What the arrangement was compared with. If nothing, say so. |
| Result | What the study reports, in its own terms |
| Bearing | What the result means for the claim: `supports`, `contradicts` or `inconclusive` |
| Conditions | Where the result was observed: the setting, actors and period |

Record contrary and inconclusive results as well as supporting ones. A domain that records only support misleads its readers.

### How it affects a grade

Effect evidence never changes a grade by itself. Studies differ in how closely they match the pattern, so a person decides what a result means:

- **Supports:** if the study states the cause and the effect, add a read proposition to the claim's `stated_by`. The [grading rules](#4-evidence-strength) then apply.
- **Contradicts:** the checker warns, and the [improvement loop](LOOP.md#2-where-the-work-comes-from) asks for a ruling. The reviewer can narrow the claim's conditions, lower its grade with a limiting proposition, or decide that the study doesn't bear on it. Name the accepted ruling in `resolved_by`.
- **Inconclusive:** the record stays visible and needs no decision.

An [actual case](#6-cases) that contradicts a claim lowers its grade at once. A case documents what happened in 1 situation where the domain's pattern applies. Use a case for that, and effect evidence for the result of a study that compares or measures.

### Example

This record is hypothetical:

```json
{
  "id": "ABC-E1",
  "source": "ABC-S4",
  "locator": "Section 4, table 2",
  "pattern": "ABC-P1",
  "claim": "ABC-CC1",
  "match": "partial",
  "match_note": "Scores were hidden until all were in, but each reviewer saw only the average afterwards.",
  "comparison": "Panels whose reviewers saw each score as it was entered",
  "result": "Scores differed more between reviewers in the panels with hidden scores.",
  "bearing": "supports",
  "conditions": "24 university grant panels, 1 funding round"
}
```

## 15. Procedures

A procedure is a published series of steps for reaching a result, such as sealed bidding. Describing it as a combination of patterns shows how the patterns work together, and which parts the domain doesn't cover yet. Procedures sit in the domain's `procedures`.

### Fields

| Field | What to record |
| --- | --- |
| Sources | The passages that describe the steps |
| Steps | Who acts and what they do, in order. A step can name the patterns it carries out. |
| Patterns | Each pattern the procedure combines, and its role in the procedure |
| Ensures | What holds when the steps are followed, and the patterns it depends on |
| Missing | Parts of the procedure that no pattern in the domain describes. Leave the list empty when nothing is missing. |
| Limits | Choices you made for the description, and what the source leaves open |

The steps are read from the sources. The roles and what the combination ensures are an interpretation.

A procedure has no evidence grade. What it ensures follows from its steps, such as "no bid is opened before the deadline". Whether the procedure leads to good outcomes is a causal question, which belongs in causal claims and effect evidence.

### Example

This record is hypothetical:

```json
{
  "id": "ABC-PD1",
  "name": "Two-stage grant review",
  "sources": [{"source": "ABC-S2", "locator": "Pages 3 to 5"}],
  "steps": [
    {"who": "Each reviewer", "action": "Scores the proposal without seeing other scores.", "patterns": ["ABC-P1"]},
    {"who": "The panel chair", "action": "Releases all scores and opens the discussion.", "patterns": ["ABC-P1"]},
    {"who": "The panel", "action": "Votes on the grant, without members who declared an interest.", "patterns": ["ABC-P2"]}
  ],
  "patterns": [
    {"pattern": "ABC-P1", "role": "Keeps the first scores independent."},
    {"pattern": "ABC-P2", "role": "Keeps members with an interest out of the vote."}
  ],
  "ensures": [{"text": "No reviewer sees another score before entering their own.", "patterns": ["ABC-P1"]}],
  "missing": ["How the chair picks the reviewers"],
  "limits": ["The source doesn't say what happens when a reviewer submits no score."]
}
```

## 16. Instruments

An instrument is a policy, programme, rule or standard that exists in the setting the topic describes, such as a tax credit or a regulation. Patterns say what actors do about a problem and why it works. Instruments say what is in place now, and how 1 affects another. Instruments sit in the domain's `instruments`, and the links between them in `instrument_links`.

Record instruments when the user needs to know what is in place. Leave them out when a policy matters only as evidence: a source is enough for that.

### Fields

| Field | What to record |
| --- | --- |
| Name, kind and issuer | What it is called, what kind of instrument it is in the domain's own terms, and who makes or runs it |
| Status | `proposed`, `in force`, `paused` when it exists but takes no new cases or applications, or `ended`. Put what this leaves out, such as uncertain funding, in `status_note`. |
| From and until | When it came or comes into force, and when it ended or is set to end. Give a year, a month or a day, as far as the source says. |
| Checked on | The day the status and terms were last checked |
| Terms | The main amounts, limits and conditions |
| Propositions | The propositions that describe it. At least 1 is read. |
| Patterns | The patterns whose arrangement it carries out, in whole or in part. Leave it out when there is none. |

### Links between instruments

| Type | Meaning |
| --- | --- |
| changes the value of | What A gives changes how much B gives |
| sets a term of | B takes a limit, rate or definition from A |
| counts towards the limit of | Support from A uses up room under B's limit |
| excludes | A doesn't accept, or can't be combined with, B |
| requires | A is open only to those who have B, or follow it |
| amends | A changes B, or would change it if adopted |
| replaces | A takes the place of B |
| overlaps with | A and B serve the same purpose or cover the same costs, and no source states a rule between them |
| shares a body with | The same organization funds or runs A and B |

Each link says how it works in `explanation`, and is marked read when a source states it or inferred when you worked it out. An inferred link is a question to check with whoever runs the instrument.

### What a record doesn't show

An instrument never changes a grade. That it exists, or has lasted, isn't evidence that it works. Use [causal claims](#4-evidence-strength) and [effect evidence](#14-effect-evidence) for that. A pattern listed in `patterns` describes the instrument's design. The pattern's grade comes from research, which may have studied other instruments elsewhere.

Status goes out of date. The [improvement loop](LOOP.md#2-where-the-work-comes-from) asks for a new check after the watch interval, and when a start or end date has passed.

### Example

These records are hypothetical:

```json
{
  "id": "ABC-IN1",
  "name": "Provincial training credit",
  "kind": "Tax credit",
  "issued_by": "A provincial government",
  "status": "in force",
  "status_note": "Funding after 2028 is not confirmed.",
  "from": "2024-04",
  "checked_on": "2027-01-01",
  "terms": "20% of training costs, up to $10,000 a year for each firm",
  "propositions": ["ABC-PP11"],
  "patterns": ["ABC-P1"]
}
```

```json
{
  "from": "ABC-IN1",
  "type": "changes the value of",
  "to": "ABC-IN2",
  "explanation": "The federal credit is calculated on costs after provincial support is taken off.",
  "marker": "read",
  "propositions": ["ABC-PP12"]
}
```

## References

- California Department of Education (n.d.). Evidence-Based Interventions Under the ESSA. <https://www.cde.ca.gov/re/es/evidence.asp>. Opened January 1, 2027.
- What Works Centre for Local Economic Growth (n.d.). The Maryland Scientific Methods Scale (SMS). <https://whatworksgrowth.org/resource-library/the-maryland-scientific-methods-scale-sms/>. Opened January 1, 2027.
