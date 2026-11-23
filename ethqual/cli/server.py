"""CLI del servidor pasivo de diagnóstico Ethernet (ethqual)."""

from __future__ import annotations

import argparse
import logging
import platform
import socket
import threading
from collections.abc import Sequence

from ethqual.core.discovery import ServerBeacon
from ethqual.core.server_engine import handle_client_session

__all__ = ["build_parser", "main"]

logger = logging.getLogger("ethqual.server")


def _serve_client(
    conn: socket.socket, addr: tuple[str, int], iface: str | None, sem: threading.Semaphore
) -> None:
    try:
        logger.info("Sesión iniciada desde %s:%s", addr[0], addr[1])
        with conn:
            handle_client_session(conn, iface)
        logger.info("Sesión finalizada (%s:%s)", addr[0], addr[1])
    except Exception as exc:  # noqa: BLE001
        logger.error("Error en sesión (%s:%s): %s", addr[0], addr[1], exc)
    finally:
        sem.release()


def build_parser() -> argparse.ArgumentParser:
    """Construye el parser de argumentos de la CLI servidor."""
    parser = argparse.ArgumentParser(description="Servidor de diagnóstico Ethernet ethqual")
    parser.add_argument("--host", default="0.0.0.0", help="IP de escucha (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=5000, help="Puerto de control TCP (default: 5000)")
    parser.add_argument("--iface", default=None, help="Forzar nombre de interfaz NIC (opcional)")
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [ethqual-server] %(levelname)s: %(message)s",
        )
    parser = build_parser()
    args = parser.parse_args(argv)

    beacon = ServerBeacon(tcp_port=args.port)
    beacon.start()
    session_sem = threading.Semaphore(4)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((args.host, args.port))
        srv.listen(4)
        logger.info("Escuchando en %s:%s (SO: %s)", args.host, args.port, platform.system())
        try:
            while True:
                conn, addr = srv.accept()
                acquired = False
                try:
                    session_sem.acquire()
                    acquired = True
                    t = threading.Thread(
                        target=_serve_client,
                        args=(conn, addr, args.iface, session_sem),
                        daemon=True,
                    )
                    t.start()
                except BaseException:
                    conn.close()
                    if acquired:
                        session_sem.release()
                    raise
        except KeyboardInterrupt:
            logger.info("Detenido por el usuario.")
        finally:
            beacon.stop()
            beacon.join(timeout=2.0)


if __name__ == "__main__":
    main()
