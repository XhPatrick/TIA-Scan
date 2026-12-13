import struct
import unittest
from threading import Event

from snap7 import Server, SrvArea

from scan_ui.online_s7 import read_s7_batch


class S7Loopback(unittest.TestCase):
    def test_maximum_wstring_cancellation_at_the_server_request_boundary(self):
        value = "A泵Î站" * 4095 + "A!"
        raw = struct.pack(">HH", 16382, len(value)) + value.encode("utf-16-be")
        host = "127.0.0.1"
        with Server(log=False) as server:
            server.register_area(SrvArea.DB, 7, bytearray(19) + raw, read_only=True)
            server.start_to(host, 0)
            port = server.server_socket.getsockname()[1]
            for kind, limit in (("WString[16382]", 1), ("WString[16382]", 3), ("WString", 4), ("WString", 0)):
                with self.subTest(kind=kind, limit=limit):
                    requests = []
                    cancelled = Event()

                    def on_read(event):
                        requests.append((event.EvtParam3, event.EvtParam4))
                        if len(requests) == limit:
                            cancelled.set()

                    server.set_read_events_callback(on_read)
                    targets = [("DB7.DBB19", kind), ("DB7.DBB0", "Byte")]
                    result = read_s7_batch(host, 0, 1, targets, port=port, stopped=cancelled.is_set)
                    if limit:
                        self.assertEqual(result, [])
                        self.assertEqual(len(requests), limit)
                    else:
                        self.assertEqual(result, [(True, value), (True, "0")])
                        self.assertEqual(requests[0], (19, 2))
                        self.assertEqual(requests[-1], (0, 1))
                        self.assertEqual(sum(size for _, size in requests[1:-1]), len(raw))
