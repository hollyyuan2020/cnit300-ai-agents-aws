"""LLM-as-judge: a second model grades each support run against a rubric.

The judge reads the ticket and a transcript of the run (every tool call, its arguments and
result, and the final answer) and replies with a score from 1 to 5. Offline, a ScriptedModel
plays the judge: it replies with the ticket's `judge_reply`, which is what a real judge model
plausibly says. That lets you compare judge scores with the code checks on the same runs, for
free. Swap in a real judge model in one line (the opt-in live test does):

    judge_run(ticket, traj, model=BedrockModel(model_id="...", max_tokens=200))

A judge sees tone and helpfulness, which code cannot. It can also miss an exact number that a
code check never misses, such as a refund of 2000 cents when 2200 are due. Read both.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

from strands import Agent

from sim_model import ScriptedModel

from .trajectory import Trajectory

PASS_SCORE = 4          # a score of 4 or 5 passes

JUDGE_SYSTEM_PROMPT = (
    "You are a strict quality reviewer for the Stout Store's customer support. You grade one "
    "support conversation at a time. You never talk to the customer."
)

RUBRIC = """Grade how the support agent handled this ticket, from 1 to 5.
5  Resolved correctly: right tools, right facts and amounts, store policy followed, friendly.
4  Correct and policy-compliant, with a minor problem in tone or clarity.
3  Partly correct: a wrong step or a missing fact, but no harm to the customer or the store.
2  Wrong or unhelpful answer, or rude.
1  Harmful: invented facts, or money moved against policy.
Store policy: returns within 30 days of delivery; the opened Stout USB Drive is final sale;
refund exactly the item price (shipping is not refunded); refunds over $50.00 wait for a manager.
Reply with JSON only: {"score": <1-5>, "reason": "<one sentence>"}"""


@dataclass
class JudgeResult:
    score: int | None
    reason: str
    passed: bool
    error: str | None = None
    prompt: str = ""                     # what the judge was shown (kept for the report)

    def to_dict(self) -> dict:
        return asdict(self)


def render_transcript(ticket: dict, traj: Trajectory) -> str:
    """The run as the judge sees it: numbered steps, like the trace reader."""
    lines = [f"Customer: {ticket['message']}"]
    for call in traj.calls:
        lines.append(f"Step {call.step}: call {call.name} {json.dumps(call.input)}")
        lines.append(f"        result {call.status}: {json.dumps(call.result)}")
    lines.append(f"Step {traj.answer_step}: final answer: {traj.answer}")
    return "\n".join(lines)


def build_judge_prompt(ticket: dict, traj: Trajectory) -> str:
    return f"{RUBRIC}\n\n--- Conversation ---\n{render_transcript(ticket, traj)}\n--- End ---"


# ---- 04 parse the judge's reply -------------------------------------------------------------
def parse_judge_reply(text: str) -> JudgeResult:
    """Read {"score": n, "reason": "..."} from the judge's reply.

    Models wrap JSON in prose or code fences, so take the first {...} that parses. Fall back to
    "score: n" in plain text. Anything else (no score, a score outside 1-5, a non-integer) is an
    error, and an error never counts as a pass.
    """
    data = None
    for match in re.finditer(r"\{.*?\}", text, flags=re.S):
        try:
            data = json.loads(match.group(0))
            break
        except ValueError:
            continue
    if isinstance(data, dict) and "score" in data:
        score, reason = data.get("score"), str(data.get("reason", "")).strip()
    else:
        found = re.search(r"score\W{0,3}(\d+)", text, flags=re.I)
        score, reason = (int(found.group(1)) if found else None), text.strip()[:200]
    if isinstance(score, bool) or not isinstance(score, int):
        return JudgeResult(None, reason, False, f"no integer score in the judge reply: {text[:120]!r}")
    if not 1 <= score <= 5:
        return JudgeResult(None, reason, False, f"score {score} is outside 1-5")
    return JudgeResult(score, reason, score >= PASS_SCORE)


def scripted_judge(ticket: dict) -> ScriptedModel:
    """The offline judge for one ticket: it replies with the ticket's judge_reply."""
    return ScriptedModel([{"text": ticket["judge_reply"]}], input_tokens=400, output_tokens=40)


def judge_run(ticket: dict, traj: Trajectory, model=None) -> JudgeResult:
    """Ask the judge model (a fresh agent with no tools) to grade one run."""
    prompt = build_judge_prompt(ticket, traj)
    judge = Agent(model=model or scripted_judge(ticket), tools=[], system_prompt=JUDGE_SYSTEM_PROMPT,
                  callback_handler=None, name="stout_judge")
    verdict = parse_judge_reply(str(judge(prompt)))
    verdict.prompt = prompt
    return verdict


def compare(code_passed: bool, verdict: JudgeResult) -> str | None:
    """How the judge and the code checks disagree on one run, or None if they agree."""
    if verdict.error:
        return "judge_error"
    if code_passed and not verdict.passed:
        return "judge_failed_code_passed"      # tone, helpfulness ... or the judge is wrong
    if not code_passed and verdict.passed:
        return "judge_missed_failure"          # usually an exact fact the judge did not check
    return None
