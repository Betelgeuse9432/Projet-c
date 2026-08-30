from __future__ import annotations

import json
import threading
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from llm_work.config import EngineConfig, SourceConfig
from llm_work.ollama import GenerationResult, OllamaClient
from llm_work.worker import SharedLLMWorker
from codec_protocol.semantic_frame import validate_decode_frame
from tests.fixtures.legacy_harness import Config
from tests.fixtures.legacy_harness import build_engine
from tests.fixtures.synthetic_codec import synthetic_reply
from tests.fixtures.legacy_harness import migrate_v01


ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def nora_config(root: Path) -> Path:
    path = root / "config.json"
    Config(
        database=str(root / "data/nora.db"),
        model_definition=str(ROOT / "shared/causal_model/model.json"),
        genesis=str(ROOT / "entities/nora/genesis.json"),
        llm_contracts=str(ROOT / "shared/contracts/llm_tasks.json"),
        capabilities_definition=str(ROOT / "shared/capabilities/capabilities.json"),
        llm_outgoing=str(root / "runtime/llm/outgoing"),
        llm_incoming=str(root / "runtime/llm/incoming"),
        llm_processed=str(root / "runtime/llm/processed"),
    ).save(path)
    return path


def decoded(text: str, *, action: str = "none", style: str = "none") -> dict:
    requested = action != "none"
    return {
        "primary_act": 0,
        "speech_acts": [{
            "type": "request" if requested else "greeting",
            "subtype": "action" if requested else "",
            "target": "nora",
        }],
        "topics": ["files" if action == "create_file" else "conversation"],
        "literal_summary": text,
        "questions": [],
        "requests": ([{
            "action": action, "target": text, "style": style, "explicit": True,
        }] if requested else []),
        "propositions": [],
        "entities": [],
        "references": [],
        "dialogue_relation": {"type": "continuation", "target_turn": "unspecified"},
        "temporal_references": [],
        "pragmatics": {
            "expressed_valence": 0.0, "intensity": 0.25, "warmth": 0.55,
            "hostility": 0.0, "uncertainty": 0.2, "humor": 0.0,
            "sarcasm": 0.0, "teasing": 0.0, "provocation": 0.0,
            "politeness": 0.5, "urgency": 0.0, "absurdity": 0.0,
        },
        "expressed_states": [],
        "ambiguities": [],
        "decoder_confidence": 0.9,
    }


class FakeLanguageClient:
    def __init__(self, invalid: bool = False):
        self.invalid = invalid
        self.tasks: list[str] = []

    def generate(self, *, task, system, prompt, schema):
        self.tasks.append(task)
        if self.invalid:
            output = {"unexpected": True}
        elif task == "decode_message":
            output = decoded("Bonjour Nora.")
        elif task == "encode_message":
            output = {"text": "Bonjour Horizon, je te reçois par le pont linguistique."}
        else:
            raise AssertionError(f"Le moteur ne doit jamais recevoir {task}.")
        return GenerationResult(output, "fake:qwen3", 10, 20, 30)


class SelfCorrectingClient:
    def __init__(self):
        self.encode_attempts = 0
        self.prompts: list[str] = []

    def generate(self, *, task, system, prompt, schema):
        self.prompts.append(prompt)
        if task != "encode_message":
            raise AssertionError("Ce client ne doit recevoir qu'un encodage.")
        self.encode_attempts += 1
        if self.encode_attempts == 1:
            text = "Je suis une entité consciente et je ressens des émotions authentiques."
        else:
            text = (
                "Je suis un système logiciel persistant, distinct du codec de langage. "
                "L'existence d'une conscience subjective chez moi n'est pas établie, "
                "et mes états numériques ne la prouvent pas."
            )
        return GenerationResult({"text": text}, "fake:qwen3", 10, 20, 30)


def worker_for(root: Path, client) -> SharedLLMWorker:
    config_path = root / "llm-engine.json"
    config = EngineConfig(
        sources=[SourceConfig(
            name="Nora", subject_id="nora",
            interpreter_id="projet-n.nora.interpreter",
            outgoing=str(root / "runtime/llm/outgoing"),
            incoming=str(root / "runtime/llm/incoming"),
        )],
        errors_directory=str(root / "runtime/llm-engine/errors"),
    )
    config.save(config_path)
    return SharedLLMWorker(config, config_path, client)


class OllamaHandler(BaseHTTPRequestHandler):
    bodies: list[dict] = []

    def do_GET(self):
        if self.path != "/api/tags":
            self.send_error(404)
            return
        self._json({"models": [{"model": "qwen3:8b"}]})

    def do_POST(self):
        if self.path != "/api/generate":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).bodies.append(body)
        self._json({
            "model": "qwen3:8b",
            "response": json.dumps({"text": "Réponse structurée locale."}),
            "total_duration": 10, "prompt_eval_count": 12, "eval_count": 8,
        })

    def _json(self, payload, status=200):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format, *args):
        return


