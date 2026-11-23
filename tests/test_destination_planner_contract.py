import pytest
from pydantic import ValidationError


def test_planner_response_schema_rejects_resolver_owned_objectives():
    from refinery_ai.agents.modernization import PlannerDestinationChoices

    with pytest.raises(ValidationError):
        PlannerDestinationChoices.model_validate(
            {
                "rationale": "Upgrade platform",
                "objectives": [
                    {
                        "id": "java-runtime-21",
                        "category": "compatibility",
                        "rationale": "Upgrade Java",
                        "evidence_ids": ["discovery"],
                        "completion": {"kind": "receipt"},
                    }
                ],
            }
        )


def test_planner_source_objective_survives_resolver_handoff(tmp_path, monkeypatch):
    from refinery_ai.agents.modernization import PlannerDestinationChoices
    from refinery_ai.modernization.resolver import DestinationChoices

    response = PlannerDestinationChoices.model_validate(
        {
            "spring_boot_version": "3.5.16",
            "rationale": "Upgrade platform and source",
            "objectives": [
                {
                    "id": "text-blocks",
                    "category": "source",
                    "rationale": "Simplify strings",
                    "evidence_ids": ["sonarqube"],
                    "completion": {
                        "kind": "finding",
                        "analyzer": "sonarqube",
                        "finding_ids": ["java:S6126"],
                    },
                }
            ],
        }
    )
    from refinery_ai.agents.modernization import LangGraphDestinationPlanner
    from refinery_ai.config import Settings
    from refinery_ai.models import BuildSystem, DiscoverySnapshot
    from refinery_ai.modernization.evidence import ProjectEvidence
    from refinery_ai.modernization.resolver import IntentResolutionRequest
    from refinery_ai.recipes.catalog import RecipeCatalogSession

    def create_agent(model, **kwargs):
        schema = kwargs["response_format"].schema
        invalid = response.model_dump()
        invalid["objectives"][0]["category"] = "compatibility"
        with pytest.raises(ValidationError):
            schema.model_validate(invalid)

        class Agent:
            def invoke(self, inputs, config):
                return {"structured_response": schema.model_validate(response.model_dump())}

        return Agent()

    monkeypatch.setattr("refinery_ai.agents.modernization.create_agent", create_agent)
    monkeypatch.setattr(
        "refinery_ai.agents.modernization._planning_model", lambda *a, **kw: object()
    )
    handoff = LangGraphDestinationPlanner(Settings(), RecipeCatalogSession([])).resolve(
        IntentResolutionRequest(
            evidence=ProjectEvidence(
                snapshot=DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.MAVEN),
                revision="abc",
                build_fingerprint="b",
                source_fingerprint="s",
            ),
            mode="full",
            requested_jdk=21,
            framework_candidates=[],
        )
    )
    assert isinstance(handoff, DestinationChoices)
    assert handoff.spring_boot_version == "3.5.16"
    assert handoff.objectives[0].category == "source"
    assert handoff.objectives[0].completion.finding_ids == ["java:S6126"]


