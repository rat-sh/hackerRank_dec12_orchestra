# Decision record

| ID | Decision | Status | One-line reason |
|---|---|---|---|
| D-001 | Use a per-case orchestrator and focused evidence tools | proposed | Keeps retrieval explicit and makes each case independently traceable. |
| D-002 | Use an LLM/multimodal layer for request and creative interpretation, with caching | accepted | User approved the provider/model and scope; assets are cached by SHA-256. |
| D-003 | Keep metric calculations and allocation deterministic | accepted | User explicitly restricted LLM output to interpretation, recommendations, and rationales. |
| D-004 | Apply the request cutoff to evidence; treat pending nulls as unknown and aggregate A/B arms across deliveries | proposed | Prevents later snapshots from leaking into the decision and preserves test-arm data. |
| D-005 | Enforce effective/reported cutoffs, scope caps, ad caps, and remaining capacity | accepted | These constraints were directly specified by the user. |
| D-006 | Resolve repeated limit records by latest eligible effective date, then report date; preserve nonconflicting dated test terms | proposed | Uses only known records while handling both changed caps and test logistics. |
| D-007 | Keep the evaluator independent of the decision layer | accepted | Allows the evaluator to check the result without reusing its decision logic. |
| D-008 | Record per-case traces and aggregate token/cost usage | proposed | Makes evidence paths and full-run model usage reviewable. |
| D-009 | Validate case_01, then the 37 samples, then scale to 500; compare sample output separately | proposed | Finds retrieval and contract problems on a small slice before the full run. |
| D-010 | Add a typed, read-only evidence access layer with peer partitioning and source lineage | proposed | Centralizes cutoff filters and snapshot resolution across the requested data tools. |
| D-011 | Gate candidate funding on confirmed primary results and a passing secondary guardrail | proposed | Keeps unknown and failing secondary evidence from receiving this slice's budget. |
| D-012 | Apply the tightest applicable scope, ad spend, and remaining-capacity limit | proposed | Prevents allocations from exceeding known placement constraints. |
| D-013 | Keep the case_01 implementation deterministic and make no LLM calls | proposed | Delivers a reproducible baseline before adding model-based interpretation. |
| D-014 | Write the slice output and trace under a sample-only directory | proposed | Keeps this partial run separate from the final root output file. |
| D-015 | Rank by the requested objective using cohort metrics | proposed | Keeps cost, net contribution, and volume goals distinct. |
| D-016 | Apply inclusive secondary operators and fail closed on unknown guardrails | proposed | Honors the exact client threshold and avoids treating pending evidence as zero. |
| D-017 | Parse question and limit prose into a typed, validated rule schema | proposed | Makes caps, hard stops, and test terms explicit and traceable. |
| D-018 | Compare every sample case's allocations, remainder, and guardrails | proposed | Shows agreement and groups any mismatch causes across the worked samples. |
| D-019 | Use OpenAI GPT-5.4-mini and environment-based credentials/model selection | accepted | Explicitly approved by the user. |
| D-020 | Enforce a shared $10 API budget across tests, retries, media analysis, and transcription | accepted | Prevents the approved test run from exceeding the user's total cap. |
| D-021 | Preserve unresolved text conditions and never turn gated test requests into unconditional plans | accepted | 500-case audit found conditional requests and alternative capacity quotes. |

## Recording rules

- Record architecture, data handling, allocation, model use, evaluation, and scope decisions; skip trivial edits.
- Do not invent the user's reasoning. If it was not stated, write `not stated` and ask.
- Keep old decisions. Mark replaced decisions and add a new ID instead of deleting history.
- Label anything unverified as an assumption.
- Update this file in the same turn a decision is made and report its ID.
- Proposed decisions remain proposals until the user approves them. User-directed constraints are marked accepted only where the instruction is explicit.

## D-001: Per-case orchestrator and focused evidence tools
- Date and time (IST): 2026-12-13 01:37
- Phase: Architecture planning
- Problem: Decide how a request gathers its brief, eligible scopes, historical evidence, limits, and creative records.
- Options considered: (1) One monolithic routine: fewer interfaces, but retrieval and decision logic become harder to inspect. (2) Per-case orchestrator with focused tools: clearer evidence flow and traces, but more components to maintain.
- Chosen: Proposed option 2: an orchestrator runs each request through focused retrieval and decision tools.
- Why: not stated; Codex proposal is to make evidence retrieval inspectable per case.
- Decided by: Codex default, not reviewed
- My words: “agent tools and an orchestrator”
- Evidence: `problem_statement.md`; 500 rows in `dataset/marketing_requests.csv`; case_01 retrieval inspected across `case_scopes.sqlite` and related report databases.
- Trade-off: More interfaces and trace plumbing than a single routine.
- Revisit if: Tool boundaries make a full 500-case run too slow or evidence retrieval cannot be independently reviewed.
- Status: proposed
- How to explain it in the interview: Each request gets its own evidence retrieval path. The orchestrator calls small tools so we can see which records supported the plan.

