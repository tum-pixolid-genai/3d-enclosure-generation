import json
from os import getenv
from pathlib import Path

import cadquery as cq
import pytest
from fastapi import HTTPException

from agent.agent import PROJECT_DIR, extract_design
from agent.hardened_agent import HardenedAgent
from agent.llm_agent import PROGRAM_FIELDS, AgentError, LLMAgent
from backend import agent_service, geometry_service, main, pi4_assembly_routes


PI4_PROMPT = "Create a rectangular case for Raspberry Pi 4 without a lid."
SCREWED_LID_PROMPT = "Design a rectangular enclosure for Raspberry Pi 4 with a screwed lid"


def fixture_chat(payload):
    request = json.loads(payload["messages"][-1]["content"])
    draft = extract_design({**request, "task_id": "model-fixture"}, allow_assembly=True)
    model_fields = {
        key: value for key, value in draft.items() if key not in PROGRAM_FIELDS
    }
    return {"done": True, "message": {"content": json.dumps(model_fields)}}


@pytest.fixture(autouse=True)
def isolated_cad_output(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(geometry_service, "OUTPUT_DIR", tmp_path)


@pytest.mark.parametrize("mode", ["mock", "llm_fixture"])
def test_pi4_generates_step_and_stl(mode, monkeypatch):
    text_agent = HardenedAgent(LLMAgent(chat=fixture_chat)) if mode == "llm_fixture" else None
    monkeypatch.setattr(agent_service, "text_agent", text_agent)

    result = main.create_design(main.DesignRequest(prompt=PI4_PROMPT))

    assert result["status"] in {"generated", "generated_with_warnings"}
    assert result["design_spec"]["board_id"] == "raspberry_pi_4"
    assert result["design_spec"]["case_shape"] == "rectangular"
    assert result["design_spec"]["lid"]["present"] is False
    assert result["geometry_result"]["dimensions"]["outer_height_mm"] == pytest.approx(23.6)
    task_id = result["task_id"]
    assert result["model_url"] == f"/design/{task_id}/model.stl"
    step = main.download_design(task_id)
    stl = main.get_design_stl(task_id)
    assert step.status_code == stl.status_code == 200
    assert Path(stl.path).stat().st_size > 84
    shape = cq.importers.importStep(str(step.path))
    assert shape.solids().size() == 1
    assert shape.val().BoundingBox().zlen == pytest.approx(23.6, abs=0.001)


@pytest.mark.parametrize("mode", ["mock", "llm_fixture"])
def test_t004_stops_before_geometry(mode, monkeypatch, tmp_path):
    text_agent = HardenedAgent(LLMAgent(chat=fixture_chat)) if mode == "llm_fixture" else None
    monkeypatch.setattr(agent_service, "text_agent", text_agent)

    def unexpected_geometry(_spec):
        pytest.fail("Geometry was invoked for an unsupported request")

    monkeypatch.setattr(main, "run_geometry", unexpected_geometry)
    t004 = json.loads(
        (PROJECT_DIR / "examples/complex_request_T004.json").read_text(encoding="utf-8")
    )

    result = main.create_design(main.DesignRequest(prompt=t004["request_text"]))

    assert result["status"] == "unsupported"
    assert len(result["capability"]["unsupported"]) == 4
    assert "model_url" not in result
    assert not list(tmp_path.iterdir())
    for route in (main.download_design, main.get_design_stl):
        with pytest.raises(HTTPException) as failure:
            route(result["task_id"])
        assert failure.value.status_code == 404


@pytest.mark.parametrize("mode", ["mock", "llm_fixture"])
def test_screwed_lid_routes_through_assembly(mode, monkeypatch):
    text_agent = HardenedAgent(LLMAgent(chat=fixture_chat)) if mode == "llm_fixture" else None
    monkeypatch.setattr(agent_service, "text_agent", text_agent)

    def blocked_assembly(task_id):
        return {"task_id": task_id, "status": "geometry_blocked", "assembly_validated": False}

    monkeypatch.setattr(main, "generate_pi4_assembly", blocked_assembly)
    result = main.create_design(main.DesignRequest(
        prompt=f"{SCREWED_LID_PROMPT}, automatic port cutouts, and 2 mm wall thickness.",
    ))
    assert result["status"] == "geometry_blocked"
    assert result["capability"]["allow_geometry"] is True
    assert result["design_spec"]["wall_thickness_mm"] == 2
    assert result["model_url"] is None
    assert "downloads" not in result


def test_screwed_lid_exports_verified_assembly(monkeypatch, tmp_path):
    default_reference = pi4_assembly_routes.OUTPUT_DIR / "reference-models" / "raspberry-pi-4.step"
    reference = Path(getenv("PIXOLID_PI4_REFERENCE_STEP") or default_reference).resolve()
    if not reference.is_file():
        pytest.skip("Pi 4 reference STEP is unavailable")
    monkeypatch.setenv("PIXOLID_PI4_REFERENCE_STEP", str(reference))
    monkeypatch.setattr(pi4_assembly_routes, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(agent_service, "text_agent", HardenedAgent(LLMAgent(chat=fixture_chat)))

    result = main.create_design(main.DesignRequest(prompt=(
        "Design a rectangular case for Raspberry Pi 4 with a screwed lid, "
        "automatic port cutouts, and wall thickness of 2 mm."
    )))

    assert result["status"] == "generated"
    assert result["assembly_validated"] is True
    spec = result["design_spec"]
    assert spec["board_id"] == "raspberry_pi_4"
    assert spec["case_shape"] == "rectangular"
    assert spec["lid"] == {"present": True, "style": "screwed"}
    assert spec["wall_thickness_mm"] == 2
    task_id = result["task_id"]
    for artifact in ("enclosure", "lid", "report", "enclosure_stl", "lid_stl"):
        assert result["downloads"][artifact] == f"/design/pi4-assembly/{task_id}/{artifact}"
        download = pi4_assembly_routes.download_pi4_artifact(task_id, artifact)
        path = Path(download.path)
        assert download.status_code == 200 and path.stat().st_size > 0
        if artifact in ("enclosure", "lid"):
            assert cq.importers.importStep(str(path)).solids().size() == 1
        elif artifact == "report":
            report = json.loads(path.read_text(encoding="utf-8"))
            assert report["verification_summary"]["all_cutouts_applied"] is True


def test_round_enclosure_is_rejected_without_cad(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_service, "text_agent", HardenedAgent(LLMAgent(chat=fixture_chat)))

    result = main.create_design(main.DesignRequest(
        prompt="Create a round enclosure for Raspberry Pi 4 with no lid.",
    ))

    assert result["capability"]["allow_geometry"] is False
    assert {"code": "unsupported_shape", "shape": "custom"} in result["capability"]["unsupported"]
    assert not {"model_url", "downloads", "geometry_result"} & result.keys()
    assert not list(tmp_path.iterdir())
    with pytest.raises(HTTPException) as failure:
        main.download_design(result["task_id"])
    assert failure.value.status_code == 404


@pytest.mark.parametrize(("requirements", "issue"), [
    (" and 3 mm wall thickness", "assembly_wall_thickness"),
    (" and HDMI openings on the left", "port_opening"),
    (" and two wall-mount holes", "external_wall_mount_holes"),
])
def test_screwed_lid_unsupported_requirements_stop_before_assembly(requirements, issue, monkeypatch):
    monkeypatch.setattr(agent_service, "text_agent", None)
    result = main.create_design(main.DesignRequest(prompt=f"{SCREWED_LID_PROMPT}{requirements}."))
    assert result["status"] == "unsupported"
    assert [item["code"] for item in result["capability"]["unsupported"]] == [issue]
    assert "downloads" not in result


@pytest.mark.parametrize("mode", ["mock", "llm_fixture"])
@pytest.mark.parametrize(("prompt", "status", "feedback"), [
    (
        "Make a rectangular Raspberry Pi 4 enclosure with a screwed lid and a height of 25 mm.",
        "needs_clarification", "Does 25 mm mean internal clearance or total exterior height?",
    ),
    (
        "Make a rectangular Raspberry Pi 4 enclosure with a screwed lid and 25 mm of internal clearance.",
        "unsupported", "custom_enclosure_height",
    ),
    (
        "Make a rectangular Raspberry Pi 4 enclosure with a screwed lid and 25 mm total exterior height.",
        "unsupported", "custom_enclosure_height",
    ),
    (
        "Make a rectangular case for Raspberry Pi 4 with no lid and wall thickness of 0.6 mm.",
        "unsupported", "minimum_wall_thickness",
    ),
    (
        "Make a rectangular case for Raspberry Pi 4 with no lid, and wall thickness of 0.06 cm.",
        "unsupported", "minimum_wall_thickness",
    ),
])
def test_dimension_feedback_blocks_geometry(mode, prompt, status, feedback, monkeypatch, tmp_path):
    text_agent = HardenedAgent(LLMAgent(chat=fixture_chat)) if mode == "llm_fixture" else None
    monkeypatch.setattr(agent_service, "text_agent", text_agent)

    def unexpected_geometry(_argument):
        pytest.fail("Geometry was invoked for a blocked dimension")

    monkeypatch.setattr(main, "run_geometry", unexpected_geometry)
    monkeypatch.setattr(main, "generate_pi4_assembly", unexpected_geometry)

    result = main.create_design(main.DesignRequest(prompt=prompt))

    assert result["status"] == status
    assert result["capability"]["allow_geometry"] is False
    assert not {"model_url", "downloads", "geometry_result"} & result.keys()
    assert not list(tmp_path.iterdir())
    if status == "needs_clarification":
        assert result["questions"][0] == feedback
    else:
        assert feedback in {issue["code"] for issue in result["capability"]["unsupported"]}
    if feedback == "minimum_wall_thickness":
        assert "Wall thickness must be at least 1.2 mm." in result["capability"]["review_reasons"]
        assert {
            "code": feedback, "requested_mm": 0.6, "minimum_mm": 1.2,
        } in result["capability"]["unsupported"]


@pytest.mark.parametrize(
    ("failure_code", "http_status"),
    [("ollama_connection_error", 503), ("invalid_model_json", 502)],
)
def test_agent_errors_do_not_generate_cad(failure_code, http_status, monkeypatch, tmp_path):
    def failed_chat(_payload):
        raise AgentError(failure_code, "fixture failure")

    monkeypatch.setattr(agent_service, "text_agent", HardenedAgent(LLMAgent(chat=failed_chat)))

    with pytest.raises(HTTPException) as failure:
        main.create_design(main.DesignRequest(prompt=PI4_PROMPT))

    assert failure.value.status_code == http_status
    assert failure.value.detail["code"] == failure_code
    assert not list(tmp_path.iterdir())
