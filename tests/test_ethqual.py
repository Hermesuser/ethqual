"""Pruebas unitarias y de integración local para ethqual."""

from __future__ import annotations

import csv
import json
import socket
import struct
import sys
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ethqual.core import autotest, discovery, engine, lldp
from ethqual.core.discovery import DISCOVERY_MAGIC, ServerBeacon, discover_servers, run_port_blink
from ethqual.core.engine import DiagnosticConfig, evaluate_verdict
from ethqual.core.metrics import (
    analyze_link_negotiation,
    compute_nic_delta,
    is_safe_interface_name,
    validate_ip_address,
)
from ethqual.core.protocol import (
    BER_HEADER_FMT,
    ProtocolError,
    count_bit_differences,
    generate_deterministic_block,
    recv_control_msg,
    send_control_msg,
)
from ethqual.core.remediation import build_remediations
from ethqual.core.reports import (
    _code39_svg,
    _sanitize_csv_cell,
    write_html_report,
    write_labels_csv,
    write_labels_html,
)
from ethqual.core.server_engine import handle_client_session


class TestProtocol(unittest.TestCase):
    def test_control_message_roundtrip(self) -> None:
        s1, s2 = socket.socketpair()
        with s1, s2:
            payload = {"cmd": "HELLO", "seq": 1, "tags": ["a", "b"]}
            send_control_msg(s1, payload)
            received = recv_control_msg(s2)
            self.assertEqual(received, payload)

    def test_invalid_control_length_raises(self) -> None:
        s1, s2 = socket.socketpair()
        with s1, s2:
            s1.sendall(struct.pack("!I", 0))
            with self.assertRaises(ProtocolError):
                recv_control_msg(s2)

    def test_deterministic_block_and_bit_diff(self) -> None:
        b1 = generate_deterministic_block(42, 128)
        b2 = generate_deterministic_block(42, 128)
        self.assertEqual(b1, b2)
        self.assertEqual(len(b1), 128)

        corrupted = bytes([b1[0] ^ 0b00000101]) + b1[1:]
        self.assertEqual(count_bit_differences(b1, corrupted), 2)
        self.assertNotEqual(zlib.crc32(b1), zlib.crc32(corrupted))
        self.assertEqual(struct.calcsize(BER_HEADER_FMT), 16)