## D-002: LLM and multimodal interpretation with caching
- Date and time (IST): 2026-12-13 01:37
- Phase: Architecture planning
- Problem: Decide how to interpret natural-language requests and inspect copy, images, and video without repeating expensive work.
- Options considered: (1) LLM/multimodal interpretation for every item: flexible, but can repeat work and vary. (2) Cached interpretation: reduces repeated calls, but depends on correct cache keys and invalidation. (3) No model layer: simpler and reproducible, but weak for open-ended question and creative interpretation.
- Chosen: Proposed LLM/multimodal layer for questions and creatives, with caching by stable asset/context identifiers.
- Why: not stated; caching was requested, while the cache key and invalidation design are Codex assumptions.
- Decided by: Codex default, not reviewed
- My words: “an LLM/multimodal layer for questions and creatives, with caching”
- Evidence: `problem_statement.md` requires creative inspection when relevant; `dataset/ads.sqlite` contains media paths; case_01 references `video-segment_02`.
- Trade-off: Model variability, cache invalidation needs, and cost estimation.
- Revisit if: Runtime/model availability, token pricing, or cache correctness cannot be established.
- Status: proposed
- How to explain it in the interview: The model interprets the request and creative details. We cache reusable interpretations so repeated assets do not need the same analysis each time.

## D-003: Deterministic metrics and allocation
- Date and time (IST): 2026-12-13 01:37
- Phase: Architecture planning
- Problem: Decide which parts of a recommendation may vary and which must be reproducible.
- Options considered: (1) Let the model calculate metrics and allocations: concise, but arithmetic and constraint handling may vary. (2) Use deterministic calculations for metrics and allocation: auditable and repeatable, but requires explicit metric and allocation rules.
- Chosen: Proposed deterministic calculations for metrics, budgets, eligibility, limits, and allocations; model outputs remain interpretive inputs.
- Why: not stated; Codex proposal is to make numerical decisions reproducible.
- Decided by: Codex default, not reviewed
- My words: “deterministic metrics and allocation”
- Evidence: `problem_statement.md` output contract; case_01 worked plan in `dataset/sample_output.csv`.
- Trade-off: More explicit rules must be implemented for varied objectives and incomplete data.
- Revisit if: A scored requirement cannot be expressed as deterministic checks without losing necessary context.
- Status: proposed
- How to explain it in the interview: The model can help interpret evidence, but code does the arithmetic and budget checks. That makes the final allocation repeatable.

## D-004: Cutoff-aware snapshots, pending values, and multi-delivery A/B arms
- Date and time (IST): 2026-12-13 01:37
- Phase: Data handling
- Problem: Decide how to use records that have repeated snapshots, pending values, or several deliveries per test arm.
- Options considered: (1) Use all rows or collapse each event without date filtering: simpler, but risks future leakage and losing historical changes. (2) Filter by the request cutoff, retain the latest eligible snapshot, keep null pending values unknown, and aggregate deliveries by comparison arm: preserves timing and arm membership, but requires careful aggregation.
- Chosen: Proposed option 2; select only evidence available by `as_of`, never convert pending nulls to zero, and aggregate test results across every delivery assigned to an arm.
- Why: not stated; this follows the challenge's evidence cutoff and the inspected schema.
- Decided by: Codex default, not reviewed
- My words: “outcomes have repeated snapshots; a null count may be pending” and “an A/B arm may span several deliveries”
- Evidence: `dataset/outcome_reports.sqlite` has 167 repeated delivery/event groups and 62 null counts with settlement dates; `dataset/ab_tests.sqlite` has 14 comparison/arm groups with multiple deliveries; case_01 Seattle text is pending at `as_of` 2026-06-05 and settles 2026-06-08.
- Trade-off: Snapshot selection and aggregation need event-specific rules; pending evidence may leave some decisions less certain.
- Revisit if: The published contract specifies different snapshot or arm aggregation semantics.
- Status: proposed
- How to explain it in the interview: We only use records visible at the decision cutoff. A pending number stays unknown, and a test arm includes all deliveries assigned to it.

