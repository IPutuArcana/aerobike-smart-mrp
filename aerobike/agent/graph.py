"""LangGraph loop: planner (Gemini) -> act (validated tool) -> planner ... -> end.

The planner is pluggable:
  GeminiPlanner    the real agent (Gemini function calling)
  ScriptedPlanner  a fixed top-down BOM walk with the same tools, used for tests
                   and as a clearly labelled fallback; it is NOT an AI agent
Stops on finish, on the step limit, or when the planner fails. If Gemini is
unavailable, forecast and ROP results are already saved and drafts wait for the
next run (proposal slide 12). After the loop, a deterministic check lists any
requirement that was neither drafted nor flagged.
"""

from __future__ import annotations

import itertools
import time
import logging
from typing import Annotated, Any, Callable, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from aerobike.agent.tools import AGENT_ACTOR, AgentContext, execute_tool, missing_drafts, tool_result_text
from aerobike.config import MAX_AGENT_STEPS
from aerobike.planning.bom import children_map, low_level_codes

log = logging.getLogger(__name__)
Planner = Callable[[list[AnyMessage]], AIMessage]


class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    steps: int
    status: str


class GeminiPlanner:
    """Gemini with tool calling. A failed call is retried a few times with a short
    wait (transient 429/503 from the API, defect D9); if every attempt fails the
    error goes to the AI_UNAVAILABLE path and drafts wait."""

    ATTEMPTS = 3
    BACKOFF_SECONDS = (2.0, 6.0)

    def __init__(self, model_name: str, sleep: Callable[[float], None] = time.sleep) -> None:
        from aerobike.agent.llm import PLANNER_PROMPT, chat_model, tool_specs

        self.prompt = PLANNER_PROMPT
        self.llm = chat_model(model_name).bind_tools(tool_specs())
        self._sleep = sleep

    def __call__(self, messages: list[AnyMessage]) -> AIMessage:
        for attempt in range(self.ATTEMPTS):
            try:
                return self.llm.invoke([SystemMessage(self.prompt), *messages])
            except Exception as exc:          # retried, then re-raised to the caller
                if attempt == self.ATTEMPTS - 1:
                    raise
                log.warning("Gemini call failed (%s); retry %d", type(exc).__name__, attempt + 1)
                self._sleep(self.BACKOFF_SECONDS[min(attempt, len(self.BACKOFF_SECONDS) - 1)])
        raise RuntimeError("unreachable")


class ScriptedPlanner:
    """Deterministic top-down BOM walk. Labelled as a fallback, not as AI."""

    def __init__(self, ctx: AgentContext) -> None:
        bom = ctx.plan.snapshot.bom
        levels = low_level_codes(bom)
        parents = sorted(children_map(bom), key=lambda c: (levels.get(c, 0), c))
        reqs = sorted(ctx.plan.requirements, key=lambda p: (levels.get(p.code, 0), p.code))
        calls: list[tuple[str, dict[str, Any]]] = [("list_requirements", {})]
        calls += [("get_bom", {"product_code": c}) for c in parents]
        calls += [("create_draft_work_order" if p.kind == "make" else "create_draft_purchase_request",
                   {"product_code": p.code, "reason": f"{p.net.severity}: available "
                    f"{p.net.available:g} below ROP {p.net.rop:g}"}) for p in reqs]
        calls.append(("finish", {"summary": f"Scripted fallback drafted {len(reqs)} requirement(s)."}))
        self._calls = iter(calls)
        self._ids = itertools.count(1)

    def __call__(self, messages: list[AnyMessage]) -> AIMessage:
        name, args = next(self._calls, ("finish", {"summary": "done"}))
        return AIMessage(content="", tool_calls=[{"name": name, "args": args,
                                                  "id": f"call_{next(self._ids)}"}])


def build_graph(ctx: AgentContext, planner: Planner, max_steps: int):
    def plan_node(state: AgentState) -> dict[str, Any]:
        if state["steps"] >= max_steps:
            return {"status": "MAX_STEPS"}
        try:
            msg = planner(state["messages"])
        except Exception as exc:
            ctx.store.audit(AGENT_ACTOR, "AI_UNAVAILABLE", {"run_id": ctx.plan.run_id,
                                                            "error": type(exc).__name__})
            log.warning("planner failed: %s", type(exc).__name__)
            return {"status": "AI_UNAVAILABLE"}
        return {"messages": [msg], "status": "RUNNING" if msg.tool_calls else "NO_TOOL_CALL"}

    def act_node(state: AgentState) -> dict[str, Any]:
        last = state["messages"][-1]
        out, steps = [], state["steps"]
        for call in last.tool_calls:
            steps += 1
            result = execute_tool(ctx, call["name"], call.get("args"))
            out.append(ToolMessage(content=tool_result_text(result), tool_call_id=call["id"]))
            if ctx.done:
                break
        return {"messages": out, "steps": steps, "status": "DONE" if ctx.done else "RUNNING"}

    def after_plan(state: AgentState) -> str:
        return "act" if state["status"] == "RUNNING" else END

    def after_act(state: AgentState) -> str:
        return END if state["status"] == "DONE" else "plan"

    g = StateGraph(AgentState)
    g.add_node("plan", plan_node)
    g.add_node("act", act_node)
    g.add_edge(START, "plan")
    g.add_conditional_edges("plan", after_plan, {"act": "act", END: END})
    g.add_conditional_edges("act", after_act, {"plan": "plan", END: END})
    return g.compile()


def run_agent(ctx: AgentContext, planner: Planner, max_steps: int = MAX_AGENT_STEPS) -> dict[str, Any]:
    graph = build_graph(ctx, planner, max_steps)
    start = HumanMessage(f"Planning run {ctx.plan.run_id}: create the draft orders now.")
    final = graph.invoke({"messages": [start], "steps": 0, "status": "RUNNING"},
                         config={"recursion_limit": 2 * max_steps + 10})
    missing = missing_drafts(ctx)
    if missing:
        ctx.store.audit(AGENT_ACTOR, "AGENT_INCOMPLETE", {"run_id": ctx.plan.run_id, "missing": missing})
    return {"status": final["status"], "steps": final["steps"], "missing": missing,
            "summary": ctx.summary, "trace": ctx.trace}
