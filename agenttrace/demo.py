"""Demo CLI: run the harness under each fault and print the autopsy.

Usage:
    python -m agenttrace.demo                 # all scenarios
    python -m agenttrace.demo --fault timeout # one scenario
    python -m agenttrace.demo --json          # also dump the trace JSON
"""

from __future__ import annotations

import argparse
import json

from .analyzer import analyze
from .faults import FaultFlags
from .harness import run_agent

SCENARIOS = {
    "clean": FaultFlags(),
    "timeout": FaultFlags.only("swallow_timeout"),
    "loop": FaultFlags.only("wrong_tool_loop"),
    "truncation": FaultFlags.only("context_truncation"),
    "all": FaultFlags.all(),
}


def run_scenario(name: str, dump_json: bool = False) -> None:
    answer, trace = run_agent(faults=SCENARIOS[name])
    findings = analyze(trace)
    print(f"=== scenario: {name} ===")
    print(f"answer: {answer['summary']}")
    print(f"spans: {len(trace['spans'])}  findings: {len(findings)}")
    for f in findings:
        print(" ", f.line())
    if not findings:
        print("  [OK] no faults detected")
    if dump_json:
        print(json.dumps(trace, indent=2, sort_keys=True))
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fault", choices=sorted(SCENARIOS), default=None)
    parser.add_argument("--json", action="store_true", help="dump trace JSON")
    args = parser.parse_args()
    names = [args.fault] if args.fault else ["clean", "timeout", "loop", "truncation", "all"]
    for name in names:
        run_scenario(name, dump_json=args.json)


if __name__ == "__main__":
    main()
