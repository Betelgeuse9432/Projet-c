from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
from pathlib import Path
import time
from typing import Any

from causal_motor.codec_adapter import CodecAdapter
from causal_motor.codec_contracts import ContractRegistry
from causal_motor.context_storage import ContextStorage
from causal_motor.definitions import ModelDefinition, load_json
from causal_motor.dynamics import StateEngine
from causal_motor.engine import CausalEngine
from causal_motor.entity_config import EntityConfig
from causal_motor.models import InboundMessage, parse_time, utc_now
from causal_motor.storage import Storage
from la_poste import Channel, MessageEnvelope, MessageRouter, MessageScheduler
from project_schema import CausalMotorConfig, EntityRegistry, LaPosteConfig

from .codec_bridge import CodecBridge


@dataclass(slots=True)
class EntityRuntime:
    entity_config: EntityConfig
    engine: CausalEngine
    codec_bridge: CodecBridge

    @property
    def entity_id(self) -> str:
        return self.entity_config.entity_id


class ProjectRuntime:
    """Orchestrateur de Projet C.

    Il assemble les services communs et les instances d'entité. Il n'implémente aucune loi
    causale et aucune logique linguistique.
    """

    def __init__(
        self,
        *,
        registry: EntityRegistry,
        router: MessageRouter,
        community_channel_id: str,
    ):
        self.registry = registry
        self.router = router
        self.community_channel_id = community_channel_id
        self.scheduler = MessageScheduler(router)
        self.entities: dict[str, EntityRuntime] = {}
        self._last_tick_monotonic: dict[str, float] = {}

    @property
    def agents(self) -> dict[str, CausalEngine]:
        """Vue de compatibilité conceptuelle : entités actives -> moteurs instanciés."""
        return {entity_id: item.engine for entity_id, item in self.entities.items()}

    def register_entity(self, entity: EntityRuntime) -> None:
        if entity.entity_id in self.entities:
            raise ValueError(f"Entité déjà enregistrée : {entity.entity_id}")
        new_paths = {
            entity.codec_bridge.outgoing.resolve(),
            entity.codec_bridge.incoming.resolve(),
            entity.codec_bridge.processed.resolve(),
        }
        for other in self.entities.values():
            old_paths = {
                other.codec_bridge.outgoing.resolve(),
                other.codec_bridge.incoming.resolve(),
                other.codec_bridge.processed.resolve(),
            }
            if new_paths & old_paths:
                raise ValueError(
                    f"Collision de mailbox entre {entity.entity_id} et {other.entity_id}."
                )
        self.entities[entity.entity_id] = entity
        self.scheduler.register_recipient(
            entity.entity_id,
            lambda envelope, at, entity_id=entity.entity_id: self._deliver_to_entity(
                entity_id, envelope, at
            ),
        )

    def _deliver_to_entity(
        self, entity_id: str, envelope: MessageEnvelope, at: datetime
    ) -> dict[str, Any]:
        runtime = self.entities[entity_id]
        message = InboundMessage(
            message_id=envelope.message_id,
            channel_id=envelope.channel_id,
            sender_id=envelope.sender_id,
            recipient_ids=envelope.recipient_ids,
            visibility=envelope.visibility,
            content=envelope.content,
            normalized_content=envelope.normalized_content,
            created_at=envelope.created_at,
            reply_to=envelope.reply_to,
            thread_id=envelope.thread_id,
            hop_count=envelope.hop_count,
            envelope_record=envelope.to_dict(),
        )
        return runtime.engine.receive_message(message, now=at)

    def ensure_default_channels(self, at: datetime | None = None) -> None:
        now = at or utc_now()
        for entity_id, item in sorted(self.entities.items()):
            contact = item.engine.config.primary_contact_id
            self.router.register_channel(
                Channel(
                    channel_id=f"private:{contact}:{entity_id}",
                    kind="private",
                    visibility="private",
                    members=(contact, entity_id),
                ),
                now,
            )
        community_members = tuple(
            [*sorted(self.registry.principals), *sorted(self.entities)]
        )
        self.router.register_channel(
            Channel(
                channel_id=self.community_channel_id,
                kind="community",
                visibility="community",
                members=community_members,
            ),
            now,
            replace_members=True,
        )

    def publish_principal(
        self,
        principal_id: str,
        text: str,
        *,
        channel_id: str,
        now: datetime | None = None,
        reply_to: str | None = None,
    ) -> dict[str, Any]:
        if principal_id not in self.registry.principals:
            raise PermissionError(f"Principal inconnu : {principal_id}")
        at = now or utc_now()
        channel = self.router.channel(channel_id)
        if principal_id not in channel.members:
            raise PermissionError(f"{principal_id} n'est pas membre de {channel_id}.")
        inactive = [
            member for member in channel.members
            if member not in self.registry.principals and member not in self.entities
        ]
        if inactive:
            raise PermissionError(
                "Canal inactif pour ce runtime ; entité(s) non active(s) : "
                + ", ".join(sorted(inactive))
            )
        envelope = self.router.publish(
            sender_id=principal_id,
            channel_id=channel_id,
            content=text,
            at=at,
            reply_to=reply_to,
            reset_hops=True,
        )
        return {
            "envelope": envelope.to_dict(),
            "entity_deliveries": self.scheduler.dispatch(envelope, at),
        }

    def acknowledge_principal_delivery(
        self, principal_id: str, message_id: str, now: datetime | None = None, *, surface: str = "interface"
    ) -> None:
        at = now or utc_now()
        if principal_id in self.router.pending_recipients(message_id):
            self.router.mark_delivery(
                message_id,
                principal_id,
                status="delivered",
                at=at,
                result={"surface": surface, "principal_id": principal_id},
            )

    def pending_entity_messages(self) -> list[tuple[EntityRuntime, dict[str, Any]]]:
        result: list[tuple[EntityRuntime, dict[str, Any]]] = []
        for entity in self.entities.values():
            for message in entity.engine.storage.outbound_messages(undelivered_only=True):
                result.append((entity, message))
        return result

    def route_entity_outbound(
        self,
        entity: EntityRuntime,
        message_id: str,
        now: datetime | None = None,
        *,
        dispatch_entities: bool = True,
    ) -> dict[str, Any]:
        """Publie un message sortant d'entité dans La Poste.

        `dispatch_entities=True` conserve la frontière historique utilisée par les tests et les
        outils synchrones. Le service de vie événementiel passe False : la publication persistante
        déclenche alors uniquement les notifications La Poste, et chaque destinataire intègre le
        message dans sa propre boucle causale.
        """
        at = now or utc_now()
        local = entity.engine.storage.outbound_message(message_id)
        if local is None:
            raise ValueError("Message sortant local inconnu.")
        target = str(local["actor_id"])
        channel_id = str(
            local.get("channel_id") or f"private:{target}:{entity.entity_id}"
        )
        envelope = self.router.publish(
            sender_id=entity.entity_id,
            channel_id=channel_id,
            content=str(local["text"]),
            at=at,
            reply_to=str(local["reply_to_message_id"]) if local.get("reply_to_message_id") else None,
            message_id=message_id,
            reset_hops=False,
        )
        entity.engine.storage.mark_outbound_routed(message_id, envelope.message_id)
        local_delivery = entity.engine.deliver_message(
            message_id, at, routed_envelope=envelope.to_dict()
        )
        downstream = self.scheduler.dispatch(envelope, at) if dispatch_entities else []
        return {
            "envelope": envelope.to_dict(),
            "local_delivery": local_delivery,
            "entity_deliveries": downstream,
        }

    def route_all_pending(self, now: datetime | None = None) -> list[dict[str, Any]]:
        at = now or utc_now()
        results: list[dict[str, Any]] = []
        for envelope in self.router.pending_messages(set(self.entities)):
            deliveries = self.scheduler.dispatch(envelope, at)
            if deliveries:
                results.append(
                    {"envelope": envelope.to_dict(), "recovered_delivery": True, "entity_deliveries": deliveries}
                )
        for entity, message in self.pending_entity_messages():
            try:
                results.append(self.route_entity_outbound(entity, str(message["message_id"]), at))
            except RuntimeError as error:
                results.append(
                    {
                        "blocked": True,
                        "entity_id": entity.entity_id,
                        "message_id": str(message["message_id"]),
                        "error": str(error),
                    }
                )
        return results

    def pump_once(self, now: datetime | None = None, *, run_ticks: bool = False) -> dict[str, Any]:
        at = now or utc_now()
        activity: list[dict[str, Any]] = []
        monotonic_now = time.monotonic()
        if run_ticks:
            for item in self.entities.values():
                previous = self._last_tick_monotonic.get(item.entity_id)
                if previous is None or monotonic_now - previous >= item.engine.config.tick_seconds:
                    tick_result = item.engine.tick(at)
                    self._last_tick_monotonic[item.entity_id] = monotonic_now
                    if tick_result.get("acted") or tick_result.get("consolidation"):
                        activity.append({"entity_id": item.entity_id, "tick": tick_result})
        for item in self.entities.values():
            imported = item.codec_bridge.import_replies(item.engine.process_codec_reply, at)
            exported = item.codec_bridge.export_pending(at)
            if imported or exported:
                activity.append(
                    {
                        "entity_id": item.entity_id,
                        "imported": imported,
                        "exported": [path.name for path in exported],
                    }
                )
        routed = self.route_all_pending(at)
        if routed:
            activity.append({"routed": routed})
        for item in self.entities.values():
            exported = item.codec_bridge.export_pending(at)
            if exported:
                activity.append(
                    {"entity_id": item.entity_id, "exported": [path.name for path in exported]}
                )
        return {"time": at.isoformat(), "activity": activity}