## D-005: Apply dated constraints and enforce both scope and ad limits
- Date and time (IST): 2026-12-13 01:37
- Phase: Data handling and allocation
- Problem: Decide which dated limit records apply and how simultaneous spend and capacity constraints affect a plan.
- Options considered: (1) Check only the request budget: simple, but can exceed placement or inventory limits. (2) Apply only the ad limit: still risks exceeding a scope cap or capacity. (3) Apply cutoff-eligible records and enforce request budget, scope cap, ad cap, and remaining capacity together.
- Chosen: Option 3. A limit must be effective and reported by `as_of`; respect both applicable scope and ad spend caps, and check `remaining_capacity` as its own constraint.
- Why: User instruction; further reasoning not stated.
- Decided by: me
- My words: “When limits have several records, use only those effective and reported by as_of.” and “Where a scope cap and an ad limit both apply, respect both. Also check remaining_capacity.”
- Evidence: `dataset/ad_limits.sqlite` schema includes `scope_id`, `ad_id`, `effective_on`, `reported_on`, `max_spend_usd`, and `remaining_capacity`; scope_287/ad_01 for case_50 has a $99 scope cap and eligible $47 ad cap at the 2026-01-27 cutoff.
- Trade-off: Some capacity constraints may be in units described in `reason`, so a mapping from proposed dollars to reserved units may need evidence or remain unresolved.
- Revisit if: The challenge defines a different as-of interpretation or provides a new constraint source.
- Status: accepted

- How to explain it in the interview: We filter limits by both dates first. Then the plan has to fit the request budget, the scope cap, the ad cap, and the available capacity.

## D-006: Precedence for repeated limits and dated test terms
- Date and time (IST): 2026-12-13 01:37
- Phase: Data handling and allocation
- Problem: Decide which record governs when a scope/ad pair has multiple effective and reported limit rows, while reasons may describe test logistics.
- Options considered: (1) Take the lowest historical cap: conservative, but can keep expired limits in force. (2) Take the latest row regardless of cutoff: simple, but leaks future information. (3) Filter by both dates, then use the latest eligible record by `effective_on`, breaking ties by `reported_on`; honor explicit supersession and keep nonconflicting test terms only while their slot remains applicable.
- Chosen: Proposed option 3. Treat `max_spend_usd` and `remaining_capacity` as current values from the latest eligible applicable record; reason text may supply separate dated test terms. Unclear same-date conflicting records or setup-fee treatment must be flagged rather than guessed.
- Why: not stated; this is a Codex proposal pending user approval.
- Decided by: Codex default, not reviewed
- My words: “Propose a precedence rule with examples (see scope_287 and ad_01) before coding it.”
- Evidence: `dataset/ad_limits.sqlite`; scope_287/ad_01: as_of 2026-01-27 admits Jan 22 and Jan 26 rows, but excludes the Jan 28 revision. Jan 26 reason gives Jan 28 slot terms, $22 per arm, $6 setup, quantities, capacity, and reporting time. `case_50` has a $166 budget and $99 scope cap. Whether the $6 setup fee counts against the $47 `max_spend_usd` cap is an assumption, not resolved.
- Trade-off: Latest-record logic can miss a still-valid nonconflicting term unless reasons are interpreted carefully; field-level merging adds complexity.
- Revisit if: The user rejects this precedence, a same-date conflict appears, or reason text shows terms persist beyond the dated slot.
- Status: proposed
- How to explain it in the interview: We ignore records that were not both effective and reported by the cutoff. Among the eligible records, the latest one governs that limit, while separate test terms remain usable only for their stated slot.

## D-007: Independent evaluator boundary
- Date and time (IST): 2026-12-13 01:37
- Phase: Evaluation architecture
- Problem: Decide whether evaluation can call the decision implementation or must check it independently.
- Options considered: (1) Import the decision layer: less duplicated code, but risks the evaluator repeating the same mistake. (2) Recompute checks independently: stronger separation, but some validation logic is duplicated.
- Chosen: Evaluator must not import the decision layer; implement independent evidence, metric, constraint, and output checks at `code/evaluation/main.py`.
- Why: User instruction; further reasoning not stated.
- Decided by: me
- My words: “The evaluator must not import the decision layer.”
- Evidence: `problem_statement.md` requires evaluation from evidence retrieval through decision; `code/evaluation/main.py` currently exists but is empty.
- Trade-off: Independent checks require some duplicated calculations and separate maintenance.
- Revisit if: The evaluator boundary is changed explicitly by the user or the published submission contract.
- Status: accepted
- How to explain it in the interview: The evaluator checks the plan through a separate path. It does not trust the decision code that produced the plan.

