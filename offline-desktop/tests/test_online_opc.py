import asyncio
import os
import socket
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from asyncua import Server, ua
from asyncua.crypto.cert_gen import setup_self_signed_certificate
from cryptography.x509.oid import ExtendedKeyUsageOID
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from scan_ui.online_opc import read_opc, read_opc_batch
from scan_ui.online_page import OnlinePage


class OpcRead(unittest.IsolatedAsyncioTestCase):
    async def test_monitor_keeps_the_same_node_after_namespace_reordering(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication.instance() or QApplication([])
        page = OnlinePage()
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        page.import_targets(1, [dict(source=None, target="ns=2;s=Speed", kind="Real")])
        refreshed = asyncio.Event()
        page.idle.connect(refreshed.set)

        async def read_once(lines, port=0):
            server = Server()
            await server.init()
            server.set_endpoint(f"opc.tcp://127.0.0.1:{port}")
            server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
            for line in lines:
                ns = await server.register_namespace(f"urn:test:line-{line}")
                await server.nodes.objects.add_variable(ua.NodeId("Speed", ns), ua.QualifiedName("Speed", ns),
                                                        12.5 if line == "A" else 87.5)
            async with server:
                port = server.bserver.port
                page.endpoint.setText(f"opc.tcp://127.0.0.1:{port}")
                refreshed.clear()
                page.set_active(True)
                try:
                    async with asyncio.timeout(12):
                        while not refreshed.is_set():
                            app.processEvents()
                            await asyncio.sleep(0.01)
                finally:
                    page.set_active(False)
                    if page.job:
                        await asyncio.to_thread(page.job.wait)
                        app.processEvents()
                return port, page.table.model().index(0, 3).data()

        port, first = await read_once("AB")
        self.assertEqual(first, "12.5")
        self.assertEqual(await read_once("BA", port), (port, "12.5"))
        address = page.table.model().index(0, 1)
        self.assertEqual(address.data(), "ns=2;s=Speed")
        self.assertIn("urn:test:line-A", address.data(Qt.ItemDataRole.ToolTipRole))
        _, missing = await read_once("B", port)
        self.assertIn("urn:test:line-A", missing)
        self.assertEqual(await read_once("BA", port), (port, "12.5"))
        # Changing endpoint deliberately starts a fresh binding for the entered short address.
        page.endpoint.clear()
        _, other = await read_once("BA")
        self.assertEqual(other, "87.5")

    async def test_only_successful_rows_bind_and_missing_namespace_does_not_hide_other_values(self):
        server = Server()
        await server.init()
        server.set_endpoint("opc.tcp://127.0.0.1:0")
        server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        ns = await server.register_namespace("urn:test:line-B")
        await server.nodes.objects.add_variable(ua.NodeId("Speed", ns), "Speed", 87.5)
        await server.nodes.objects.add_variable(ua.NodeId("Count", ns), "Count", 8)
        targets = [(f"ns={ns};s={name}", "") for name in ("Speed", "Unknown", "Count")]
        bindings = ["urn:test:line-A", None, None]
        async with server:
            endpoint = f"opc.tcp://127.0.0.1:{server.bserver.port}"
            missing, unknown, count = await asyncio.to_thread(
                read_opc_batch, endpoint, targets, stopped=lambda: False, namespace_uris=bindings)
        self.assertFalse(missing[0])
        self.assertIn("urn:test:line-A", missing[1])
        self.assertFalse(unknown[0])
        self.assertIn("BadNodeIdUnknown", unknown[1])
        self.assertEqual(count, (True, "8"))
        self.assertEqual(bindings, ["urn:test:line-A", None, "urn:test:line-B"])

    async def test_bytestring_nodeid_with_base64_starting_in_0x_reads_the_requested_node(self):
        server = Server()
        await server.init()
        server.set_endpoint("opc.tcp://127.0.0.1:0")
        server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        ns = await server.register_namespace("urn:test:binary")
        target = ua.NodeId(bytes.fromhex("d31001"), ns)
        other = ua.NodeId(bytes.fromhex("ab"), ns)
        await server.nodes.objects.add_variable(target, "Requested", 12.5)
        await server.nodes.objects.add_variable(other, "Other", 87.5)
        self.assertEqual(target.to_string(), f"ns={ns};b=0xAB")

        async with server:
            endpoint = f"opc.tcp://127.0.0.1:{server.bserver.port}"
            targets = [(target.to_string(), ""), (other.to_string(), "")]
            result = await asyncio.to_thread(read_opc_batch, endpoint, targets, stopped=lambda: False)
            self.assertEqual(result, [(True, "12.5"), (True, "87.5")])

    async def test_batch_with_a_server_read_limit_preserves_order_and_bad_node_status(self):
        server = Server()
        await server.init()
        server.set_endpoint("opc.tcp://127.0.0.1:0")
        server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        ns = await server.register_namespace("urn:test:read-limit")
        targets = []
        for name, value in (("A", 1), ("B", 2), ("Missing", None), ("C", 3), ("D", 4)):
            node_id = ua.NodeId(name, ns)
            targets.append((node_id.to_string(), ""))
            if value is not None:
                await server.nodes.objects.add_variable(node_id, name, value)
        service = server.iserver.attribute_service
        read = service.read

        def limited_read(params, user):
            if len(params.NodesToRead) > 2:
                raise ua.uaerrors.BadTooManyOperations()
            return read(params, user)

        async with server:
            endpoint = f"opc.tcp://127.0.0.1:{server.bserver.port}"
            with patch.object(service, "read", side_effect=limited_read):
                a, b, missing, c, d = await asyncio.to_thread(read_opc_batch, endpoint, targets, stopped=lambda: False)
        self.assertEqual([a, b, c, d], [(True, str(n)) for n in range(1, 5)])
        self.assertFalse(missing[0])
        self.assertIn("BadNodeIdUnknown", missing[1])

    async def test_lost_session_discards_partial_values_and_the_next_read_recovers(self):
        server = Server()
        await server.init()
        server.set_endpoint("opc.tcp://127.0.0.1:0")
        server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        ns = await server.register_namespace("urn:test:recovery")
        targets = []
        values = [0, False, "", ua.Variant(None, ua.VariantType.Null), datetime(2026, 12, 12, tzinfo=timezone.utc)]
        for index, value in enumerate(values):
            node = await server.nodes.objects.add_variable(ua.NodeId(index + 1, ns), f"Value{index}", value)
            targets.append((node.nodeid.to_string(), ""))
        service = server.iserver.attribute_service
        read = service.read
        requests = []

        def disconnect_during_second_group(params, user):
            requests.append(len(params.NodesToRead))
            if requests[-1] > 2:
                raise ua.uaerrors.BadTooManyOperations()
            if len(requests) == 3:
                server.bserver.clients[0].transport.abort()
            return read(params, user)

        async with server:
            endpoint = f"opc.tcp://127.0.0.1:{server.bserver.port}"
            with patch.object(service, "read", side_effect=disconnect_during_second_group):
                with self.assertRaises(ConnectionError):
                    await asyncio.to_thread(read_opc_batch, endpoint, targets, stopped=lambda: False)
            self.assertEqual(requests, [5, 2, 2])
            result = await asyncio.to_thread(read_opc_batch, endpoint, targets, stopped=lambda: False)
        self.assertEqual(result, [(True, "0"), (True, "False"), (True, ""), (True, "Null"),
                                  (True, "2026-12-12T00:00:00+00:00")])

    async def test_read_only_sessions(self):
        server = Server()
        await server.init()
        server.set_endpoint("opc.tcp://127.0.0.1:0")
        server.set_security_policy([ua.SecurityPolicyType.NoSecurity, ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt])
        server.set_identity_tokens([ua.AnonymousIdentityToken, ua.UserNameIdentityToken])
        with tempfile.TemporaryDirectory() as folder:
            files = Path(folder)
            for name, usage in (("server", ExtendedKeyUsageOID.SERVER_AUTH), ("client", ExtendedKeyUsageOID.CLIENT_AUTH)):
                await setup_self_signed_certificate(files / f"{name}.pem", files / f"{name}.der",
                                                    f"urn:test:{name}", socket.gethostname(), [usage], {})
            await server.set_application_uri("urn:test:server")
            await server.load_certificate(files / "server.der")
            await server.load_private_key(files / "server.pem")
            ns = await server.register_namespace("urn:test:tags")
            node = await server.nodes.objects.add_variable(ua.NodeId("Running", ns), "Running", False)
            async with server:
                endpoint = f"opc.tcp://127.0.0.1:{server.bserver.port}"
                self.assertEqual(await asyncio.to_thread(read_opc, endpoint, None), "Running")
                self.assertEqual(await asyncio.to_thread(read_opc, endpoint, node.nodeid.to_string()), "False")
                credentials = dict(certificate=files / "client.der", private_key=files / "client.pem",
                                   server_certificate=str(files / "server.der"), username="operator", password="example")
                self.assertEqual(await asyncio.to_thread(read_opc, endpoint, node.nodeid.to_string(), **credentials), "False")
                targets = [(f"ns={ns};s=Missing", ""), (node.nodeid.to_string(), "")]
                missing, running = await asyncio.to_thread(read_opc_batch, endpoint, targets,
                                                           stopped=lambda: False, **credentials)
                self.assertFalse(missing[0])
                self.assertIn("BadNodeIdUnknown", missing[1])
                self.assertEqual(running, (True, "False"))
                with self.assertRaises(ua.UaStatusCodeError):
                    await asyncio.to_thread(read_opc, endpoint, f"ns={ns};s=Missing")
                await node.write_value(ua.DataValue(ua.Variant(False), ua.StatusCode(ua.StatusCodes.Uncertain)))
                with self.assertRaises(ua.UaStatusCodeError):
                    await asyncio.to_thread(read_opc, endpoint, node.nodeid.to_string())

    def test_credentials_require_encrypted_session(self):
        for endpoint in ("opc.tcp://user:secret@localhost:4840", "opc.tcp://localhost:4840"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                read_opc(endpoint, None, username="user", password="secret")
