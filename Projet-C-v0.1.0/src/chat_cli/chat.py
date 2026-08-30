from __future__ import annotations

import codecs
import os
import queue
import select
import sys
import threading
import time
from typing import Any, Callable

from causal_motor.models import utc_now
from .version import __version__


class ExternalLLMTimeout(TimeoutError):
    pass


class LiveTerminal:
    """Petit éditeur de ligne événementiel sans dépendance externe.

    Le thread runtime ne touche jamais à stdout : il dépose les messages dans une file.
    Le thread UI est le seul propriétaire du terminal. Lorsqu'un message arrive pendant
    qu'un principal saisit une ligne, la saisie est effacée visuellement, le message est
    affiché, puis le prompt et le buffer courant sont restaurés.
    """

    def __init__(self):
        self._pending: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._drawn_width = 0

    @staticmethod
    def supported() -> bool:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())

    def enqueue_message(self, message: dict[str, Any]) -> None:
        self._pending.put(("message", dict(message)))

    def enqueue_notice(self, text: str) -> None:
        self._pending.put(("notice", str(text)))

    @staticmethod
    def _message_text(message: dict[str, Any], current_channel: str) -> str:
        sender = str(message.get("sender_id", "agent")).capitalize()
        channel = str(message.get("channel_id", ""))
        prefix = f"[{channel}] " if channel != current_channel or channel == "community:main" else ""
        content = str(message.get("content", ""))
        lines = content.splitlines() or [""]
        first = f"{prefix}{sender} > {lines[0]}"
        if len(lines) == 1:
            return first
        continuation = "\n".join(f"{' ' * (len(prefix) + len(sender) + 3)}{line}" for line in lines[1:])
        return first + "\n" + continuation

    def _clear_input_line(self) -> None:
        # Pas d'ANSI obligatoire : fonctionne aussi dans cmd.exe/PowerShell classiques.
        if self._drawn_width > 0:
            sys.stdout.write("\r" + (" " * self._drawn_width) + "\r")
        else:
            sys.stdout.write("\r")
        sys.stdout.flush()

    def _draw(self, prompt: str, buffer: str) -> None:
        rendered = prompt + buffer
        sys.stdout.write(rendered)
        sys.stdout.flush()
        self._drawn_width = len(rendered)

    def _drain(self, *, prompt: str, buffer: str, current_channel: str) -> None:
        items: list[tuple[str, Any]] = []
        while True:
            try:
                items.append(self._pending.get_nowait())
            except queue.Empty:
                break
        if not items:
            return
        self._clear_input_line()
        for kind, payload in items:
            if kind == "message":
                print(self._message_text(payload, current_channel), flush=True)
            else:
                print(str(payload), flush=True)
        self._drawn_width = 0
        self._draw(prompt, buffer)

    def _read_windows_chars(self):
        import msvcrt  # type: ignore
        chars: list[str] = []
        while msvcrt.kbhit():
            ch = msvcrt.getwch()
            # Touches étendues (flèches, F-keys). On les ignore pour garder un éditeur minimal.
            if ch in {"\x00", "\xe0"}:
                if msvcrt.kbhit():
                    msvcrt.getwch()
                continue
            chars.append(ch)
        return chars

    def read_line(self, prompt: str, *, current_channel: str, pump: "RuntimePump") -> str:
        buffer: list[str] = []
        self._drawn_width = 0
        self._draw(prompt, "")

        if os.name == "nt":
            while True:
                if pump.last_error is not None:
                    self.enqueue_notice(f"ERREUR RUNTIME > {pump.last_error}")
                    pump.last_error = None
                self._drain(prompt=prompt, buffer="".join(buffer), current_channel=current_channel)
                for ch in self._read_windows_chars():
                    if ch == "\x03":
                        raise KeyboardInterrupt
                    if ch in {"\r", "\n"}:
                        sys.stdout.write("\n")
                        sys.stdout.flush()
                        self._drawn_width = 0
                        return "".join(buffer)
                    if ch in {"\x08", "\x7f"}:
                        if buffer:
                            buffer.pop()
                            sys.stdout.write("\b \b")
                            sys.stdout.flush()
                            self._drawn_width = len(prompt) + len(buffer)
                        continue
                    if ch == "\x04":
                        raise EOFError
                    if ch.isprintable() or ch == "\t":
                        buffer.append(ch)
                        sys.stdout.write(ch)
                        sys.stdout.flush()
                        self._drawn_width = len(prompt) + len(buffer)
                time.sleep(0.02)

        # POSIX : mode non canonique et sans echo, puis même logique de redessin.
        import termios
        fd = sys.stdin.fileno()
        original = termios.tcgetattr(fd)
        decoder = codecs.getincrementaldecoder("utf-8")()
        modified = termios.tcgetattr(fd)
        modified[3] &= ~(termios.ICANON | termios.ECHO)
        modified[6][termios.VMIN] = 0
        modified[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSADRAIN, modified)
        try:
            while True:
                if pump.last_error is not None:
                    self.enqueue_notice(f"ERREUR RUNTIME > {pump.last_error}")
                    pump.last_error = None
                self._drain(prompt=prompt, buffer="".join(buffer), current_channel=current_channel)
                ready, _, _ = select.select([fd], [], [], 0.02)
                if not ready:
                    continue
                raw = os.read(fd, 4096)
                if not raw:
                    raise EOFError
                text = decoder.decode(raw)
                for ch in text:
                    if ch == "\x03":
                        raise KeyboardInterrupt
                    if ch in {"\r", "\n"}:
                        sys.stdout.write("\n")
                        sys.stdout.flush()
                        self._drawn_width = 0
                        return "".join(buffer)
                    if ch in {"\x08", "\x7f"}:
                        if buffer:
                            buffer.pop()
                            sys.stdout.write("\b \b")
                            sys.stdout.flush()
                            self._drawn_width = len(prompt) + len(buffer)
                        continue
                    if ch == "\x04":
                        raise EOFError
                    if ch == "\x1b":
                        # Les séquences de navigation ne sont pas encore éditées : on ignore ESC.
                        continue
                    if ch.isprintable() or ch == "\t":
                        buffer.append(ch)
                        sys.stdout.write(ch)
                        sys.stdout.flush()
                        self._drawn_width = len(prompt) + len(buffer)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, original)


