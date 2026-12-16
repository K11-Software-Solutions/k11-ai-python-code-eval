"""Compatibility entry point. The code lives in k11_eval/batch.py; prefer the `k11-eval batch` command."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k11_eval import batch as _module  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(_module.main())
globals().update({key: value for key, value in vars(_module).items() if not key.startswith("__")})
sys.modules[__name__] = _module
