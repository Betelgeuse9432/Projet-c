from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timezone, timedelta

from codec_protocol.poste import causal_frame_from_intent
from tests.fixtures.legacy_harness import Config, build_engine
from tests.fixtures.synthetic_codec import synthetic_reply

ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class V060StateTests(unittest.TestCase):
    def make_engine(self):
        tmp = TemporaryDirectory()
        root = Path(tmp.name)
        config = root / 'config.json'
        Config(
            database=str(root/'nora.db'), model_definition=str(ROOT/'shared/causal_model/model.json'),
            genesis=str(ROOT/'entities/nora/genesis.json'), llm_contracts=str(ROOT/'shared/contracts/llm_tasks.json'),
            capabilities_definition=str(ROOT/'shared/capabilities/capabilities.json'),
            llm_outgoing=str(root/'out'), llm_incoming=str(root/'in'), llm_processed=str(root/'done'),
        ).save(config)
        return tmp, build_engine(config, initialize=True, now=START)

    def test_state_response_changes_new_variables(self):
        tmp, engine = self.make_engine()
        try:
            before = engine.state_engine.visible_snapshot('state')
            received = engine.receive_user_message('caca', now=START)
            job = engine.storage.job(received['llm_job_id']); assert job
            reply = synthetic_reply(job, engine.interpreter.contracts.protocol_version)
            reply['output']['pragmatics']['absurdity'] = 0.95
            reply['output']['pragmatics']['humor'] = 0.80
            reply['output']['speech_acts'] = [{"type":"social_reaction","subtype":"absurd_reaction","target":"recent_context","strength":1.0,"confidence":0.95}]
            reply['output']['primary_act'] = 0
            processed = engine.process_llm_reply(reply, START)
            after = engine.state_engine.visible_snapshot('state')
            self.assertGreater(after['amusement'], before['amusement'])
            self.assertGreater(after['playfulness_activation'], before['playfulness_activation'])
            self.assertIn('state_impulses', processed)
        finally:
            tmp.cleanup()

    def test_repeated_semantic_stimulus_reduces_amusement_and_increases_saturation(self):
        tmp, engine = self.make_engine()
        try:
            amusement_deltas=[]
            for i, text in enumerate(['caca','pipi','prout']):
                now=START+timedelta(seconds=i+1)
                received=engine.receive_user_message(text, now=now)
                job=engine.storage.job(received['llm_job_id']); assert job
                reply=synthetic_reply(job, engine.interpreter.contracts.protocol_version)
                reply['output']['pragmatics']['absurdity']=0.95
                reply['output']['pragmatics']['humor']=0.8
                reply['output']['speech_acts']=[{"type":"social_reaction","subtype":"absurd_reaction","target":"recent_context","strength":1.0,"confidence":0.95}]
                reply['output']['primary_act']=0
                result=engine.process_llm_reply(reply, now)
                amusement_deltas.append(result['state_impulses']['amusement'])
                next_job = engine.storage.job(result['next_job_id']); assert next_job
                encoded = engine.process_llm_reply(
                    synthetic_reply(next_job, engine.interpreter.contracts.protocol_version),
                    now,
                )
                self_job = engine.storage.job(encoded['self_perception_job_id']); assert self_job
                engine.process_llm_reply(
                    synthetic_reply(self_job, engine.interpreter.contracts.protocol_version),
                    now,
                )
            state=engine.state_engine.visible_snapshot('state')
            self.assertLess(amusement_deltas[-1], amusement_deltas[0])
            self.assertGreater(state['repetition_saturation'], 0.06)
        finally:
            tmp.cleanup()

    def test_expression_projection_hides_raw_affect_from_transported_causal_frame(self):
        tmp, engine = self.make_engine()
        try:
            received=engine.receive_user_message('bonjour', now=START)
            job=engine.storage.job(received['llm_job_id']); assert job
            processed=engine.process_llm_reply(synthetic_reply(job, engine.interpreter.contracts.protocol_version), START)
            encode=engine.storage.job(processed['next_job_id']); assert encode
            intent = encode.request['decision']['communicative_intent']
            frame = causal_frame_from_intent(intent)
            style = frame['style']
            serialized = str(style)
            self.assertNotIn('actual_affect', serialized)
            self.assertNotIn('behavioral_tendencies', serialized)
            self.assertTrue(style)
            self.assertNotIn('context', encode.request)
        finally:
            tmp.cleanup()


if __name__ == '__main__':
    unittest.main()
