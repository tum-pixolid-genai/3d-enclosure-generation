
from decimal import InvalidOperation
from os import getenv
import re

from jsonschema import ValidationError

from agent.agent import HEIGHT_REFERENCE_QUESTION, PROJECT_DIR, extract_design, load_validator
from agent.capability_check import check_capability
from agent.hardened_agent import HardenedAgent
from agent.llm_agent import PORT, AgentError, LLMAgent
from agent.semantic_checks import AMOUNT, UNIT, WALL, wall_value
from geometry.checks import DEFAULT_WALL_THICKNESS_MM, MIN_WALL_THICKNESS_MM


HEIGHT_REFERENCE = r"internal(?: clearance)?|inside|exterior|external|outside|overall|total(?: exterior)?"
ENCLOSURE_HEIGHT = re.compile(
    rf"(?:^|\b(?:with|and)\s+|[,;]\s*)(?:an?\s+)?(?:"
    rf"(?:(?P<leading_reference>{HEIGHT_REFERENCE})\s+)?height\s+(?:of\s+)?"
    rf"(?P<value>{AMOUNT}\s*(?:{UNIT}))(?!\w)"
    rf"|{AMOUNT}\s*(?:{UNIT})\s+(?:of\s+)?(?P<trailing_reference>{HEIGHT_REFERENCE})"
    rf"(?:\s+height)?)(?=\s*(?:[.,;!?]|$|\band\b))"
)

# Load the Agent's input and output JSON Schemas
request_validator = load_validator(
    PROJECT_DIR / "schemas" / "request.schema.json"
)

design_validator = load_validator(
    PROJECT_DIR / "schemas" / "design_spec.schema.json"
)


agent_mode = getenv("PIXOLID_TEXT_AGENT", "mock")
if agent_mode not in {"mock", "llm"}:
    raise ValueError("PIXOLID_TEXT_AGENT must be mock or llm")

text_agent = (
    HardenedAgent(LLMAgent(port=int(getenv("PIXOLID_OLLAMA_PORT", str(PORT)))))
    if agent_mode == "llm"
    else None
)


def run_agent(agent_request: dict) -> tuple[dict, dict]:
    try:
        request_validator.validate(agent_request)
    except ValidationError as error:
        raise AgentError("invalid_request", error.message) from error

    if text_agent is not None:
        try:
            extraction = text_agent.extract(
                agent_request, assembly_wall_thickness_mm=DEFAULT_WALL_THICKNESS_MM,
            )
        except ValidationError as error:
            raise AgentError("invalid_design", error.message) from error
        design_spec, capability = extraction.design_spec, extraction.capability
    else:
        design_spec = extract_design(agent_request, allow_assembly=True)
        design_validator.validate(design_spec)
        capability = check_capability(
            design_spec, request=agent_request,
            assembly_wall_thickness_mm=DEFAULT_WALL_THICKNESS_MM,
        )

    return design_spec, add_dimension_feedback(agent_request["request_text"], design_spec, capability)


def add_dimension_feedback(prompt, design_spec, capability):
    text = " ".join(prompt.lower().split())
    questions = list(capability["questions"])
    unsupported = list(capability["unsupported"])
    review_reasons = list(capability["review_reasons"])
    needs_height_reference = False

    height = ENCLOSURE_HEIGHT.search(text)
    if height and (height["leading_reference"] or height["trailing_reference"]):
        unsupported.append({"code": "custom_enclosure_height"})
        review_reasons.insert(0, "Custom enclosure height is not supported by the current generator.")
    elif height:
        needs_height_reference = True
        measured_question = f"Does {height['value']} mean internal clearance or total exterior height?"
        questions = [measured_question] + [
            question for question in questions
            if question not in (HEIGHT_REFERENCE_QUESTION, measured_question)
        ]

    thickness = design_spec["wall_thickness_mm"]
    if thickness is None:
        # A partial draft may omit a dimension that is explicit in the request.
        try:
            stated_thicknesses = {wall_value(match) for match in WALL.finditer(text)}
        except (InvalidOperation, OverflowError, ValueError):
            stated_thicknesses = set()
        if len(stated_thicknesses) == 1:
            thickness = float(stated_thicknesses.pop())
    if thickness is not None and thickness < MIN_WALL_THICKNESS_MM:
        unsupported.append({
            "code": "minimum_wall_thickness",
            "requested_mm": thickness,
            "minimum_mm": MIN_WALL_THICKNESS_MM,
        })
        review_reasons.insert(0, f"Wall thickness must be at least {MIN_WALL_THICKNESS_MM:g} mm.")

    if needs_height_reference:
        status = "clarification_required"
    elif unsupported == capability["unsupported"]:
        return capability
    else:
        status = "unsupported"
    return {
        **capability,
        "status": status,
        "allow_geometry": False,
        "unsupported": unsupported,
        "questions": questions,
        "review_reasons": review_reasons,
    }