class RuntimePump:
    """Boucle runtime indépendante de l'interface bloquée sur la saisie."""

    def __init__(
        self, runtime, *, principal_id: str, poll_seconds: float = 0.25,
        on_visible_message: Callable[[dict[str, Any]], None] | None = None,
    ):
        self.runtime = runtime
        self.principal_id = principal_id
        self.poll_seconds = max(0.05, float(poll_seconds))
        self.on_visible_message = on_visible_message
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_error: Exception | None = None
        self._seen_visible: set[str] = set()

    def _channel_ids(self) -> list[str]:
        private = []
        for entity_id, item in sorted(self.runtime.entities.items()):
            channel_id = f"private:{self.principal_id}:{entity_id}"
            try:
                channel = self.runtime.router.channel(channel_id)
            except Exception:
                continue
            if self.principal_id in channel.members:
                private.append(channel_id)
        return [*private, self.runtime.community_channel_id]

    def _prime_seen(self) -> None:
        for channel_id in self._channel_ids():
            try:
                history = self.runtime.router.history(
                    channel_id, limit=500, principal_id=self.principal_id
                )
            except Exception:
                continue
            self._seen_visible.update(item.message_id for item in history)

    def _emit_visible(self) -> None:
        if self.on_visible_message is None:
            return
        for channel_id in self._channel_ids():
            try:
                history = self.runtime.router.history(
                    channel_id, limit=100, principal_id=self.principal_id
                )
            except Exception:
                continue
            for item in history:
                if item.message_id in self._seen_visible:
                    continue
                self._seen_visible.add(item.message_id)
                if item.sender_id == self.principal_id or self.principal_id not in item.recipient_ids:
                    continue
                payload = item.to_dict()
                self.runtime.acknowledge_principal_delivery(
                    self.principal_id, item.message_id, utc_now(), surface="async-chat"
                )
                self.on_visible_message(payload)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._prime_seen()
        self._thread = threading.Thread(target=self._run, name="project-c-runtime-pump", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.runtime.pump_once(utc_now(), run_ticks=True)
                self._emit_visible()
                self.last_error = None
            except Exception as error:
                self.last_error = error
            self._stop.wait(self.poll_seconds)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=max(1.0, self.poll_seconds * 4))