## D-008: Per-case traces and token/cost accounting
- Date and time (IST): 2026-12-13 01:37
- Phase: Observability and reporting
- Problem: Decide what evidence and model usage to preserve for review and submission reporting.
- Options considered: (1) Aggregate only: compact, but hides case-level evidence and usage. (2) Save per-case traces and aggregate usage: auditable, but uses more storage and requires careful redaction.
- Chosen: Proposed per-case scored traces plus a full-run token/cost report, with per-model breakdowns where applicable.
- Why: not stated; this matches the challenge output requirements.
- Decided by: Codex default, not reviewed
- My words: “per-case agent traces and token/cost logging”
- Evidence: `AGENTS.md` and `problem_statement.md` require scored traces and a full-run usage report; `code/evaluation/usage_report.md` is currently empty.
- Trade-off: Storage, trace privacy review, and estimated costs depend on provider/model pricing that is not yet verified.
- Revisit if: The selected runtime cannot export per-case traces or reliable token counts.
- Status: proposed
- How to explain it in the interview: Each case keeps a record of what evidence and tools the agent used. The full report adds up model calls, tokens, and estimated costs.

## D-009: Staged validation and sample comparison
- Date and time (IST): 2026-12-13 01:37
- Phase: Validation and scaling
- Problem: Decide how to reduce implementation risk before producing all 500 plans, and how to use the worked sample.
- Options considered: (1) Run all 500 immediately: fastest to a full output, but defects repeat across the dataset. (2) Validate case_01, then 37 samples, then 500: catches systematic issues earlier, but adds a validation stage. (3) Treat sample output as exact truth: easy comparison, but can conceal valid evidence-based differences.
- Chosen: Proposed staged rollout: end-to-end case_01, then all 37 sample requests, then 500; a separate script reports semantic differences from `sample_output.csv` for review and never patches generated output.
- Why: not stated; this is a Codex proposal.
- Decided by: Codex default, not reviewed
- My words: “Plan an end-to-end slice for case_01 before scaling to 37, then 500.” and “a sample comparison script”
- Evidence: `dataset/sample_marketing_requests.csv` and `dataset/sample_output.csv` each contain 37 unique case IDs; case_01 has a worked allocation and evidence references.
- Trade-off: Sample plans are comparison signals, not necessarily the only correct outputs; semantic review remains necessary.
- Revisit if: The sample pack changes or evaluation rules require a different validation sequence.
- Status: proposed
- How to explain it in the interview: We validate one case end to end, then the full sample, then scale to all requests. A comparison script flags differences for review without editing the generated CSV.

## D-010: Typed, read-only evidence access layer
- Date and time (IST): 2026-12-13 01:48
- Phase: Data access implementation
- Problem: Decide whether each agent tool should query SQLite independently or share one typed boundary that applies temporal filters, preserves lineage, and separates peers.
- Options considered: (1) Ad hoc SQL in each tool: quick to start, but repeats date and eligibility rules and can drift. (2) One typed, read-only data-access module: centralizes those rules and is testable, but creates a shared abstraction that must track source schemas.
- Chosen: Option 2, implemented in `code/data_access.py`, with immutable typed records, read-only SQLite connections, `EvidenceSet.client`/`EvidenceSet.peers`, source IDs, cutoff filters, and snapshot resolution.
- Why: not stated; the user directly required a typed, read-only layer and the listed tool interfaces.
- Decided by: me
- My words: “Build a typed, read-only data access layer in code/.” and “Return source IDs with every record for evidence lineage.”
- Evidence: The eight SQLite schemas in `dataset/`; records `outcome-report_2200` and `outcome-report_5211` for the same case_323 delivery demonstrate that a later operational dashboard export should not replace a signed qualifying-outcome revision.
- Trade-off: Schema changes and new measurement-definition wording require updates to the typed models and resolver.
- Revisit if: The dataset contract changes or the report-definition precedence is rejected by the user.
- Status: proposed
- How to explain it in the interview: All evidence tools use one read-only layer. It applies the cutoff, keeps peer evidence separate, and returns the source IDs behind each result.

