"""Answer with Claude, which picks tools, reads their results and writes the reply."""
from __future__ import annotations

import json
import os

import anthropic
from pydantic import ValidationError

from ..scenario import Scenario
from ..service import Busy, Service
from .prompt import SYSTEM, question_text, tool_list
from .tools import ToolError, call

MODEL = os.environ.get("GROUNDS_MODEL") or "claude-haiku-5-5"
MAX_TURNS = 6


def send(client: anthropic.Anthropic, **request):
    """One call to Claude, with the settings the chosen model accepts."""
    if "haiku" in MODEL:            # if Haiku declines, no other model can step in, and asking for one can be an error
        return client.messages.create(model=MODEL, output_config={"effort": "medium"}, **request)
    return client.beta.messages.create(model=MODEL, output_config={"effort": "low"}, betas=["server-side-fallback-2026-07-01"], fallbacks="default", **request)


def answer(question: str, here: dict, minute: int, today: dict, service: Service, client: anthropic.Anthropic | None = None,
           now: Scenario | None = None, role: str = "fan") -> dict:
    client = client or anthropic.Anthropic(timeout=60, max_retries=2)
    messages: list = [{"role": "user", "content": question_text(question, here, minute, today, now, role)}]
    actions, used = [], []
    for _ in range(MAX_TURNS):
        reply = send(client, max_tokens=8000, system=SYSTEM, tools=tool_list(), messages=messages, cache_control={"type": "ephemeral"})
        if reply.stop_reason == "refusal":
            return {"answer": "I can't help with that one. Ask me about getting around, studying or events on Grounds.", "actions": [], "tools": used}
        if reply.stop_reason != "tool_use":
            text = "\n\n".join(b.text for b in reply.content if b.type == "text").strip()
            return {"answer": text or "I couldn't work that out. Try rewording it.", "actions": actions, "tools": used, "model": reply.model}
        messages.append({"role": "assistant", "content": reply.content})
        results = []
        for block in reply.content:
            if block.type != "tool_use":
                continue
            used.append(block.name)
            try:
                summary, action = call(block.name, block.input, service, here)
                if action:
                    actions.append(action)
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": json.dumps(summary)})
            except (ToolError, ValidationError, Busy) as err:
                text = "The simulator is busy." if isinstance(err, Busy) else str(err)[:600]
                results.append({"type": "tool_result", "tool_use_id": block.id, "is_error": True, "content": text})
        messages.append({"role": "user", "content": results})
    return {"answer": "That took more steps than I allow. Try asking for one thing at a time.", "actions": actions, "tools": used}


def brief(text: str, client: anthropic.Anthropic | None = None) -> dict:
    """One plain reply to a prepared prompt, and the model that wrote it. The answer is empty if Claude declines."""
    client = client or anthropic.Anthropic(timeout=60, max_retries=2)
    reply = send(client, max_tokens=4000, messages=[{"role": "user", "content": text}])
    text = "" if reply.stop_reason == "refusal" else "\n\n".join(b.text for b in reply.content if b.type == "text").strip()
    return {"answer": text, "model": reply.model}