class TestMetricsAndVerdict(unittest.TestCase):
    def test_nic_delta_handles_reset(self) -> None:
        before = {
            "interface": "eth0",
            "errin": 10,
            "errout": 0,
            "dropin": 2,
            "dropout": 0,
            "bytes_sent": 1000,
            "bytes_recv": 2000,
            "packets_sent": 10,
            "packets_recv": 20,
            "os_physical_errors": {"rx_crc_errors": 1},
        }
        after = {
            "interface": "eth0",
            "errin": 4,  # menor que before (simula reset)
            "errout": 1,
            "dropin": 5,
            "dropout": 0,
            "bytes_sent": 2500,
            "bytes_recv": 2000,
            "packets_sent": 25,
            "packets_recv": 20,
            "os_physical_errors": {"rx_crc_errors": 3},
        }
        delta = compute_nic_delta(before, after)
        self.assertEqual(delta["counters"]["errin"], 0)
        self.assertEqual(delta["counters"]["errout"], 1)
        self.assertEqual(delta["counters"]["dropin"], 3)
        self.assertEqual(delta["os_physical_errors"]["rx_crc_errors"], 2)

    def test_link_degradation_1000_to_100(self) -> None:
        link = {"interface": "eth0", "is_up": True, "speed_mbps": 100, "duplex": "full", "mtu": 1500}
        delta = {"counters": {"errin": 0, "errout": 0, "dropin": 0, "dropout": 0}, "os_physical_errors": {}}
        res = analyze_link_negotiation(link, delta, expected_speed_mbps=1000, role="cliente")
        self.assertEqual(res["status"], "DEGRADADO")
        self.assertTrue(any("4-5 o 7-8" in f for f in res["findings"]))

    def test_evaluate_verdict_states(self) -> None:
        thresholds = {
            "expected_link_speed_mbps": 1000,
            "min_throughput_mbps": 500.0,
            "max_packet_loss_pct": 1.0,
            "max_nic_error_delta": 0,
            "max_ber": 0.0,
        }
        ok_phy = {"status": "OK", "total_nic_errors_delta": 0, "findings": []}
        deg_phy = {"status": "DEGRADADO", "total_nic_errors_delta": 0, "findings": ["100 Mbps"]}
        ok_conn = {"reachable": True, "packet_loss_pct": 0.0}
        ok_ber = {"corrupted_blocks": 0, "application_ber": 0.0}

        verdict, _ = evaluate_verdict(ok_conn, 920.0, ok_ber, ok_phy, ok_phy, thresholds)
        self.assertEqual(verdict, "APROBADO")

        verdict, _ = evaluate_verdict(ok_conn, 920.0, ok_ber, deg_phy, ok_phy, thresholds)
        self.assertEqual(verdict, "ADVERTENCIA")

        bad_ber = {"corrupted_blocks": 1, "application_ber": 1e-5}
        verdict, _ = evaluate_verdict(ok_conn, 920.0, bad_ber, ok_phy, ok_phy, thresholds)
        self.assertEqual(verdict, "FALLO")

        verdict, reasons = evaluate_verdict(
            ok_conn, 920.0, ok_ber, ok_phy, ok_phy, thresholds, reverse_throughput_mbps=95.0
        )
        self.assertEqual(verdict, "FALLO")
        self.assertTrue(any("Throughput reverso" in r for r in reasons))

        verdict, reasons = evaluate_verdict(
            ok_conn,
            920.0,
            ok_ber,
            ok_phy,
            ok_phy,
            thresholds,
            udp_jitter_results={"loss_pct": 2.5, "jitter_ms": 0.4},
        )
        self.assertEqual(verdict, "FALLO")
        self.assertTrue(any("Pérdida UDP" in r for r in reasons))

        verdict, reasons = evaluate_verdict(
            ok_conn,
            920.0,
            ok_ber,
            ok_phy,
            ok_phy,
            thresholds,
            full_duplex_results={
                "server_rx": {"throughput_mbps": 450.0},
                "client_rx": {"throughput_mbps": 900.0},
            },
        )
        self.assertEqual(verdict, "FALLO")
        self.assertTrue(any("Full-Duplex" in r for r in reasons))

        verdict, reasons = evaluate_verdict(
            ok_conn,
            920.0,
            ok_ber,
            ok_phy,
            ok_phy,
            thresholds,
            udp_sweep_results=[
                {"packet_size_bytes": 36, "pps_target": 5000, "server_rx": {"loss_pct": 3.2}}
            ],
        )
        self.assertEqual(verdict, "FALLO")
        self.assertTrue(any("Barrido UDP" in r for r in reasons))

    def test_build_remediations_for_100m_degradation(self) -> None:
        thresholds = {
            "expected_link_speed_mbps": 1000,
            "min_throughput_mbps": 500.0,
            "max_packet_loss_pct": 1.0,
            "max_nic_error_delta": 0,
            "max_ber": 0.0,
        }
        deg_phy = {
            "role": "cliente",
            "status": "DEGRADADO",
            "link_info": {"is_up": True, "speed_mbps": 100, "duplex": "full"},
            "total_nic_errors_delta": 0,
            "rx_crc_errors_delta": 0,
        }
        ok_phy = {
            "role": "servidor",
            "status": "OK",
            "link_info": {"is_up": True, "speed_mbps": 1000, "duplex": "full"},
            "total_nic_errors_delta": 0,
            "rx_crc_errors_delta": 0,
        }
        rems = build_remediations(
            {"reachable": True, "packet_loss_pct": 0.0},
            94.0,
            {"corrupted_blocks": 0},
            deg_phy,
            ok_phy,
            thresholds,
        )
        self.assertTrue(any("4-5" in r["cause"] for r in rems))
        self.assertTrue(any("umbral mínimo" in r["issue"] for r in rems))

    def test_filtered_icmp_with_tcp_ok_is_warning(self) -> None:
        thresholds = {
            "expected_link_speed_mbps": 1000,
            "min_throughput_mbps": 100.0,
            "max_packet_loss_pct": 1.0,
            "max_nic_error_delta": 0,
            "max_ber": 0.0,
        }
        ok_phy = {"status": "OK", "total_nic_errors_delta": 0, "findings": []}
        verdict, reasons = evaluate_verdict(
            {"reachable": False, "packet_loss_pct": 100.0},
            900.0,
            {"corrupted_blocks": 0, "application_ber": 0.0},
            ok_phy,
            ok_phy,
            thresholds,
            tcp_control_ok=True,
        )
        self.assertEqual(verdict, "ADVERTENCIA")
        self.assertTrue(any("ICMP bloqueado" in r for r in reasons))

    def test_diagnostic_config_clamps_bounds(self) -> None:
        cfg = DiagnosticConfig(server_ip="127.0.0.1", duration_s=0, streams=999, chunk_size=10)
        self.assertEqual(cfg.duration_s, 1)
        self.assertEqual(cfg.streams, 32)
        self.assertEqual(cfg.chunk_size, 1024)

    def test_discovery_beacon_and_port_blink(self) -> None:
        beacon = ServerBeacon(tcp_port=5099, listen_port=0)
        beacon.start()
        beacon.wait_ready(timeout=2.0)
        try:
            if beacon.bind_error is None and beacon.bound_port is not None:
                # Comprobar si el entorno permite envío UDP loopback (algunos sandboxes bloquean sendto)
                can_send_udp = True
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe_sock:
                    try:
                        probe_sock.sendto(b"{}", ("127.0.0.1", beacon.bound_port))
                    except PermissionError:
                        can_send_udp = False
                if can_send_udp:
                    servers = discover_servers(timeout_s=0.6, discovery_port=beacon.bound_port)
                    self.assertTrue(any(s["port"] == 5099 for s in servers))
        finally:
            beacon.stop()
            beacon.join(timeout=1.5)

        pulses: list[bool] = []
        cancel = threading.Event()

        def _on_pulse(state: bool) -> None:
            pulses.append(state)
            if state:
                cancel.set()

        run_port_blink("127.0.0.1", duration_s=1, port=15009, on_pulse=_on_pulse, cancel_event=cancel)
        self.assertIn(True, pulses)

    def test_html_and_csv_reports(self) -> None:
        import tempfile

        sample = {
            "metadata": {"project_name": "Obra X", "cable_id": "T-01", "technician": "Ana", "profile_name": "1G", "timestamp_utc": "2026-11-17T00:00:00Z"},
            "tests": {"connectivity_layer2": {"rtt_avg_ms": 0.3, "packet_loss_pct": 0.0}, "throughput": {"server_rx": {"throughput_mbps": 930.0}}, "data_integrity_ber": {"server_rx": {"corrupted_blocks": 0}}},
            "phy_link_diagnosis": {"client": {"link_info": {"speed_mbps": 1000}}, "server": {"link_info": {"speed_mbps": 1000}}},
            "network_autotest": {"lldp": {"neighbors": [{"switch_name": "SW-CORE", "port_id": "Gi1/0/5", "vlan_id": 10}]}},
            "verdict": "APROBADO",
            "verdict_reasons": [],
            "remediations": [],
        }
        with tempfile.TemporaryDirectory() as tmp:
            html_p = Path(tmp) / "rep.html"
            csv_p = Path(tmp) / "labels.csv"
            lbl_html_p = Path(tmp) / "labels.html"
            write_html_report(str(html_p), [sample])
            write_labels_csv(str(csv_p), [sample])
            write_labels_html(str(lbl_html_p), [sample])
            html_txt = html_p.read_text(encoding="utf-8")
            self.assertIn("T-01", html_txt)
            self.assertIn("SW-CORE / Gi1/0/5", html_txt)
            self.assertIn("<svg", html_txt)
            self.assertIn("viewport", html_txt)
            self.assertIn("table-wrap", html_txt)
            self.assertIn("Obra X,T-01,APROBADO,1000,930.0", csv_p.read_text(encoding="utf-8"))
            lbl_txt = lbl_html_p.read_text(encoding="utf-8")
            self.assertIn("<svg", lbl_txt)
            self.assertIn("@media(max-width:720px)", lbl_txt)

    def test_diagnostic_cancel_event(self) -> None:
        import threading
        from ethqual.core.engine import run_diagnostic, run_soak_test

        ev = threading.Event()
        ev.set()
        cfg = DiagnosticConfig(server_ip="127.0.0.1")
        with self.assertRaises(RuntimeError):
            run_diagnostic(cfg, cancel_event=ev)
        with self.assertRaises(RuntimeError):
            run_soak_test(cfg, rounds=2, interval_s=1, cancel_event=ev)

    def test_recv_ok_or_raise_handles_server_error(self) -> None:
        from ethqual.core.engine import _recv_ok_or_raise

        s1, s2 = socket.socketpair()
        with s1, s2:
            send_control_msg(s1, {"status": "ERROR", "error": "puerto ocupado"})
            with self.assertRaises(RuntimeError) as ctx:
                _recv_ok_or_raise(s2)
            self.assertIn("puerto ocupado", str(ctx.exception))

    def test_remediation_for_ip_conflict_and_dhcp(self) -> None:
        thresholds = {
            "expected_link_speed_mbps": 1000,
            "min_throughput_mbps": 100.0,
            "max_packet_loss_pct": 1.0,
            "max_nic_error_delta": 0,
            "max_ber": 0.0,
        }
        ok_phy = {"role": "cliente", "status": "OK", "link_info": {"is_up": True, "speed_mbps": 1000, "duplex": "full"}, "total_nic_errors_delta": 0}
        rems = build_remediations(
            {"reachable": True, "packet_loss_pct": 0.0},
            900.0,
            {"corrupted_blocks": 0},
            ok_phy,
            ok_phy,
            thresholds,
            autotest_results={
                "arp_conflict": {"conflict_detected": True, "target_ip": "192.168.1.50", "macs": ["aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02"]},
                "dhcp_scan": {"multiple_dhcp_detected": True, "servers": ["192.168.1.1", "192.168.1.254"]},
            },
        )
        self.assertTrue(any("Conflicto de IP" in r["issue"] for r in rems))
        self.assertTrue(any("servidores DHCP" in r["issue"] for r in rems))


