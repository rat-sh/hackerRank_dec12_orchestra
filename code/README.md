# Campaign planning and optional interpretation layer

Runtime: CPython 3.12 (see the repository-root `.python-version`). Install optional LLM/media dependencies with `py.exe -3.12 -m pip install -r code/requirements.txt`.

Run all 37 sample requests and compare their allocations, budget remainder, and guardrail results from the repository root:

```powershell
py.exe -3.12 code/main.py --requests dataset/sample_marketing_requests.csv --dataset dataset --output sample_output/all37/output.csv --traces sample_output/all37/traces
py.exe -3.12 code/evaluation/compare_samples.py
py.exe -3.12 -m unittest discover -s code/tests -v
```

The deterministic engine reads evidence through `data_access.py`, supports the three request objectives, and calculates all performance metrics and allocations. Under the approved clearance rule, the multimodal layer may classify a delivered creative against a signed, cutoff-effective placement requirement; deterministic code applies that `complies` / `does_not` / `unclear` result as an eligibility gate. `does_not` and `unclear` are not fundable. It may not change performance metrics, budgets, guardrails, or allocation amounts directly.

For an explicitly selected run, set `OPENAI_API_KEY` and `OPENAI_MODEL` in the process environment. Video audio uses `OPENAI_TRANSCRIPTION_MODEL` when set; it defaults to `gpt-transcribe`. Do not put credentials in source files or logs.

```powershell
py.exe -3.12 code/main.py --requests dataset/marketing_requests.csv --case-ids case_38 case_41 case_36 case_37 case_43 --llm --output sample_output/llm5/output.csv --traces sample_output/llm5/traces
```

Allocation-changing condition extraction is limited to the allowlist in `code/condition_rules.py`. Each extracted condition must match an exact source quote and zero-based source offsets, use existing target IDs, satisfy the type-specific schema, and pass cutoff and signed-source checks before deterministic application. Unsupported or ambiguous conditions are rejected and traced. Signed visual clearances are cached by delivered-media SHA-256 plus exact requirement text; assessments cite an image detail or sampled video timestamp. Video processing samples up to six frames; clearance assessment makes no audio claims. The existing recommendation layer may mention audio only when transcription produced a transcript.

The layer uses schema-validated Responses API outputs, bounded retries, request timeouts, and deterministic fallback. `sample_output/llm_usage.json` enforces a persistent $10 API cap across condition extraction, clearance, model interpretation, retries, and transcription. It charges a failed attempt at its reserved upper bound to account for uncertain timeouts. All generated output, traces, media caches, and usage ledgers remain under `sample_output/`.

The comparison script writes reports only under `sample_output/`. The repository root `output.csv` is the 500-row deterministic safety version generated before the signed creative-clearance gate was added; it is not an LLM-enhanced run or a scored output.