## D-011: Require usable primary evidence and a passing secondary guardrail
- Date and time (IST): 2026-12-13 02:11
- Phase: Case-slice allocation
- Problem: Decide which historically observed ad placements can receive this request's budget.
- Options considered: (1) Rank only by primary cost: uses more candidates, but can violate the client's protected metric. (2) Require a usable primary metric and a confirmed secondary result that passes the request limit: protects the stated guardrail, but excludes pending candidates.
- Chosen: Proposed option 2 for the single-request slice.
- Why: not stated; this is a proposed deterministic gating rule.
- Decided by: Codex default, not reviewed
- My words: "Then build only the case_01 slice on top of code/data_access.py: metrics, limits, allocation, output row, trace and code/main.py."
- Evidence: request fields and cutoff-filtered outcomes and secondary reports returned by `code/data_access.py`; sample comparison at `sample_output/case_01/comparison.md`.
- Trade-off: A potentially promising placement with pending guardrail evidence receives no funding in this rule.
- Revisit if: The client explicitly permits provisional spending under unresolved secondary evidence.
- Status: proposed
- How to explain it in the interview: Each placement needs a usable cost result and a secondary result that passes the client's limit. Pending and failing results do not qualify.

## D-012: Enforce placement caps and convert remaining capacity to a spend bound
- Date and time (IST): 2026-12-13 02:11
- Phase: Limit handling
- Problem: Decide how multiple budget and fulfillment constraints bound a placement's allocation.
- Options considered: (1) Apply only dollar caps: simple, but can ignore a remaining fulfillment capacity. (2) Apply the tightest scope cap, ad spend cap, and spend equivalent of remaining capacity: respects all represented limits, but requires interpreting capacity units.
- Chosen: Proposed option 2. For this slice, remaining capacity is assumed to count additional qualifying outcomes; multiply it by observed cost per outcome to bound spend.
- Why: not stated; this is a proposed interpretation for a deterministic cap.
- Decided by: Codex default, not reviewed
- My words: "Where a scope cap and an ad limit both apply, respect both. Also check remaining_capacity."
- Evidence: `scope_110`, `scope_29`, and `ad-limit_01`; case-slice trace records all three cap components.
- Trade-off: The unit interpretation for `remaining_capacity` is an assumption and may produce a conservative spend bound.
- Revisit if: Dataset documentation clarifies capacity units or an applicable limit record defines another conversion.
- Status: proposed
- How to explain it in the interview: The allocator takes the smallest applicable spend limit. It treats remaining capacity as additional qualifying outcomes and converts that quantity using the observed cost per outcome; that interpretation is still an assumption.

## D-013: Keep the first case slice deterministic with no model calls
- Date and time (IST): 2026-12-13 02:11
- Phase: Case-slice implementation
- Problem: Decide whether the first implementation should call an LLM to interpret the request or creative.
- Options considered: (1) Add model interpretation now: could name visual details, but adds nondeterminism and setup. (2) Use request fields and measured records only: repeatable and easy to audit, but less specific about unprocessed visual content.
- Chosen: Proposed option 2 for the case_01 slice.
- Why: The user directly requested no LLM calls for this slice; no additional reasoning was stated.
- Decided by: Codex default, not reviewed
- My words: "No LLM calls yet."
- Evidence: `code/main.py` has no model client; `sample_output/case_01/trace.json` records zero model calls.
- Trade-off: The proposed creative edit cites a measured video segment but does not identify its scene content.
- Revisit if: The user approves multimodal interpretation for a later stage.
- Status: proposed
- How to explain it in the interview: This baseline uses structured data and measured video engagement only. It avoids claiming to recognize visual content without a model.

## D-014: Keep the case-slice output in a sample-only location
- Date and time (IST): 2026-12-13 02:11
- Phase: Output handling
- Problem: Decide where to write a one-case result before the complete scored run exists.
- Options considered: (1) Write the root `output.csv`: matches the final filename, but a partial run can be mistaken for the scored submission. (2) Write under `sample_output/case_01/`: clearly identifies the artifact as a sample and keeps the final path untouched.
- Chosen: Proposed option 2.
- Why: not stated; this is a proposed handling rule for the requested slice.
- Decided by: Codex default, not reviewed
- My words: "Write the test output to a separate sample location, not the final root output.csv."
- Evidence: `sample_output/case_01/output.csv` and `sample_output/case_01/trace.json` were generated; root `output.csv` was not written.
- Trade-off: The sample artifact is not directly at the final submission path.
- Revisit if: The full scored run is ready and the user requests final output generation.
- Status: proposed
- How to explain it in the interview: The one-case result and trace live under a sample directory. That keeps a partial result separate from the final submission file.

