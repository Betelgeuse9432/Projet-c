from __future__ import annotations

from causal_motor.llm_instruction import build_llm_instruction
from codec_protocol.poste import request_from_job
from codec_protocol.version import PROTOCOL_VERSION
from llm_work.config import EngineConfig, SourceConfig
from llm_work.ollama import GenerationResult
from llm_work.poste_processor import PosteCodecProcessor


class RecordingClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def generate(self, *, task, system, prompt, schema, temperature):
        self.calls.append({
            "task": task,
            "system": system,
            "prompt": prompt,
            "schema": schema,
            "temperature": temperature,
        })
        return GenerationResult(
            output={"text": "Réponse exécutée telle que demandée."},
            model="fake:qwen3",
            total_duration=1,
            prompt_tokens=2,
            output_tokens=3,
        )


def _config() -> EngineConfig:
    return EngineConfig(sources=[SourceConfig(
        name="Nora",
        subject_id="nora",
        interpreter_id="project-c.nora.interpreter",
        outgoing="unused/outgoing",
        incoming="unused/incoming",
    )])


def _intent() -> dict:
    return {
        "authority": "causal_core",
        "decision_origin": "external_stimulus",
        "recipient": "horizon",
        "selected_intention": {"kind": "communicate", "utility": 0.9},
        "intent_vector": {"communicate": 0.9, "answer": 0.8},
        "parametric_intent": {},
        "semantic_focus": ["current_state"],
        "speech_plan": {
            "act": "answer",
            "response_relation": "response_to_external_stimulus",
            "length": "short",
        },
        "communicative_payload": {
            "version": "2.0",
            "speech_act": "answer",
            "topic": "current_state",
            "recipient": "horizon",
            "selected_sources": ["current_state"],
            "content_goals": [{"source": "current_state", "basis_key": "current_state", "priority": 1.0}],
            "response_targets": {},
            "relation_to_previous_turn": "new_turn",
            "required_novelty": 0.0,
            "constraints": {"preserve_causal_meaning": True},
        },
        "grounding": {
            "answer_basis": {
                "current_state": {
                    "mood": "neutral",
                    "tension": "moderate",
                    "engagement": "high",
                },
                "current_stimulus": {
                    "literal_summary": "Comment vas-tu ?",
                    "questions": [{
                        "type": "state_query",
                        "target": "nora",
                        "domain": "internal_state",
                        "aspect": "overall_state",
                        "answer_form": "description",
                    }],
                },
            }
        },
        "validation": {},
        "style": {},
    }


def _encode_job() -> dict:
    request = {
        "protocol_version": PROTOCOL_VERSION,
        "job_id": "job_test",
        "interpreter_id": "project-c.nora.interpreter",
        "subject_id": "nora",
        "task": "encode_message",
        "contract_version": "2.4",
        "causal_seq": 4,
        "trigger": {"source_message_id": "msg_source"},
        "decision": {"communicative_intent": _intent()},
        "constraints": {"llm_role": "execution_only"},
    }
    request["llm_instruction"] = build_llm_instruction(request)
    return request


def _transported_job() -> dict:
    return request_from_job(_encode_job(), causal_seq=4)


def test_causal_motor_authors_the_language_instruction_and_selects_schema_contract():
    request = _encode_job()
    instruction = request["llm_instruction"]

    assert instruction["schema_name"] == "encode_message"
    assert instruction["temperature"] == 0.55
    assert "causal_frame" in instruction["prompt"]
    assert "current_state" in instruction["prompt"]
    assert "Comment vas-tu ?" in instruction["prompt"]


def test_la_poste_expands_motor_schema_choice_before_llm_work():
    request = _transported_job()
    instruction = request["llm_instruction"]

    assert "schema_name" not in instruction
    assert instruction["schema"]["required"] == ["text"]
    assert instruction["temperature"] == 0.55


def test_llm_work_executes_exact_motor_instruction_without_rewriting_or_parameter_choice():
    client = RecordingClient()
    processor = PosteCodecProcessor(_config(), client)
    request = _transported_job()
    instruction = request["llm_instruction"]

    processed = processor.process(request)

    assert len(client.calls) == 1
    assert client.calls[0]["system"] == instruction["system"]
    assert client.calls[0]["prompt"] == instruction["prompt"]
    assert client.calls[0]["schema"] == instruction["schema"]
    assert client.calls[0]["task"] == "encode_message"
    assert client.calls[0]["temperature"] == instruction["temperature"] == 0.55
    assert processed.reply["output"] == {"text": "Réponse exécutée telle que demandée."}
    assert processed.log["instruction_owner"] == "causal_motor"
    assert processed.log["temperature"] == 0.55


def test_llm_work_rejects_a_job_without_motor_authored_instruction():
    processor = PosteCodecProcessor(_config(), RecordingClient())
    request = _transported_job()
    request.pop("llm_instruction")

    try:
        processor.process(request)
    except ValueError as error:
        assert "llm_instruction" in str(error)
    else:
        raise AssertionError("llm_work a accepté un job sans instruction du moteur causal.")


def test_motor_instruction_explains_translation_but_does_not_override_noras_decision():
    prompt = _encode_job()["llm_instruction"]["prompt"].casefold()

    assert "réalise exactement cette intention" in prompt
    assert "une répétition, une citation, un écho" in prompt
    assert "ne recopie jamais" not in prompt
    assert "répétition interdite" not in prompt
    assert not hasattr(PosteCodecProcessor, "_causal_blocking_violations")