def _build_causal_engine(
    *,
    entity_config_path: Path,
    motor_config: CausalMotorConfig,
    motor_config_path: Path,
    initialize: bool,
    now: datetime,
) -> CausalEngine:
    config = EntityConfig.load(entity_config_path)
    model_path = motor_config.model_path(motor_config_path)
    model = ModelDefinition.load(model_path)
    storage = ContextStorage(
        config.database_path(entity_config_path),
        default_private_channel=f"private:{config.primary_contact_id}:{config.entity_id}",
    )
    genesis = load_json(config.genesis_path(entity_config_path))
    genesis_hash = hashlib.sha256(Storage._json(genesis).encode("utf-8")).hexdigest()

    def previous_model_for(version: str) -> ModelDefinition:
        history = motor_config.model_history_path(motor_config_path) / f"model-{version}.json"
        if not history.exists():
            raise ValueError(
                f"Migration explicite requise : définition historique absente pour le modèle {version}."
            )
        return ModelDefinition.load(history)

    if initialize:
        try:
            storage.bootstrap(model, genesis, now)
        except ValueError as error:
            if "modèle a changé après la genèse" not in str(error):
                raise
            old_version = storage.metadata("model_version")
            storage.migrate_additive_model(
                model, genesis, now, allowed_from={"0.1.0"},
                previous_model=previous_model_for(old_version),
            )
    else:
        storage.validate_instance_identity(
            subject_id=config.entity_id,
            model_id=model.model_id,
            genesis_subject_id=str(genesis.get("subject_id", "")),
            genesis_hash=genesis_hash,
        )
        stored_fingerprint = storage.metadata("model_fingerprint")
        if stored_fingerprint != model.fingerprint:
            if stored_fingerprint == model.legacy_fingerprint:
                with storage.transaction():
                    storage.set_metadata("model_fingerprint", model.fingerprint)
                    storage.add_event(
                        "model_fingerprint_canonicalized", "migration",
                        {"old": stored_fingerprint, "new": model.fingerprint}, now,
                    )
            else:
                old_version = storage.metadata("model_version")
                storage.migrate_additive_model(
                    model, genesis, now, allowed_from={"0.1.0"},
                    previous_model=previous_model_for(old_version),
                )
    storage.validate_instance_identity(
        subject_id=config.entity_id,
        model_id=model.model_id,
        genesis_subject_id=str(genesis.get("subject_id", "")),
        genesis_hash=genesis_hash,
    )
    state_engine = StateEngine(
        storage,
        model,
        integration_step_minutes=config.integration_step_minutes,
        maximum_elapsed_hours=config.maximum_elapsed_hours,
    )
    contracts = ContractRegistry(motor_config.contracts_path(motor_config_path))
    capabilities = load_json(motor_config.capabilities_path(motor_config_path))
    adapter = CodecAdapter(config, storage, state_engine, contracts)
    return CausalEngine(config, model, storage, state_engine, adapter, capabilities)