## D-015: Rank placements by the request's primary objective
- Date and time (IST): 2026-12-13 02:37
- Phase: Sample-run allocation
- Problem: Decide how to compare placements when requests optimize cost, net contribution, or confirmed volume.
- Options considered: (1) Use one cost-per-outcome ranking for every request: simple, but it ignores net value and volume objectives. (2) Calculate the requested objective and rank by its per-spend efficiency: supports all three objectives, but requires explicit valuation fields for net value.
- Chosen: Proposed option 2: cost per outcome ranks ascending; net value is confirmed count times (unit value minus per-outcome incentive) less observed spend, ranked by net value per spend; max confirmed outcomes ranks by observed outcomes per spend.
- Why: not stated; this is a proposed objective mapping.
- Decided by: Codex default, not reviewed
- My words: "Support cost_per_outcome, net_value and max_confirmed_outcomes."
- Evidence: `case_12` has a $26 retained-order value and sample net contributions; `case_03` requests max confirmed outcomes; `case_01`'s sampled CPA ranking and allocation are reproduced.
- Trade-off: Historical efficiency is used as a proxy for future marginal performance; it is not a forecast.
- Revisit if: The evaluator defines another allocation mapping for net value or volume.
- Status: proposed
- How to explain it in the interview: The engine uses the metric named by the request. It compares net contribution per dollar for net-value goals and confirmed outcomes per dollar for volume goals.

## D-016: Apply inclusive secondary limits and keep unknown results unbooked
- Date and time (IST): 2026-12-13 02:37
- Phase: Guardrail handling
- Problem: Decide whether values at a secondary threshold pass and how to handle pending or missing results.
- Options considered: (1) Apply a strict comparison or assume missing is zero: easy, but contradicts inclusive request operators and confuses unknown with measured zero. (2) Apply the stated inclusive operator and require a known denominator: follows the request and preserves pending status, but withholds spend until evidence settles.
- Chosen: Proposed option 2 for both `<=` and `>=`; a zero numerator with positive denominator is measured, while pending, missing, and zero-denominator values are unknown and cannot fund.
- Why: not stated; this is the generalization of the request contract and case_01 behavior.
- Decided by: Codex default, not reviewed
- My words: "Apply the guardrail operator (<= or >=)."
- Evidence: `case_25` has an exact 94% `>=` boundary; `case_24` distinguishes zero misroutes from a blank; tests cover boundary, pending, and zero states.
- Trade-off: Unknown results leave potentially useful budget unallocated.
- Revisit if: A request explicitly permits provisional spend or defines another missing-data rule.
- Status: proposed
- How to explain it in the interview: The engine uses the exact operator in the request, including equality. A measured zero is usable, but a pending or missing value does not pass.

## D-017: Validate prose rules into a typed schema before using them
- Date and time (IST): 2026-12-13 02:37
- Phase: Rule and test-term parsing
- Problem: Decide how to use constraints and test economics written in questions and ad-limit reasons.
- Options considered: (1) Read prose only when writing rationale: avoids parsing errors, but can miss spend caps, hard stops, test prices, or timing. (2) Parse recognized fields into a versioned typed schema with source text, errors, and partial status: auditable and useful for feasibility, but only supports known patterns.
- Chosen: Proposed option 2; recognized per-arm cost, setup fee, sample size, per-arm capacity, daily assignments, dates, and reporting/delivery days are validated and retain source IDs. Unresolved fields are not fabricated.
- Why: not stated; this is a proposed implementation rule.
- Decided by: Codex default, not reviewed
- My words: "Read ad_limits.reason and the question text for rules, test costs, sample sizes and timing. Parse them into a validated schema."
- Evidence: `case_636` and `case_637` ask for $25 per arm; `ad-limit_10` for `scope_287` contains $22 per arm, a $6 setup, 15 recipients per arm, 34 available per arm, 18 daily assignments, and reporting time. Parser tests cover both sources.
- Trade-off: Unrecognized prose remains partial and may limit test-feasibility claims.
- Revisit if: New rule wording appears or parsing coverage changes.
- Status: proposed
- How to explain it in the interview: Text rules are converted into typed fields and linked to their source. The trace says which values were parsed and which text remains unresolved.