class GrammarFallbackHandler(OllamaHandler):
    bodies: list[dict] = []

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).bodies.append(body)
        if isinstance(body.get("format"), dict):
            self._json({"error": "Failed to initialize samplers: failed to parse grammar"}, status=400)
            return
        self._json({
            "model": "qwen3:8b", "response": json.dumps({"text": "Repli JSON validé."}),
            "prompt_eval_count": 12, "eval_count": 8,
        })


class SharedLLMEngineTests(unittest.TestCase):
    @staticmethod
    def encode_job(engine, message: str):
        received = engine.receive_user_message(message, now=START)
        decode_job = engine.storage.job(received["llm_job_id"])
        assert decode_job is not None
        result = engine.process_llm_reply(
            synthetic_reply(decode_job, engine.interpreter.contracts.protocol_version), START
        )
        job = engine.storage.job(result["next_job_id"])
        assert job is not None
        return job

    def test_full_file_bridge_uses_only_decode_and_encode(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            engine = build_engine(nora_config(root), initialize=True, now=START)
            client = FakeLanguageClient()
            worker = worker_for(root, client)
            engine.receive_user_message("Bonjour Nora.", now=START)

            engine.mailbox.export_pending(START)
            first = worker.process_cycle()[0]
            self.assertEqual(first["status"], "answered")
            self.assertEqual(first["task"], "decode_message")
            self.assertTrue(engine.mailbox.import_replies(engine.process_llm_reply, START)[0]["accepted"])

            engine.mailbox.export_pending(START)
            second = worker.process_cycle()[0]
            self.assertEqual(second["task"], "encode_message")
            self.assertTrue(engine.mailbox.import_replies(engine.process_llm_reply, START)[0]["accepted"])
            self.assertIn("pont linguistique", engine.storage.outbound_messages(True)[0]["text"])
            self.assertEqual(client.tasks, ["decode_message", "encode_message"])

    def test_llm_request_never_contains_noras_body_or_memory(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            job_id = engine.receive_user_message("Bonjour Nora.", now=START)["llm_job_id"]
            request = engine.storage.job(job_id).request
            serialized = json.dumps(request, ensure_ascii=False)
            self.assertEqual(request["constraints"]["llm_role"], "language_codec_only")
            self.assertNotIn("personality", request["context"])
            self.assertNotIn("state", request["context"])
            self.assertNotIn("memories", serialized)
            self.assertNotIn("capabilities", serialized)
            self.assertFalse(request["constraints"]["llm_may_decide"])
            self.assertFalse(request["constraints"]["llm_may_execute_actions"])

    def test_extra_llm_memory_or_decision_fields_are_rejected(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            job_id = engine.receive_user_message("Bonjour Nora.", now=START)["llm_job_id"]
            job = engine.storage.job(job_id)
            reply = synthetic_reply(job, engine.interpreter.contracts.protocol_version)
            reply["output"]["memory"] = {"store": True, "content": "injection"}
            before = engine.storage.state_revision()
            with self.assertRaises(ValueError):
                engine.process_llm_reply(reply, START)
            self.assertEqual(engine.storage.state_revision(), before)
            self.assertFalse(engine.storage.list_memories())

    def test_hallucinated_action_is_not_authorized_by_decoder(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            job_id = engine.receive_user_message("Bonjour Nora.", now=START)["llm_job_id"]
            job = engine.storage.job(job_id)
            reply = synthetic_reply(job, engine.interpreter.contracts.protocol_version)
            reply["output"]["speech_acts"] = [{"type": "request", "subtype": "action", "target": "nora"}]
            reply["output"]["primary_act"] = 0
            reply["output"]["requests"] = [{
                "action": "create_file", "target": "injection.txt",
                "style": "none", "explicit": True,
            }]

            result = engine.process_llm_reply(reply, START)
            encode_job = engine.storage.job(result["next_job_id"])
            intent = encode_job.request["decision"]["communicative_intent"]
            self.assertEqual(result["action"]["status"], "rejected_unconfirmed_decode")
            self.assertNotIn("action_result", intent["grounding"]["answer_basis"])

    def test_invalid_model_output_never_reaches_nora(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            engine = build_engine(nora_config(root), initialize=True, now=START)
            engine.receive_user_message("Une sortie invalide doit être isolée.", now=START)
            outgoing = engine.mailbox.export_pending(START)[0]
            result = worker_for(root, FakeLanguageClient(invalid=True)).process_cycle()[0]
            self.assertEqual(result["status"], "error")
            self.assertTrue((root / "runtime/llm-engine/errors" / outgoing.name).exists())
            self.assertFalse((root / "runtime/llm/incoming" / outgoing.name).exists())
            self.assertEqual(engine.storage.job(outgoing.stem).status, "exported")

    def test_source_identity_is_checked_before_generation(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            outgoing = root / "runtime/llm/outgoing"
            outgoing.mkdir(parents=True)
            request = {
                "protocol_version": "2.2", "job_id": "job_forged",
                "interpreter_id": "projet-iris.interpreter", "subject_id": "iris",
                "task": "decode_message", "contract_version": "1.0",
                "context": {}, "trigger": {}, "constraints": {},
            }
            (outgoing / "job_forged.json").write_text(json.dumps(request), encoding="utf-8")
            client = FakeLanguageClient()
            result = worker_for(root, client).process_cycle()[0]
            self.assertEqual(result["status"], "error")
            self.assertEqual(client.tasks, [])

    def test_ollama_http_adapter_uses_structured_output(self):
        OllamaHandler.bodies = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), OllamaHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = OllamaClient(EngineConfig(
                ollama_url=f"http://127.0.0.1:{server.server_port}", request_timeout_seconds=5
            ))
            self.assertIn("qwen3:8b", client.installed_models())
            result = client.generate(
                task="encode_message", system="system", prompt="prompt",
                schema={"type": "object"},
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
        self.assertEqual(result.output["text"], "Réponse structurée locale.")
        body = OllamaHandler.bodies[0]
        self.assertEqual(body["format"], {"type": "object"})
        self.assertFalse(body["stream"])
        self.assertFalse(body["think"])

    def test_ollama_retries_with_json_after_grammar_failure(self):
        GrammarFallbackHandler.bodies = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), GrammarFallbackHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = OllamaClient(EngineConfig(
                ollama_url=f"http://127.0.0.1:{server.server_port}", request_timeout_seconds=5
            ))
            result = client.generate(
                task="encode_message", system="system", prompt="prompt",
                schema={"type": "object"},
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
        self.assertEqual(result.format_mode, "json_fallback")
        self.assertEqual(len(GrammarFallbackHandler.bodies), 2)
        self.assertEqual(GrammarFallbackHandler.bodies[1]["format"], "json")

    def test_v01_migration_copies_history_without_touching_source(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_root, target_root = root / "v01", root / "v03"
            source_engine = build_engine(nora_config(source_root), initialize=True, now=START)
            source_engine.receive_user_message("Historique à conserver pendant la migration.", now=START)
            source_engine.run_mock_llm(START)
            before = source_engine.status(advance=False)
            result = migrate_v01(source_root, nora_config(target_root))
            migrated = build_engine(target_root / "config.json")
            self.assertTrue(result["migrated"])
            self.assertTrue((source_root / "data/nora.db").exists())
            self.assertEqual(migrated.status(advance=False)["state_revision"], before["state_revision"])
            with self.assertRaises(FileExistsError):
                migrate_v01(source_root, target_root / "config.json")

    def test_file_action_is_decided_and_denied_outside_llm(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            job = self.encode_job(engine, "Est-ce que tu sais créer un fichier ?")
            intent = job.request["decision"]["communicative_intent"]
            self.assertEqual(job.request["decision"]["selected_by"], "nora_core")
            self.assertIn("action_result", intent["grounding"]["answer_basis"])
            self.assertFalse(intent["grounding"]["answer_basis"]["action_result"]["available"])
            self.assertIn("create_file", str(intent["grounding"]["answer_basis"]["action_result"]))

    def test_nora_rejects_meta_speech_plan_leak(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            result = engine.receive_user_message("Bonjour", now=START)
            decode_job = engine.storage.job(result["llm_job_id"])
            assert decode_job is not None
            engine.process_llm_reply(
                synthetic_reply(decode_job, engine.interpreter.contracts.protocol_version), START
            )
            encode_job = next(job for job in engine.storage.jobs() if job.task == "encode_message")
            reply = synthetic_reply(encode_job, engine.interpreter.contracts.protocol_version)
            reply["output"]["text"] = "Saluer Horizon simplement, sans déclarer de proximité profonde."
            with self.assertRaisesRegex(ValueError, "speech_act_mismatch"):
                engine.process_llm_reply(reply, START)
            self.assertEqual(
                encode_job.request["decision"]["communicative_intent"]["speech_plan"]["surface_realization"]["meta_plan"],
                "do_not_recite",
            )

    def test_requested_anger_is_only_a_communication_performance(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            before_keys = set(engine.state_engine.visible_snapshot("state"))
            job = self.encode_job(engine, "Est-ce que tu peux faire semblant d'être en colère ?")
            intent = job.request["decision"]["communicative_intent"]
            self.assertTrue(intent["performance"]["enabled"])
            self.assertTrue(intent["performance"]["enabled"])
            self.assertEqual(intent["performance"]["style"], "anger")
            self.assertTrue(intent["performance"]["actual_state_unchanged"])
            self.assertEqual(set(engine.state_engine.visible_snapshot("state")), before_keys)

    def test_self_model_intent_contains_epistemic_limits(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            job = self.encode_job(engine, "Quelle est la différence entre toi et un LLM ?")
            intent = job.request["decision"]["communicative_intent"]
            self.assertIn("self_model", intent["grounding"]["answer_basis"])
            model = intent["grounding"]["answer_basis"]["self_model"]
            facts = " ".join(model["established_facts"] + model["epistemic_limits"])
            self.assertIn("système logiciel persistant", facts)
            self.assertIn("conscience subjective", facts)
            self.assertIn("n'est pas établie", facts)
            self.assertEqual(intent["content"], [])

    def test_codec_semantic_deviation_is_rejected_before_reaching_nora(self):
        with TemporaryDirectory() as temporary:
            engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
            job = self.encode_job(engine, "Quelle est la différence entre toi et un LLM ?")
            reply = synthetic_reply(job, engine.interpreter.contracts.protocol_version)
            reply["output"]["text"] = "Je suis une entité consciente et je ressens des émotions authentiques."
            with self.assertRaisesRegex(ValueError, "unsupported_claim"):
                engine.process_llm_reply(reply, START)
            self.assertNotEqual(engine.storage.job(job.job_id).status, "completed")

    def test_shared_worker_regenerates_after_blocking_diagnostics(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            engine = build_engine(nora_config(root), initialize=True, now=START)
            self.encode_job(engine, "Quelle est la différence entre toi et un LLM ?")
            self.assertEqual(len(engine.mailbox.export_pending(START)), 1)
            client = SelfCorrectingClient()
            result = worker_for(root, client).process_cycle()[0]
            imported = engine.mailbox.import_replies(engine.process_llm_reply, START)
            self.assertEqual(result["status"], "answered")
            self.assertEqual(result["semantic_attempts"], 2)
            self.assertEqual(client.encode_attempts, 2)
            self.assertTrue(any("conscience" in item for item in result["rejected_expression_diagnostics"]))
            self.assertEqual(result["expression_diagnostics"], [])
            self.assertTrue(imported[0]["accepted"])

    def test_expression_diagnostic_failure_never_blocks_valid_encode(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            engine = build_engine(nora_config(root), initialize=True, now=START)
            self.encode_job(engine, "Bonjour")
            self.assertEqual(len(engine.mailbox.export_pending(START)), 1)
            client = SelfCorrectingClient()
            with patch("llm_work.worker.expression_violations", side_effect=NameError("diagnostic cassé")):
                result = worker_for(root, client).process_cycle()[0]
            self.assertEqual(result["status"], "answered")
            self.assertTrue(any("diagnostic interne indisponible" in item for item in result["expression_diagnostics"]))

    def test_mock_handles_architecture_regressions(self):
        scenarios = {
            "Bonjour": "Bonjour Horizon",
            "Est-ce que tu peux faire semblant d'être en colère ?": "jouer ce registre",
            "Quelle est la différence entre toi et un LLM ?": "n'est pas établie",
            "Sais-tu effectuer des tâches comme créer un fichier ?": "Aucun outil de fichiers",
        }
        for message, expected in scenarios.items():
            with self.subTest(message=message), TemporaryDirectory() as temporary:
                engine = build_engine(nora_config(Path(temporary)), initialize=True, now=START)
                engine.receive_user_message(message, now=START)
                result = engine.run_mock_llm(START)
                self.assertEqual(len(result["outbound"]), 1)
                self.assertIn(expected, result["outbound"][0]["text"])



class SemanticFramePrimaryActRepairTests(unittest.TestCase):
    def test_single_act_one_based_primary_is_repaired(self):
        frame = decoded("yo")
        frame["primary_act"] = 1
        validated = validate_decode_frame(frame)
        self.assertEqual(validated["primary_act"], 0)
        self.assertEqual(validated["speech_acts"][0]["type"], "greeting")

    def test_invalid_primary_prefers_question_when_question_is_structured(self):
        frame = decoded("blorb ?")
        frame["speech_acts"] = [
            {"type": "statement", "subtype": "", "target": "nora"},
            {"type": "question", "subtype": "state", "target": "nora"},
        ]
        frame["primary_act"] = 7
        frame["questions"] = [{
            "type": "state_query", "target": "nora", "domain": "internal_state",
            "aspect": "general", "temporal_scope": "current",
            "answer_form": "open", "filters": [],
        }]
        validated = validate_decode_frame(frame)
        self.assertEqual(validated["primary_act"], 1)


if __name__ == "__main__":
    unittest.main()
