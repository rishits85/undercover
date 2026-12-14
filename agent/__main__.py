"""Work the queue with the UnderCover Agent.

uv run -m agent                 works every waiting claim
uv run -m agent --limit 5       works at most five claims
uv run -m agent CLM-1001        works one claim
"""

import argparse
import sys

from agent.main import StopBatch, provider, work_claim
from agent.orchestrator import run_queue


def main(args: list[str]) -> None:
    """Work the claim named on the command line, or run the queue."""
    parser = argparse.ArgumentParser(prog="uv run -m agent")
    parser.add_argument("claim_id", nargs="?")
    parser.add_argument("--limit", type=int, default=0)
    options = parser.parse_args(args)
    try:
        provider()
        if options.claim_id:
            print(work_claim(options.claim_id))
        else:
            run_queue(options.limit)
    except StopBatch as stop:
        print(stop)
    except KeyboardInterrupt:
        print("Stopped by the user")


if __name__ == "__main__":
    main(sys.argv[1:])
