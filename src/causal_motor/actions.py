from __future__ import annotations

import unicodedata
from typing import Any


def _normalized(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return " ".join(
        "".join(char for char in decomposed if not unicodedata.combining(char)).split()
    )


class ActionBus:
    """Route les actions vers des adaptateurs corporels. Aucun LLM n'exécute ici."""

    CAPABILITY_BY_ACTION = {
        "remember": "persistent_memory",
        "create_file": "create_files",
        "execute_command": "execute_os_commands",
        "simulate_style": "emotion_performance",
    }

    def __init__(
        self, definition: dict[str, Any], *, subject_id: str, display_name: str,
        human_id: str,
    ):
        declared = definition.get("subject_id")
        if declared is not None and str(declared) not in {subject_id, "*"}:
            raise ValueError(f"Le catalogue de capacités n'appartient pas au sujet {subject_id!r}.")
        def render(value):
            if isinstance(value, str):
                return value.replace("{display_name}", display_name)
            if isinstance(value, list):
                return [render(item) for item in value]
            if isinstance(value, dict):
                return {key: render(item) for key, item in value.items()}
            return value
        self.definition = render(definition)
        self.subject_id = subject_id
        self.human_id = human_id
        self.adapters: dict[str, Any] = {}

    @staticmethod
    def _source_supports(action: str, source_text: str) -> bool:
        text = _normalized(source_text)
        if action == "remember":
            return any(fragment in text for fragment in ("retiens", "souviens", "memorise", "garde en memoire"))
        if action == "create_file":
            return "fichier" in text and any(fragment in text for fragment in ("cree", "creer", "ecris", "modifier", "modifie"))
        if action == "execute_command":
            return "commande" in text and any(fragment in text for fragment in ("execute", "executer", "lance"))
        if action == "simulate_style":
            return any(fragment in text for fragment in ("faire semblant", "simule", "adopte un ton", "joue la"))
        return False

    @staticmethod
    def _action_request(decoded: dict[str, Any]) -> dict[str, Any] | None:
        for request in decoded.get("requests", []):
            if request.get("explicit") and request.get("action") != "none":
                return request
        return None

    def dispatch(
        self, decoded: dict[str, Any], *, source_text: str, sender_id: str | None = None,
        channel_id: str | None = None, visibility: str = "private",
    ) -> dict[str, Any]:
        request = self._action_request(decoded)
        if request is None:
            return {"requested": False, "status": "none", "action": "none"}
        action = str(request["action"])
        if not self._source_supports(action, source_text):
            return {
                "requested": False,
                "status": "rejected_unconfirmed_decode",
                "action": action,
                "available": False,
                "reason": "Le texte source ne confirme pas la demande décodée.",
            }
        # Politique d'autorité avant tout futur adaptateur corporel : les actions externes
        # sensibles ne peuvent être demandées que par l'humain principal dans son canal privé.
        if action in {"create_file", "execute_command"}:
            expected_private = f"private:{self.human_id}:{self.subject_id}"
            if sender_id != self.human_id or visibility != "private" or channel_id != expected_private:
                return {
                    "requested": True, "status": "denied_by_action_policy", "action": action,
                    "available": False,
                    "reason": "Cette action externe exige l'autorisation de l'humain principal dans le canal privé de l'instance.",
                }
        capability_key = self.CAPABILITY_BY_ACTION.get(action)
        if capability_key is None:
            return {
                "requested": True, "status": "unsupported", "action": action,
                "available": False, "reason": "Aucune capacité ne correspond à cette action.",
            }
        capability = self.definition["capabilities"][capability_key]
        if not capability["available"]:
            return {
                "requested": True, "status": "unavailable", "action": action,
                "capability": capability_key, "available": False,
                "reason": capability.get("reason", "Capacité indisponible."),
            }
        if action in {"remember", "simulate_style"}:
            return {
                "requested": True, "status": "handled_internally", "action": action,
                "capability": capability_key, "available": True,
            }
        adapter = self.adapters.get(action)
        if adapter is None:
            return {
                "requested": True, "status": "no_adapter", "action": action,
                "capability": capability_key, "available": False,
                "reason": "La capacité est déclarée mais aucun adaptateur corporel n'est branché.",
            }
        return adapter.execute(request)
