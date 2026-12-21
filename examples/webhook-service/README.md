# webhook-service (tether example)

A tiny, made-up service used by tether's docs and `examples/demo.sh`. It isn't
meant to run in production; it exists to have realistic things for tether to
check:

- `src/webhooks/sender.py`: sends webhook events. Most demo tasks change this.
- `src/log.py`: the approved structured logger, the pattern agents should copy.
- `src/billing/charge.py`: legacy code with `print()` calls and a bare `except:`,
  the patterns tether should stop from spreading.
- `requirements.txt`: one pinned dependency, for the dependency checks.