## D-018: Compare sample allocations, budget remainder, and guardrail decisions per case
- Date and time (IST): 2026-12-13 02:37
- Phase: Sample validation
- Problem: Decide which parts of generated plans to compare against the worked sample and how to report failures.
- Options considered: (1) Compare complete CSV strings: sensitive to harmless formatting differences. (2) Compare normalized allocation placements and amounts, unallocated budget, and guardrail results per case, then group mismatches: focuses on decision outcomes, but does not validate every narrative field.
- Chosen: Proposed option 2; report writes only beneath `sample_output/`.
- Why: not stated; this follows the requested sample checks.
- Decided by: Codex default, not reviewed
- My words: "Write code/evaluation/compare_samples.py to report allocation, unallocated and guardrail matches per case, writing only to sample_output/."
- Evidence: `dataset/sample_output.csv`; all 37 sample cases currently match for allocations, unallocated budget, and guardrail statuses.
- Trade-off: Creative detail, comparison prose, and rationale quality are outside this comparator.
- Revisit if: The sample contract or required comparison dimensions change.
- Status: proposed
- How to explain it in the interview: The comparator normalizes each decision outcome so CSV formatting does not affect the result. It lists each case and groups any mismatches by allocation, budget, or guardrail cause.

## D-019: OpenAI GPT-5.4-mini with environment-based configuration
- Date and time (IST): 2026-12-13 12:59
- Phase: LLM implementation
- Problem: Select the approved model and configuration source for interpretation and creative analysis.
- Chosen: OpenAI Responses API with `OPENAI_API_KEY` and `OPENAI_MODEL`; transcription uses `OPENAI_TRANSCRIPTION_MODEL` (default `gpt-transcribe`).
- Why: Explicit user approval.
- Decided by: User
- Evidence: User instruction in the 2026-12-13 turn.
- Trade-off: Live tests require those environment variables to be present in the runner.
- Status: accepted

## D-020: Enforce a $10 persistent total API spend cap
- Date and time (IST): 2026-12-13 12:59
- Phase: LLM implementation and usage accounting
- Problem: Bound API charges including test requests, retries, media interpretation, and transcription.
- Chosen: Reserve worst-case request cost in a persistent `sample_output/llm_usage.json` ledger before each API call; settle on usage, charge a failed request's reservation, and reject calls that would exceed $10.
- Why: Explicit user approval; uncertain timeouts may still be billed.
- Decided by: User
- Evidence: User instruction in the 2026-12-13 turn; official model and transcription rates are encoded in `code/llm_layer.py`.
- Trade-off: Conservative reservations may stop work before the actual bill reaches $10.
- Status: accepted

## D-021: Preserve unresolved question conditions and alternatives
- Date and time (IST): 2026-12-13 12:59
- Phase: Deterministic audit
- Problem: Avoid collapsing different test capacities or making conditional test requests unconditional.
- Chosen: Keep differing capacity values unresolved with a warning; retain explicit question condition clauses in the typed trace; suppress deterministic test suggestions when the question gates them with `only if`, `unless`, `provided that`, or `subject to`.
- Why: 500-case dry run found two conflicts caused by alternative capacity quotes and explicit conditional test instructions.
- Decided by: Codex implementation under the user's general-rule-only instruction.
- Evidence: `case_433`/`case_459` capacity alternatives; question clauses such as gated follow-up tests. Sample comparator remains 37/37.
- Trade-off: The deterministic engine captures raw question conditions but does not interpret every free-text condition into eligibility; unresolved conditions remain visible for the language layer.
- Status: accepted

## D-022: Parse signed net-value terms and minimum outcome gates with cutoff checks
- Date and time (IST): 2026-12-13 13:23
- Phase: Deterministic audit corrections
- Problem: Sixteen net-value requests had blank CSV outcome values even though eligible per-ad contribution terms were supplied in the request or signed ad-limit record; minimum-confirmed-outcome clauses also need to gate funding.
- Chosen: Parse only signed/published terms effective and reported by `as_of`; ignore unapproved/future revisions. For reservation questions, use the question's floor projection formula and reserve the full booking as one alternative. Apply numeric minimum-confirmed-outcome gates in the deterministic guardrail path.
- Why: These are explicit, typed conditions with numeric values and source evidence, so general cutoff-aware rules can apply them without case-specific exceptions.
- Decided by: Codex under the user's general-rule-only instruction.
- Evidence: `case_36` request contribution terms; `case_59` signed records `ad-limit_737` and `ad-limit_739`; regression tests in `code/tests/test_engine.py`; 37-case comparator and 500-request dry run.
- Trade-off: Creative approval and other free-text conditions remain unresolved until a reviewable typed extractor is approved.
- Revisit if: The output/evidence contract changes or the user approves structured extraction of the remaining condition clauses.
- Status: implemented
- How to explain it in the interview: Explicit signed numeric conditions are cutoff-filtered, source-linked, parsed into typed fields, and applied by deterministic metric and allocation code.

