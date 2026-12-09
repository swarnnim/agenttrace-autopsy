# Strict-judge review — AgentTrace Autopsy (prep, 9 Dec 2026)

Reviewed as a hostile judge would: trace realism against Sentry's span
model, false-positive risk, demo narrative strength for a DEV post, and
exposure to the official requirements that had not dropped yet at prep
time. Every flaw below was either fixed in this prep session (marked
**FIXED**, with the guarding test named) or carried as an explicit
build-window task.

## Flaws found and fixed

1. **Fault masking (found by a failing test).** With all faults on, the
   wrong-tool loop meant `get_regime_indicators` was never called, so the
   timeout fault never manifested — the "all faults" demo silently showed
   only 2 findings. A judge running the combined scenario would catch the
   story contradicting itself. **FIXED:** the loop exhausts its retry
   budget and falls through to the intended tool, so co-injected faults
   compose instead of masking. Guard: `test_all_faults_together_all_found`.

2. **Op names did not match Sentry's GenAI conventions.** Prep used
   invented ops (`agent.plan`, `tool.call`, `agent.answer`). Sentry's AI
   agent monitoring keys on `gen_ai.*` ops; invented ops would make the
   SDK migration a rewrite and could miss whatever the challenge checks.
   **FIXED:** ops renamed to `gen_ai.invoke_agent`, `gen_ai.chat`,
   `gen_ai.execute_tool` (custom `context.build` retained and documented
   as a custom op). README carries the span→SDK mapping table.

3. **Timeout rule was circular.** Detection was gated on the answer span's
   `based_on` list — instrumentation only this harness emits. A judge
   would rightly ask whether the analyzer detects faults or merely reads
   its own breadcrumbs. **FIXED:** `based_on` is now corroboration that
   raises severity (high vs medium), not a gate; the core evidence
   (`deadline_exceeded` tool span under an `ok` transaction) is standard
   Sentry data. Guard: `test_timeout_without_answer_reliance_is_medium_not_silent`.

4. **Slow-but-successful tools would false-positive.** The duration-only
   path flagged any call exceeding `timeout_ms`, including one that
   returned a real result late (clock skew, unenforced deadline).
   **FIXED:** duration-only detection additionally requires an empty
   result or a recorded `error_type`. Guard:
   `test_slow_but_successful_tool_is_not_flagged`.

5. **Loop rule counted planner mismatches globally.** One unrelated
   mismatch anywhere in the trace could convict an intended repeat group.
   **FIXED:** mismatches are counted per tool (≥2 for that tool), and
   spans tagged `poll=true` (declared polling, where identical repeats
   are the design) are exempt. Guards:
   `test_unrelated_planner_mismatch_does_not_convict_intended_repeats`,
   `test_declared_polling_repeats_are_not_flagged`.

6. **Raw tool arguments were stored in span data.** Real arguments can
   carry user data; shipping that pattern into a Sentry demo teaches a
   privacy anti-pattern and risks hitting span-data size limits.
   **FIXED:** spans store `args_hash` + `args_keys` only. The analyzer
   never needed the values.

7. **Test collection depended on the caller's working directory.**
   `pytest` from the repo root failed to import the package.
   **FIXED:** `pythonpath = ["."]` in `pyproject.toml`; 22 tests green
   from a clean checkout layout.

## Flaws carried into the build window (not fixable in prep)

8. **No live Sentry evidence yet.** Prep deliberately takes no SDK
   dependency and no keys (zero-cost, no account wired). The DEV post's
   hero evidence must be Sentry UI waterfalls, not CLI text. Build-window
   tasks: create the Sentry free account, `sentry_sdk` init with the DSN
   from an environment variable (never in code), replace the local tracer
   calls with SDK transactions/spans per the README mapping, capture the
   timeout as a handled error event for the contrast case, screenshot
   before/after per fault, and ship one fix commit per fault so the post
   can show the clean trace. Keep demo traffic scripted and tiny until
   free-tier event/trace limits are verified.

9. **Detection quality equals instrumentation quality — say so honestly.**
   The truncation rule can name *which* constraint dropped only because
   the harness records constraint ids in span data; Sentry cannot infer
   that from raw prompts. This is legitimate (choosing span data is the
   instrumentation design being demonstrated) but the post must frame it
   that way, not as Sentry magic. The timeout and loop rules rest mostly
   on standard span fields and should be presented first.

10. **Finance-flavoured demo task.** The market-regime explainer is the
    author's real pattern (authentic), but position-sizing output could
    read as financial advice to a casual judge. Mitigations in place:
    README disclaimer, deterministic fake data, no real market feed. If
    the dropped requirements include content restrictions, swap the demo
    domain to a neutral planner task — the harness is domain-thin by
    design, so this is a one-file change (`harness.py` + `tools.py`).

11. **Simulated timing.** `FakeClock` makes durations deterministic for
    tests; the post must not present prep timings as measured latency.
    SDK wiring replaces the fake clock with real timestamps automatically.

## False-positive posture (summary)

Clean control: zero findings. Near-miss variants covered by tests: handled
timeout, legitimate retry with changing arguments/results, summarized
constraint, slow-but-successful tool, declared polling, unrelated planner
mismatch, empty trace. Residual risks: (a) a real polling loop without
the `poll` tag and with byte-identical results would still flag — the
mismatch requirement (planner intended a different tool) makes this
unlikely in practice; (b) truncation detection needs the root span to
carry `constraint_ids`; traces from harnesses that do not record them
yield no truncation findings rather than false ones — fail-quiet is the
right direction for a demo analyzer, but the post should state it.

## What must change when official requirements drop (12 Dec recheck)

- **Submission format:** DEV challenges typically mandate a specific tag,
  post template and cover image. Adapt the post skeleton; keep the
  before/after trace screenshots per fault as the spine.
- **Sentry usage requirements:** if the rules require specific Sentry
  features (AI agent monitoring, LLM spans, trace explorer), the
  `gen_ai.*` op alignment already positions for it; verify span
  attributes the SDK auto-populates (model, token usage) and add them to
  `gen_ai.chat` spans if checked.
- **"New project" rule:** this prep is dated inside the 9–27 Dec run
  window; keep all commits in-period and do not reuse any earlier repo.
- **Eligibility/prizes/close time:** confirm age/region eligibility, exact
  close timestamp in IST, and whether solo entries are accepted; adjust
  the 21–22 Dec build plan if the close moves.
- **Signup:** Sentry challenge registration was blocked by a DEV fault at
  prep time (tag followed as fallback; retries set 10 and 12 Dec). No
  submission work counts until registration is confirmed.
- **Free-tier limits:** verify Sentry free-plan event/trace quotas before
  generating demo traffic; keep fault runs scripted (3 faults × before/
  after), not load-shaped.

## Narrative verdict

The story is strong because each fault is *silent in the answer but loud
in the trace* — the exact gap agent tracing exists to close. Weakest link
today is evidence form (CLI lines), not substance; the build window
converts the same three scenarios into Sentry waterfalls plus fix commits.
The analyzer's role in the post: a CI-style guard that runs the same rules
over exported traces, proving the fix — not a replacement for Sentry's UI.
