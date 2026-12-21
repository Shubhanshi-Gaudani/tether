# tether docs

tether ties every agent-written commit to an intent a person approved before the
code existed, measures how far each commit drifts from it, and stops bad patterns
from spreading through the codebase.

| If you want to… | Read |
|---|---|
| Install tether and try it in five minutes | [Getting started](getting-started.md) |
| Understand intents, drift, the ratchet and overrides | [Concepts](concepts.md) |
| See every feature on a real repo, step by step | [Tutorial](tutorial.md) |
| Find the workflow for your situation | [Use cases](use-cases.md) |
| Test tether itself, or test it on your own repo | [Testing](testing.md) |
| Fix something that isn't working | [Troubleshooting](troubleshooting.md) |

The tutorial follows `examples/demo.sh`, a script that builds the example
`webhook-service` repo in a throwaway folder and runs every feature against it.
`examples/demo-expected-output.txt` is a full transcript of one run, with
hashes, times and paths replaced by placeholders, and `examples/verify-demo.sh`
checks a fresh run against it.

Quick reference for all commands: the [README](../README.md#commands).
How it's built and what's planned: [DESIGN.md](../DESIGN.md).