def exchange_runtime(
    runtime,
    text: str,
    *,
    principal_id: str,
    channel_id: str,
    timeout_seconds: float = 180.0,
    poll_seconds: float = 0.25,
    drive_runtime: bool = True,
    pump: RuntimePump | None = None,
) -> dict[str, Any]:
    """Publie un message et collecte les réponses visibles sans faire du codec un routeur."""
    before = {
        item.message_id
        for item in runtime.router.history(channel_id, limit=500, principal_id=principal_id)
    }
    received = runtime.publish_principal(principal_id, text, channel_id=channel_id)
    deadline = time.monotonic() + timeout_seconds
    trace: list[dict[str, Any]] = []

    while time.monotonic() < deadline:
        now = utc_now()
        if drive_runtime:
            cycle = runtime.pump_once(now, run_ticks=True)
            if cycle["activity"]:
                trace.append(cycle)
        elif pump and pump.last_error:
            raise RuntimeError(f"Boucle runtime en erreur : {pump.last_error}") from pump.last_error

        new_history = [
            item.to_dict()
            for item in runtime.router.history(channel_id, limit=200, principal_id=principal_id)
            if item.message_id not in before
            and item.sender_id != principal_id
            and principal_id in item.recipient_ids
        ]
        if new_history:
            for message in new_history:
                runtime.acknowledge_principal_delivery(
                    principal_id, str(message["message_id"]), now, surface="chat-history"
                )
            return {"received": received, "messages": new_history, "trace": trace, "silence": False}

        if all(
            not item.engine.storage.has_open_llm_jobs()
            for item in runtime.entities.values()
        ) and not runtime.pending_entity_messages():
            return {"received": received, "messages": [], "trace": trace, "silence": True}
        time.sleep(max(0.05, poll_seconds))

    raise ExternalLLMTimeout(
        "Aucune verbalisation routée reçue. Vérifie llm_work et les entités actives."
    )


def interactive(
    runtime,
    *,
    principal_id: str,
    default_entity_id: str,
    timeout_seconds: float = 180.0,
    poll_seconds: float = 0.25,
    default_mode: str = "private",
) -> int:
    """Interface événementielle multi-entités de Projet C."""
    if principal_id not in runtime.registry.principals:
        raise ValueError(f"Principal inconnu : {principal_id}")
    if default_entity_id not in runtime.entities:
        raise ValueError(f"Entité active inconnue : {default_entity_id}")
    principal_name = runtime.registry.principals[principal_id].display_name
    default_name = runtime.entities[default_entity_id].engine.config.display_name
    current = {
        "channel_id": (
            runtime.community_channel_id
            if default_mode == "community"
            else f"private:{principal_id}:{default_entity_id}"
        )
    }

    live = LiveTerminal() if LiveTerminal.supported() else None

    def show_message(message: dict[str, Any]) -> None:
        if live is not None:
            live.enqueue_message(message)
            return
        sender = str(message.get("sender_id", "entity"))
        channel = str(message.get("channel_id", ""))
        prefix = f"[{channel}] " if channel != current["channel_id"] or channel == runtime.community_channel_id else ""
        print(f"\n{prefix}{sender.capitalize()} > {message.get('content', '')}\n")

    pump = RuntimePump(
        runtime, principal_id=principal_id, poll_seconds=poll_seconds,
        on_visible_message=show_message,
    )
    pump.start()

    print(f"Projet C — chat_cli v{__version__} — /help pour les commandes.")
    print(f"Canal actuel : privé avec {default_name}. llm_work doit tourner dans une autre fenêtre.")
    print("Une entité peut répondre, garder le silence ou initier une prise de parole.\n")

    try:
        while True:
            channel_id = current["channel_id"]
            prompt = (
                f"{principal_name} > "
                if channel_id.startswith("private:")
                else f"[communauté] {principal_name} > "
            )
            try:
                if live is not None:
                    text = live.read_line(prompt, current_channel=channel_id, pump=pump).strip()
                else:
                    text = input(prompt).strip()
            except (EOFError, KeyboardInterrupt):
                print("\nInterface arrêtée.")
                return 0
            if live is None and pump.last_error:
                print(f"ERREUR RUNTIME > {pump.last_error}\n")
                pump.last_error = None
            if not text:
                continue
            lowered = text.casefold()
            if lowered in {"/quit", "/exit", "quit", "exit"}:
                print("Interface arrêtée.")
                return 0
            if lowered == "/help":
                print(
                    f"/private [entité] → canal privé ({default_name} par défaut)\n"
                    "/community       → chat communautaire visible\n"
                    "/where           → afficher le canal\n"
                    "/quit            → quitter\n"
                )
                continue
            if lowered.startswith("/private"):
                parts = text.split(maxsplit=1)
                entity_id = parts[1].strip().casefold() if len(parts) > 1 else default_entity_id
                candidate = f"private:{principal_id}:{entity_id}"
                runtime.router.channel(candidate)
                current["channel_id"] = candidate
                print(f"Canal actuel : privé avec {entity_id}.\n")
                continue
            if lowered == "/community":
                current["channel_id"] = runtime.community_channel_id
                print("Canal actuel : communauté. Tout message est visible par les membres du canal.\n")
                continue
            if lowered == "/where":
                channel = runtime.router.channel(current["channel_id"])
                print(f"{channel.channel_id} — {channel.visibility} — membres={', '.join(channel.members)}\n")
                continue

            try:
                runtime.publish_principal(principal_id, text, channel_id=current["channel_id"])
            except Exception as error:
                print(f"ERREUR > {error}\n")
    finally:
        pump.stop()
