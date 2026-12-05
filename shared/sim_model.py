"""A simulated model for Strands Agents: the agent loop runs offline, free, and the same every time.

`ScriptedModel` replays a script of model turns instead of calling Amazon Bedrock. Each turn is
either a final answer, {"text": "..."}, or a tool call, {"tool": "get_order", "input": {...}}.
It reports token usage like a real model, so cost and budget code can be tested, and it records
every request (messages and the tools offered) so tests can check what the agent sent.

Swap it for a real model in one line (module 7):
    from strands.models import BedrockModel
    model = BedrockModel(model_id="...")

This file is shared: the canonical copy is shared/sim_model.py, and each module's labs/ holds an
identical copy (validation/test_shared_copies.py checks that they match).
"""
from __future__ import annotations

import json
from typing import Any

from strands.models.model import Model


class ScriptExhausted(RuntimeError):
    """The agent asked the model for more turns than the script has."""


class ScriptedModel(Model):
    def __init__(self, turns: list[dict], input_tokens: int = 150, output_tokens: int = 30):
        self.turns = list(turns)
        self.requests: list[dict] = []
        self.input_tokens, self.output_tokens = input_tokens, output_tokens
        self.config: dict[str, Any] = {"model_id": "simulated"}

    # Model interface ------------------------------------------------------------------
    def update_config(self, **model_config: Any) -> None:
        self.config.update(model_config)

    def get_config(self) -> dict:
        return self.config

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError("ScriptedModel does not do structured output")
        yield  # pragma: no cover  (makes this an async generator)

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.requests.append({"messages": messages, "system_prompt": system_prompt,
                              "tools": [t["name"] for t in tool_specs or []]})
        if not self.turns:
            raise ScriptExhausted(f"script has no turn {len(self.requests)}")
        turn = self.turns.pop(0)
        yield {"messageStart": {"role": "assistant"}}
        if "tool" in turn:
            use_id = f"tooluse_{len(self.requests)}"
            yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": use_id, "name": turn["tool"]}}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(turn.get("input", {}))}}}}
            yield {"contentBlockStop": {}}
            stop = "tool_use"
        else:
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": turn["text"]}}}
            yield {"contentBlockStop": {}}
            stop = "end_turn"
        yield {"messageStop": {"stopReason": stop}}
        yield {"metadata": {"usage": {"inputTokens": self.input_tokens, "outputTokens": self.output_tokens,
                                      "totalTokens": self.input_tokens + self.output_tokens},
                            "metrics": {"latencyMs": 1}}}

    # Helpers for tests ----------------------------------------------------------------
    @property
    def calls(self) -> int:
        return len(self.requests)


def loop_forever(tool: str, tool_input: dict, n: int = 50) -> list[dict]:
    """A script for a runaway agent: the same tool call, n times. Used to test stopping conditions."""
    return [{"tool": tool, "input": tool_input} for _ in range(n)]
