from __future__ import annotations
import hashlib, json, os, sqlite3, types
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from causal_motor.codec_adapter import CodecAdapter
from causal_motor.codec_contracts import ContractRegistry
from causal_motor.definitions import ModelDefinition, load_json
from causal_motor.dynamics import StateEngine
from causal_motor.engine import CausalEngine
from causal_motor.entity_config import CausalTiming, EntityConfig
from causal_motor.models import InboundMessage, parse_time, utc_now
from causal_motor.storage import Storage
from la_poste import Channel, MessageEnvelope, MessageRouter
from project_runtime.codec_bridge import CodecBridge
from .synthetic_codec import synthetic_reply


@dataclass(slots=True)
class Config:
    subject_id: str = "nora"
    display_name: str = "Nora"
    interpreter_id: str = "projet-n.nora.interpreter"
    human_id: str = "horizon"
    router_database: str = "data/router.db"
    database: str = "data/nora.db"
    model_definition: str = "definitions/model.json"
    genesis: str = "genesis/nora.json"
    llm_contracts: str = "contracts/llm_tasks.json"
    capabilities_definition: str = "definitions/capabilities.json"
    llm_outgoing: str = "runtime/llm/{subject_id}/outgoing"
    llm_incoming: str = "runtime/llm/{subject_id}/incoming"
    llm_processed: str = "runtime/llm/{subject_id}/processed"
    tick_seconds: int = 30
    consolidation_interval_seconds: int = 86400
    integration_step_minutes: float = 15.0
    maximum_elapsed_hours: float = 8760.0
    initiative_cooldown_seconds: int = 1800
    action_threshold: float = 0.50
    expectation_default_min_seconds: int = 300
    expectation_default_max_seconds: int = 21600
    snapshot_memory_limit: int = 8
    dialogue_context_limit: int = 8
    history_recall_limit: int = 16

    @classmethod
    def load(cls,path:Path,*,allow_missing:bool=False):
        if not path.exists():
            if allow_missing:return cls()
            raise FileNotFoundError(path)
        raw=json.loads(path.read_text(encoding='utf-8'))
        extra=set(raw)-set(cls.__dataclass_fields__)
        if extra: raise ValueError(f"Clés inconnues dans la configuration d'agent : {sorted(extra)}")
        obj=cls(**raw); obj.validate(path); return obj
    def save(self,path:Path):
        path.parent.mkdir(parents=True,exist_ok=True); path.write_text(json.dumps(asdict(self),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    @staticmethod
    def _resolve(config_path:Path,value:str)->Path:
        p=Path(value); return p if p.is_absolute() else config_path.parent/p
    def _instance_value(self,value:str)->str:return value.format(subject_id=self.subject_id)
    def database_path(self,p):return self._resolve(p,self.database)
    def model_path(self,p):return self._resolve(p,self.model_definition)
    def genesis_path(self,p):return self._resolve(p,self.genesis)
    def contracts_path(self,p):return self._resolve(p,self.llm_contracts)
    def capabilities_path(self,p):return self._resolve(p,self.capabilities_definition)
    def router_database_path(self,p):return self._resolve(p,self.router_database)
    def outgoing_path(self,p):return self._resolve(p,self._instance_value(self.llm_outgoing))
    def incoming_path(self,p):return self._resolve(p,self._instance_value(self.llm_incoming))
    def processed_path(self,p):return self._resolve(p,self._instance_value(self.llm_processed))
    def validate(self,config_path:Path|None=None):
        if not self.subject_id.strip(): raise ValueError('subject_id ne peut pas être vide.')
        if not self.display_name.strip(): raise ValueError('display_name ne peut pas être vide.')
        if not self.interpreter_id.strip(): raise ValueError('interpreter_id ne peut pas être vide.')
        if not self.human_id.strip(): raise ValueError('human_id ne peut pas être vide.')
        if self.subject_id==self.human_id: raise ValueError('subject_id et human_id doivent être distincts.')
        if self.tick_seconds<1: raise ValueError('tick_seconds doit être positif.')
        if self.consolidation_interval_seconds<60: raise ValueError('consolidation_interval_seconds doit valoir au moins 60.')
        if not 0<self.integration_step_minutes<=60: raise ValueError('integration_step_minutes doit être dans ]0, 60].')
        if self.maximum_elapsed_hours<=0: raise ValueError('maximum_elapsed_hours doit être strictement positif.')
        if self.initiative_cooldown_seconds<0: raise ValueError('initiative_cooldown_seconds doit être positif ou nul.')
        if not 0<=self.action_threshold<=1: raise ValueError('action_threshold doit être dans [0, 1].')
        if self.expectation_default_min_seconds<0: raise ValueError('expectation_default_min_seconds doit être positif ou nul.')
        if self.expectation_default_max_seconds<=self.expectation_default_min_seconds: raise ValueError("La durée maximale d'attente doit dépasser la durée minimale.")
        if self.snapshot_memory_limit<0: raise ValueError('snapshot_memory_limit doit être positif ou nul.')
        if self.dialogue_context_limit<0: raise ValueError('dialogue_context_limit doit être positif ou nul.')
        if self.history_recall_limit<1: raise ValueError('history_recall_limit doit être strictement positif.')
        if config_path is not None:
            ps=[self.outgoing_path(config_path).resolve(),self.incoming_path(config_path).resolve(),self.processed_path(config_path).resolve()]
            if len(set(ps))!=3:raise ValueError("Les trois mailboxes LLM d'une instance doivent être physiquement distinctes.")


def _entity_config(cfg:Config)->EntityConfig:
    return EntityConfig('1.0',cfg.subject_id,cfg.display_name,cfg.human_id,cfg.interpreter_id,cfg.genesis,cfg.database,
        CausalTiming(cfg.tick_seconds,cfg.consolidation_interval_seconds,cfg.integration_step_minutes,cfg.maximum_elapsed_hours,cfg.initiative_cooldown_seconds,cfg.action_threshold,cfg.expectation_default_min_seconds,cfg.expectation_default_max_seconds,cfg.snapshot_memory_limit,cfg.dialogue_context_limit,cfg.history_recall_limit))


def _to_inbound(envelope:MessageEnvelope)->InboundMessage:
    return InboundMessage(message_id=envelope.message_id,channel_id=envelope.channel_id,sender_id=envelope.sender_id,
        recipient_ids=envelope.recipient_ids,visibility=envelope.visibility,content=envelope.content,normalized_content=envelope.normalized_content,
        created_at=envelope.created_at,reply_to=envelope.reply_to,thread_id=envelope.thread_id,hop_count=envelope.hop_count,envelope_record=envelope.to_dict())


def build_engine(config_path:Path,*,initialize:bool=False,now:datetime|None=None)->CausalEngine:
    cfg=Config.load(config_path); cfg.validate(config_path); ecfg=_entity_config(cfg)
    model=ModelDefinition.load(cfg.model_path(config_path)); storage=Storage(cfg.database_path(config_path),default_private_channel=f'private:{cfg.human_id}:{cfg.subject_id}')
    genesis=load_json(cfg.genesis_path(config_path)); genesis_hash=hashlib.sha256(Storage._json(genesis).encode('utf-8')).hexdigest(); current=now or utc_now()
    def prev(version:str):
        h=cfg.model_path(config_path).parent/'history'/f'model-{version}.json'
        if not h.exists(): raise ValueError(f'Migration explicite requise : définition historique absente pour le modèle {version}.')
        return ModelDefinition.load(h)
    if initialize:
        try: storage.bootstrap(model,genesis,current)
        except ValueError as error:
            if 'modèle a changé après la genèse' not in str(error): raise
            storage.migrate_additive_model(model,genesis,current,allowed_from={'0.1.0'},previous_model=prev(storage.metadata('model_version')))
    else:
        storage.validate_instance_identity(subject_id=cfg.subject_id,model_id=model.model_id,genesis_subject_id=str(genesis.get('subject_id','')),genesis_hash=genesis_hash)
        fp=storage.metadata('model_fingerprint')
        if fp!=model.fingerprint:
            if fp==model.legacy_fingerprint:
                with storage.transaction(): storage.set_metadata('model_fingerprint',model.fingerprint)
            else: storage.migrate_additive_model(model,genesis,current,allowed_from={'0.1.0'},previous_model=prev(storage.metadata('model_version')))
    storage.validate_instance_identity(subject_id=cfg.subject_id,model_id=model.model_id,genesis_subject_id=str(genesis.get('subject_id','')),genesis_hash=genesis_hash)
    state=StateEngine(storage,model,integration_step_minutes=cfg.integration_step_minutes,maximum_elapsed_hours=cfg.maximum_elapsed_hours)
    contracts=ContractRegistry(cfg.contracts_path(config_path)); caps=load_json(cfg.capabilities_path(config_path)); adapter=CodecAdapter(ecfg,storage,state,contracts)
    engine=CausalEngine(ecfg,model,storage,state,adapter,caps)
    router=MessageRouter(cfg.router_database_path(config_path)); bridge=CodecBridge(storage,cfg.outgoing_path(config_path).parent)
    engine.router=router; engine.mailbox=bridge
    core_receive=engine.receive_message
    def receive_message(self,envelope:MessageEnvelope,*,now:datetime|None=None):
        if self.config.subject_id not in envelope.recipient_ids: raise PermissionError(f'Le message {envelope.message_id} n’est pas destiné à {self.config.subject_id}.')
        if not self.router.verify_delivery(envelope,self.config.subject_id): raise PermissionError('Enveloppe refusée : preuve de routage absente ou invalide.')
        return core_receive(_to_inbound(envelope),now=now)
    engine.receive_message=types.MethodType(receive_message,engine)
    def receive_user_message(self,text:str,*,actor_id:str|None=None,now:datetime|None=None):
        at=now or utc_now(); actor=actor_id or self.config.human_id; cid=f'private:{actor}:{self.config.subject_id}'
        self.router.register_channel(Channel(cid,'private','private',(actor,self.config.subject_id)),at)
        env=self.router.publish(sender_id=actor,channel_id=cid,content=text,at=at,reset_hops=True)
        result=self.receive_message(env,now=at); self.router.mark_delivery(env.message_id,self.config.subject_id,status='delivered',at=at,result=result); return result
    engine.receive_user_message=types.MethodType(receive_user_message,engine)
    engine.process_llm_reply=engine.process_codec_reply
    def run_mock_llm(self,now:datetime|None=None,max_rounds:int=8):
        at=now or utc_now(); rounds=[]
        for _ in range(max_rounds):
            exported=self.mailbox.export_pending(at); jobs=self.storage.jobs(('exported',))
            if not exported and not jobs: break
            generated=[]
            for job in jobs:
                self.mailbox.write_reply_for_test(synthetic_reply(job,self.interpreter.contracts.protocol_version)); generated.append(job.job_id)
            imported=self.mailbox.import_replies(self.process_codec_reply,at); rounds.append({'exported':[p.name for p in exported],'generated':generated,'imported':imported})
        return {'rounds':rounds,'outbound':self.storage.outbound_messages(undelivered_only=True)}
    engine.run_mock_llm=types.MethodType(run_mock_llm,engine)
    return engine

NEngine=CausalEngine

class LegacyScheduler:
    def __init__(self,router):self.router=router;self.agents={}
    def register_agent(self,e):self.agents[e.config.subject_id]=e
    def dispatch(self,envelope,at):
        out=[]; pending=set(self.router.pending_recipients(envelope.message_id))
        for rid in envelope.recipient_ids:
            e=self.agents.get(rid)
            if e is None or rid not in pending:continue
            if not self.router.verify_delivery(envelope,rid):raise PermissionError(f'Routage refusé vers {rid}.')
            try:
                r=e.receive_message(envelope,now=at);self.router.mark_delivery(envelope.message_id,rid,status='delivered',at=at,result=r);out.append({'recipient_id':rid,'status':'delivered',**r})
            except Exception as error:
                self.router.mark_delivery(envelope.message_id,rid,status='failed',at=at,error=str(error));out.append({'recipient_id':rid,'status':'failed','error':str(error)})
        return out

class ProjectNRuntime:
    def __init__(self,router:MessageRouter,*,human_id='horizon',authoritative_registry=False,project_path=None):
        self.router=router;self.human_id=human_id;self.authoritative_registry=authoritative_registry;self.project_path=project_path;self.scheduler=LegacyScheduler(router);self._last_tick_monotonic={}
    @property
    def agents(self):return self.scheduler.agents
    def register_agent(self,e):
        if e.config.human_id!=self.human_id:raise ValueError('Tous les agents d’un runtime doivent partager le même human_id.')
        e.router=self.router
        new={e.mailbox.outgoing.resolve(),e.mailbox.incoming.resolve(),e.mailbox.processed.resolve()}
        for o in self.agents.values():
            if new&{o.mailbox.outgoing.resolve(),o.mailbox.incoming.resolve(),o.mailbox.processed.resolve()}:raise ValueError('Collision de mailbox')
        self.scheduler.register_agent(e)
    def ensure_default_channels(self,at=None):
        at=at or utc_now()
        for aid in sorted(self.agents):self.router.register_channel(Channel(f'private:{self.human_id}:{aid}','private','private',(self.human_id,aid)),at)
        self.router.register_channel(Channel('community:main','community','community',tuple([self.human_id,*sorted(self.agents)])),at,replace_members=self.authoritative_registry)
    def publish_human(self,text,*,channel_id,now=None,reply_to=None):
        at=now or utc_now();ch=self.router.channel(channel_id);inactive=[m for m in ch.members if m!=self.human_id and m not in self.agents]
        if inactive:raise PermissionError('Canal inactif')
        env=self.router.publish(sender_id=self.human_id,channel_id=channel_id,content=text,at=at,reply_to=reply_to,reset_hops=True)
        return {'envelope':env.to_dict(),'agent_deliveries':self.scheduler.dispatch(env,at)}
    def acknowledge_human_delivery(self,message_id,now=None,*,surface='interface'):
        at=now or utc_now()
        if self.human_id in self.router.pending_recipients(message_id):self.router.mark_delivery(message_id,self.human_id,status='delivered',at=at,result={'surface':surface,'principal_id':self.human_id})
    def route_agent_outbound(self,e,message_id,now=None):
        at=now or utc_now();local=e.storage.outbound_message(message_id)
        if local is None:raise ValueError('Message sortant local inconnu.')
        cid=str(local.get('channel_id') or f'private:{self.human_id}:{e.config.subject_id}')
        env=self.router.publish(sender_id=e.config.subject_id,channel_id=cid,content=str(local['text']),at=at,reply_to=str(local['reply_to_message_id']) if local.get('reply_to_message_id') else None,message_id=message_id,reset_hops=False)
        e.storage.mark_outbound_routed(message_id,env.message_id); local_delivery=e.deliver_message(message_id,at,routed_envelope=env.to_dict()); downstream=self.scheduler.dispatch(env,at)
        return {'envelope':env.to_dict(),'local_delivery':local_delivery,'agent_deliveries':downstream}
    def pending_agent_messages(self):return [(e,m) for e in self.agents.values() for m in e.storage.outbound_messages(undelivered_only=True)]
    def route_all_pending(self,now=None):
        at=now or utc_now();results=[]
        for env in self.router.pending_messages(set(self.agents)):
            d=self.scheduler.dispatch(env,at)
            if d:results.append({'envelope':env.to_dict(),'recovered_delivery':True,'agent_deliveries':d})
        for e,m in self.pending_agent_messages():
            try:results.append(self.route_agent_outbound(e,str(m['message_id']),at))
            except RuntimeError as error:results.append({'blocked':True,'agent_id':e.config.subject_id,'message_id':str(m['message_id']),'error':str(error)})
        return results

def build_runtime(path:Path,*,initialize=False,now=None):
    current=now or utc_now();raw=json.loads(path.read_text(encoding='utf-8'))
    if isinstance(raw,dict) and isinstance(raw.get('agents'),list):
        cfgs=[]
        for item in raw['agents']:
            if isinstance(item,str): val=item;active=True
            else:val=str(item.get('config',''));active=bool(item.get('active',True))
            if active:
                q=Path(val);cfgs.append(q if q.is_absolute() else (path.parent/q).resolve())
    else:cfgs=[path]
    es=[build_engine(c,initialize=initialize,now=current) for c in cfgs]; rp={e.router.path.resolve() for e in es}; hs={e.config.human_id for e in es}
    if len(rp)!=1:raise ValueError('Les agents du projet n’utilisent pas la même base de routage.')
    if len(hs)!=1:raise ValueError('Les agents du projet n’utilisent pas le même human_id.')
    rt=ProjectNRuntime(es[0].router,human_id=es[0].config.human_id,authoritative_registry=len(cfgs)>1,project_path=path)
    for e in es:rt.register_agent(e)
    rt.ensure_default_channels(current);return rt


def migrate_v01(source:Path,target_config_path:Path)->dict[str,Any]:
    if not target_config_path.exists():Config().save(target_config_path)
    cfg=Config.load(target_config_path); src=source if source.is_file() else (Config.load(source/'config.json').database_path(source/'config.json') if (source/'config.json').exists() else source/'data/nora.db'); dst=cfg.database_path(target_config_path)
    if dst.exists():raise FileExistsError(dst)
    model=ModelDefinition.load(cfg.model_path(target_config_path)); con=sqlite3.connect(f'file:{src.resolve().as_posix()}?mode=ro',uri=True)
    try:
        md=dict(con.execute('SELECT key,value FROM metadata').fetchall())
        if md.get('subject_id')!='nora':raise ValueError('La base source n’appartient pas à Nora.')
        if md.get('model_fingerprint')!=model.fingerprint:raise ValueError('Le modèle numérique de la v0.1 n’est pas compatible avec cette version.')
        rev=int(md.get('state_revision','0'));ev=con.execute('SELECT COUNT(*) FROM events').fetchone()[0];mem=con.execute('SELECT COUNT(*) FROM memories').fetchone()[0];dst.parent.mkdir(parents=True,exist_ok=True);tmp=dst.with_suffix(dst.suffix+'.migrating')
        out=sqlite3.connect(tmp)
        try:con.backup(out);out.commit()
        finally:out.close()
        os.replace(tmp,dst)
    finally:con.close()
    return {'migrated':True,'subject_id':'nora','source':str(src.resolve()),'destination':str(dst.resolve()),'state_revision':rev,'events':ev,'memories':mem,'model_fingerprint':model.fingerprint}
