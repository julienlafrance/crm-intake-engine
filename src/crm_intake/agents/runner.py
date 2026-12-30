"""One run of an agent on the Anthropic SDK's tool runner: read, answer in the contract's format, one
retry that states why the first answer was refused.

The request marks four cache breakpoints, the most the API allows: the tools, the instructions, the CRM lists,
and one that moves forward with the conversation. The source itself carries no fixed breakpoint.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .tools import DESCRIPTIONS, PARAMETERS, TOOL_NAMES, Read, ReadTools

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 64_000  # streamed
MAX_TURNS = 20
EFFORT = "medium"
CACHED = {"type": "ephemeral"}
# JSON Schema keywords the structured outputs refuse. The full contract is checked here, after the answer.
UNSUPPORTED_KEYWORDS = {"$schema", "$id", "minimum", "maximum", "minLength", "allOf"}
USAGE = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


class AgentError(Exception):
    """The agent gave no usable answer. Nothing is written."""


@dataclass
class AgentRun:
    model: str
    output: dict | None = None
    errors: list[str] = field(default_factory=list)  # why the last answer was refused
    reads: list[Read] = field(default_factory=list)
    turns: int = 0
    attempts: int = 0
    usage: Counter = field(default_factory=Counter)


def run_agent(
    system: str,
    crm_lists: str,
    source: str,
    tools: ReadTools,
    schema: dict,
    check: Callable[[Any], list[str]],
    client: Any = None,
    model: str | None = None,
) -> AgentRun:
    """Run the agent until `check` accepts its answer, with one retry that quotes the errors."""
    model = model or os.environ.get("CRM_INTAKE_MODEL") or DEFAULT_MODEL
    if client is None:
        import anthropic  # needed only to call the API: the engine and its tests run without it

        client = anthropic.Anthropic()
    run = AgentRun(model, reads=tools.reads)
    request = {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": [{"type": "text", "text": system, "cache_control": CACHED}],
        "thinking": {"type": "adaptive"},
        "output_config": {"format": {"type": "json_schema", "schema": api_schema(schema)}, "effort": EFFORT},
        "cache_control": CACHED,
        "tools": _runner_tools(tools),
        "max_iterations": MAX_TURNS,
        "stream": True,
    }
    content = [
        {"type": "text", "text": crm_lists, "cache_control": CACHED},
        {"type": "text", "text": source},
    ]
    messages: list[dict] = [{"role": "user", "content": content}]
    for attempt in (1, 2):
        run.attempts = attempt
        final, messages = _converse(client, request, messages, run)
        run.output, run.errors = _answer(final)
        run.errors = run.errors or check(run.output)
        if not run.errors:
            return run
        reason = "The engine refuses this extraction: " + "; ".join(run.errors) + ". Correct it and return it whole."
        messages = [*messages, final.to_param(), {"role": "user", "content": reason}]
    raise AgentError("answer refused twice: " + "; ".join(run.errors))


def api_schema(node: Any) -> Any:
    """The contract without the keywords the API refuses."""
    if isinstance(node, dict):
        return {k: api_schema(v) for k, v in node.items() if k not in UNSUPPORTED_KEYWORDS}
    return [api_schema(v) for v in node] if isinstance(node, list) else node


def _runner_tools(tools: ReadTools) -> list:
    from anthropic.lib.tools import ToolError, beta_tool

    def make(tool: str) -> Callable[..., str]:
        def read(name: str, why: str) -> str:
            result = tools.call(tool, name, why)
            if result.failed:
                raise ToolError(result.text)
            return result.text

        return read

    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": list(PARAMETERS),
        "properties": {name: {"type": "string", "description": text} for name, text in PARAMETERS.items()},
    }
    return [
        beta_tool(
            make(name),
            name=name,
            description=DESCRIPTIONS[name],
            input_schema=schema,
            cache_control=CACHED if name == TOOL_NAMES[-1] else None,
        )
        for name in TOOL_NAMES
    ]


def _converse(client: Any, request: dict, messages: list, run: AgentRun) -> tuple[Any, list]:
    """Let the runner call the tools until the model answers: (final message, conversation before it)."""
    runner = client.beta.messages.tool_runner(**request, messages=messages)
    history = list(messages)
    final = None
    for stream in runner:
        final = stream.get_final_message()
        run.turns += 1
        for key in USAGE:
            run.usage[key] += getattr(final.usage, key, None) or 0
        if final.stop_reason != "tool_use":
            return final, history
        history += [final.to_param(), runner.generate_tool_call_response()]
    raise AgentError(f"no answer within {MAX_TURNS} turns" if final else "the model was not called")


def _answer(message: Any) -> tuple[dict | None, list[str]]:
    if message.stop_reason == "refusal":
        raise AgentError("the model declined the request")
    text = "".join(block.text for block in message.content if block.type == "text")
    try:
        return json.loads(text), []
    except ValueError:
        return None, [f"unreadable answer (JSON expected, stop reason: {message.stop_reason})"]
