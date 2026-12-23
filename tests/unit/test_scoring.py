from redis_doctor.models.finding import Category, Finding, Severity
from redis_doctor.scoring import category_scores, health_score


def _f(sev, cat=Category.SERVER, id="x"):
    return Finding(id=id, severity=sev, category=cat, title="t")


def test_empty_is_100():
    assert health_score([]) == 100


def test_penalties():
    assert health_score([_f(Severity.CRITICAL)]) == 85
    assert health_score([_f(Severity.WARNING)]) == 95
    assert health_score([_f(Severity.INFO)]) == 100
    assert health_score([_f(Severity.CRITICAL), _f(Severity.WARNING, id="y")]) == 80


def test_clamped_to_zero():
    assert health_score([_f(Severity.CRITICAL, id=str(i)) for i in range(10)]) == 0


def test_same_problem_counts_once():
    assert health_score([_f(Severity.WARNING)] * 9) == 95
    assert category_scores([_f(Severity.WARNING)] * 9)["server"] == 95


def test_same_problem_counts_at_its_worst_severity():
    mixed = [_f(Severity.WARNING), _f(Severity.CRITICAL), _f(Severity.INFO)]
    assert health_score(mixed) == 85
    assert health_score(mixed[::-1]) == 85


def test_category_scores():
    findings = [_f(Severity.CRITICAL, Category.MEMORY), _f(Severity.WARNING, Category.CLIENTS)]
    scores = category_scores(findings)
    assert scores["memory"] == 85
    assert scores["clients"] == 95
    assert scores["streams"] == 100  # no findings -> 100
