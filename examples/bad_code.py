"""Deliberately flawed code, used to exercise the reviewer end to end.

Every function here trips at least one analyzer. Do not fix them.
"""

import pickle
import subprocess


def process_data(items):
    """Quadratic string building."""
    result = ""
    for item in items:
        result += str(item) + ", "
    return result


def load_user_data(filename):
    """Deserialising untrusted input."""
    with open(filename, "rb") as handle:
        return pickle.load(handle)


def find_matches(list1, list2):
    """Pairwise comparison where a set would do."""
    matches = []
    for item1 in list1:
        for item2 in list2:
            if item1 == item2:
                matches.append(item1)
    return matches


def divide_numbers(a, b):
    """No zero check."""
    return a / b


def add_tag(tag, tags=[]):
    """Mutable default shared across calls."""
    tags.append(tag)
    return tags


def run_command(user_input):
    """Shell injection."""
    return subprocess.run(user_input, shell=True, check=False)


def summarise(records):
    """Iterating indices instead of values, and an explicit .keys()."""
    lines = []
    for i in range(len(records)):
        lines.append(str(records[i]))
    return lines


def risky():
    """Silently swallowed failure."""
    try:
        return divide_numbers(1, 0)
    except Exception:
        pass


unique_items = set([1, 2, 3, 4, 5])
