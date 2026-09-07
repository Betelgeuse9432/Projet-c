from __future__ import annotations

import unittest

from chat_ui.server import _client_disconnect


class ChatUiTransportTests(unittest.TestCase):
    def test_common_connection_errors_are_disconnects(self) -> None:
        self.assertTrue(_client_disconnect(BrokenPipeError()))
        self.assertTrue(_client_disconnect(ConnectionResetError()))
        self.assertTrue(_client_disconnect(ConnectionAbortedError()))
        self.assertTrue(_client_disconnect(TimeoutError()))

    def test_windows_socket_codes_are_disconnects(self) -> None:
        error = OSError("socket closed")
        error.winerror = 10038
        self.assertTrue(_client_disconnect(error))

    def test_application_errors_are_not_misclassified(self) -> None:
        self.assertFalse(_client_disconnect(RuntimeError("causal runtime failed")))
        self.assertFalse(_client_disconnect(ValueError("invalid payload")))


if __name__ == "__main__":
    unittest.main()