def test_large_analysis_is_not_inlined_and_remains_available(tmp_path, monkeypatch):
    import json

    from refinery_ai.agents.modernization import LangGraphDestinationPlanner
    from refinery_ai.config import Settings
    from refinery_ai.models import BuildSystem, DiscoverySnapshot
    from refinery_ai.modernization.evidence import ProjectEvidence
    from refinery_ai.modernization.models import EvidenceReference
    from refinery_ai.modernization.resolver import IntentResolutionRequest
    from refinery_ai.recipes.catalog import RecipeCatalogSession

    detail = json.dumps(
        {
            "tool": {"metadata": {"advisory": "large advisory " * 100000}},
            "findings": [{"rule": "java:S6126", "message": "Use text blocks"}] * 1000,
        }
    )
    evidence = ProjectEvidence(
        snapshot=DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.MAVEN),
        revision="abc",
        build_fingerprint="b",
        source_fingerprint="s",
        references=[EvidenceReference(id="sonarqube", source="sonarqube", detail=detail)],
        findings={"sonarqube": ["java:S6126"] * 10000},
        vulnerabilities={"example": [{"details": detail}]},
    )
    original = evidence.model_dump_json()
    from refinery_ai.recipes.sources import RecipeSource

    catalog = RecipeCatalogSession(
        [
            RecipeSource(
                recipe="example.Source",
                display_name="Source",
                description="Source recipe",
                repository="example/source",
                file_path="source.yml",
                artifact="org.example:source:1.2.3",
            )
        ]
    )

    def create_agent(model, **kwargs):
        tools = {tool.__name__: tool for tool in kwargs["tools"]}

        class Agent:
            def invoke(self, inputs, config):
                content = inputs["messages"][0]["content"]
                assert len(content) < 20000
                payload = json.loads(content)
                assert payload["evidence"]["findings"]["sonarqube"] == ["java:S6126"]
                assert payload["evidence"]["references"][0]["id"] == "sonarqube"
                recipe = tools["get_recipe"]("example.Source")
                assert recipe["artifact"] == "org.example:source:1.2.3"
                assert "example.Source" in catalog.inspected_recipes
                assert tools["get_recipe"]("unknown") is None
                read = tools["read_evidence"]
                first = read("sonarqube")
                assert "Use text blocks" in first["text"]
                assert first["next_offset"] > 0
                second = read("sonarqube", first["next_offset"])
                assert second["offset"] == first["next_offset"]
                total = len(json.dumps(recipe)) + len(first["text"]) + len(second["text"])
                for _ in range(30):
                    total += len(read("sonarqube")["text"])
                assert total <= 24000
                catalog.inspected_recipes.clear()
                assert "error" in tools["get_recipe"]("example.Source")
                assert "example.Source" not in catalog.inspected_recipes
                assert read("missing")["text"] == ""
                with pytest.raises(ValueError):
                    read("sonarqube", -1)
                return {"structured_response": {"rationale": "Grounded destination"}}

        return Agent()

    monkeypatch.setattr("refinery_ai.agents.modernization.create_agent", create_agent)
    monkeypatch.setattr(
        "refinery_ai.agents.modernization._planning_model", lambda *a, **kw: object()
    )
    LangGraphDestinationPlanner(Settings(), catalog).resolve(
        IntentResolutionRequest(
            evidence=evidence, mode="full", requested_jdk=21, framework_candidates=[]
        )
    )
    assert evidence.model_dump_json() == original


@pytest.mark.parametrize("valid", [True, False])
def test_destination_planner_records_actual_message_usage(tmp_path, monkeypatch, valid):
    from contextlib import nullcontext

    from langchain_core.messages import AIMessage
    from test_modernization_progress import evidence

    from refinery_ai.agents.modernization import LangGraphDestinationPlanner
    from refinery_ai.config import Settings
    from refinery_ai.modernization.resolver import IntentResolutionRequest
    from refinery_ai.monitor.recording import capture_usage
    from refinery_ai.recipes.catalog import RecipeCatalogSession

    class Agent:
        def invoke(self, inputs, config):
            return {
                "messages": [
                    AIMessage(
                        content="",
                        usage_metadata={"input_tokens": 12, "output_tokens": 4, "total_tokens": 16},
                    )
                ],
                "structured_response": {"rationale": "Keep current destination"} if valid else {},
            }

    monkeypatch.setattr("refinery_ai.agents.modernization.create_agent", lambda *a, **kw: Agent())
    monkeypatch.setattr(
        "refinery_ai.agents.modernization._planning_model", lambda *a, **kw: object()
    )
    recorded = []
    with (
        capture_usage(lambda *args: recorded.append(args)),
        nullcontext() if valid else pytest.raises(ValidationError),
    ):
        LangGraphDestinationPlanner(Settings(), RecipeCatalogSession([])).resolve(
            IntentResolutionRequest(
                evidence=evidence(tmp_path),
                mode="full",
                requested_jdk=21,
                framework_candidates=[],
            )
        )
    assert len(recorded) == 1
    assert recorded[0][:2] == (12, 4)
