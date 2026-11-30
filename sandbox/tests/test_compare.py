import pytest

from app.compare import matches


@pytest.mark.parametrize("actual, expected", [
    (6, 6), (6.0, 6), (0.1 + 0.2, 0.3), ([0, 1], [0, 1]), ({"a": [1]}, {"a": [1]}), (None, None),
])
def test_equal(actual, expected):
    assert matches(actual, expected)


@pytest.mark.parametrize("actual, expected", [
    (True, 1), (1, True), ("1", 1), ([1, 0], [0, 1]), ([0], [0, 1]), (None, 0),
    (10**18 + 1, 10**18), (10**400, 1.5), ({"a": 1}, {"b": 1}),
])
def test_not_equal(actual, expected):
    assert not matches(actual, expected)
