# Campaign planning and optional interpretation layer

Runtime: CPython 3.12 (see the repository-root `.python-version`). Install optional LLM/media dependencies with `py.exe -3.12 -m pip install -r code/requirements.txt`.

Run all 37 sample requests and compare their allocations, budget remainder, and guardrail results from the repository root:

```powershell
py.exe -3.12 code/main.py --requests dataset/sample_marketing_requests.csv --dataset dataset --output sample_output/all37/output.csv --traces sample_output/all37/traces
py.exe -3.12 code/evaluation/compare_samples.py
py.exe -3.12 -m unittest discover -s code/tests -v
```

The deterministic engine reads evidence through `data_access.py`, supports the three request objectives, and owns all metric, eligibility, guardrail, and allocation values. The optional layer may write only question interpretation, creative recommendations, and rationale text.

For an explicitly selected run, set `OPENAI_API_KEY` and `OPENAI_MODEL` in the process environment. Video audio uses `OPENAI_TRANSCRIPTION_MODEL` when set; it defaults to `gpt-transcribe`. Do not put credentials in source files or logs.

```powershell
py.exe -3.12 code/main.py --requests dataset/marketing_requests.csv --case-ids case_38 case_41 case_36 case_37 case_43 --llm --output sample_output/llm5/output.csv --traces sample_output/llm5/traces
```

The layer uses schema-validated Responses API outputs, citations checked against the supplied source and locator list, hash-keyed creative media caches, bounded retries, request timeouts, and deterministic text fallback. `sample_output/llm_usage.json` enforces a persistent $10 API cap across model calls, retries, and transcription. It charges a failed attempt at its reserved upper bound to account for uncertain timeouts. Video processing samples up to six frames across the clip; audio is only mentioned when transcription produced a transcript. All generated output, traces, media caches, and usage ledgers remain under `sample_output/`.

The comparison script writes reports only under `sample_output/`. The 500-request dry run is a no-LLM audit; this repository has not generated the scored root `output.csv`.
