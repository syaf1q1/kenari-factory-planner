"""LangGraph workflow that turns inbox messages into checked planning facts.

    screen -> rules -> [model] -> cross_check

- screen:      hold back hostile or oversized messages; they never reach the model.
- rules:       the rule parser reads every safe message (plain Python, always runs).
- model:       a LangChain chat model reads the same messages (skipped when the model is off,
               cooling down after an error, or there is nothing safe to read).
- cross_check: use a fact automatically only when the model and the rules agree; anything else
               becomes a proposal or a review flag for the human planner.

The graph only reads text. It has no tools and cannot touch the simulator: planning, purchasing
and submitting stay in plain Python (planner_rules.py and planner_service.py).
"""

import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from planner_inbox import INJECTION, rule_fact, validate_fact

MAX_MESSAGE_CHARS = 2000
MODEL_BATCH = 12
ESTIMATE = re.compile(r"about|roughly|maybe|thinks|estimate|expect|~", re.I)


class InboxState(TypedDict, total=False):
    messages: list[dict[str, Any]]  # new inbox messages, each with last_day added
    master: dict[str, Any]          # stations, products, materials and suppliers from the simulator
    use_model: bool
    safe: list[dict[str, Any]]      # messages that passed the screen
    rules: dict[str, Any]           # message id -> validated rule fact (or None)
    model_facts: dict[str, Any]     # message id -> validated, grounded model fact
    results: list[dict[str, Any]]   # one row per message for the planner screens


def build_inbox_graph(inbox):
    """Compile the graph. `inbox` supplies the model call (Inbox.ask) and its cool-down state."""

    def screen(state: InboxState) -> InboxState:
        safe = [m for m in state["messages"]
                if len(m["text"]) <= MAX_MESSAGE_CHARS and not INJECTION.search(m["text"])]
        return {"safe": safe}

    def rules(state: InboxState) -> InboxState:
        master = state["master"]
        return {"rules": {m["id"]: validate_fact(rule_fact(m, master), m, master) for m in state["safe"]}}

    def model(state: InboxState) -> InboxState:
        return {"model_facts": inbox.ask(state["safe"][:MODEL_BATCH], state["master"])}

    def after_rules(state: InboxState) -> str:
        wanted = state.get("use_model", True) and state["safe"]
        return "model" if wanted and inbox.model_available() else "cross_check"

    def cross_check(state: InboxState) -> InboxState:
        rules_by_id, model_by_id = state.get("rules", {}), state.get("model_facts", {})
        results = []
        for message in state["messages"]:
            rule, candidate = rules_by_id.get(message["id"]), model_by_id.get(message["id"])
            agreed = bool(candidate) and candidate == rule
            # A model reading the rules do not confirm is only a proposal for human review.
            proposed = candidate if candidate and not agreed else None
            fact = rule
            results.append({
                "message": message, "fact": fact, "proposed": proposed,
                "source": "model + rules" if fact and agreed else "rules" if fact else "review",
                "review": fact is None or bool(ESTIMATE.search(message["text"])) or bool(proposed),
            })
        return {"results": results}

    graph = StateGraph(InboxState)
    graph.add_node("screen", screen)
    graph.add_node("rules", rules)
    graph.add_node("model", model)
    graph.add_node("cross_check", cross_check)
    graph.add_edge(START, "screen")
    graph.add_edge("screen", "rules")
    graph.add_conditional_edges("rules", after_rules, ["model", "cross_check"])
    graph.add_edge("model", "cross_check")
    graph.add_edge("cross_check", END)
    return graph.compile()
