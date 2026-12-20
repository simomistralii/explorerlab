# Contributing

Thanks for looking. Two rules matter more than style here.

1. **No third-party service.** No explorer API, no hosted RPC provider, no CDN,
   no analytics, no telemetry. `tests/test_no_third_party.py` reads the code and
   fails if one appears; if a change needs a host, it needs a conversation first.
2. **Say what the node cannot do.** A chain that keeps no address index gets an
   explanation, not an empty list. A view that could not be built gets an error
   that names the call that failed.

## Getting set up

```bash
pip install -e ".[dev]"
cd web && npm ci && npm run build && npm test && cd ..
python -m pytest
ruff check src tests tools && mypy
python tools/figures.py --check   # or without --check, to redraw
```

## What a good pull request has

- A test that fails before the change and passes after, in `tests/` or
  `web/src/*.test.tsx`.
- The README updated if the change is visible from the outside, and
  `python tools/figures.py` re-run so its figures and numbers match the code.
- No new dependency unless the alternative is worse. The Python side has one
  runtime dependency (chainlab); the web side has React and nothing else at
  runtime.