def build_runtime(
    project_path: Path,
    *,
    initialize: bool = False,
    now: datetime | None = None,
) -> ProjectRuntime:
    project_path = project_path.resolve()
    current = now or utc_now()
    registry = EntityRegistry.load(project_path)
    motor_path = registry.project.service_path(project_path, "causal_motor")
    poste_path = registry.project.service_path(project_path, "la_poste")
    motor_config = CausalMotorConfig.load(motor_path)
    poste_config = LaPosteConfig.load(poste_path)
    router = MessageRouter(poste_config.router_path(poste_path))
    runtime = ProjectRuntime(
        registry=registry,
        router=router,
        community_channel_id=poste_config.community_channel_id,
    )
    project_root = project_path.parent
    db_paths: set[Path] = set()
    for registered in registry.active():
        db_path = registered.config.database_path(registered.config_path).resolve()
        if db_path in db_paths:
            raise ValueError(f"Collision de DB d'entité : {db_path}")
        db_paths.add(db_path)
        engine = _build_causal_engine(
            entity_config_path=registered.config_path,
            motor_config=motor_config,
            motor_config_path=motor_path,
            initialize=initialize,
            now=current,
        )
        bridge = CodecBridge(
            engine.storage,
            project_root / "runtime" / "llm_work" / registered.config.entity_id,
        )
        runtime.register_entity(
            EntityRuntime(registered.config, engine, bridge)
        )
    runtime.ensure_default_channels(current)
    return runtime