## D-023: Proposed structured extraction of remaining free-text conditions
- Date and time (IST): 2026-12-13 13:23
- Phase: Pending user approval
- Problem: Remaining partial-rule cases include creative-clearance requirements, conditional eligibility, test logistics, evidence-version rules, and ambiguous alternatives.
- Proposed: Have the LLM return only a schema-validated condition record containing `source_id`, exact `quote`, character `start/end`, `condition_type`, target IDs, typed operator/value/unit, effective/reported dates if present, and a confidence/status field. Reject records unless the quoted span exactly matches the cited source, target IDs exist in the deterministic request context, numeric values and units validate, dates are cutoff-safe, and the condition type/value combination is in a closed allowlist. The deterministic engine applies only supported validated types; unsupported/ambiguous records remain unresolved and cannot alter metrics or allocations. Keep model output, citations, validation result, and application decision in the trace. Creative-feature interpretation may be surfaced for human review; it must not independently set eligibility or spend.
- Decided by: Pending user approval.
- Evidence: 500-case partial-rule clause grouping from `sample_output/audit500/partial_groups.py`; source-backed approval and prohibition examples in limit records.
- Status: proposal superseded by D-024 after user approval.
- How to explain it in the interview: The LLM proposes cited, exact-quote structured conditions; deterministic validation admits a narrow set of typed rules, while anything ambiguous stays out of the allocation path.

## D-024: Apply only validated allocation-changing conditions from LLM extraction
- Date and time (IST): 2026-12-13 13:48
- Phase: Approved condition extraction
- Problem: Free-text conditions can alter candidate eligibility or spend limits, while arbitrary model output must not directly alter allocations.
- Chosen: Extract only `minimum_confirmed_outcomes`, `spend_cap_usd`, `hard_stop`, and `creative_clearance`. Require an exact quote with source offsets, a known source, existing target IDs, type-specific units/values, and cutoff-safe signed limit evidence where applicable. Code rejects invalid proposals and deterministically applies the accepted types. Unsupported condition types remain unresolved.
- Why: Explicit user approval in the 2026-12-13 turn; exact-span and allowlist validation keep model interpretation reviewable.
- Decided by: User approval; Codex implementation.
- Evidence: `code/condition_rules.py`; tests in `code/tests/test_condition_rules.py`.
- Trade-off: The allowlist intentionally leaves other allocation-sensitive prose unresolved until its semantics are added and tested.
- Status: implemented; live provider validation pending environment configuration.
- How to explain it in the interview: The model proposes exact quoted conditions, then code checks source spans, IDs, dates, types, values, and applies only a narrow deterministic rule set.

## D-025: Gate funding on signed creative clearance
- Date and time (IST): 2026-12-13 13:48
- Phase: Multimodal eligibility
- Problem: Signed placement requirements can require visual elements in the ad actually delivered; a generic hard stop cannot distinguish a compliant creative from a prohibited variant.
- Chosen: For each latest signed cutoff-visible creative requirement and its ad/scope, inspect delivered media and return `complies`, `does_not`, or `unclear` with image-detail or video-timestamp evidence. Cache each result by media SHA-256 and exact requirement. Deterministic allocation code funds only `complies`; the other statuses block funding and appear in the trace/rationale.
- Why: Explicit user instruction; uncertainty must not result in funding.
- Decided by: User.
- Evidence: User-requested cases `case_303`, `case_93`, and `case_86`; tests for the fail-closed gate and cutoff/supersession handling in `code/tests/test_engine.py`.
- Trade-off: A missing asset or ambiguous visual assessment can reduce spend until reviewed.
- Status: implemented offline; live tests pending `OPENAI_API_KEY` and `OPENAI_MODEL` in the runner.
- How to explain it in the interview: A signed visual condition gets a cited assessment, and deterministic code uses that status only as a candidate eligibility gate.
