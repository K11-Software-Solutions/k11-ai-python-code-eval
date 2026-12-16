"""Compatibility entry point. The code lives in k11_eval/collect.py; prefer the `k11-eval collect` command."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k11_eval import collect as _module  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(_module.main())
globals().update({key: value for key, value in vars(_module).items() if not key.startswith("__")})
sys.modules[__name__] = _module