class TestSecurityAndParsers(unittest.TestCase):
    def test_is_safe_interface_name(self) -> None:
        for valid in ("eth0", "en0", "enp0s3", "eth0.100", "br-lan0", "eth0:1"):
            self.assertTrue(is_safe_interface_name(valid), valid)
        for invalid in (None, "", "../etc/passwd", "eth0/../../x", "-c", "eth0;id", "eth 0", "a" * 65, "eth0\\x"):
            self.assertFalse(is_safe_interface_name(invalid), repr(invalid))

    def test_validate_ip_address(self) -> None:
        self.assertEqual(validate_ip_address("192.168.1.10"), "192.168.1.10")
        self.assertEqual(validate_ip_address(" 10.0.0.1 "), "10.0.0.1")
        self.assertEqual(validate_ip_address("::1"), "::1")
        for invalid in (None, "", "-c", "192.168.1.1; rm -rf /", "example.com", "999.999.999.999"):
            self.assertIsNone(validate_ip_address(invalid), repr(invalid))

    def test_reports_html_escape_raw_code39_and_csv_injection(self) -> None:
        sample = {
            "metadata": {
                "project_name": "=CMD|' /C calc'!A0 <script>alert(1)</script>",
                "cable_id": "A&B-01",
                "technician": "<b>Ana</b>",
                "profile_name": "1G",
                "timestamp_utc": "2026-11-18T00:00:00Z",
            },
            "tests": {
                "connectivity_layer2": {"rtt_avg_ms": 0.4, "packet_loss_pct": 0.0},
                "throughput": {"server_rx": {"throughput_mbps": 940.0}},
                "data_integrity_ber": {"server_rx": {"corrupted_blocks": 0}},
            },
            "phy_link_diagnosis": {
                "client": {"link_info": {"speed_mbps": 1000}},
                "server": {"link_info": {"speed_mbps": 1000}},
            },
            "network_autotest": {"lldp": {"neighbors": []}},
            "verdict": "APROBADO",
            "verdict_reasons": [],
            "remediations": [{"action": "Revisar <img src=x onerror=1>"}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            html_p = Path(tmp) / "rep.html"
            lbl_html_p = Path(tmp) / "labels.html"
            csv_p = Path(tmp) / "labels.csv"

            write_html_report(str(html_p), [sample])
            write_labels_html(str(lbl_html_p), [sample])
            write_labels_csv(str(csv_p), [sample])

            html_txt = html_p.read_text(encoding="utf-8")
            self.assertNotIn("<script>alert(1)</script>", html_txt)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_txt)
            self.assertNotIn("<img src=x onerror=1>", html_txt)
            self.assertIn("A&amp;B-01", html_txt)
            # El código de barras debe codificar el cable_id crudo ("A&B-01"), no "&amp;"
            self.assertIn(_code39_svg("A&B-01", 18), html_txt)
            self.assertNotIn(_code39_svg("A&amp;B-01", 18), html_txt)

            lbl_txt = lbl_html_p.read_text(encoding="utf-8")
            self.assertIn(_code39_svg("A&B-01", 22), lbl_txt)
            self.assertNotIn(_code39_svg("A&amp;B-01", 22), lbl_txt)

            with csv_p.open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.reader(fh))
            self.assertTrue(rows[1][0].startswith("'="))

        for dangerous in ("=1+1", "+SUM(A1)", "-cmd", "@HYPERLINK"):
            self.assertEqual(_sanitize_csv_cell(dangerous), f"'{dangerous}")
        self.assertEqual(_sanitize_csv_cell("TOMA-01"), "TOMA-01")

    def test_check_ip_conflict_arp_exact_ip_boundary(self) -> None:
        arp_output = (
            "? (192.168.1.10) at aa:bb:cc:dd:ee:01 on en0\n"
            "? (192.168.1.100) at aa:bb:cc:dd:ee:02 on en0\n"
            "? (192.168.1.1) at 11:22:33:44:55:66 on en0\n"
        )
        fake_proc = mock.Mock(returncode=0, stdout=arp_output)
        with mock.patch("ethqual.core.autotest.subprocess.run", return_value=fake_proc):
            res = autotest.check_ip_conflict_arp("192.168.1.1")
        self.assertTrue(res["checked"])
        self.assertFalse(res["conflict_detected"])
        self.assertEqual(res["macs"], ["11:22:33:44:55:66"])

        bad = autotest.check_ip_conflict_arp("-a")
        self.assertFalse(bad["checked"])

    def test_lldp_parses_lldpctl_and_networkctl(self) -> None:
        lldpctl_json = json.dumps({
            "lldp": {
                "interface": [
                    {
                        "eth0": {
                            "chassis": {"SW-ACCESS-01": {}},
                            "port": {"id": {"value": "Gi0/12"}, "descr": "Piso 2"},
                            "vlan": {"vlan-id": 20},
                        }
                    }
                ]
            }
        })
        with (
            mock.patch("ethqual.core.lldp.platform.system", return_value="Linux"),
            mock.patch("ethqual.core.lldp.shutil.which", side_effect=lambda b: "/usr/sbin/lldpctl" if b == "lldpctl" else None),
            mock.patch("ethqual.core.lldp.subprocess.run", return_value=mock.Mock(returncode=0, stdout=lldpctl_json)),
        ):
            res = lldp.get_lldp_neighbor("eth0")
        self.assertTrue(res["supported"])
        self.assertEqual(res["source"], "lldpctl")
        self.assertEqual(res["neighbors"][0]["switch_name"], "SW-ACCESS-01")
        self.assertEqual(res["neighbors"][0]["port_id"], "Gi0/12")
        self.assertEqual(res["neighbors"][0]["vlan_id"], 20)

        netctl_out = (
            "LINK             CHASSIS ID          SYSTEM NAME      PORT ID           PORT DESCRIPTION\n"
            "eth0             00:11:22:33:44:55   SW-CORE-02       Ethernet1/5       Uplink\n"
        )
        with (
            mock.patch("ethqual.core.lldp.platform.system", return_value="Linux"),
            mock.patch("ethqual.core.lldp.shutil.which", side_effect=lambda b: "/bin/networkctl" if b == "networkctl" else None),
            mock.patch("ethqual.core.lldp.subprocess.run", return_value=mock.Mock(returncode=0, stdout=netctl_out)),
        ):
            res2 = lldp.get_lldp_neighbor("eth0")
        self.assertTrue(res2["supported"])
        self.assertEqual(res2["source"], "networkctl")
        self.assertEqual(res2["neighbors"][0]["switch_name"], "SW-CORE-02")

        with mock.patch("ethqual.core.lldp.platform.system", return_value="Linux"):
            bad = lldp.get_lldp_neighbor("../eth0")
        self.assertFalse(bad["supported"])

    def test_discovery_beacon_validates_magic_with_mock_socket(self) -> None:
        sent_packets: list[tuple[bytes, tuple[str, int]]] = []
        beacon_ref: list[ServerBeacon] = []
        incoming = iter([
            (b"DISCOVER", ("192.168.1.50", 40001)),
            (json.dumps({"magic": "wrong", "cmd": "DISCOVER"}).encode("utf-8"), ("192.168.1.50", 40002)),
            (json.dumps({"magic": DISCOVERY_MAGIC, "cmd": "PING"}).encode("utf-8"), ("192.168.1.50", 40003)),
            (json.dumps({"magic": DISCOVERY_MAGIC, "cmd": "DISCOVER"}).encode("utf-8"), ("192.168.1.50", 40004)),
        ])

        class _FakeUdpSocket:
            def setsockopt(self, *_args: object) -> None:
                pass

            def bind(self, _addr: object) -> None:
                pass

            def getsockname(self) -> tuple[str, int]:
                return ("0.0.0.0", 54321)

            def settimeout(self, _t: float) -> None:
                pass

            def recvfrom(self, _n: int) -> tuple[bytes, tuple[str, int]]:
                try:
                    return next(incoming)
                except StopIteration:
                    beacon_ref[0].stop()
                    raise socket.timeout()

            def sendto(self, data: bytes, addr: tuple[str, int]) -> int:
                sent_packets.append((data, addr))
                return len(data)

            def close(self) -> None:
                pass

        with mock.patch.object(discovery.socket, "socket", return_value=_FakeUdpSocket()):
            beacon = ServerBeacon(tcp_port=5123, listen_port=0)
            beacon_ref.append(beacon)
            beacon.start()
            beacon.wait_ready(timeout=2.0)
            beacon.join(timeout=2.0)

        self.assertEqual(beacon.bound_port, 54321)
        self.assertEqual(len(sent_packets), 1)
        payload, addr = sent_packets[0]
        self.assertEqual(addr, ("192.168.1.50", 40004))
        decoded = json.loads(payload.decode("utf-8"))
        self.assertEqual(decoded["magic"], DISCOVERY_MAGIC)
        self.assertEqual(decoded["port"], 5123)


