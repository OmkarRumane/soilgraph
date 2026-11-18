"""
observability.py

Langfuse tracing (design doc 6.5) behind a single decorator, `traced`.

Tracing is OPT-IN: it is active only when LANGFUSE_PUBLIC_KEY and
LANGFUSE_SECRET_KEY are set (and the SDK imports). Otherwise `traced` returns
the function unchanged, so the pipeline, tests and CI never depend on a
Langfuse server. Self-host Langfuse with `docker compose up -d langfuse`,
create a project in its UI (http://localhost:3000) and put the keys in .env.

Never put secrets or personal data in span names or arguments you add here.
"""

import functools
import os
from typing import Callable, TypeVar

F = TypeVar("F", bound=Callable)


def tracing_enabled() -> bool:
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


def traced(name: str | None = None) -> Callable[[F], F]:
    """Decorator: record the call as a Langfuse observation when enabled.

    The decision is made at call time, so keys added to the environment after
    import take effect. A failure inside Langfuse never breaks the wrapped call.
    """
    def decorator(fn: F) -> F:
        span_name = name or fn.__qualname__
        wrapped_cache: dict[str, Callable] = {}

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if not tracing_enabled():
                return fn(*args, **kwargs)
            try:
                if "obs" not in wrapped_cache:
                    from langfuse.decorators import observe
                    wrapped_cache["obs"] = observe(name=span_name)(fn)
                runner = wrapped_cache["obs"]
            except Exception:
                return fn(*args, **kwargs)
            return runner(*args, **kwargs)
        return wrapper  # type: ignore[return-value]
    return decorator
