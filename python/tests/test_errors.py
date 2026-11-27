import asyncio

from portfolio_resilience import (
    ErrorClassificationOptions,
    ErrorClassifier,
    ResilienceErrorCategory,
    ResilienceException,
)


class HttpError(Exception):
    def __init__(self, status_code: int):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


class DbError(Exception):
    def __init__(self, sqlstate: str):
        super().__init__(f"DB {sqlstate}")
        self.sqlstate = sqlstate


def test_resilience_exception_passthrough():
    ex = ResilienceException(
        message="x",
        policy_name="p",
        category=ResilienceErrorCategory.TRANSIENT,
        attempts_made=2,
        total_duration=0.5,
    )
    assert ErrorClassifier().classify(ex) == ResilienceErrorCategory.TRANSIENT


def test_resilience_exception_passthrough_permanent():
    ex = ResilienceException(
        message="x",
        policy_name="p",
        category=ResilienceErrorCategory.PERMANENT,
        attempts_made=1,
        total_duration=0.1,
    )
    assert ErrorClassifier().classify(ex) == ResilienceErrorCategory.PERMANENT


def test_http_status_classification():
    assert (
        ErrorClassifier().classify(HttpError(408)) == ResilienceErrorCategory.TRANSIENT
    )
    assert (
        ErrorClassifier().classify(HttpError(429)) == ResilienceErrorCategory.TRANSIENT
    )
    assert (
        ErrorClassifier().classify(HttpError(500)) == ResilienceErrorCategory.TRANSIENT
    )
    assert (
        ErrorClassifier().classify(HttpError(503)) == ResilienceErrorCategory.TRANSIENT
    )
    assert (
        ErrorClassifier().classify(HttpError(599)) == ResilienceErrorCategory.TRANSIENT
    )
    assert (
        ErrorClassifier().classify(HttpError(400)) == ResilienceErrorCategory.PERMANENT
    )
    assert (
        ErrorClassifier().classify(HttpError(404)) == ResilienceErrorCategory.PERMANENT
    )
    assert (
        ErrorClassifier().classify(HttpError(422)) == ResilienceErrorCategory.PERMANENT
    )
    assert (
        ErrorClassifier().classify(HttpError(418)) == ResilienceErrorCategory.PERMANENT
    )


def test_sqlstate_classification():
    assert (
        ErrorClassifier().classify(DbError("40001"))
        == ResilienceErrorCategory.TRANSIENT
    )
    assert (
        ErrorClassifier().classify(DbError("40P01"))
        == ResilienceErrorCategory.TRANSIENT
    )
    assert (
        ErrorClassifier().classify(DbError("23505"))
        == ResilienceErrorCategory.PERMANENT
    )


def test_type_name_classification():
    assert (
        ErrorClassifier().classify(ConnectionError("x"))
        == ResilienceErrorCategory.TRANSIENT
    )
    assert (
        ErrorClassifier().classify(TimeoutError("x"))
        == ResilienceErrorCategory.TRANSIENT
    )
    assert (
        ErrorClassifier().classify(ValueError("x")) == ResilienceErrorCategory.PERMANENT
    )
    assert (
        ErrorClassifier().classify(RuntimeError("x"))
        == ResilienceErrorCategory.PERMANENT
    )


def test_cancellation_classification():
    assert (
        ErrorClassifier().classify(asyncio.CancelledError())
        == ResilienceErrorCategory.PERMANENT
    )


def test_custom_transient_type():
    class MyTransient(Exception):
        pass

    opts = ErrorClassificationOptions(transient_exception_type_names={"MyTransient"})
    classifier = ErrorClassifier(opts)
    assert classifier.classify(MyTransient()) == ResilienceErrorCategory.TRANSIENT


def test_custom_permanent_type():
    class MyPermanent(Exception):
        pass

    opts = ErrorClassificationOptions(permanent_exception_type_names={"MyPermanent"})
    classifier = ErrorClassifier(opts)
    assert classifier.classify(MyPermanent()) == ResilienceErrorCategory.PERMANENT


def test_custom_permanent_wins_over_transient():
    # C# ErrorClassifier checks PermanentExceptionTypeNames before
    # TransientExceptionTypeNames, so permanent wins when a type is in both.
    class Both(Exception):
        pass

    opts = ErrorClassificationOptions(
        transient_exception_type_names={"Both"},
        permanent_exception_type_names={"Both"},
    )
    classifier = ErrorClassifier(opts)
    assert classifier.classify(Both()) == ResilienceErrorCategory.PERMANENT


def test_custom_status_codes():
    opts = ErrorClassificationOptions(transient_http_status_codes={418})
    classifier = ErrorClassifier(opts)
    assert classifier.classify(HttpError(418)) == ResilienceErrorCategory.TRANSIENT


def test_custom_sqlstates():
    opts = ErrorClassificationOptions(transient_sql_states={"99999"})
    classifier = ErrorClassifier(opts)
    assert classifier.classify(DbError("99999")) == ResilienceErrorCategory.TRANSIENT


def test_exception_fields():
    ex = ResilienceException(
        message="m",
        policy_name="pol",
        category=ResilienceErrorCategory.PERMANENT,
        attempts_made=3,
        total_duration=1.5,
        metadata={"k": "v"},
    )
    assert ex.policy_name == "pol"
    assert ex.category == ResilienceErrorCategory.PERMANENT
    assert ex.attempts_made == 3
    assert ex.total_duration == 1.5
    assert ex.metadata == {"k": "v"}
    assert "pol" in repr(ex)


def test_exception_inner():
    inner = ValueError("root cause")
    ex = ResilienceException(
        message="wrapped",
        policy_name="p",
        category=ResilienceErrorCategory.TRANSIENT,
        attempts_made=1,
        total_duration=0.1,
        inner=inner,
    )
    assert ex.inner is inner