class TestServerSessionAndEngine(unittest.TestCase):
    def test_handle_client_session_handles_type_error_on_malformed_json(self) -> None:
        s_client, s_server = socket.socketpair()

        class _InetProxy:
            def __init__(self, inner: socket.socket) -> None:
                self._inner = inner

            def getsockname(self) -> tuple[str, int]:
                return ("127.0.0.1", 5000)

            def getpeername(self) -> tuple[str, int]:
                return ("127.0.0.1", 55000)

            def __getattr__(self, name: str) -> object:
                return getattr(self._inner, name)

        t = threading.Thread(target=handle_client_session, args=(_InetProxy(s_server), "lo0"), daemon=True)
        t.start()
        try:
            with s_client:
                # duration_s=None provoca TypeError en int(None) y debe responder ERROR sin tumbar la sesión
                send_control_msg(s_client, {"cmd": "START_THROUGHPUT", "duration_s": None})
                err_resp = recv_control_msg(s_client)
                self.assertEqual(err_resp["status"], "ERROR")

                send_control_msg(s_client, {"cmd": "BYE"})
                bye_resp = recv_control_msg(s_client)
                self.assertEqual(bye_resp["status"], "OK")
        finally:
            t.join(timeout=2.0)
            s_server.close()

    def test_udp_jitter_not_overwritten_by_udp_sweep(self) -> None:
        ok_link = mock.Mock(to_dict=lambda: {"interface": "en0", "is_up": True, "speed_mbps": 1000, "duplex": "full", "mtu": 1500})
        snap_dict = {
            "interface": "en0", "errin": 0, "errout": 0, "dropin": 0, "dropout": 0,
            "bytes_sent": 0, "bytes_recv": 0, "packets_sent": 0, "packets_recv": 0, "os_physical_errors": {},
        }
        ok_snap = mock.Mock(to_dict=lambda: dict(snap_dict))

        sent_cmds: list[str] = []
        get_results_calls = 0

        def _fake_send(_sock: object, payload: dict[str, object]) -> None:
            sent_cmds.append(str(payload.get("cmd")))

        def _fake_recv(_sock: object) -> dict[str, object]:
            nonlocal get_results_calls
            cmd = sent_cmds[-1]
            if cmd == "HELLO":
                return {"status": "OK", "os": "Darwin", "hostname": "srv", "server_ip": "127.0.0.1", "interface": "en0", "link_info": ok_link.to_dict()}
            if cmd == "SNAPSHOT_NIC":
                return {"status": "OK", "snapshot": dict(snap_dict)}
            if cmd in ("START_THROUGHPUT", "START_BER", "START_UDP_JITTER"):
                return {"status": "READY", "data_port": 55555}
            if cmd == "GET_RESULTS":
                get_results_calls += 1
                if get_results_calls == 1:
                    return {"status": "OK", "results": {"udp_jitter": {"jitter_ms": 0.42, "loss_pct": 0.1}}}
                if get_results_calls == 2:
                    return {"status": "OK", "results": {"udp_jitter": {"jitter_ms": 9.99, "loss_pct": 5.0}}}
                return {
                    "status": "OK",
                    "results": {
                        "throughput": {"throughput_mbps": 920.0},
                        "ber": {"corrupted_blocks": 0, "application_ber": 0.0},
                        "udp_jitter": {"jitter_ms": 9.99, "loss_pct": 5.0},
                    },
                }
            return {"status": "OK"}

        class _DummyCtrl:
            def __enter__(self) -> "_DummyCtrl":
                return self

            def __exit__(self, *_args: object) -> None:
                pass

            def settimeout(self, _t: float) -> None:
                pass

            def getsockname(self) -> tuple[str, int]:
                return ("127.0.0.1", 51111)

        cfg = DiagnosticConfig(
            server_ip="127.0.0.1",
            duration_s=1,
            udp_jitter=True,
            udp_duration_s=1,
            udp_pps=10,
            udp_sweep=True,
            udp_sweep_sizes=(36,),
            udp_sweep_pps=(500,),
            udp_sweep_duration_s=1,
        )
        with (
            mock.patch.object(engine.socket, "create_connection", return_value=_DummyCtrl()),
            mock.patch.object(engine, "send_control_msg", side_effect=_fake_send),
            mock.patch.object(engine, "_recv_ok_or_raise", side_effect=_fake_recv),
            mock.patch.object(engine, "run_ping", return_value={"reachable": True, "packet_loss_pct": 0.0, "rtt_avg_ms": 0.2}),
            mock.patch.object(engine, "get_arp_mac", return_value="aa:bb:cc:dd:ee:ff"),
            mock.patch.object(engine, "detect_interface_by_ip", return_value="en0"),
            mock.patch.object(engine, "get_link_info", return_value=ok_link),
            mock.patch.object(engine, "get_nic_snapshot", return_value=ok_snap),
            mock.patch.object(engine, "_run_throughput_sender", return_value={"bytes_sent": 1000, "throughput_mbps": 920.0}),
            mock.patch.object(engine, "_run_ber_sender", return_value={"blocks_sent": 10}),
            mock.patch.object(engine, "_run_udp_jitter_sender", return_value={"packets_sent": 10, "packet_size_bytes": 36}),
            mock.patch.object(
                engine,
                "run_network_autotest",
                return_value={"lldp": {"neighbors": []}, "ethtool_cable_test": {"supported": False}},
            ),
        ):
            report = engine.run_diagnostic(cfg)

        self.assertEqual(report["tests"]["udp_jitter"]["server_rx"]["jitter_ms"], 0.42)
        self.assertEqual(report["tests"]["udp_sweep"][0]["server_rx"]["jitter_ms"], 9.99)

    def test_verdict_and_remediations_consistency(self) -> None:
        thresholds = {
            "expected_link_speed_mbps": 1000,
            "min_throughput_mbps": 100.0,
            "max_packet_loss_pct": 1.0,
            "max_nic_error_delta": 0,
            "max_ber": 0.0,
        }
        ok_conn = {"reachable": True, "packet_loss_pct": 0.0}
        ok_ber = {"corrupted_blocks": 0, "application_ber": 0.0}
        ok_phy = {"role": "cliente", "status": "OK", "total_nic_errors_delta": 0, "rx_crc_errors_delta": 0, "findings": []}

        warn_phy = {"role": "cliente", "status": "ADVERTENCIA", "total_nic_errors_delta": 0, "rx_crc_errors_delta": 0, "findings": ["Half-duplex"]}
        verdict, _ = evaluate_verdict(ok_conn, 900.0, ok_ber, warn_phy, ok_phy, thresholds)
        self.assertEqual(verdict, "ADVERTENCIA")

        crc_phy = {"role": "servidor", "status": "OK", "total_nic_errors_delta": 0, "rx_crc_errors_delta": 3, "findings": []}
        verdict, reasons = evaluate_verdict(ok_conn, 900.0, ok_ber, ok_phy, crc_phy, thresholds)
        self.assertEqual(verdict, "ADVERTENCIA")
        self.assertTrue(any("CRC" in r for r in reasons))

        verdict_arp, _ = evaluate_verdict(
            ok_conn, 900.0, ok_ber, ok_phy, ok_phy, thresholds,
            autotest_results={"arp_conflict": {"conflict_detected": True, "target_ip": "10.0.0.5", "macs": ["aa:aa:aa:aa:aa:01", "aa:aa:aa:aa:aa:02"]}},
        )
        self.assertEqual(verdict_arp, "FALLO")

        verdict_dhcp, _ = evaluate_verdict(
            ok_conn, 900.0, ok_ber, ok_phy, ok_phy, thresholds,
            autotest_results={"dhcp_scan": {"multiple_dhcp_detected": True, "servers": ["10.0.0.1", "10.0.0.2"]}},
        )
        self.assertEqual(verdict_dhcp, "ADVERTENCIA")

        rems = build_remediations(
            {"reachable": False, "packet_loss_pct": 100.0},
            900.0,
            ok_ber,
            ok_phy,
            ok_phy,
            thresholds,
            tcp_control_ok=True,
        )
        self.assertTrue(any(r["severity"] == "ADVERTENCIA" and "ICMP" in r["issue"] for r in rems))
        self.assertFalse(any(r["severity"] == "FALLO" for r in rems))

    def test_snapshot_nic_rejects_invalid_label(self) -> None:
        s_client, s_server = socket.socketpair()

        class _InetProxy:
            def __init__(self, inner: socket.socket) -> None:
                self._inner = inner

            def getsockname(self) -> tuple[str, int]:
                return ("127.0.0.1", 5000)

            def getpeername(self) -> tuple[str, int]:
                return ("127.0.0.1", 55001)

            def __getattr__(self, name: str) -> object:
                return getattr(self._inner, name)

        t = threading.Thread(target=handle_client_session, args=(_InetProxy(s_server), "lo0"), daemon=True)
        t.start()
        try:
            with s_client:
                send_control_msg(s_client, {"cmd": "SNAPSHOT_NIC", "label": "arbitrary_key"})
                resp = recv_control_msg(s_client)
                self.assertEqual(resp["status"], "ERROR")

                send_control_msg(s_client, {"cmd": "BYE"})
                self.assertEqual(recv_control_msg(s_client)["status"], "OK")
        finally:
            t.join(timeout=2.0)
            s_server.close()

    def test_count_bit_differences_large_chunked_buffers(self) -> None:
        size = 133120  # 130 KiB (> 2 bloques de 64 KiB)
        buf_a = bytearray(b"\xAA" * size)
        buf_b = bytearray(buf_a)
        buf_b[0] ^= 0b00000001        # +1 bit
        buf_b[65535] ^= 0b00000011    # +2 bits (borde bloque 1)
        buf_b[65536] ^= 0b00000001    # +1 bit  (inicio bloque 2)
        buf_b[-1] ^= 0b10000000       # +1 bit  (bloque 3)
        self.assertEqual(count_bit_differences(bytes(buf_a), bytes(buf_b)), 5)

    def test_run_soak_test_preserves_failed_round_reasons_and_remediations(self) -> None:
        r1 = {
            "verdict": "FALLO",
            "verdict_reasons": ["Throughput bajo: 80 Mbps"],
            "remediations": [{"severity": "FALLO", "issue": "Throughput bajo", "cause": "Cable", "action": "Revisar"}],
            "tests": {"throughput": {"server_rx": {"throughput_mbps": 80.0}}},
        }
        r2 = {
            "verdict": "APROBADO",
            "verdict_reasons": [],
            "remediations": [],
            "tests": {"throughput": {"server_rx": {"throughput_mbps": 930.0}}},
        }
        cfg = DiagnosticConfig(server_ip="127.0.0.1")
        with mock.patch.object(engine, "run_diagnostic", side_effect=[r1, r2]):
            final = engine.run_soak_test(cfg, rounds=2, interval_s=0)

        self.assertEqual(final["verdict"], "FALLO")
        self.assertTrue(any("[Ronda 1]" in r and "Throughput bajo" in r for r in final["verdict_reasons"]))
        self.assertEqual(len(final["remediations"]), 1)
        self.assertEqual(final["soak_summary"]["failed_rounds"], 1)
        self.assertEqual(final["soak_summary"]["passed_rounds"], 1)

    def test_cli_precedence_and_udp_sweep_validation(self) -> None:
        import client as client_cli

        captured: list[DiagnosticConfig] = []
        fake_report = {
            "verdict": "APROBADO",
            "verdict_reasons": [],
            "tests": {
                "throughput": {"server_rx": {"throughput_mbps": 910.0}},
                "connectivity_layer2": {"packet_loss_pct": 0.0},
                "data_integrity_ber": {"server_rx": {"application_ber": 0.0}},
            },
        }

        def _capture_diag(cfg: DiagnosticConfig, **_kwargs: object) -> dict[str, object]:
            captured.append(cfg)
            return fake_report

        with tempfile.TemporaryDirectory() as tmp:
            out_path = str(Path(tmp) / "out.json")
            argv = [
                "client.py",
                "--server", "127.0.0.1",
                "--profile", "1000BASE-T Oficina",
                "--streams", "8",
                "--min-throughput", "500",
                "--output", out_path,
            ]
            with (
                mock.patch.object(sys, "argv", argv),
                mock.patch.object(client_cli, "run_diagnostic", side_effect=_capture_diag),
            ):
                client_cli.main()

        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0].streams, 8)
        self.assertEqual(captured[0].min_throughput_mbps, 500.0)
        self.assertTrue(captured[0].reverse)  # heredado del perfil 1000BASE-T Oficina

        for bad_args in (
            ["client.py", "--server", "127.0.0.1", "--udp-sweep-sizes", "10"],
            ["client.py", "--server", "127.0.0.1", "--udp-sweep-pps", "abc"],
        ):
            with mock.patch.object(sys, "argv", bad_args), mock.patch("sys.stderr"):
                with self.assertRaises(SystemExit) as ctx:
                    client_cli.main()
                self.assertEqual(ctx.exception.code, 2)


