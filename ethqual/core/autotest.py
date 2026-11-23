"""AutoTest de servicios de red (Gateway, DNS) y TDR por driver Linux (ethtool)."""

from __future__ import annotations

import platform
import re
import shutil
import socket
import subprocess
import time
from typing import Any

from ethqual.core.lldp import get_lldp_neighbor
from ethqual.core.metrics import (
    is_safe_interface_name,
    no_window_kwargs,
    run_ping,
    validate_ip_address,
)


def get_default_gateway() -> str | None:
    """Detecta la IP del gateway por defecto de forma multiplataforma."""
    system = platform.system()
    try:
        if system == "Linux":
            proc = subprocess.run(
                ["ip", "route", "show", "default"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            match = re.search(r"default\s+via\s+(\d+\.\d+\.\d+\.\d+)", proc.stdout)
            return match.group(1) if match else None
        if system == "Darwin":
            proc = subprocess.run(
                ["route", "-n", "get", "default"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            match = re.search(r"gateway:\s*(\d+\.\d+\.\d+\.\d+)", proc.stdout)
            return match.group(1) if match else None
        if system == "Windows":
            proc = subprocess.run(
                ["route", "print", "0.0.0.0"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
                **no_window_kwargs(),
            )
            candidates: list[tuple[int, str]] = []
            for line in proc.stdout.splitlines():
                m = re.search(
                    r"0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)\s+\d+\.\d+\.\d+\.\d+\s+(\d+)",
                    line,
                )
                if m:
                    candidates.append((int(m.group(2)), m.group(1)))
            if candidates:
                candidates.sort(key=lambda item: item[0])
                return candidates[0][1]
            match = re.search(
                r"0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)", proc.stdout
            )
            return match.group(1) if match else None
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def check_dns_resolution(hostname: str = "one.one.one.one") -> dict[str, Any]:
    """Mide el tiempo de resolución DNS del sistema sin fallar en redes aisladas."""
    start = time.perf_counter()
    try:
        ip = socket.gethostbyname(hostname)
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return {"ok": True, "target": hostname, "resolved_ip": ip, "elapsed_ms": elapsed_ms}
    except OSError as exc:
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return {
            "ok": False,
            "target": hostname,
            "resolved_ip": None,
            "elapsed_ms": elapsed_ms,
            "error": str(exc),
        }


def run_ethtool_cable_test(iface: str | None) -> dict[str, Any]:
    """Ejecuta `ethtool --cable-test <iface>` en Linux si el hardware/kernel lo soporta."""
    if platform.system() != "Linux":
        return {
            "supported": False,
            "reason": f"No soportado en {platform.system()} (solo Linux kernel 5.6+ con PHY compatible).",
            "pairs": {},
        }
    if not iface or iface == "lo" or not is_safe_interface_name(iface):
        return {"supported": False, "reason": "Interfaz no válida o loopback.", "pairs": {}}

    ethtool_bin = shutil.which("ethtool")
    if not ethtool_bin:
        return {"supported": False, "reason": "Binario `ethtool` no instalado.", "pairs": {}}

    try:
        proc = subprocess.run(
            [ethtool_bin, "--cable-test", iface],
            capture_output=True,
            text=True,
            timeout=6.0,
            check=False,
            **no_window_kwargs(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"supported": False, "reason": str(exc), "pairs": {}}

    output = f"{proc.stdout}\n{proc.stderr}".strip()
    if proc.returncode != 0:
        return {
            "supported": False,
            "reason": output or f"ethtool retornó código {proc.returncode} (requiere root o driver compatible).",
            "pairs": {},
        }

    pairs: dict[str, dict[str, Any]] = {}
    for line in output.splitlines():
        m_pair = re.search(r"Pair\s+([A-D]):\s*([^\n,]+)", line, re.IGNORECASE)
        if m_pair:
            pair_id = m_pair.group(1).upper()
            status_txt = m_pair.group(2).strip()
            m_dist = re.search(r"Fault\s+length:\s*([\d.]+)\s*m", line, re.IGNORECASE)
            pairs[pair_id] = {
                "status": status_txt,
                "fault_length_m": float(m_dist.group(1)) if m_dist else None,
            }

    return {"supported": bool(pairs), "raw_output": output, "pairs": pairs}


def check_ip_conflict_arp(target_ip: str | None) -> dict[str, Any]:
    """Verifica en la tabla ARP/Neighbor si múltiples MACs responden a la misma IP."""
    safe_ip = validate_ip_address(target_ip)
    if not safe_ip:
        return {"checked": False, "conflict_detected": False, "macs": []}

    system = platform.system()
    if system == "Windows":
        cmd = ["arp", "-a", safe_ip]
    elif system == "Darwin":
        cmd = ["arp", "-n", safe_ip]
    else:
        cmd = ["ip", "neigh", "show", safe_ip]

    ip_re = re.compile(rf"(?<![\d.]){re.escape(safe_ip)}(?![\d.])")
    mac_re = re.compile(r"([0-9a-fA-F]{1,2}(?:[:-][0-9a-fA-F]{1,2}){5})")
    macs: set[str] = set()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3.0, check=False, **no_window_kwargs())
        for line in proc.stdout.splitlines():
            if ip_re.search(line):
                m = mac_re.search(line)
                if m:
                    macs.add(m.group(1).lower().replace("-", ":"))
    except (OSError, subprocess.SubprocessError):
        return {"checked": False, "conflict_detected": False, "macs": []}

    return {
        "checked": True,
        "target_ip": safe_ip,
        "macs": sorted(macs),
        "conflict_detected": len(macs) > 1,
    }


def _parse_dhcp_offer(data: bytes, xid: bytes) -> tuple[bool, str | None]:
    """Valida BOOTREPLY + magic cookie + opción 53 (DHCPOFFER) y extrae opción 54."""
    if len(data) < 240 or data[0] != 2 or data[4:8] != xid or data[236:240] != b"\x63\x82\x53\x63":
        return False, None
    msg_type: int | None = None
    server_id: str | None = None
    idx = 240
    while idx < len(data):
        opt = data[idx]
        if opt == 0xFF:
            break
        if opt == 0x00:
            idx += 1
            continue
        if idx + 1 >= len(data):
            break
        opt_len = data[idx + 1]
        opt_val = data[idx + 2 : idx + 2 + opt_len]
        if len(opt_val) < opt_len:
            break
        if opt == 53 and opt_len == 1:
            msg_type = opt_val[0]
        elif opt == 54 and opt_len == 4:
            server_id = socket.inet_ntoa(opt_val)
        idx += 2 + opt_len
    return msg_type == 2, server_id


def detect_dhcp_servers(timeout_s: float = 1.5) -> dict[str, Any]:
    """Envía sonda DHCPDISCOVER (si el SO permite puerto 68) para detectar doble DHCP."""
    import os

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("0.0.0.0", 68))
        sock.settimeout(0.4)
    except OSError as exc:
        sock.close()
        return {
            "supported": False,
            "reason": f"Sin privilegios para puerto UDP 68 ({exc}).",
            "servers": [],
            "multiple_dhcp_detected": False,
        }

    xid = os.urandom(4)
    raw_mac = bytearray(os.urandom(6))
    raw_mac[0] = (raw_mac[0] & 0xFE) | 0x02
    mac_bytes = bytes(raw_mac)
    # Paquete BOOTP/DHCPDISCOVER mínimo (244 bytes)
    discover = (
        b"\x01\x01\x06\x00"
        + xid
        + b"\x00\x00\x80\x00"
        + b"\x00" * 16
        + mac_bytes
        + b"\x00" * 10
        + b"\x00" * 192
        + b"\x63\x82\x53\x63"
        + b"\x35\x01\x01"
        + b"\xff"
    )
    servers: set[str] = set()
    try:
        sock.sendto(discover, ("255.255.255.255", 67))
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline:
            try:
                data, addr = sock.recvfrom(1024)
            except socket.timeout:
                continue
            is_offer, server_id = _parse_dhcp_offer(data, xid)
            if is_offer:
                servers.add(server_id or addr[0])
    except OSError:
        pass
    finally:
        sock.close()

    return {
        "supported": True,
        "servers": sorted(servers),
        "multiple_dhcp_detected": len(servers) > 1,
    }


def run_network_autotest(
    iface: str | None,
    dns_target: str = "one.one.one.one",
    target_ip: str | None = None,
    check_dhcp: bool = False,
) -> dict[str, Any]:
    """Ejecuta AutoTest de servicios de red (Gateway, DNS, ARP/DHCP) y TDR PHY si está disponible."""
    gw = get_default_gateway()
    gw_ping = run_ping(gw, count=2, timeout_ms=800) if gw else None
    dns_res = check_dns_resolution(dns_target)
    cable_test = run_ethtool_cable_test(iface)
    lldp_res = get_lldp_neighbor(iface)
    arp_conflict = check_ip_conflict_arp(target_ip)
    dhcp_scan = detect_dhcp_servers() if check_dhcp else {
        "supported": False,
        "reason": "Escaneo DHCP no solicitado.",
        "servers": [],
        "multiple_dhcp_detected": False,
    }
    return {
        "gateway_ip": gw,
        "gateway_ping": gw_ping,
        "dns": dns_res,
        "ethtool_cable_test": cable_test,
        "lldp": lldp_res,
        "arp_conflict": arp_conflict,
        "dhcp_scan": dhcp_scan,
    }
