import math

FLOAT_TOLERANCE = 1e-9

def matches(actual, expected) -> bool:
    # 1 if either is bool > exact same type AND equal values
    if isinstance(expected, bool) or isinstance(actual, bool):
        return type(actual) is type(expected) and actual == expected

    #2 if expected is a number
    if isinstance(expected, (int, float)):
        #2.1 if  actual not number > False
        if not isinstance(actual, (int, float)):
            return False
        #2.2 if both int >  ==
        if isinstance(expected, int) and isinstance(actual, int):
            return actual == expected
        #2.3 otherwise isclose with tolerance (huge numbers → False)
        try:
            return math.isclose(actual, expected, rel_tol=FLOAT_TOLERANCE, abs_tol=FLOAT_TOLERANCE)
        except OverflowError:
            return False

    #3 if different types > False
    if type(actual) is not type(expected):
        return False

    #4 if list > recursively check same length AND every element matches()
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(map(matches, actual, expected))

    #5 if dist > recursively check same keys AND every value matches()
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            matches(actual[key], expected[key]) for key in expected)

    #6 otherwise > ==
    return actual == expected