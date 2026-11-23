"""Hilos en segundo plano (QThread) para la interfaz gráfica de ethqual."""

from __future__ import annotations

import platform
import socket
import threading

from PySide6.QtCore import QThread, Signal

from ethqual.core.discovery import ServerBeacon, discover_servers, run_port_blink
from ethqual.core.engine import DiagnosticConfig, run_diagnostic, run_soak_test
from ethqual.core.server_engine import handle_client_session
from ethqual.core.wiggle import MAX_DURATION_S as WIGGLE_MAX_DURATION_S, run_wiggle_client


class DiagnosticWorker(QThread):
    """Hilo en segundo plano para ejecutar la batería de pruebas sin bloquear la UI."""

    progress = Signal(int, str)
    finished_report = Signal(dict)
    failed = Signal(str)

    def __init__(self, cfg: DiagnosticConfig, soak_rounds: int = 1, soak_interval_s: int = 10) -> None:
        super().__init__()
        self.cfg = cfg
        self.soak_rounds = soak_rounds
        self.soak_interval_s = soak_interval_s
        self.cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            if self.soak_rounds > 1:
                report = run_soak_test(
                    self.cfg,
                    rounds=self.soak_rounds,
                    interval_s=self.soak_interval_s,
                    on_progress=lambda pct, msg: self.progress.emit(pct, msg),
                    cancel_event=self.cancel_event,
                )
            else:
                report = run_diagnostic(
                    self.cfg,
                    on_progress=lambda pct, msg: self.progress.emit(pct, msg),
                    cancel_event=self.cancel_event,
                )
            self.finished_report.emit(report)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class ServerWorker(QThread):
    """Hilo pasivo del servidor con parada limpia por evento y cierre de sesiones."""

    log_line = Signal(str)
    stopped = Signal()
    failed = Signal(str)

    def __init__(self, host: str, port: int, iface: str | None) -> None:
        super().__init__()
        self.host = host
        self.port = port
        self.iface = iface
        self._stop_event = threading.Event()
        self._conns_lock = threading.Lock()
        self._active_conns: set[socket.socket] = set()

    def request_stop(self) -> None:
        self._stop_event.set()
        with self._conns_lock:
            conns = list(self._active_conns)
        for conn in conns:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass

    def _emit_log(self, msg: str) -> None:
        if self._stop_event.is_set():
            return
        try:
            self.log_line.emit(msg)
        except RuntimeError:
            pass

    def run(self) -> None:
        beacon = ServerBeacon(tcp_port=self.port)
        beacon.start()
        session_sem = threading.Semaphore(4)
        session_threads: list[threading.Thread] = []

        def _serve(conn: socket.socket, addr: tuple[str, int]) -> None:
            try:
                self._emit_log(f"Sesión iniciada desde {addr[0]}:{addr[1]}")
                with conn:
                    handle_client_session(conn, self.iface)
                self._emit_log(f"Sesión finalizada ({addr[0]}:{addr[1]})")
            except Exception as sess_exc:  # noqa: BLE001
                self._emit_log(
                    f"[ERROR sesión {addr[0]}:{addr[1]}] {sess_exc}"
                )
            finally:
                with self._conns_lock:
                    self._active_conns.discard(conn)
                session_sem.release()

        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind((self.host, self.port))
                srv.listen(4)
                srv.settimeout(0.5)
                self._emit_log(
                    f"Escuchando en {self.host}:{self.port} ({platform.system()}) + Beacon LAN activo"
                )
                while not self._stop_event.is_set():
                    try:
                        conn, addr = srv.accept()
                    except socket.timeout:
                        continue
                    acquired = False
                    while not self._stop_event.is_set():
                        if session_sem.acquire(timeout=0.5):
                            acquired = True
                            break
                    if not acquired:
                        try:
                            conn.close()
                        except OSError:
                            pass
                        break
                    with self._conns_lock:
                        self._active_conns.add(conn)
                    t = threading.Thread(
                        target=_serve, args=(conn, addr), daemon=True
                    )
                    try:
                        t.start()
                    except RuntimeError:
                        with self._conns_lock:
                            self._active_conns.discard(conn)
                        try:
                            conn.close()
                        except OSError:
                            pass
                        session_sem.release()
                        continue
                    session_threads = [th for th in session_threads if th.is_alive()]
                    session_threads.append(t)
        except Exception as exc:  # noqa: BLE001
            if not self._stop_event.is_set():
                try:
                    self.failed.emit(str(exc))
                except RuntimeError:
                    pass
        finally:
            self._stop_event.set()
            with self._conns_lock:
                remaining_conns = list(self._active_conns)
            for conn in remaining_conns:
                try:
                    conn.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    conn.close()
                except OSError:
                    pass
            for th in session_threads:
                th.join(timeout=1.0)
            beacon.stop()
            beacon.join(timeout=2.0)
            try:
                self.stopped.emit()
            except RuntimeError:
                pass


class BlinkWorker(QThread):
    """Hilo ligero para parpadear el LED del puerto del switch."""

    failed = Signal(str)
    finished_blink = Signal()

    def __init__(self, target_ip: str, duration_s: int = 8) -> None:
        super().__init__()
        self.target_ip = target_ip
        self.duration_s = duration_s
        self.cancel_event = threading.Event()

    def run(self) -> None:
        try:
            run_port_blink(
                self.target_ip,
                duration_s=self.duration_s,
                cancel_event=self.cancel_event,
            )
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
        finally:
            self.finished_blink.emit()


class WiggleWorker(QThread):
    """Hilo de Wiggle Test en vivo: delega el protocolo UDP en ethqual.core.wiggle."""

    sample = Signal(float, float)  # loss_pct, avg_rtt_ms
    failed = Signal(str)
    finished_wiggle = Signal()

    MAX_DURATION_S = WIGGLE_MAX_DURATION_S

    def __init__(self, server_ip: str, port: int) -> None:
        super().__init__()
        self.server_ip = server_ip
        self.port = port
        self._stop_event = threading.Event()
        self._sock_lock = threading.Lock()
        self._ctrl_sock: socket.socket | None = None
        self._udp_sock: socket.socket | None = None

    def _set_sockets(
        self,
        ctrl_sock: socket.socket | None,
        udp_sock: socket.socket | None,
    ) -> None:
        with self._sock_lock:
            self._ctrl_sock = ctrl_sock
            self._udp_sock = udp_sock

    def request_stop(self) -> None:
        self._stop_event.set()
        with self._sock_lock:
            socks = (self._udp_sock, self._ctrl_sock)
        for sock in socks:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass

    def run(self) -> None:
        try:
            run_wiggle_client(
                self.server_ip,
                self.port,
                max_duration_s=self.MAX_DURATION_S,
                on_sample=self.sample.emit,
                stop_event=self._stop_event,
                on_sockets=self._set_sockets,
            )
        except Exception as exc:  # noqa: BLE001
            if not self._stop_event.is_set():
                self.failed.emit(str(exc))
        finally:
            self._set_sockets(None, None)
            self.finished_wiggle.emit()


class DiscoverWorker(QThread):
    """Hilo en segundo plano para descubrir servidores ethqual en LAN sin congelar la UI."""

    discovered = Signal(list)
    failed = Signal(str)

    def __init__(self, timeout_s: float = 0.9) -> None:
        super().__init__()
        self.timeout_s = timeout_s
        self.cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            servers = discover_servers(timeout_s=self.timeout_s)
            if not self.cancel_event.is_set():
                self.discovered.emit(servers)
        except Exception as exc:  # noqa: BLE001
            if not self.cancel_event.is_set():
                self.failed.emit(str(exc))
