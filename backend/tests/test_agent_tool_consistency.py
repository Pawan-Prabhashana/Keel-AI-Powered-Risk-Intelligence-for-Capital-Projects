"""Regression tests for the "agent calls an unregistered tool" bug class.

Root cause of the live incident this guards against: the logistics risk agent
tried to call `LogisticsRiskPlugin-assess_logistics_risk`, a function that was
never defined anywhere in the codebase (confirmed by grepping the full source
tree and git history). No instruction literally named it either - the model
pattern-matched off the scheduler's real RiskCalculationPlugin.categorize_risk
call, visible earlier in the same shared AgentGroupChat history, and invented
a plausible-sounding tool for its own domain.

Two things pin this down against recurrence:

  * Static consistency: if ANY risk agent's instructions are ever edited to
    literally tell the model to call a named function, that function must
    actually be attached to that agent's kernel (this AST-based check reads
    the real plugin wiring in chatbot_manager.py - not a hand-maintained
    parallel list that can drift out of sync with the code).
  * The explicit guardrail we added: each risk agent's instructions state its
    complete tool list and say outright that it has no risk-scoring function,
    so severity/confidence must come from the model's own reasoning.

    pytest tests/test_agent_tool_consistency.py -v
"""

import ast
import os
import re

import pytest

from agents.agent_definitions import (
    get_logistics_risk_agent_instructions,
    get_political_risk_agent_instructions,
    get_tariff_risk_agent_instructions,
)

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHATBOT_MANAGER_PATH = os.path.join(BACKEND_DIR, "managers", "chatbot_manager.py")
PLUGINS_DIR = os.path.join(BACKEND_DIR, "plugins")

RISK_AGENT_INSTRUCTIONS = {
    "POLITICAL_RISK_AGENT": get_political_risk_agent_instructions(),
    "TARIFF_RISK_AGENT": get_tariff_risk_agent_instructions(),
    "LOGISTICS_RISK_AGENT": get_logistics_risk_agent_instructions(),
}


