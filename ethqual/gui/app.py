"""Interfaz gráfica nativa multiplataforma (PySide6) para ethqual."""

from __future__ import annotations

import json
import logging
import platform
import re
import socket
import sys
import traceback
from pathlib import Path
from typing import Any

import psutil
from PySide6.QtCore import QThread
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ethqual import __version__
from ethqual.core.engine import PRESET_PROFILES, DiagnosticConfig, write_markdown_summary
from ethqual.core.reports import write_html_report, write_labels_csv, write_labels_html
from ethqual.gui.storage import (
    append_autosave,
    get_autosave_path,
    get_log_path,
    get_prefs_path,
    load_autosave,
    load_prefs,
    rewrite_autosave,
    save_prefs,
)
from ethqual.gui.styles import APP_STYLESHEET, GUIDE_HTML, VERDICT_STYLE_MAP
from ethqual.gui.widgets import (
    BatchDialog,
    FlowLayout,
    WiggleSparkline,
    field_group as _field_group,
    make_kpi_card as _make_kpi_card,
    make_scrollable_page as _make_scrollable_page,
)
from ethqual.gui.workers import (
    BlinkWorker,
    DiagnosticWorker,
    DiscoverWorker,
    ServerWorker,
    WiggleWorker,
)

__all__ = [
    "APP_STYLESHEET",
    "BlinkWorker",
    "DiagnosticWorker",
    "DiscoverWorker",
    "EthqualMainWindow",
    "FlowLayout",
    "MainWindow",
    "ServerWorker",
    "WiggleSparkline",
    "WiggleWorker",
    "main",
]


def _list_ipv4_interfaces() -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for iface, addrs in psutil.net_if_addrs().items():
        for addr in addrs:
            if addr.family == socket.AF_INET and not addr.address.startswith("127."):
                items.append((iface, addr.address))
    return items


