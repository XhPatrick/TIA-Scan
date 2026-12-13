"""Run from offline-desktop with PYTHONPATH=. python tests/verify_online_stability.py --cycles 301."""

import argparse
import asyncio
import gc
import logging
import multiprocessing
import os
import struct
import time
from pathlib import Path


HOST = "127.0.0.1"
COUNT = 33  # A full UI batch, then one point on a second connection.


async def serve(control, disconnects):
    from asyncua import Server, ua
    from snap7 import Server as S7Server, SrvArea

    class DisconnectingPLC(S7Server):
        cycle = 0
        drop = False

        def on_read(self, event):
            if event.EvtParam3 == 2 * (COUNT - 1):
                self.cycle += 1
                self.drop = self.cycle in disconnects

        def _process_request(self, data, address):
            reply = super()._process_request(data, address)
            if self.drop:
                self.drop = False
                # The server's handler closes the peer before sending the reply.
                raise ConnectionAbortedError()
            return reply

    opc = Server()
    await opc.init()
    opc.set_endpoint(f"opc.tcp://{HOST}:0")
    opc.set_security_policy([ua.SecurityPolicyType.NoSecurity])
    ns = await opc.register_namespace("urn:mingcedar:loopback")
    nodes = []
    for i in range(COUNT):
        node = await opc.nodes.objects.add_variable(ua.NodeId(i + 1, ns), f"Reading{i}", i)
        nodes.append(node.nodeid)
    read = opc.iserver.attribute_service.read
    cycle = 0

    def disconnect_last(params, user):
        nonlocal cycle
        if any(item.NodeId == nodes[-1] for item in params.NodesToRead):
            cycle += 1
            if cycle in disconnects:
                opc.bserver.clients[-1].transport.abort()
        return read(params, user)

    opc.iserver.attribute_service.read = disconnect_last
    with DisconnectingPLC(log=False) as plc:
        plc.register_area(SrvArea.DB, 1, bytearray(struct.pack(f">{COUNT}h", *range(COUNT))), read_only=True)
        plc.set_read_events_callback(plc.on_read)
        plc.start_to(HOST, 0)
        async with opc:
            control.send((plc.server_socket.getsockname()[1], opc.bserver.port, [n.to_string() for n in nodes]))
            await asyncio.to_thread(control.recv)


def start_servers(control, disconnects):
    logging.basicConfig(level=logging.ERROR)
    asyncio.run(serve(control, disconnects))


def resources():
    proc = Path("/proc/self")
    if not proc.exists():
        return {}
    status = dict(line.split(":", 1) for line in (proc / "status").read_text().splitlines())
    return dict(rss_kib=int(status["VmRSS"].split()[0]), threads=int(status["Threads"]),
                fds=len(list((proc / "fd").iterdir())))


def verify(endpoints, cycles, disconnects):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    from scan_ui.engine import Job
    from scan_ui.online_page import OnlinePage

    app = QApplication([])
    s7_port, opc_port, nodes = endpoints
    pages = [OnlinePage(), OnlinePage()]
    pages[0].host.setText(HOST)
    pages[0].port.setValue(s7_port)
    pages[0].import_targets(0, [dict(source=None, target=f"DB1.DBW{2 * i}", kind="Int") for i in range(COUNT)])
    pages[1].endpoint.setText(f"opc.tcp://{HOST}:{opc_port}")
    pages[1].import_targets(1, [dict(source=None, target=node, kind="") for node in nodes])
    batches = [0, 0]
    previous = [[None] * COUNT for _ in pages]
    errors = []
    progress = [time.monotonic()] * 2

    def finished(mode):
        page = pages[mode]
        cycle = batches[mode] // 2 + 1
        first = batches[mode] % 2 == 0
        failed = not first and cycle in disconnects
        rows = list(page.readings[mode].values())
        if len(rows) != COUNT or bool(page.poll_queue) != first:
            errors.append(f"mode {mode} cycle {cycle} unexpected batch or early session loss: {rows[-1:]}")
        for i, row in enumerate(rows[:-1] if first else rows):
            if failed:
                valid = row.failed and row.timestamp is None and row.value and row.value != str(i)
            else:
                refreshed = first or i == COUNT - 1
                valid = (not row.failed and row.timestamp is not None and row.value == str(i)
                         and (not refreshed or row.timestamp != previous[mode][i]))
            previous[mode][i] = row.timestamp
            if not valid:
                errors.append(f"mode {mode} cycle {cycle} expected failed={failed}, got {row}")
                break
        batches[mode] += 1
        progress[mode] = time.monotonic()
        if batches[mode] == cycles * 2:
            page.set_active(False)

    started = time.monotonic()
    for mode, page in enumerate(pages):
        page.idle.connect(lambda mode=mode: finished(mode))
        page.set_active(True)
    sampled = 0
    try:
        while min(batches) < 2 * cycles:
            time.sleep(0.01)
            app.processEvents()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            for mode, last in enumerate(progress):
                if batches[mode] < 2 * cycles and time.monotonic() - last > 25:
                    raise TimeoutError(f"mode {mode} stalled after {batches[mode]} batches")
            if errors:
                raise AssertionError(errors[0])
            done = min(batches) // 2
            if done > sampled and (done in (1, cycles) or done % max(1, cycles // 5) == 0):
                if any(page.busy for page in pages):
                    continue
                jobs = sum(len(page.findChildren(Job)) for page in pages)
                if jobs:
                    raise AssertionError(f"{jobs} jobs retained after completion")
                sampled = done
                print(f"cycles={done} elapsed={time.monotonic() - started:.1f}s jobs={jobs}", resources(), flush=True)
        gc.collect()
        print(f"per protocol: batches={cycles * 2} disconnects={len(disconnects)} "
              f"recoveries={len(disconnects)} final", resources(), flush=True)
    finally:
        for page in pages:
            page.set_active(False)
            if page.job:
                page.job.wait()
            page.close()


def main():
    parser = argparse.ArgumentParser(description="Test both online pages with loopback-only servers at normal refresh speed.")
    parser.add_argument("--cycles", type=int, default=61)
    parser.add_argument("--disconnect-every", type=int, default=5, help="drop every Nth cycle except the last")
    args = parser.parse_args()
    if not 2 <= args.disconnect_every < args.cycles:
        parser.error("require 2 <= disconnect-every < cycles to exercise loss and recovery")
    disconnects = range(args.disconnect_every, args.cycles, args.disconnect_every)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    logging.basicConfig(level=logging.ERROR)
    # Keep simulator allocations and sockets out of the client measurements.
    context = multiprocessing.get_context("spawn")
    control, child = context.Pipe()
    server = context.Process(target=start_servers, args=(child, disconnects))
    server.start()
    child.close()
    try:
        if not control.poll(30):
            raise TimeoutError("Loopback servers did not start")
        verify(control.recv(), args.cycles, disconnects)
    finally:
        if server.is_alive():
            control.send("stop")
        control.close()
        server.join(10)
        if server.is_alive():
            server.terminate()
            server.join()
    if server.exitcode:
        raise RuntimeError(f"Loopback servers exited with {server.exitcode}")


if __name__ == "__main__":
    main()
