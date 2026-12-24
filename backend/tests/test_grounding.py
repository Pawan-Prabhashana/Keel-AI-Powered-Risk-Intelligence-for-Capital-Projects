"""The check that figures in an answer came from the data."""

import pytest

from agents.grounding import check

DATA = {
    "p_miss": 0.7812, "cost": 2205066.25, "days": 12.68, "needed_on": "2027-02-20",
    "note": "Duty of 8% on a USD 2.05 million order", "ships": ["KL-1001", "KL-1002"],
}


@pytest.mark.parametrize("answer", [
    "There is a 78% chance of missing the date.",
    "There is a 78.1 percent chance.",
    "It costs USD 2,205,066.",
    "It costs about $2.2 million.",
    "It costs about USD 2,210,000.",
    "Expect 13 days of delay, or 12.7 to be precise.",
    "It is needed on 20 February 2027.",
    "It is needed on February 20.",
    "It is needed on 2027-02-20.",
    "The duty is 8% on USD 2.05 million.",
    "KL-1001 and KL-1002 are the two at risk.",
    "1. First\n2. Second",
    "Nothing numeric here.",
])
def test_supported_figures_pass(answer):
    assert check(answer, [DATA])["unsupported"] == []


@pytest.mark.parametrize("answer, wrong", [
    ("There is an 87% chance.", ["87%"]),
    ("It costs USD 3.1 million.", ["3.1 million"]),
    ("Expect 45 days of delay.", ["45"]),
    ("It is needed on 21 February 2027.", ["21 February 2027"]),
    ("A 78% chance and 99 days.", ["99"]),
])
def test_invented_figures_are_reported(answer, wrong):
    result = check(answer, [DATA])
    assert result["unsupported"] == wrong
    assert result["supported"] == result["checked"] - len(wrong)


def test_the_question_can_be_a_source():
    assert check("Within your 300,000 budget.", ["I have 300k"])["unsupported"] == []
