import pytest

from observability import traced, tracing_enabled


def test_disabled_by_default_and_passthrough(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    assert tracing_enabled() is False

    @traced("t")
    def add(a, b=1):
        """doc"""
        return a + b

    assert add(2, b=3) == 5 and add.__name__ == "add" and add.__doc__ == "doc"


def test_exceptions_propagate_when_disabled(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)

    @traced()
    def boom():
        raise ValueError("x")

    with pytest.raises(ValueError):
        boom()


def test_enabled_requires_both_keys(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    assert tracing_enabled() is False
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk")
    assert tracing_enabled() is True


def test_enabled_with_unreachable_server_does_not_break_call(monkeypatch):
    # Keys set, but the host is a dead port: the wrapped function must still return.
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    monkeypatch.setenv("LANGFUSE_HOST", "http://127.0.0.1:9")

    @traced("t")
    def f():
        return 42

    assert f() == 42
