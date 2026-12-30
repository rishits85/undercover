"""Work one claim with the UnderCover Agent: uv run -m agent CLM-1001

A whole queue is worked by a dispatch, started on the dashboard's queue page.
"""

import argparse
import sys

from agent import checkpoints, harness, provider, tracing

USE_THE_DASHBOARD = (
    "Name a claim, such as uv run -m agent CLM-1001. To work the queue, start a"
    " dispatch on the dashboard's queue page."
)


def main(args: list[str]) -> None:
    """Work the claim named on the command line."""
    parser = argparse.ArgumentParser(prog="uv run -m agent")
    parser.add_argument("claim_id", nargs="?")
    options = parser.parse_args(args)
    if not options.claim_id:
        print(USE_THE_DASHBOARD)
        return
    try:
        provider.provider()
        with checkpoints.open_saver():
            print(harness.run_claim(options.claim_id))
    except provider.ProviderError as error:
        print(error)
    except Exception as error:
        if not harness.stays_in_progress(error):
            raise
        print(
            f"{options.claim_id}  stays in progress: {harness.describe(error)}."
            " Run it again later to carry on."
        )
    except KeyboardInterrupt:
        print("Stopped by the user. The next run carries on from where it got to.")
    finally:
        tracing.flush_traces()


if __name__ == "__main__":
    main(sys.argv[1:])
