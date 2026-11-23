"""Estilos QSS, paleta de veredictos y contenido HTML de la guía interna."""

from __future__ import annotations

VERDICT_STYLE_MAP: dict[str, str] = {
    "APROBADO": "VerdictPass",
    "ADVERTENCIA": "VerdictWarn",
    "FALLO": "VerdictFail",
}

VERDICT_HEX_COLORS: dict[str, str] = {
    "APROBADO": "#10B981",
    "ADVERTENCIA": "#F59E0B",
    "FALLO": "#EF4444",
}

GUIDE_HTML = """
<h2 style="color:#F8FAFC;margin-top:0">Guía Rápida de Cualificación en Campo</h2>
<p style="color:#9AA4B5">Sigue estos pasos para evaluar un enlace Ethernet entre dos notebooks:</p>
<ol style="line-height:1.6;color:#E2E8F0">
  <li><b>Preparación física:</b> Conecta ambas notebooks mediante el cable UTP o switch no gestionado. Si no hay DHCP, asigna IPs en la misma subred (ej. Servidor <code>192.168.50.20/24</code>, Cliente <code>192.168.50.10/24</code>).</li>
  <li><b>Equipo Servidor:</b> Abre la pestaña <b>Modo Servidor</b>, verifica tu IP local (usa <i>Copiar IP</i>) y pulsa <b>Iniciar Servidor</b>. El beacon UDP en LAN se activa automáticamente.</li>
  <li><b>Equipo Cliente:</b> En <b>Modo Cliente</b>, ingresa <i>Proyecto</i>, <i>ID Toma</i> (ej. <code>P1-R1-04</code>), selecciona un <i>Perfil</i> y pulsa <b>Buscar LAN</b> para autocompletar la IP del servidor (o ingrésala manualmente).</li>
  <li><b>Herramientas rápidas de campo:</b> Usa <b>Blink Puerto</b> para hacer parpadear el LED del switch durante 8 s y localizar el puerto físico, o <b>Wiggle Test</b> para mover conectores con monitor en vivo y alerta sonora de micro-cortes.</li>
  <li><b>Ejecución y Soak Test:</b> Pulsa <b>Iniciar Diagnóstico</b> (o <code>Ctrl+Enter</code> / <code>Cmd+Enter</code> en macOS; <code>Esc</code> para cancelar). Si configuras <b>Soak &gt; 1</b>, se ejecutan múltiples rondas cada 10 s para detectar fallos térmicos o intermitentes.</li>
  <li><b>Entrega de Obra y Lote:</b> Cada toma se autoguarda y auto-incrementa su ID. Usa <b>Ver Lote</b> para revisar o eliminar tomas, <b>Exportar Reporte HTML</b> para el consolidado imprimible a PDF y <b>Etiquetas Patch Panel</b> para exportar códigos de barras (HTML o CSV).</li>
</ol>
<h3 style="color:#F8FAFC">Qué significa cada veredicto</h3>
<ul style="line-height:1.6;color:#CBD5E1">
  <li><b style="color:#10B981">APROBADO:</b> Velocidad esperada, Full-Duplex, throughput dentro de umbral, pérdida nula y cero errores NIC.</li>
  <li><b style="color:#F59E0B">ADVERTENCIA:</b> Enlace operativo pero degradado (ej. caída de 1000 a 100 Mbps por fallo en pares 4-5/7-8, Half-Duplex o errores CRC).</li>
  <li><b style="color:#EF4444">FALLO:</b> Host inalcanzable, throughput insuficiente, pérdida de paquetes UDP/ICMP o corrupción de bloques.</li>
</ul>
<p style="color:#8B95A7;font-size:12px"><i>Nota técnica: ethqual cualifica rendimiento, integridad y negociación activa IEEE 802.3; no reemplaza certificación RF de capa física (NEXT/FEXT/Atenuación en dB) bajo TIA-568.2-D.</i></p>
"""

