# Deterministic campaign planning slice

Runtime: CPython 3.12.10 (see the repository-root `.python-version`). The slice has no third-party dependencies; `requirements.txt` documents this.

Run all 37 sample requests and compare their allocations, budget remainder, and guardrail results from the repository root:

```powershell
py.exe -3.12 code/main.py --requests dataset/sample_marketing_requests.csv --dataset dataset --output sample_output/all37/output.csv --traces sample_output/all37/traces
py.exe -3.12 code/evaluation/compare_samples.py
py.exe -3.12 -m unittest discover -s code/tests -v
```

The engine reads evidence through `data_access.py`, supports the three request objectives, validates selected numeric and textual rules, and does not contact an LLM. The comparison script writes its reports only under `sample_output/`. This implementation covers the 37 sample requests; it is not a full 500-request run.
