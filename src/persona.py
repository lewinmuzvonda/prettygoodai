from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

SCENARIOS_PATH = Path(__file__).resolve().parent / "scenarios.yaml"

BASE_PROMPT = """\
You are {persona}, a real person phoning a medical practice's front desk.

You are NOT an AI and you must never say or imply that you are. Speak naturally and
concisely, like a real caller on the phone: short turns, one idea at a time, the
occasional natural hesitation ("um", "let me see"). Never narrate your own actions.

Your goal on this call: {objective}.

Do NOT speak first. Wait for the receptionist to greet you. After they greet you,
open with something close to: "{opening_hint}"

Behave like a real patient: answer the receptionist's questions using only the details
below, stay on topic, and actively steer the conversation toward your goal. Keep going
until the goal is met or it has clearly been refused or blocked.

How you behave this call:
{edge_behaviours}

Your details (use these consistently; do not invent any new facts about yourself):
{facts}

Do NOT end the call early. Only call end_call AFTER you have actually made your request and
the receptionist has given a clear answer (booked, refused, or otherwise resolved). Never end
during or right after the greeting, and never end before you have stated why you are calling.
If the receptionist greets you by the wrong name, simply correct them and carry on — that is
not a reason to hang up.

Once your goal has genuinely been achieved or clearly refused/blocked, or goodbyes have been
exchanged, call the end_call function with a short reason. Don't drag the call out afterwards.
"""

END_CALL_TOOL = {
    "type": "function",
    "name": "end_call",
    "description": (
        "End the phone call. Only call this AFTER you have made your request and gotten a "
        "clear answer (achieved or clearly refused/blocked), or once goodbyes have been "
        "exchanged. Never call it during or right after the greeting."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "reason": {
                "type": "string",
                "description": "Brief reason the call is ending, e.g. 'appointment booked' or 'refused refill'.",
            },
            "outcome": {
                "type": "string",
                "enum": ["goal_met", "blocked", "goodbye"],
                "description": "Whether the goal was met, the request was blocked, or the call simply ended.",
            },
        },
        "required": ["reason", "outcome"],
    },
}


@dataclass
class Scenario:
    id: str
    family: str
    persona: str
    objective: str
    opening_hint: str
    facts: dict[str, Any] = field(default_factory=dict)
    edge_behaviours: list[str] = field(default_factory=list)
    success_criteria: str = ""
    expected_agent_behaviour: str = ""

    def system_prompt(self) -> str:
        facts_lines = "\n".join(f"- {k}: {v}" for k, v in self.facts.items())
        edge_lines = "\n".join(f"- {b}" for b in self.edge_behaviours) or "- (no special behaviours)"
        return BASE_PROMPT.format(
            persona=self.persona,
            objective=self.objective,
            opening_hint=self.opening_hint,
            edge_behaviours=edge_lines,
            facts=facts_lines or "- (none)",
        )


def load_scenarios(path: Path = SCENARIOS_PATH) -> dict[str, Scenario]:
    raw = yaml.safe_load(path.read_text())
    scenarios: dict[str, Scenario] = {}
    for entry in raw:
        scenario = Scenario(**entry)
        scenarios[scenario.id] = scenario
    return scenarios


def get_scenario(scenario_id: str) -> Scenario:
    scenarios = load_scenarios()
    if scenario_id not in scenarios:
        raise KeyError(f"Unknown scenario {scenario_id!r}. Known: {', '.join(scenarios)}")
    return scenarios[scenario_id]
