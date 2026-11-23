"""Cliente de protocolo Wiggle Test (sondas UDP continuas para detectar micro-cortes)."""

from __future__ import annotations

import socket
import struct
import threading
import time
from collections.abc import Callable
from typing import Any

from ethqual.core.protocol import UDP_HEADER_FMT, recv_control_msg, send_control_msg

MAX_DURATION_S = 120


def run_wiggle_client(
    server_ip: str,
    port: int,
    *,
    max_duration_s: int = MAX_DURATION_S,
    burst_size: int = 10,
    interval_s: float = 0.03,
    on_sample: Callable[[float, float], None] | None = None,
    on_log: Callable[[str], None] | None = None,
    stop_event: threading.Event | None = None,
    on_sockets: Callable[[socket.socket | None, socket.socket | None], None] | None = None,
) -> dict[str, Any]:
    """Negocia START_WIGGLE y envía ráfagas UDP de eco para medir pérdida y RTT en vivo."""
    effective_dur = max(5, min(300, int(max_duration_s)))
    burst = max(1, int(burst_size))
    pause_s = max(0.0, float(interval_s))

    samples = 0
    total_sent = 0
    total_received = 0
    ctrl_sock: socket.socket | None = None
    udp_sock: socket.socket | None = None

    def _is_stopped() -> bool:
        return stop_event is not None and stop_event.is_set()

    try:
        with socket.create_connection((server_ip, port), timeout=10.0) as ctrl:
            ctrl_sock = ctrl
            if on_sockets is not None:
                on_sockets(ctrl_sock, udp_sock)
            ctrl.settimeout(10.0)
            send_control_msg(ctrl, {"cmd": "START_WIGGLE", "max_duration_s": effective_dur})
            ready = recv_control_msg(ctrl)
            if ready.get("status") != "READY" or "data_port" not in ready:
                err_msg = ready.get("error", "El servidor rechazó START_WIGGLE.")
                raise RuntimeError(str(err_msg))
            udp_port = int(ready["data_port"])
            if on_log is not None:
                on_log(f"Wiggle Test iniciado contra {server_ip}:{udp_port} (máx. {effective_dur} s).")

            deadline = time.monotonic() + effective_dur
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                udp_sock = udp
                if on_sockets is not None:
                    on_sockets(ctrl_sock, udp_sock)
                udp.settimeout(0.05)
                seq = 0
                while not _is_stopped() and time.monotonic() < deadline:
                    sent_actual = 0
                    received = 0
                    rtts: list[float] = []
                    for _ in range(burst):
                        if _is_stopped() or time.monotonic() >= deadline:
                            break
                        t0 = time.perf_counter()
                        pkt = struct.pack(UDP_HEADER_FMT, seq, t0) + b"\x55" * 32
                        seq += 1
                        udp.sendto(pkt, (server_ip, udp_port))
                        sent_actual += 1
                        try:
                            _data, _ = udp.recvfrom(512)
                            received += 1
                            rtts.append((time.perf_counter() - t0) * 1000.0)
                        except socket.timeout:
                            pass
                        if pause_s > 0:
                            if stop_event is not None:
                                if stop_event.wait(pause_s):
                                    break
                            else:
                                time.sleep(pause_s)
                    if _is_stopped() or sent_actual == 0:
                        break
                    total_sent += sent_actual
                    total_received += received
                    samples += 1
                    loss_pct = round(((sent_actual - received) / sent_actual) * 100.0, 1)
                    avg_rtt = round(sum(rtts) / len(rtts), 2) if rtts else 0.0
                    if on_sample is not None:
                        on_sample(loss_pct, avg_rtt)
                try:
                    udp.sendto(b"WIGGLE_STOP", (server_ip, udp_port))
                except OSError:
                    pass
            if not _is_stopped():
                try:
                    send_control_msg(ctrl, {"cmd": "BYE"})
                except OSError:
                    pass
            if on_log is not None:
                on_log(f"Wiggle Test finalizado ({samples} muestras).")
    finally:
        if on_sockets is not None:
            on_sockets(None, None)

    return {
        "samples": samples,
        "total_sent": total_sent,
        "total_received": total_received,
    }
