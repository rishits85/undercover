"""Work the queue with the UnderCover Agent.

uv run -m agent                 carries on stopped claims, then works the queue
uv run -m agent --limit 5       works at most five claims
uv run -m agent CLM-1001        works one claim
"""

import argparse
import sys

from agent import checkpoints, harness, orchestrator, provider, tracing


def main(args: list[str]) -> None:
    """Work the claim named on the command line, or run the queue."""
    parser = argparse.ArgumentParser(prog="uv run -m agent")
    parser.add_argument("claim_id", nargs="?")
    parser.add_argument("--limit", type=int, default=0)
    options = parser.parse_args(args)
    try:
        provider.provider()
        with checkpoints.open_saver():
            if options.claim_id:
                print(harness.run_claim(options.claim_id))
            else:
                orchestrator.run_orchestrator(options.limit)
    except (harness.StopRun, provider.ProviderError) as stop:
        print(stop)
    except KeyboardInterrupt:
        print("Stopped by the user. The next run carries on from where it got to.")
    finally:
        tracing.flush_traces()


if __name__ == "__main__":
    main(sys.argv[1:])