class TestRound3Refactor(unittest.TestCase):
    def test_cli_package_and_root_wrappers(self) -> None:
        import client as root_client
        import server as root_server
        from ethqual.cli import client as pkg_client
        from ethqual.cli import server as pkg_server

        self.assertIs(root_client.build_parser, pkg_client.build_parser)
        self.assertIs(root_server.build_parser, pkg_server.build_parser)
        self.assertTrue(callable(root_client.main))
        self.assertTrue(callable(root_server.main))

        c_args = pkg_client.build_parser().parse_args(["--server", "192.168.1.20", "--streams", "4"])
        self.assertEqual(c_args.server, "192.168.1.20")
        self.assertEqual(c_args.streams, 4)

        s_args = pkg_server.build_parser().parse_args(["--host", "127.0.0.1", "--port", "5050"])
        self.assertEqual(s_args.host, "127.0.0.1")
        self.assertEqual(s_args.port, 5050)

    def test_write_markdown_summary_and_engine_reexport(self) -> None:
        from ethqual.core.reports import write_markdown_summary

        self.assertIs(engine.write_markdown_summary, write_markdown_summary)
        sample = {
            "metadata": {
                "timestamp_utc": "2026-11-18T00:00:00Z",
                "client": {"hostname": "nb-cli", "ip": "192.168.50.10", "interface": "en0"},
                "server": {"hostname": "nb-srv", "ip": "192.168.50.20", "interface": "eth0"},
            },
            "verdict": "APROBADO",
            "verdict_reasons": [],
            "tests": {
                "connectivity_layer2": {"rtt_avg_ms": 0.3, "packet_loss_pct": 0.0, "arp_mac": "aa:bb:cc:dd:ee:ff"},
                "throughput": {"server_rx": {"throughput_mbps": 935.0, "streams": 2}},
                "data_integrity_ber": {"server_rx": {"corrupted_blocks": 0, "application_ber": 0.0}},
            },
            "phy_link_diagnosis": {
                "client": {"status": "OK", "link_info": {"speed_mbps": 1000, "duplex": "full"}, "total_nic_errors_delta": 0},
                "server": {"status": "OK", "link_info": {"speed_mbps": 1000, "duplex": "full"}, "total_nic_errors_delta": 0},
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            md_path = Path(tmp) / "resumen.md"
            write_markdown_summary(str(md_path), sample)
            md_txt = md_path.read_text(encoding="utf-8")
            self.assertIn("APROBADO", md_txt)
            self.assertIn("935.0", md_txt)

    def test_gui_storage_prefs_and_corrupt_autosave(self) -> None:
        from ethqual.gui.storage import append_autosave, load_autosave, load_prefs, save_prefs

        with tempfile.TemporaryDirectory() as tmp:
            prefs_file = Path(tmp) / "prefs.json"
            payload = {"project": "Obra Sur", "port": 5000, "window_w": 960}
            save_prefs(payload, path=prefs_file)
            self.assertEqual(load_prefs(path=prefs_file), payload)

            autosave_file = Path(tmp) / "last_session.jsonl"
            append_autosave({"verdict": "APROBADO", "id": 1}, path=autosave_file)
            with autosave_file.open("a", encoding="utf-8") as fh:
                fh.write("{corrupt json line\n")
                fh.write("[1, 2, 3]\n")
                fh.write("\n")
            append_autosave({"verdict": "ADVERTENCIA", "id": 2}, path=autosave_file)

            loaded = load_autosave(path=autosave_file)
            self.assertEqual(len(loaded), 2)
            self.assertEqual([r["id"] for r in loaded], [1, 2])

    def test_gui_styles_headless_import(self) -> None:
        from ethqual.gui.styles import APP_STYLESHEET, GUIDE_HTML

        self.assertIn("QMainWindow", APP_STYLESHEET)
        self.assertIn("Buscar LAN", GUIDE_HTML)
        self.assertIn("Wiggle Test", GUIDE_HTML)

    def test_wiggle_core_module(self) -> None:
        from ethqual.core.wiggle import MAX_DURATION_S, run_wiggle_client

        self.assertEqual(MAX_DURATION_S, 120)
        self.assertTrue(callable(run_wiggle_client))


if __name__ == "__main__":
    unittest.main()
