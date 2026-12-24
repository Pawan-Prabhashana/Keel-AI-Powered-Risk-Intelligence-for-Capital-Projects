"""Tests for the interim-message verdict-capture fix in _process_risk_agents_in_turn.

The live incident: a risk agent's turn ended with only an interim "still
working" reply captured (or, after the plugin fix, its one real reply) and no
later, longer reply ever arrived - so the pass recorded zero findings for
that agent even though a usable verdict (or a finding_json block) was sitting
in the interim slot the whole time. `_looks_like_a_verdict` is the gate that
decides whether that stored interim reply is worth promoting to the agent's
final answer instead of being thrown away.

    pytest tests/test_risk_agent_turn_fallback.py -v
"""

from managers.chatbot_manager import ChatbotManager


def test_a_finding_json_block_is_always_a_verdict_even_if_short():
    content = "Brief. ```finding_json\n{\"findings\": []}\n```"
    assert ChatbotManager._looks_like_a_verdict(content) is True


def test_a_long_reply_without_finding_json_still_counts():
    content = "x" * 600
    assert ChatbotManager._looks_like_a_verdict(content) is True


def test_a_short_ack_with_no_finding_json_is_not_a_verdict():
    content = "Searching now, will provide the analysis shortly."
    assert ChatbotManager._looks_like_a_verdict(content) is False


def test_empty_or_none_content_is_not_a_verdict():
    assert ChatbotManager._looks_like_a_verdict("") is False
    assert ChatbotManager._looks_like_a_verdict(None) is False


def test_finding_json_marker_is_case_insensitive():
    content = "```FINDING_JSON\n{}\n```"
    assert ChatbotManager._looks_like_a_verdict(content) is True