def _kernel_function_registry():
    """Maps every @kernel_function method name to the plugin class that owns it.

    Built by parsing backend/plugins/*.py, not by hand, so it can't go stale.
    """
    registry = {}
    for filename in os.listdir(PLUGINS_DIR):
        if not filename.endswith(".py"):
            continue
        path = os.path.join(PLUGINS_DIR, filename)
        tree = ast.parse(open(path, encoding="utf-8").read(), filename=path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for item in node.body:
                if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                decorated = any(
                    (isinstance(d, ast.Call) and getattr(d.func, "id", None) == "kernel_function")
                    or (isinstance(d, ast.Name) and d.id == "kernel_function")
                    for d in item.decorator_list
                )
                if decorated:
                    registry.setdefault(item.name, set()).add(node.name)
    return registry


def _dotted_name(node):
    """Renders a Name or a self.attr Attribute node as a string key, else None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f"{node.value.id}.{node.attr}"
    return None


def _resolve_classes(node, var_classes):
    """Best-effort: what plugin class(es) could this expression evaluate to?"""
    if node is None:
        return set()
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return {node.func.id}
    key = _dotted_name(node)
    if key is not None:
        return set(var_classes.get(key, set()))
    if isinstance(node, ast.IfExp):
        return _resolve_classes(node.body, var_classes) | _resolve_classes(node.orelse, var_classes)
    if isinstance(node, (ast.List, ast.Tuple)):
        out = set()
        for el in node.elts:
            inner = el.value if isinstance(el, ast.Starred) else el
            out |= _resolve_classes(inner, var_classes)
        return out
    return set()


def _agent_plugin_classes():
    """Maps each risk agent name to the set of plugin classes wired to it.

    Reads the real construction in ChatbotManager.__init__ (for self.X
    plugins) and _create_agents_for_session (for the per-agent plugins=[...]
    lists), so this test fails loudly if the wiring changes shape rather than
    silently going stale.
    """
    func_types = (ast.FunctionDef, ast.AsyncFunctionDef)
    tree = ast.parse(open(CHATBOT_MANAGER_PATH, encoding="utf-8").read(), filename=CHATBOT_MANAGER_PATH)
    class_def = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "ChatbotManager")
    init_fn = next(n for n in class_def.body if isinstance(n, func_types) and n.name == "__init__")
    create_fn = next(
        n for n in class_def.body if isinstance(n, func_types) and n.name == "_create_agents_for_session"
    )

    var_classes = {}

    # self.X = SomePlugin(...) assignments in __init__. Union rather than
    # overwrite, so a self.X = None in an except branch never erases the
    # real class assigned in the try branch above it.
    for node in ast.walk(init_fn):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        key = _dotted_name(node.targets[0])
        if key is None:
            continue
        var_classes.setdefault(key, set())
        var_classes[key] |= _resolve_classes(node.value, var_classes)

    # Local var = SomePlugin(...) / [self.x] if self.x else [] assignments in
    # _create_agents_for_session.
    for node in ast.walk(create_fn):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        key = _dotted_name(node.targets[0])
        if key is None:
            continue
        var_classes.setdefault(key, set())
        var_classes[key] |= _resolve_classes(node.value, var_classes)

    # Now find each create_or_reuse_agent(...) call and read its agent_name /
    # plugins kwargs.
    agent_plugins = {}
    for node in ast.walk(create_fn):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "create_or_reuse_agent"):
            continue
        kwargs = {kw.arg: kw.value for kw in node.keywords if kw.arg}
        agent_name_node = kwargs.get("agent_name")
        plugins_node = kwargs.get("plugins")
        if not (isinstance(agent_name_node, ast.Name) and isinstance(plugins_node, ast.List)):
            continue
        agent_plugins[agent_name_node.id] = _resolve_classes(plugins_node, var_classes)

    return agent_plugins


AGENT_PLUGIN_CLASSES = _agent_plugin_classes()
FUNCTION_REGISTRY = _kernel_function_registry()


@pytest.mark.parametrize("agent_name", sorted(RISK_AGENT_INSTRUCTIONS))
def test_agent_wiring_was_actually_found(agent_name):
    """Sanity check on the AST parser itself: every risk agent must show up
    with at least one attached plugin class, or the parser silently found
    nothing and every other assertion below would be vacuously true."""
    assert agent_name in AGENT_PLUGIN_CLASSES
    assert AGENT_PLUGIN_CLASSES[agent_name], f"{agent_name}: parser found zero attached plugin classes"


@pytest.mark.parametrize("agent_name", sorted(RISK_AGENT_INSTRUCTIONS))
def test_every_named_function_call_is_actually_attached(agent_name):
    """If an instruction tells the model to call some_function(...), that
    function's plugin must be wired to this agent - the exact class of bug
    that produced "Plugin 'LogisticsRiskPlugin' not found" in production."""
    instructions = RISK_AGENT_INSTRUCTIONS[agent_name]
    attached = AGENT_PLUGIN_CLASSES[agent_name]

    for function_name, owning_classes in FUNCTION_REGISTRY.items():
        if not re.search(rf"\b{re.escape(function_name)}\(", instructions):
            continue
        assert owning_classes & attached, (
            f"{agent_name} instructions call {function_name}(), owned by "
            f"{owning_classes}, but only {attached} is attached to this agent"
        )


def test_no_risk_scoring_plugin_leaks_into_the_prose_agents():
    """RiskCalculationPlugin (categorize_risk / calculate_risk_percentage) is
    scheduler/assistant-only. The historical bug was the model inventing a
    same-shaped tool for its own domain after seeing the scheduler use one in
    shared chat history - this pins the specific plugin/function names that
    must never be attached to, or referenced by, the free-text risk agents."""
    for agent_name, instructions in RISK_AGENT_INSTRUCTIONS.items():
        assert "RiskCalculationPlugin" not in AGENT_PLUGIN_CLASSES[agent_name]
        assert not re.search(r"\bcategorize_risk\(", instructions)
        assert not re.search(r"\bcalculate_risk_percentage\(", instructions)
        # The literal historical incident, kept as a named regression check.
        assert "assess_logistics_risk" not in instructions
        assert "LogisticsRiskPlugin" not in instructions


@pytest.mark.parametrize("agent_name", sorted(RISK_AGENT_INSTRUCTIONS))
def test_risk_agent_states_it_has_no_scoring_function(agent_name):
    """Every risk agent must explicitly say it has no risk-scoring function
    and must reason severity/confidence itself - the guardrail that replaces
    reliance on the model never guessing at a tool that isn't there."""
    instructions = RISK_AGENT_INSTRUCTIONS[agent_name]
    assert "AVAILABLE FUNCTIONS" in instructions
    assert "risk-scoring" in instructions.lower()
    assert "own judgment" in instructions.lower() or "own judgment calls" in instructions.lower()