class EthqualMainWindow(QMainWindow):
    """Ventana principal minimalista y responsive para Cliente y Servidor ethqual."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("ethqual — Diagnóstico Ethernet")
        self.resize(980, 720)
        self.setMinimumSize(360, 440)

        self._last_report: dict[str, Any] | None = None
        self._autosave_path = get_autosave_path()
        self._prefs_path = get_prefs_path()
        self._session_reports: list[dict[str, Any]] = self._load_autosave()
        self._diag_worker: DiagnosticWorker | None = None
        self._srv_worker: ServerWorker | None = None
        self._blink_worker: BlinkWorker | None = None
        self._wiggle_worker: WiggleWorker | None = None
        self._discover_worker: DiscoverWorker | None = None
        self._kpi_cols: int = 0
        self._applying_profile: bool = False
        self._current_step_idx: int = 0

        root = QWidget()
        self.setCentralWidget(root)
        self._main_layout = QVBoxLayout(root)
        self._main_layout.setContentsMargins(20, 16, 20, 16)
        self._main_layout.setSpacing(14)

        self._main_layout.addLayout(self._build_header())

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_client_page())
        self.stack.addWidget(self._build_server_page())
        self.stack.addWidget(self._build_guide_page())
        self._main_layout.addWidget(self.stack, 1)

        self._load_prefs()
        self._update_responsive_layout(self.width())

        QShortcut(QKeySequence("Ctrl+Return"), self, self._shortcut_start_diagnostic)
        QShortcut(QKeySequence("Escape"), self, self._shortcut_cancel_diagnostic)

    def _shortcut_start_diagnostic(self) -> None:
        if self.stack.currentIndex() == 0:
            self._start_diagnostic()

    def _shortcut_cancel_diagnostic(self) -> None:
        if self.stack.currentIndex() == 0:
            self._cancel_diagnostic()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._update_responsive_layout(self.width())

    def _update_responsive_layout(self, width: int) -> None:
        """Adapta márgenes y columnas de tarjetas KPI según el ancho de la ventana."""
        if width < 600:
            margins = (12, 12, 12, 12)
            spacing = 10
            target_cols = 1
        elif width < 1120:
            margins = (20, 16, 20, 16)
            spacing = 12
            target_cols = 2
        else:
            margins = (24, 20, 24, 20)
            spacing = 14
            target_cols = 4

        self._main_layout.setContentsMargins(*margins)
        self._main_layout.setSpacing(spacing)

        if target_cols != self._kpi_cols and hasattr(self, "_kpi_cards"):
            self._kpi_cols = target_cols
            while self._kpi_grid.count():
                self._kpi_grid.takeAt(0)
            for c in range(4):
                self._kpi_grid.setColumnStretch(c, 0)
            for idx, card in enumerate(self._kpi_cards):
                row = idx // target_cols
                col = idx % target_cols
                self._kpi_grid.addWidget(card, row, col)
            for c in range(target_cols):
                self._kpi_grid.setColumnStretch(c, 1)

    def _build_header(self) -> FlowLayout:
        header = FlowLayout(h_spacing=12, v_spacing=8)

        title_widget = QWidget()
        title_widget.setStyleSheet("background: transparent;")
        title_box = QVBoxLayout(title_widget)
        title_box.setContentsMargins(0, 0, 0, 0)
        title_box.setSpacing(2)

        lbl_title = QLabel("ethqual")
        lbl_title.setObjectName("Title")
        lbl_sub = QLabel(
            f"Cualificación de enlaces Ethernet · {platform.system()} ({platform.machine()})"
        )
        lbl_sub.setObjectName("Subtitle")
        lbl_sub.setWordWrap(True)
        title_box.addWidget(lbl_title)
        title_box.addWidget(lbl_sub)

        seg_frame = QFrame()
        seg_frame.setObjectName("SegContainer")
        seg_frame.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        seg_layout = QHBoxLayout(seg_frame)
        seg_layout.setContentsMargins(2, 2, 2, 2)
        seg_layout.setSpacing(2)

        self.btn_mode_client = QPushButton("Modo Cliente")
        self.btn_mode_client.setObjectName("SegBtn")
        self.btn_mode_client.setCheckable(True)
        self.btn_mode_client.setChecked(True)

        self.btn_mode_server = QPushButton("Modo Servidor")
        self.btn_mode_server.setObjectName("SegBtn")
        self.btn_mode_server.setCheckable(True)

        self.btn_mode_guide = QPushButton("Guía de Uso")
        self.btn_mode_guide.setObjectName("SegBtn")
        self.btn_mode_guide.setCheckable(True)

        self.btn_mode_client.clicked.connect(lambda: self._switch_mode(0))
        self.btn_mode_server.clicked.connect(lambda: self._switch_mode(1))
        self.btn_mode_guide.clicked.connect(lambda: self._switch_mode(2))

        seg_layout.addWidget(self.btn_mode_client)
        seg_layout.addWidget(self.btn_mode_server)
        seg_layout.addWidget(self.btn_mode_guide)

        header.addWidget(title_widget)
        header.addWidget(seg_frame)
        return header

    def _switch_mode(self, idx: int) -> None:
        self.btn_mode_client.setChecked(idx == 0)
        self.btn_mode_server.setChecked(idx == 1)
        self.btn_mode_guide.setChecked(idx == 2)
        self.stack.setCurrentIndex(idx)
        if idx == 1:
            self._refresh_server_interfaces()

    def _build_client_page(self) -> QScrollArea:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(14)

        ctrl_card = QFrame()
        ctrl_card.setObjectName("Card")
        ctrl_layout = QVBoxLayout(ctrl_card)
        ctrl_layout.setContentsMargins(14, 12, 14, 12)
        ctrl_layout.setSpacing(10)

        row1 = FlowLayout(h_spacing=10, v_spacing=8)
        self.in_server_ip = QLineEdit("127.0.0.1")
        self.in_server_ip.setMinimumWidth(140)
        self.in_server_ip.setPlaceholderText("IP del servidor (ej. 192.168.50.20)")
        self.in_port = QSpinBox()
        self.in_port.setRange(1, 65535)
        self.in_port.setValue(5000)
        self.in_duration = QSpinBox()
        self.in_duration.setRange(1, 300)
        self.in_duration.setValue(5)
        self.in_duration.setSuffix(" s")
        self.in_streams = QSpinBox()
        self.in_streams.setRange(1, 16)
        self.in_streams.setValue(1)

        self.btn_run = QPushButton("Iniciar Diagnóstico")
        self.btn_run.setObjectName("PrimaryBtn")
        self.btn_run.clicked.connect(self._start_diagnostic)

        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.setObjectName("DangerBtn")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel_diagnostic)

        self.btn_discover = QPushButton("Buscar LAN")
        self.btn_discover.setToolTip("Detectar automáticamente servidores ethqual en la red local")
        self.btn_discover.clicked.connect(self._discover_lan_servers)

        self.in_discovered_servers = QComboBox()
        self.in_discovered_servers.setMinimumWidth(150)
        self.in_discovered_servers.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.in_discovered_servers.addItem("Servidores LAN...", None)
        self.in_discovered_servers.currentIndexChanged.connect(self._on_discovered_selected)

        self.btn_blink = QPushButton("Blink Puerto")
        self.btn_blink.setToolTip("Envía ráfagas 1 Hz para hacer parpadear el LED del puerto en el switch (8 s)")
        self.btn_blink.clicked.connect(self._start_port_blink)

        self.btn_wiggle = QPushButton("Wiggle Test")
        self.btn_wiggle.setToolTip("Monitor en vivo con gráfica y alerta sonora para detectar falsos contactos al mover el cable")
        self.btn_wiggle.clicked.connect(self._toggle_wiggle)

        row1.addWidget(_field_group("Servidor:", self.in_server_ip))
        row1.addWidget(self.btn_discover)
        row1.addWidget(self.in_discovered_servers)
        row1.addWidget(_field_group("Puerto:", self.in_port))
        row1.addWidget(_field_group("Duración:", self.in_duration))
        row1.addWidget(_field_group("Flujos:", self.in_streams))
        row1.addWidget(self.btn_blink)
        row1.addWidget(self.btn_wiggle)
        row1.addWidget(self.btn_run)
        row1.addWidget(self.btn_cancel)

        row2 = FlowLayout(h_spacing=12, v_spacing=8)
        self.in_expected_speed = QComboBox()
        self.in_expected_speed.addItems(["1000", "2500", "100", "10"])
        self.in_min_tp = QDoubleSpinBox()
        self.in_min_tp.setRange(1.0, 100000.0)
        self.in_min_tp.setValue(100.0)
        self.in_min_tp.setSuffix(" Mbps")
        self.chk_reverse = QCheckBox("Reverso (S→C)")
        self.chk_duplex = QCheckBox("Full-Duplex simultáneo")
        self.chk_udp = QCheckBox("UDP Jitter")
        self.chk_udp_sweep = QCheckBox("Barrido UDP")
        self.chk_dhcp = QCheckBox("DHCP")
        self.in_soak_rounds = QSpinBox()
        self.in_soak_rounds.setRange(1, 100)
        self.in_soak_rounds.setValue(1)
        self.in_soak_rounds.setToolTip("Rondas Soak Test (>1 ejecuta estabilidad prolongada cada 10 s)")

        row2.addWidget(_field_group("Enlace (Mbps):", self.in_expected_speed))
        row2.addWidget(_field_group("Mín. Mbps:", self.in_min_tp))
        row2.addWidget(self.chk_reverse)
        row2.addWidget(self.chk_duplex)
        row2.addWidget(self.chk_udp)
        row2.addWidget(self.chk_udp_sweep)
        row2.addWidget(self.chk_dhcp)
        row2.addWidget(_field_group("Soak:", self.in_soak_rounds))

        row0 = FlowLayout(h_spacing=10, v_spacing=8)
        self.in_project = QLineEdit("Proyecto Obra")
        self.in_project.setMinimumWidth(140)
        self.in_cable_id = QLineEdit("TOMA-01")
        self.in_cable_id.setMinimumWidth(100)
        self.in_technician = QLineEdit()
        self.in_technician.setMinimumWidth(110)
        self.in_technician.setPlaceholderText("Técnico")
        self.in_profile = QComboBox()
        self.in_profile.setMinimumWidth(130)
        self.in_profile.addItem("Personalizado")
        for name in PRESET_PROFILES:
            self.in_profile.addItem(name)
        self.in_profile.currentTextChanged.connect(self._apply_profile)
        self.in_expected_speed.currentIndexChanged.connect(self._mark_profile_custom)
        self.in_min_tp.valueChanged.connect(self._mark_profile_custom)
        self.in_streams.valueChanged.connect(self._mark_profile_custom)
        self.chk_reverse.toggled.connect(self._mark_profile_custom)
        self.chk_duplex.toggled.connect(self._mark_profile_custom)
        self.chk_udp.toggled.connect(self._mark_profile_custom)
        self.chk_udp_sweep.toggled.connect(self._mark_profile_custom)

        self.in_project.setToolTip("Nombre de la obra o sitio para agrupar el reporte HTML")
        self.in_cable_id.setToolTip("Identificador único de la toma o patch panel (ej. P1-R2-08)")
        self.in_profile.setToolTip("Selecciona un perfil preconfigurado según el tipo de enlace a cualificar")
        self.in_server_ip.setToolTip("IP del equipo ejecutando ethqual en Modo Servidor")
        self.in_streams.setToolTip("Cantidad de flujos TCP paralelos (usa 4 para saturar 2.5G/10G)")
        self.chk_duplex.setToolTip("Transmite y recibe simultáneamente para detectar diafonía (NEXT)")
        self.chk_udp_sweep.setToolTip("Barrido de tramas UDP (36B, 256B, 1400B) a distintas tasas PPS")

        row0.addWidget(_field_group("Proyecto:", self.in_project))
        row0.addWidget(_field_group("ID Toma:", self.in_cable_id))
        row0.addWidget(_field_group("Técnico:", self.in_technician))
        row0.addWidget(_field_group("Perfil:", self.in_profile))

        ctrl_layout.addLayout(row0)
        ctrl_layout.addLayout(row1)
        ctrl_layout.addLayout(row2)
        layout.addWidget(ctrl_card)

        # Stepper visual + barra de progreso
        prog_box = QVBoxLayout()
        prog_box.setSpacing(6)
        stepper_row = FlowLayout(h_spacing=6, v_spacing=6)
        self._step_pills: list[QLabel] = []
        for label in ("1. L2 / ICMP", "2. Handshake", "3. Carga TCP", "4. BER / UDP", "5. NIC / AutoTest"):
            pill = QLabel(label)
            pill.setObjectName("StepPill")
            pill.setProperty("state", "idle")
            stepper_row.addWidget(pill)
            self._step_pills.append(pill)

        self.lbl_progress = QLabel("Listo para iniciar diagnóstico.")
        self.lbl_progress.setObjectName("Subtitle")
        self.lbl_progress.setWordWrap(True)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        prog_box.addLayout(stepper_row)
        prog_box.addWidget(self.lbl_progress)
        prog_box.addWidget(self.progress_bar)
        layout.addLayout(prog_box)

        self.verdict_card = QFrame()
        self.verdict_card.setObjectName("VerdictNeutral")
        v_layout = QVBoxLayout(self.verdict_card)
        v_layout.setContentsMargins(16, 14, 16, 14)
        v_layout.setSpacing(4)
        self.lbl_verdict = QLabel("ESPERANDO EJECUCIÓN")
        verdict_font = self.lbl_verdict.font()
        verdict_font.setPointSize(16)
        verdict_font.setBold(True)
        self.lbl_verdict.setFont(verdict_font)
        self.lbl_verdict.setWordWrap(True)
        self.lbl_verdict_detail = QLabel(
            "Conecta el equipo remoto en Modo Servidor e inicia la prueba."
        )
        self.lbl_verdict_detail.setObjectName("KpiSub")
        self.lbl_verdict_detail.setWordWrap(True)
        v_layout.addWidget(self.lbl_verdict)
        v_layout.addWidget(self.lbl_verdict_detail)
        layout.addWidget(self.verdict_card)

        self._kpi_grid = QGridLayout()
        self._kpi_grid.setSpacing(12)
        c_tp, self.kpi_tp_val, self.kpi_tp_sub = _make_kpi_card("Rendimiento TCP")
        c_l2, self.kpi_l2_val, self.kpi_l2_sub = _make_kpi_card("Conectividad y Capa 2")
        c_ber, self.kpi_ber_val, self.kpi_ber_sub = _make_kpi_card("Integridad y UDP")
        c_phy, self.kpi_phy_val, self.kpi_phy_sub = _make_kpi_card("Enlace Físico (PHY)")

        self._kpi_cards = [c_tp, c_l2, c_ber, c_phy]
        layout.addLayout(self._kpi_grid, 1)

        self.wiggle_chart = WiggleSparkline()
        layout.addWidget(self.wiggle_chart)

        # Registro de errores, eventos y remediales sugeridos
        self.client_log = QPlainTextEdit()
        self.client_log.setReadOnly(True)
        self.client_log.setMinimumHeight(90)
        self.client_log.setMaximumHeight(160)
        self.client_log.setPlaceholderText(
            "Registro de ejecución, errores y acciones remediales sugeridas..."
        )
        layout.addWidget(self.client_log)

        footer = FlowLayout(h_spacing=8, v_spacing=8)
        self.lbl_batch = QLabel(f"Lote actual: {len(self._session_reports)} toma(s)")
        self.lbl_batch.setObjectName("Subtitle")
        self.btn_view_batch = QPushButton("Ver Lote")
        self.btn_view_batch.setEnabled(bool(self._session_reports))
        self.btn_view_batch.clicked.connect(self._show_batch_dialog)
        self.btn_undo_batch = QPushButton("Deshacer última")
        self.btn_undo_batch.setEnabled(bool(self._session_reports))
        self.btn_undo_batch.clicked.connect(self._undo_last_batch)
        self.btn_clear_batch = QPushButton("Limpiar Lote")
        self.btn_clear_batch.setEnabled(bool(self._session_reports))
        self.btn_clear_batch.clicked.connect(self._clear_batch)
        self.btn_export_json = QPushButton("Exportar reporte.json")
        self.btn_export_json.setEnabled(False)
        self.btn_export_json.clicked.connect(self._export_json)
        self.btn_export_md = QPushButton("Exportar resumen.md")
        self.btn_export_md.setEnabled(False)
        self.btn_export_md.clicked.connect(self._export_md)
        self.btn_export_html = QPushButton("Exportar Reporte HTML")
        self.btn_export_html.setEnabled(bool(self._session_reports))
        self.btn_export_html.clicked.connect(self._export_html)
        self.btn_export_labels = QPushButton("Etiquetas Patch Panel")
        self.btn_export_labels.setEnabled(bool(self._session_reports))
        self.btn_export_labels.clicked.connect(self._export_labels)

        footer.addWidget(self.lbl_batch)
        footer.addWidget(self.btn_view_batch)
        footer.addWidget(self.btn_undo_batch)
        footer.addWidget(self.btn_clear_batch)
        footer.addWidget(self.btn_export_json)
        footer.addWidget(self.btn_export_md)
        footer.addWidget(self.btn_export_html)
        footer.addWidget(self.btn_export_labels)
        layout.addLayout(footer)

        return _make_scrollable_page(page)

    def _build_server_page(self) -> QScrollArea:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(14)

        card = QFrame()
        card.setObjectName("Card")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(14, 12, 14, 12)
        c_layout.setSpacing(10)

        row = FlowLayout(h_spacing=10, v_spacing=8)
        self.in_srv_host = QLineEdit("0.0.0.0")
        self.in_srv_host.setMinimumWidth(110)
        self.in_srv_port = QSpinBox()
        self.in_srv_port.setRange(1, 65535)
        self.in_srv_port.setValue(5000)

        self.in_srv_iface = QComboBox()
        self.in_srv_iface.setMinimumWidth(160)
        self.in_srv_iface.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.in_srv_iface.addItem("Auto-detectar", None)
        for iface, ip in _list_ipv4_interfaces():
            self.in_srv_iface.addItem(f"{iface} ({ip})", iface)

        self.btn_srv_toggle = QPushButton("Iniciar Servidor")
        self.btn_srv_toggle.setObjectName("PrimaryBtn")
        self.btn_srv_toggle.clicked.connect(self._toggle_server)

        row.addWidget(_field_group("Escucha:", self.in_srv_host))
        row.addWidget(_field_group("Puerto:", self.in_srv_port))
        row.addWidget(_field_group("Interfaz:", self.in_srv_iface))
        row.addWidget(self.btn_srv_toggle)

        ip_row = FlowLayout(h_spacing=10, v_spacing=6)
        self.lbl_srv_ips = QLabel()
        self.lbl_srv_ips.setObjectName("Subtitle")
        self.lbl_srv_ips.setWordWrap(True)
        btn_refresh_ip = QPushButton("Actualizar IPs")
        btn_refresh_ip.clicked.connect(self._refresh_server_interfaces)
        btn_copy_ip = QPushButton("Copiar IP")
        btn_copy_ip.clicked.connect(self._copy_first_local_ip)
        ip_row.addWidget(self.lbl_srv_ips)
        ip_row.addWidget(btn_refresh_ip)
        ip_row.addWidget(btn_copy_ip)
        self._refresh_server_interfaces()

        c_layout.addLayout(row)
        c_layout.addLayout(ip_row)
        layout.addWidget(card)

        self.srv_log = QPlainTextEdit()
        self.srv_log.setReadOnly(True)
        self.srv_log.setMinimumHeight(180)
        self.srv_log.setPlaceholderText("El registro de sesiones aparecerá aquí...")
        layout.addWidget(self.srv_log, 1)
        return _make_scrollable_page(page)

    def _build_guide_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        guide = QTextBrowser()
        guide.setObjectName("GuideBrowser")
        guide.setHtml(GUIDE_HTML)
        layout.addWidget(guide)
        return page

    def _apply_profile(self, name: str) -> None:
        preset = PRESET_PROFILES.get(name)
        if not preset:
            return
        self._applying_profile = True
        try:
            self.in_expected_speed.setCurrentText(str(preset["expected_speed_mbps"]))
            self.in_min_tp.setValue(float(preset["min_throughput_mbps"]))
            self.in_streams.setValue(int(preset["streams"]))
            self.chk_reverse.setChecked(bool(preset["reverse"]))
            self.chk_duplex.setChecked(bool(preset["full_duplex"]))
            self.chk_udp.setChecked(bool(preset["udp_jitter"]))
            self.chk_udp_sweep.setChecked(bool(preset["udp_sweep"]))
        finally:
            self._applying_profile = False

    def _mark_profile_custom(self) -> None:
        if self._applying_profile:
            return
        if self.in_profile.currentText() != "Personalizado":
            self.in_profile.blockSignals(True)
            self.in_profile.setCurrentText("Personalizado")
            self.in_profile.blockSignals(False)

    def _refresh_server_interfaces(self) -> None:
        if not hasattr(self, "in_srv_iface"):
            return
        prev_data = self.in_srv_iface.currentData()
        ifaces = _list_ipv4_interfaces()
        self.in_srv_iface.blockSignals(True)
        self.in_srv_iface.clear()
        self.in_srv_iface.addItem("Auto-detectar", None)
        for iface, ip in ifaces:
            self.in_srv_iface.addItem(f"{iface} ({ip})", iface)
        if prev_data is not None:
            idx = self.in_srv_iface.findData(prev_data)
            if idx >= 0:
                self.in_srv_iface.setCurrentIndex(idx)
        self.in_srv_iface.blockSignals(False)
        ips = ", ".join(f"{iface}: {ip}" for iface, ip in ifaces) or "Solo loopback (127.0.0.1)"
        self.lbl_srv_ips.setText(f"IPs locales detectadas: {ips}")

    def _set_test_buttons_busy(self, active_mode: str | None) -> None:
        """Garantiza exclusión mutua entre Diagnóstico, Wiggle Test y Blink Puerto."""
        if active_mode is None:
            self.btn_run.setEnabled(True)
            self.btn_cancel.setEnabled(False)
            self.btn_wiggle.setEnabled(True)
            self.btn_blink.setEnabled(True)
        elif active_mode == "diag":
            self.btn_run.setEnabled(False)
            self.btn_cancel.setEnabled(True)
            self.btn_wiggle.setEnabled(False)
            self.btn_blink.setEnabled(False)
        elif active_mode == "wiggle":
            self.btn_run.setEnabled(False)
            self.btn_cancel.setEnabled(False)
            self.btn_wiggle.setEnabled(True)
            self.btn_blink.setEnabled(False)
        elif active_mode == "blink":
            self.btn_run.setEnabled(False)
            self.btn_cancel.setEnabled(False)
            self.btn_wiggle.setEnabled(False)
            self.btn_blink.setEnabled(True)

    def _attach_worker_cleanup(self, attr_name: str, worker: QThread) -> None:
        """Limpia la referencia y programa deleteLater() al terminar el QThread."""

        def _cleanup() -> None:
            if getattr(self, attr_name, None) is worker:
                setattr(self, attr_name, None)
            worker.deleteLater()

        worker.finished.connect(_cleanup)

    def _discover_lan_servers(self) -> None:
        if self._discover_worker and self._discover_worker.isRunning():
            return
        self.btn_discover.setEnabled(False)
        self.btn_discover.setText("Buscando...")
        self.client_log.appendPlainText("Buscando servidores ethqual en la red local...")
        worker = DiscoverWorker(timeout_s=0.9)
        self._discover_worker = worker
        worker.discovered.connect(self._on_discover_finished)
        worker.failed.connect(self._on_discover_failed)
        self._attach_worker_cleanup("_discover_worker", worker)
        worker.start()

    def _on_discover_finished(self, servers: list[dict[str, Any]]) -> None:
        self.btn_discover.setEnabled(True)
        self.btn_discover.setText("Buscar LAN")
        self.in_discovered_servers.blockSignals(True)
        self.in_discovered_servers.clear()
        if not servers:
            self.in_discovered_servers.addItem("Sin servidores LAN", None)
            self.in_discovered_servers.blockSignals(False)
            self.client_log.appendPlainText("No se detectaron servidores en LAN.")
            return
        for s in servers:
            self.in_discovered_servers.addItem(f"{s['hostname']} ({s['ip']}:{s['port']})", s)
        self.in_discovered_servers.setCurrentIndex(0)
        self.in_discovered_servers.blockSignals(False)
        self._on_discovered_selected(0)
        for s in servers:
            self.client_log.appendPlainText(
                f"Servidor detectado: {s['hostname']} ({s['os']}) -> {s['ip']}:{s['port']}"
            )

    def _on_discover_failed(self, err: str) -> None:
        self.btn_discover.setEnabled(True)
        self.btn_discover.setText("Buscar LAN")
        self.client_log.appendPlainText(f"[ERROR LAN] {err}")

    def _on_discovered_selected(self, idx: int) -> None:
        data = self.in_discovered_servers.itemData(idx)
        if isinstance(data, dict):
            self.in_server_ip.setText(str(data["ip"]))
            self.in_port.setValue(int(data["port"]))

    def _start_port_blink(self) -> None:
        if self._blink_worker and self._blink_worker.isRunning():
            self._blink_worker.cancel_event.set()
            return
        target = self.in_server_ip.text().strip()
        if not target:
            QMessageBox.warning(self, "Dato requerido", "Ingresa la IP del servidor para iniciar Blink Puerto.")
            return
        self._set_test_buttons_busy("blink")
        self.btn_blink.setText("Detener Blink")
        self.client_log.appendPlainText(f"Port Blink activo hacia {target} (8 s)...")
        worker = BlinkWorker(target, duration_s=8)
        self._blink_worker = worker
        worker.failed.connect(
            lambda err: self.client_log.appendPlainText(f"[Blink ERROR] {err}")
        )
        worker.finished_blink.connect(self._on_blink_finished)
        self._attach_worker_cleanup("_blink_worker", worker)
        worker.start()

    def _on_blink_finished(self) -> None:
        self.btn_blink.setText("Blink Puerto")
        self._set_test_buttons_busy(None)
        self.client_log.appendPlainText("Port Blink finalizado.")

    def _toggle_wiggle(self) -> None:
        if self._wiggle_worker and self._wiggle_worker.isRunning():
            self.btn_wiggle.setEnabled(False)
            self._wiggle_worker.request_stop()
            return
        server_ip = self.in_server_ip.text().strip()
        if not server_ip:
            QMessageBox.warning(self, "Dato requerido", "Ingresa la IP del servidor para iniciar Wiggle Test.")
            return
        self._set_test_buttons_busy("wiggle")
        self.wiggle_chart.clear_samples()
        self.btn_wiggle.setText("Detener Wiggle")
        self.btn_wiggle.setObjectName("DangerBtn")
        self.btn_wiggle.style().unpolish(self.btn_wiggle)
        self.btn_wiggle.style().polish(self.btn_wiggle)
        self.client_log.appendPlainText(
            f"Wiggle Test iniciado contra {server_ip}:{self.in_port.value()}. Mueve los conectores..."
        )
        worker = WiggleWorker(server_ip, self.in_port.value())
        self._wiggle_worker = worker
        worker.sample.connect(self._on_wiggle_sample)
        worker.failed.connect(
            lambda err: self.client_log.appendPlainText(f"[Wiggle ERROR] {err}")
        )
        worker.finished_wiggle.connect(self._on_wiggle_finished)
        self._attach_worker_cleanup("_wiggle_worker", worker)
        worker.start()

    def _on_wiggle_sample(self, loss_pct: float, avg_rtt: float) -> None:
        self.wiggle_chart.add_sample(loss_pct)
        if loss_pct > 0.0:
            QApplication.beep()
            self.client_log.appendPlainText(
                f"[ALERTA WIGGLE] Micro-corte detectado: pérdida={loss_pct}% (RTT={avg_rtt} ms)"
            )

    def _on_wiggle_finished(self) -> None:
        self._set_test_buttons_busy(None)
        self.btn_wiggle.setText("Wiggle Test")
        self.btn_wiggle.setObjectName("")
        self.btn_wiggle.style().unpolish(self.btn_wiggle)
        self.btn_wiggle.style().polish(self.btn_wiggle)
        self.client_log.appendPlainText("Wiggle Test finalizado.")

    def _copy_first_local_ip(self) -> None:
        ifaces = _list_ipv4_interfaces()
        ip_to_copy = ifaces[0][1] if ifaces else "127.0.0.1"
        QApplication.clipboard().setText(ip_to_copy)
        self.srv_log.appendPlainText(f"IP copiada al portapapeles: {ip_to_copy}")

    def _set_step_state(self, active_idx: int, failed: bool = False) -> None:
        if self._step_pills:
            self._current_step_idx = max(0, min(active_idx, len(self._step_pills) - 1))
        for i, pill in enumerate(self._step_pills):
            if failed and i == active_idx:
                state = "error"
            elif i < active_idx:
                state = "done"
            elif i == active_idx:
                state = "active"
            else:
                state = "idle"
            pill.setProperty("state", state)
            pill.style().unpolish(pill)
            pill.style().polish(pill)

    def _start_diagnostic(self) -> None:
        if not self.btn_run.isEnabled():
            return
        if self._diag_worker and self._diag_worker.isRunning():
            return
        server_ip = self.in_server_ip.text().strip()
        if not server_ip:
            QMessageBox.warning(self, "Dato requerido", "Ingresa la IP del servidor.")
            return

        self.client_log.clear()
        self._set_step_state(0)
        self.client_log.appendPlainText(
            f"Iniciando cualificación de '{self.in_cable_id.text().strip()}' contra {server_ip}:{self.in_port.value()}..."
        )

        cfg = DiagnosticConfig(
            server_ip=server_ip,
            port=self.in_port.value(),
            project_name=self.in_project.text().strip() or "Proyecto General",
            cable_id=self.in_cable_id.text().strip() or "TOMA-01",
            technician=self.in_technician.text().strip(),
            profile_name=self.in_profile.currentText(),
            duration_s=self.in_duration.value(),
            streams=self.in_streams.value(),
            reverse=self.chk_reverse.isChecked(),
            full_duplex=self.chk_duplex.isChecked(),
            udp_jitter=self.chk_udp.isChecked(),
            udp_sweep=self.chk_udp_sweep.isChecked(),
            check_dhcp=self.chk_dhcp.isChecked(),
            expected_speed_mbps=int(self.in_expected_speed.currentText()),
            min_throughput_mbps=self.in_min_tp.value(),
        )
        self._set_test_buttons_busy("diag")
        self.btn_export_json.setEnabled(False)
        self.btn_export_md.setEnabled(False)
        self.progress_bar.setValue(5)
        self._set_verdict_style(
            "VerdictNeutral", "EJECUTANDO...", "Realizando pruebas secuenciales en el enlace."
        )

        worker = DiagnosticWorker(
            cfg, soak_rounds=self.in_soak_rounds.value(), soak_interval_s=10
        )
        self._diag_worker = worker
        worker.progress.connect(self._on_diag_progress)
        worker.finished_report.connect(self._on_diag_finished)
        worker.failed.connect(self._on_diag_failed)
        self._attach_worker_cleanup("_diag_worker", worker)
        worker.start()

    def _on_diag_progress(self, pct: int, msg: str) -> None:
        self.progress_bar.setValue(pct)
        self.lbl_progress.setText(msg)
        self.client_log.appendPlainText(msg)
        if pct < 25:
            self._set_step_state(0)
        elif pct < 40:
            self._set_step_state(1)
        elif pct < 75:
            self._set_step_state(2)
        elif pct < 95:
            self._set_step_state(3)
        elif pct < 100:
            self._set_step_state(4)
        else:
            self._set_step_state(5)

    def _set_verdict_style(self, obj_name: str, title: str, detail: str) -> None:
        self.verdict_card.setObjectName(obj_name)
        self.verdict_card.style().unpolish(self.verdict_card)
        self.verdict_card.style().polish(self.verdict_card)
        self.lbl_verdict.setText(title)
        self.lbl_verdict_detail.setText(detail)

    def _load_autosave(self) -> list[dict[str, Any]]:
        return load_autosave(self._autosave_path)

    def _append_autosave(self, report: dict[str, Any]) -> None:
        append_autosave(report, self._autosave_path)

    def _rewrite_autosave(self) -> None:
        rewrite_autosave(self._session_reports, self._autosave_path)

    def _show_batch_dialog(self) -> None:
        if not self._session_reports:
            return

        def _delete_row(row: int) -> dict[str, Any] | None:
            if row < 0 or row >= len(self._session_reports):
                return None
            removed = self._session_reports.pop(row)
            self._update_batch_ui()
            self._rewrite_autosave()
            cid = (removed.get("metadata") or {}).get("cable_id", "toma")
            self.client_log.appendPlainText(f"Se eliminó '{cid}' del lote actual.")
            return removed

        dlg = BatchDialog(self._session_reports, _delete_row, parent=self)
        dlg.exec()

    def _update_batch_ui(self) -> None:
        count = len(self._session_reports)
        has_items = bool(count)
        self.lbl_batch.setText(f"Lote actual: {count} toma(s)")
        self.btn_view_batch.setEnabled(has_items)
        self.btn_undo_batch.setEnabled(has_items)
        self.btn_clear_batch.setEnabled(has_items)
        self.btn_export_html.setEnabled(has_items)
        self.btn_export_labels.setEnabled(has_items)

    def _undo_last_batch(self) -> None:
        if not self._session_reports:
            return
        removed = self._session_reports.pop()
        cable_id = removed.get("metadata", {}).get("cable_id", "toma")
        self._update_batch_ui()
        self._rewrite_autosave()
        self.client_log.appendPlainText(f"Se eliminó '{cable_id}' del lote actual.")

    def _clear_batch(self) -> None:
        if not self._session_reports:
            return
        reply = QMessageBox.question(
            self,
            "Limpiar lote actual",
            f"¿Eliminar las {len(self._session_reports)} toma(s) guardadas en el lote actual?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._session_reports.clear()
        self._update_batch_ui()
        self._rewrite_autosave()
        self.client_log.appendPlainText("Lote actual limpiado.")

    def _increment_cable_id(self) -> None:
        cur = self.in_cable_id.text().strip()
        m = re.search(r"(\d+)$", cur)
        if m:
            num_str = m.group(1)
            next_num = str(int(num_str) + 1).zfill(len(num_str))
            self.in_cable_id.setText(cur[: m.start(1)] + next_num)

    def _cancel_diagnostic(self) -> None:
        if self._diag_worker and self._diag_worker.isRunning():
            self.btn_cancel.setEnabled(False)
            self._diag_worker.request_cancel()
            self.client_log.appendPlainText("Cancelación solicitada...")

    def _on_diag_finished(self, report: dict[str, Any]) -> None:
        self._last_report = report
        self._session_reports.append(report)
        self._append_autosave(report)
        self._increment_cable_id()
        self._set_test_buttons_busy(None)
        self._update_batch_ui()
        self.btn_export_json.setEnabled(True)
        self.btn_export_md.setEnabled(True)

        verdict = str(report.get("verdict") or "DESCONOCIDO")
        reasons = report.get("verdict_reasons") or []
        soak = report.get("soak_summary")
        detail = (
            " · ".join(str(r) for r in reasons)
            if reasons
            else "Todos los parámetros se encuentran dentro de los umbrales configurados."
        )
        if isinstance(soak, dict):
            soak_txt = (
                f"Soak ({soak.get('rounds_completed', 0)} rondas): "
                f"Aprob={soak.get('passed_rounds', 0)} / Adv={soak.get('warned_rounds', 0)} / Fallo={soak.get('failed_rounds', 0)} · "
                f"Min/Prom/Máx={soak.get('min_throughput_mbps', 0.0)}/{soak.get('avg_throughput_mbps', 0.0)}/{soak.get('max_throughput_mbps', 0.0)} Mbps"
            )
            detail = f"{detail}\n{soak_txt}"
            self.client_log.appendPlainText(f"--- RESUMEN SOAK TEST ---\n{soak_txt}")
        self._set_verdict_style(
            VERDICT_STYLE_MAP.get(verdict, "VerdictNeutral"), f"VEREDICTO: {verdict}", detail
        )

        tests = report.get("tests") or {}
        tp_section = tests.get("throughput") or {}
        tp_srv_rx = tp_section.get("server_rx") or {}
        tp_rx = tp_srv_rx.get("throughput_mbps", 0.0)
        tp_rev = tp_section.get("reverse")
        tp_dup = tp_section.get("full_duplex")
        streams = tp_srv_rx.get("streams", 1)
        if isinstance(tp_rev, dict):
            rev_mbps = (tp_rev.get("client_rx") or {}).get("throughput_mbps", 0.0)
            self.kpi_tp_val.setText(f"{tp_rx} / {rev_mbps} Mbps")
        else:
            self.kpi_tp_val.setText(f"{tp_rx} Mbps")

        dup_note = (
            f" · Full-Duplex: {(tp_dup.get('server_rx') or {}).get('throughput_mbps', 0.0)}/"
            f"{(tp_dup.get('client_rx') or {}).get('throughput_mbps', 0.0)} Mbps"
            if isinstance(tp_dup, dict)
            else ""
        )
        self.kpi_tp_sub.setText(f"{streams} flujo(s) TCP{dup_note}")

        conn = tests.get("connectivity_layer2") or {}
        rtt = conn.get("rtt_avg_ms")
        auto = report.get("network_autotest") or {}
        gw = auto.get("gateway_ip") or "N/A"
        dns_ok = "OK" if (auto.get("dns") or {}).get("ok") else "Sin DNS"
        neighbors = (auto.get("lldp") or {}).get("neighbors") or []
        lldp_txt = (
            f" · LLDP: {neighbors[0].get('switch_name')}/{neighbors[0].get('port_id')}"
            if neighbors and isinstance(neighbors[0], dict)
            else ""
        )
        self.kpi_l2_val.setText(f"{rtt if rtt is not None else '—'} ms")
        self.kpi_l2_sub.setText(
            f"Pérdida: {conn.get('packet_loss_pct', '—')}% · MAC: {conn.get('arp_mac') or 'N/A'}\n"
            f"GW: {gw} · DNS: {dns_ok}{lldp_txt}"
        )

        ber = (tests.get("data_integrity_ber") or {}).get("server_rx") or {}
        udp = tests.get("udp_jitter")
        sweep = tests.get("udp_sweep")
        self.kpi_ber_val.setText(f"BER {ber.get('application_ber', 0.0)}")
        udp_parts = []
        if isinstance(udp, dict):
            udp_rx = udp.get("server_rx") or {}
            udp_parts.append(
                f"UDP: {udp_rx.get('loss_pct', '—')}% / {udp_rx.get('jitter_ms', '—')} ms"
            )
        if isinstance(sweep, list) and sweep:
            worst = max(
                sweep,
                key=lambda x: float((x.get("server_rx") or {}).get("loss_pct", 0.0)),
            )
            worst_loss = (worst.get("server_rx") or {}).get("loss_pct", 0.0)
            udp_parts.append(f"Barrido ({len(sweep)} pasos): máx pérdida {worst_loss}%")
        udp_txt = " · ".join(udp_parts) if udp_parts else "UDP Jitter no ejecutado"
        self.kpi_ber_sub.setText(
            f"Bloques corruptos: {ber.get('corrupted_blocks', 0)} · {udp_txt}"
        )

        phy_diag = report.get("phy_link_diagnosis") or {}
        phy_c = phy_diag.get("client") or {}
        phy_s = phy_diag.get("server") or {}
        phy_c_speed = (phy_c.get("link_info") or {}).get("speed_mbps", "—")
        phy_s_speed = (phy_s.get("link_info") or {}).get("speed_mbps", "—")
        self.kpi_phy_val.setText(f"{phy_c_speed} / {phy_s_speed} Mbps")
        self.kpi_phy_sub.setText(
            f"Cliente: {phy_c.get('status', '—')} (err Δ={phy_c.get('total_nic_errors_delta', '—')}) · "
            f"Servidor: {phy_s.get('status', '—')} (err Δ={phy_s.get('total_nic_errors_delta', '—')})"
        )

        rems = report.get("remediations") or []
        if rems:
            self.client_log.appendPlainText("--- REMEDIALES SUGERIDOS ---")
            for rm in rems:
                if not isinstance(rm, dict):
                    continue
                self.client_log.appendPlainText(
                    f"[{rm.get('severity', 'INFO')}] {rm.get('issue', '')}\n"
                    f"  Causa: {rm.get('cause', '')}\n"
                    f"  Acción: {rm.get('action', '')}"
                )
        else:
            self.client_log.appendPlainText("Sin hallazgos: el enlace cumple todos los umbrales.")

    def _on_diag_failed(self, err: str) -> None:
        self._set_test_buttons_busy(None)
        has_last = self._last_report is not None
        self.btn_export_json.setEnabled(has_last)
        self.btn_export_md.setEnabled(has_last)
        self.progress_bar.setValue(0)
        is_cancel = "cancelad" in err.lower()
        if is_cancel:
            self.lbl_progress.setText("Diagnóstico cancelado por el usuario.")
            self._set_step_state(self._current_step_idx, failed=False)
            self.client_log.appendPlainText(f"[CANCELADO] {err}")
            self._set_verdict_style("VerdictWarn", "DIAGNÓSTICO CANCELADO", err)
            return

        self.lbl_progress.setText("Error durante la ejecución.")
        self._set_step_state(self._current_step_idx, failed=True)
        self.client_log.appendPlainText(f"[ERROR] {err}")
        self.client_log.appendPlainText(
            f"  Acción sugerida: Verificar que el Servidor esté iniciado, la IP/puerto {self.in_port.value()} sean correctos y el firewall permita TCP/ICMP."
        )
        self._set_verdict_style("VerdictFail", "ERROR DE CONEXIÓN", err)

    def _export_json(self) -> None:
        if not self._last_report:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Guardar reporte JSON", "reporte.json", "JSON (*.json)"
        )
        if not path:
            return
        try:
            Path(path).write_text(
                json.dumps(self._last_report, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            self.client_log.appendPlainText(f"Reporte JSON exportado: {path}")
        except OSError as exc:
            QMessageBox.critical(self, "Error al exportar JSON", str(exc))

    def _export_md(self) -> None:
        if not self._last_report:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar resumen Markdown", "resumen.md", "Markdown (*.md)"
        )
        if not path:
            return
        try:
            write_markdown_summary(path, self._last_report)
            self.client_log.appendPlainText(f"Resumen Markdown exportado: {path}")
        except OSError as exc:
            QMessageBox.critical(self, "Error al exportar Markdown", str(exc))

    def _export_html(self) -> None:
        if not self._session_reports:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar Reporte HTML de Obra", "reporte_obra.html", "HTML (*.html)"
        )
        if not path:
            return
        try:
            write_html_report(path, self._session_reports)
            self.client_log.appendPlainText(f"Reporte HTML de obra exportado: {path}")
        except OSError as exc:
            QMessageBox.critical(self, "Error al exportar HTML", str(exc))

    def _export_labels(self) -> None:
        if not self._session_reports:
            return
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Exportar Etiquetas Patch Panel",
            "etiquetas.html",
            "Hoja Imprimible HTML (*.html);;Etiquetas CSV (*.csv)",
        )
        if not path:
            return
        try:
            want_csv = "CSV" in selected_filter or path.lower().endswith(".csv")
            out_path = Path(path)
            if want_csv:
                if out_path.suffix.lower() != ".csv":
                    out_path = out_path.with_suffix(".csv")
                write_labels_csv(out_path, self._session_reports)
            else:
                if out_path.suffix.lower() != ".html":
                    out_path = out_path.with_suffix(".html")
                write_labels_html(out_path, self._session_reports)
            self.client_log.appendPlainText(f"Etiquetas exportadas: {out_path}")
        except OSError as exc:
            QMessageBox.critical(self, "Error al exportar etiquetas", str(exc))

    def _toggle_server(self) -> None:
        if self._srv_worker and self._srv_worker.isRunning():
            self.btn_srv_toggle.setEnabled(False)
            self._srv_worker.request_stop()
            return

        host = self.in_srv_host.text().strip() or "0.0.0.0"
        port = self.in_srv_port.value()
        iface = self.in_srv_iface.currentData()

        worker = ServerWorker(host, port, iface)
        self._srv_worker = worker
        worker.log_line.connect(self.srv_log.appendPlainText)
        worker.failed.connect(
            lambda err: self.srv_log.appendPlainText(f"[ERROR] {err}")
        )
        worker.stopped.connect(self._on_server_stopped)
        self._attach_worker_cleanup("_srv_worker", worker)
        worker.start()

        self.in_srv_host.setEnabled(False)
        self.in_srv_port.setEnabled(False)
        self.in_srv_iface.setEnabled(False)
        self.btn_srv_toggle.setText("Detener Servidor")
        self.btn_srv_toggle.setObjectName("DangerBtn")
        self.btn_srv_toggle.style().unpolish(self.btn_srv_toggle)
        self.btn_srv_toggle.style().polish(self.btn_srv_toggle)

    def _on_server_stopped(self) -> None:
        self.in_srv_host.setEnabled(True)
        self.in_srv_port.setEnabled(True)
        self.in_srv_iface.setEnabled(True)
        self.btn_srv_toggle.setEnabled(True)
        self.btn_srv_toggle.setText("Iniciar Servidor")
        self.btn_srv_toggle.setObjectName("PrimaryBtn")
        self.btn_srv_toggle.style().unpolish(self.btn_srv_toggle)
        self.btn_srv_toggle.style().polish(self.btn_srv_toggle)
        self.srv_log.appendPlainText("Servidor detenido.")

    def _load_prefs(self) -> None:
        data = load_prefs(self._prefs_path)
        if not data:
            return
        if isinstance(data.get("project"), str) and data["project"]:
            self.in_project.setText(data["project"])
        if isinstance(data.get("technician"), str):
            self.in_technician.setText(data["technician"])
        if isinstance(data.get("server_ip"), str) and data["server_ip"]:
            self.in_server_ip.setText(data["server_ip"])
        if isinstance(data.get("port"), int) and 1 <= data["port"] <= 65535:
            self.in_port.setValue(data["port"])
        if isinstance(data.get("profile"), str):
            idx = self.in_profile.findText(data["profile"])
            if idx >= 0:
                self.in_profile.setCurrentIndex(idx)
        win_w = data.get("window_w")
        win_h = data.get("window_h")
        if isinstance(win_w, int) and isinstance(win_h, int) and win_w >= 360 and win_h >= 440:
            self.resize(win_w, win_h)

    def _save_prefs(self) -> None:
        payload = {
            "project": self.in_project.text().strip(),
            "technician": self.in_technician.text().strip(),
            "server_ip": self.in_server_ip.text().strip(),
            "port": self.in_port.value(),
            "profile": self.in_profile.currentText(),
            "window_w": self.width(),
            "window_h": self.height(),
        }
        save_prefs(payload, self._prefs_path)

    def closeEvent(self, event: Any) -> None:
        self._save_prefs()
        workers: list[tuple[QThread | None, int]] = [
            (self._diag_worker, 2000),
            (self._wiggle_worker, 1500),
            (self._blink_worker, 1000),
            (self._discover_worker, 1500),
            (self._srv_worker, 2500),
        ]
        if self._diag_worker and self._diag_worker.isRunning():
            self._diag_worker.request_cancel()
        if self._wiggle_worker and self._wiggle_worker.isRunning():
            self._wiggle_worker.request_stop()
        if self._blink_worker and self._blink_worker.isRunning():
            self._blink_worker.cancel_event.set()
        if self._discover_worker and self._discover_worker.isRunning():
            self._discover_worker.request_cancel()
        if self._srv_worker and self._srv_worker.isRunning():
            self._srv_worker.request_stop()

        for worker, timeout_ms in workers:
            if worker is None:
                continue
            try:
                worker.disconnect()
            except (RuntimeError, TypeError):
                pass
            if worker.isRunning():
                worker.wait(timeout_ms)
        super().closeEvent(event)


MainWindow = EthqualMainWindow


def _resolve_icon_path() -> Path | None:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
    filenames = ("icon.ico", "icon.png") if sys.platform == "win32" else ("icon.png",)
    for name in filenames:
        for candidate in (base / "ethqual" / "assets" / name, base / "assets" / name):
            if candidate.is_file():
                return candidate
    return None


def _setup_windowed_logging() -> None:
    """Registra errores en ~/.ethqual/ethqual.log cuando la app corre sin consola (--windowed)."""
    log_path = get_log_path()
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=str(log_path),
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(message)s",
        )
    except OSError:
        pass

    def _excepthook(exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        tb_text = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
        logging.error("Excepción no controlada:\n%s", tb_text)
        app = QApplication.instance()
        if app is not None and QThread.currentThread() == app.thread():
            QMessageBox.critical(
                None,
                "Error inesperado — ethqual",
                f"{exc_val}\n\nDetalle guardado en ~/.ethqual/ethqual.log",
            )

    sys.excepthook = _excepthook


def main() -> None:
    _setup_windowed_logging()
    app = QApplication(sys.argv)
    app.setApplicationName("ethqual")
    app.setApplicationVersion(__version__)
    icon_path = _resolve_icon_path()
    if icon_path is not None:
        app.setWindowIcon(QIcon(str(icon_path)))
    app.setStyleSheet(APP_STYLESHEET)
    win = EthqualMainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