APP_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0F1115;
    color: #E6EAF2;
    font-family: "SF Pro Text", "Segoe UI Variable", "Segoe UI", "Inter", "Noto Sans", sans-serif;
    font-size: 13px;
}
QFrame#Card {
    background-color: #161920;
    border: 1px solid #252A34;
    border-radius: 12px;
}
QFrame#VerdictNeutral {
    background-color: #161920;
    border: 1px solid #252A34;
    border-radius: 12px;
}
QFrame#VerdictPass {
    background-color: #0E231C;
    border: 1px solid #10B981;
    border-radius: 12px;
}
QFrame#VerdictWarn {
    background-color: #251D0F;
    border: 1px solid #F59E0B;
    border-radius: 12px;
}
QFrame#VerdictFail {
    background-color: #261215;
    border: 1px solid #EF4444;
    border-radius: 12px;
}
QLabel#Title {
    font-size: 18px;
    font-weight: 700;
    color: #F8FAFC;
}
QLabel#Subtitle {
    font-size: 12px;
    color: #8B95A7;
}
QLabel#CardTitle {
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.6px;
    color: #8B95A7;
}
QLabel#KpiValue {
    font-size: 22px;
    font-weight: 700;
    color: #F8FAFC;
}
QLabel#KpiSub {
    font-size: 12px;
    color: #9AA4B5;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #0F1115;
    border: 1px solid #2A303C;
    border-radius: 8px;
    padding: 7px 10px;
    color: #F1F5F9;
    selection-background-color: #3B82F6;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #3B82F6;
}
QComboBox QAbstractItemView {
    background-color: #161920;
    color: #F1F5F9;
    border: 1px solid #2A303C;
    selection-background-color: #1E3A8A;
    selection-color: #F8FAFC;
    outline: 0;
}
QPushButton {
    background-color: #1F242E;
    border: 1px solid #2E3543;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
    color: #E2E8F0;
}
QPushButton:hover {
    background-color: #272E3B;
}
QPushButton:focus {
    border: 1px solid #60A5FA;
    outline: none;
}
QPushButton:disabled {
    color: #5C6577;
    background-color: #14171D;
    border-color: #1E222B;
}
QPushButton#PrimaryBtn {
    background-color: #2563EB;
    border: 1px solid #3B82F6;
    color: #FFFFFF;
}
QPushButton#PrimaryBtn:hover {
    background-color: #1D4ED8;
}
QPushButton#PrimaryBtn:disabled {
    background-color: #1E3A8A;
    border-color: #1E3A8A;
    color: #93C5FD;
}
QPushButton#DangerBtn {
    background-color: #991B1B;
    border: 1px solid #EF4444;
    color: #FFFFFF;
}
QPushButton#DangerBtn:hover {
    background-color: #7F1D1D;
}
QPushButton#SegBtn {
    background-color: transparent;
    border: none;
    border-radius: 7px;
    padding: 6px 14px;
    color: #8B95A7;
    font-weight: 600;
}
QPushButton#SegBtn:checked {
    background-color: #252A34;
    color: #F8FAFC;
}
QFrame#SegContainer {
    background-color: #161920;
    border: 1px solid #252A34;
    border-radius: 9px;
    padding: 2px;
}
QProgressBar {
    background-color: #161920;
    border: none;
    border-radius: 3px;
    height: 6px;
    text-align: center;
}
QProgressBar::chunk {
    background-color: #3B82F6;
    border-radius: 3px;
}
QPlainTextEdit, QTextBrowser {
    background-color: #0B0D10;
    border: 1px solid #252A34;
    border-radius: 8px;
    padding: 8px;
    font-family: "SF Mono", "Cascadia Code", "JetBrains Mono", monospace;
    font-size: 12px;
    color: #CBD5E1;
}
QTextBrowser#GuideBrowser {
    font-family: "SF Pro Text", "Segoe UI Variable", "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
    padding: 16px;
}
QLabel#StepPill {
    background-color: #161920;
    border: 1px solid #252A34;
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
    color: #64748B;
}
QLabel#StepPill[state="active"] {
    background-color: #1E3A8A;
    border-color: #3B82F6;
    color: #EFF6FF;
}
QLabel#StepPill[state="done"] {
    background-color: #064E3B;
    border-color: #10B981;
    color: #D1FAE5;
}
QLabel#StepPill[state="error"] {
    background-color: #7F1D1D;
    border-color: #EF4444;
    color: #FEE2E2;
}
QCheckBox {
    spacing: 6px;
    color: #CBD5E1;
}
QCheckBox:focus {
    color: #93C5FD;
}
QScrollArea {
    background-color: transparent;
    border: none;
}
QScrollBar:vertical {
    background: #0F1115;
    width: 8px;
    margin: 0;
    border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: #2A303C;
    min-height: 24px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #3B4455;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: #0F1115;
    height: 8px;
    margin: 0;
    border-radius: 4px;
}
QScrollBar::handle:horizontal {
    background: #2A303C;
    min-width: 24px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: #3B4455;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QTableWidget {
    background-color: #0B0D10;
    border: 1px solid #252A34;
    border-radius: 8px;
    gridline-color: #1F242E;
    color: #E2E8F0;
    selection-background-color: #1E3A8A;
    selection-color: #F8FAFC;
}
QTableWidget:focus {
    border: 1px solid #3B82F6;
}
QHeaderView::section {
    background-color: #161920;
    color: #94A3B8;
    border: none;
    border-bottom: 1px solid #252A34;
    padding: 6px 8px;
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
}
QTableCornerButton::section {
    background-color: #161920;
    border: none;
}
"""
