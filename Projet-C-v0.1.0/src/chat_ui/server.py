from __future__ import annotations

import json
import mimetypes
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .gateway import ChatGateway


class ChatUIServer:
    def __init__(
        self,
        gateway: ChatGateway,
        *,
        host: str = "127.0.0.1",
        port: int = 8765,
    ) -> None:
        self.gateway = gateway
        self.host = host
        self.port = port

        self.static_directory = Path(__file__).parent / "static"

        self._server: ThreadingHTTPServer | None = None

    def serve_forever(self) -> None:
        gateway = self.gateway
        static_directory = self.static_directory

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:
                # Évite de remplir le terminal avec chaque GET.
                return

            def send_json(
                self,
                payload,
                status: HTTPStatus = HTTPStatus.OK,
            ) -> None:
                data = json.dumps(
                    payload,
                    ensure_ascii=False,
                ).encode("utf-8")

                self.send_response(status)
                self.send_header(
                    "Content-Type",
                    "application/json; charset=utf-8",
                )
                self.send_header(
                    "Content-Length",
                    str(len(data)),
                )
                self.end_headers()
                self.wfile.write(data)

            def send_error_json(
                self,
                message: str,
                status: HTTPStatus,
            ) -> None:
                self.send_json(
                    {"error": message},
                    status=status,
                )

            def do_GET(self) -> None:
                parsed = urlparse(self.path)

                if parsed.path == "/api/conversations":
                    conversations = [
                        conversation.to_dict()
                        for conversation
                        in gateway.list_conversations()
                    ]

                    self.send_json(conversations)
                    return

                if parsed.path == "/api/history":
                    query = parse_qs(parsed.query)
                    channel_id = query.get(
                        "channel_id",
                        [None],
                    )[0]

                    if not channel_id:
                        self.send_error_json(
                            "channel_id manquant",
                            HTTPStatus.BAD_REQUEST,
                        )
                        return

                    try:
                        history = gateway.get_history(
                            channel_id
                        )
                    except NotImplementedError as exc:
                        self.send_error_json(
                            str(exc),
                            HTTPStatus.NOT_IMPLEMENTED,
                        )
                        return

                    self.send_json(
                        [
                            message.to_dict()
                            for message in history
                        ]
                    )
                    return

                if parsed.path == "/api/events":
                    self.handle_events()
                    return

                self.serve_static(parsed.path)

            def do_POST(self) -> None:
                parsed = urlparse(self.path)

                if parsed.path != "/api/messages":
                    self.send_error_json(
                        "Route inconnue",
                        HTTPStatus.NOT_FOUND,
                    )
                    return

                length_header = self.headers.get(
                    "Content-Length"
                )

                try:
                    length = int(length_header or "0")
                except ValueError:
                    self.send_error_json(
                        "Content-Length invalide",
                        HTTPStatus.BAD_REQUEST,
                    )
                    return

                if length <= 0 or length > 65536:
                    self.send_error_json(
                        "Corps de requête invalide",
                        HTTPStatus.BAD_REQUEST,
                    )
                    return

                try:
                    body = self.rfile.read(length)
                    payload = json.loads(
                        body.decode("utf-8")
                    )
                except (
                    UnicodeDecodeError,
                    json.JSONDecodeError,
                ):
                    self.send_error_json(
                        "JSON invalide",
                        HTTPStatus.BAD_REQUEST,
                    )
                    return

                channel_id = str(
                    payload.get("channel_id", "")
                ).strip()

                content = str(
                    payload.get("content", "")
                ).strip()

                if not channel_id:
                    self.send_error_json(
                        "channel_id manquant",
                        HTTPStatus.BAD_REQUEST,
                    )
                    return

                if not content:
                    self.send_error_json(
                        "message vide",
                        HTTPStatus.BAD_REQUEST,
                    )
                    return

                try:
                    message = gateway.send_message(
                        channel_id,
                        content,
                    )
                except NotImplementedError as exc:
                    self.send_error_json(
                        str(exc),
                        HTTPStatus.NOT_IMPLEMENTED,
                    )
                    return
                except ValueError as exc:
                    self.send_error_json(
                        str(exc),
                        HTTPStatus.BAD_REQUEST,
                    )
                    return

                self.send_json(
                    message.to_dict(),
                    status=HTTPStatus.CREATED,
                )

            def handle_events(self) -> None:
                subscriber = gateway.subscribe()

                self.send_response(HTTPStatus.OK)
                self.send_header(
                    "Content-Type",
                    "text/event-stream; charset=utf-8",
                )
                self.send_header(
                    "Cache-Control",
                    "no-cache",
                )
                self.send_header(
                    "Connection",
                    "keep-alive",
                )
                self.end_headers()

                try:
                    while True:
                        event = gateway.wait_event(
                            subscriber,
                            timeout=15.0,
                        )

                        if event is None:
                            raw = b": keep-alive\n\n"
                        else:
                            data = json.dumps(
                                event,
                                ensure_ascii=False,
                            )

                            raw = (
                                f"data: {data}\n\n"
                            ).encode("utf-8")

                        self.wfile.write(raw)
                        self.wfile.flush()

                except (
                    BrokenPipeError,
                    ConnectionResetError,
                    ConnectionAbortedError,
                ):
                    # Une connexion SSE appartient au navigateur. Un rechargement d'onglet,
                    # une mise en veille ou une fermeture peut interrompre le socket côté
                    # Windows sans constituer une panne de Projet C.
                    pass
                except OSError as exc:
                    # Windows utilise notamment 64/10053/10054 pour des déconnexions normales
                    # du client. POSIX utilise typiquement EPIPE=32 ou ECONNRESET=104.
                    if getattr(exc, "winerror", None) not in {64, 10053, 10054} and getattr(exc, "errno", None) not in {32, 104}:
                        raise

                finally:
                    gateway.unsubscribe(subscriber)

            def serve_static(self, request_path: str) -> None:
                relative = request_path.lstrip("/")

                if not relative:
                    relative = "index.html"

                requested = (
                    static_directory / relative
                ).resolve()

                static_root = static_directory.resolve()

                try:
                    requested.relative_to(static_root)
                except ValueError:
                    self.send_error_json(
                        "Chemin interdit",
                        HTTPStatus.FORBIDDEN,
                    )
                    return

                if not requested.is_file():
                    self.send_error_json(
                        "Fichier introuvable",
                        HTTPStatus.NOT_FOUND,
                    )
                    return

                mime_type, _ = mimetypes.guess_type(
                    requested.name
                )

                data = requested.read_bytes()

                self.send_response(HTTPStatus.OK)
                self.send_header(
                    "Content-Type",
                    mime_type
                    or "application/octet-stream",
                )
                self.send_header(
                    "Content-Length",
                    str(len(data)),
                )
                self.end_headers()
                self.wfile.write(data)

        self._server = ThreadingHTTPServer(
            (self.host, self.port),
            Handler,
        )

        self._server.serve_forever()

    def shutdown(self) -> None:
        server = self._server

        if server is not None:
            server.shutdown()
            server.server_close()
            self._server = None