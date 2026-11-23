"""Widgets, layouts y diálogos reutilizables para la GUI de ethqual."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLayoutItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ethqual.gui.styles import VERDICT_HEX_COLORS


class FlowLayout(QLayout):
    """Layout adaptable que acomoda widgets en múltiples filas según el ancho disponible."""

    def __init__(
        self,
        parent: QWidget | None = None,
        margin: int = 0,
        h_spacing: int = 10,
        v_spacing: int = 8,
    ) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x = effective.x()
        y = effective.y()
        line_height = 0

        for item in self._items:
            wid = item.widget()
            if wid is not None and wid.isHidden():
                continue
            item_size = item.sizeHint()
            next_x = x + item_size.width() + self._h_space
            if next_x - self._h_space > effective.right() + 1 and line_height > 0:
                x = effective.x()
                y = y + line_height + self._v_space
                next_x = x + item_size.width() + self._h_space
                line_height = 0

            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item_size))

            x = next_x
            line_height = max(line_height, item_size.height())

        return y + line_height - rect.y() + margins.bottom()


class WiggleSparkline(QWidget):
    """Gráfica temporal minimalista de estabilidad (verde = 0% pérdida, rojo = micro-corte)."""

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(42)
        self.setMaximumHeight(48)
        self._samples: list[float] = []  # pérdida % por ventana

    def add_sample(self, loss_pct: float) -> None:
        self._samples.append(loss_pct)
        if len(self._samples) > 48:
            self._samples.pop(0)
        self.update()

    def clear_samples(self) -> None:
        self._samples.clear()
        self.update()

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        painter.fillRect(rect, QColor("#0B0D10"))
        painter.setPen(QPen(QColor("#252A34"), 1))
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 6, 6)

        if not self._samples:
            painter.setPen(QColor("#64748B"))
            painter.drawText(
                rect.adjusted(8, 2, -8, -2),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                "Wiggle Test inactivo (mueve conectores para probar falsos contactos)",
            )
            return

        w = max(4, (rect.width() - 16) // 48)
        x0 = 8
        h_max = rect.height() - 10
        for i, loss in enumerate(self._samples):
            ok_pct = max(0.05, (100.0 - loss) / 100.0)
            bar_h = max(4, int(h_max * ok_pct))
            color = QColor("#10B981") if loss == 0.0 else QColor("#EF4444")
            painter.fillRect(x0 + i * w, rect.height() - 5 - bar_h, max(2, w - 2), bar_h, color)


def field_group(label_text: str, widget: QWidget) -> QWidget:
    """Agrupa una etiqueta y su control para que no se separen al hacer wrap."""
    container = QWidget()
    container.setStyleSheet("background: transparent;")
    lay = QHBoxLayout(container)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)
    lbl = QLabel(label_text)
    lbl.setStyleSheet("background: transparent;")
    lbl.setBuddy(widget)
    lay.addWidget(lbl)
    lay.addWidget(widget)
    return container


def make_scrollable_page(content: QWidget) -> QScrollArea:
    """Envuelve una página en un QScrollArea sin bordes para pantallas pequeñas."""
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(content)
    return scroll


def make_kpi_card(title: str) -> tuple[QFrame, QLabel, QLabel]:
    """Construye una tarjeta KPI con título, valor principal y subtítulo."""
    card = QFrame()
    card.setObjectName("Card")
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(6)

    lbl_title = QLabel(title)
    lbl_title.setObjectName("CardTitle")
    lbl_title.setWordWrap(True)
    lbl_val = QLabel("—")
    lbl_val.setObjectName("KpiValue")
    lbl_val.setWordWrap(True)
    lbl_sub = QLabel("Sin datos")
    lbl_sub.setObjectName("KpiSub")
    lbl_sub.setWordWrap(True)

    layout.addWidget(lbl_title)
    layout.addWidget(lbl_val)
    layout.addWidget(lbl_sub)
    layout.addStretch(1)
    return card, lbl_val, lbl_sub


class BatchDialog(QDialog):
    """Diálogo tabular para inspeccionar y eliminar tomas del lote actual."""

    def __init__(
        self,
        session_reports: list[dict[str, Any]],
        on_delete: Callable[[int], dict[str, Any] | None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._session_reports = session_reports
        self._on_delete = on_delete

        self.setWindowTitle(f"Tomas en el lote actual ({len(session_reports)})")
        self.resize(760, 420)
        self.setMinimumSize(340, 260)
        v_lay = QVBoxLayout(self)

        self.table = QTableWidget(len(session_reports), 6, self)
        self.table.setHorizontalHeaderLabels(
            ["ID Toma", "Proyecto", "Veredicto", "Throughput", "PHY (C/S)", "RTT / Pérdida"]
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        verdict_colors = {k: QColor(v) for k, v in VERDICT_HEX_COLORS.items()}
        for row_idx, rep in enumerate(session_reports):
            meta = rep.get("metadata") or {}
            tests = rep.get("tests") or {}
            tp = (tests.get("throughput") or {}).get("server_rx", {}).get("throughput_mbps", 0.0)
            conn = tests.get("connectivity_layer2") or {}
            phy = rep.get("phy_link_diagnosis") or {}
            phy_c = (phy.get("client") or {}).get("link_info", {}).get("speed_mbps", "—")
            phy_s = (phy.get("server") or {}).get("link_info", {}).get("speed_mbps", "—")
            verdict = str(rep.get("verdict") or "")
            vals = [
                str(meta.get("cable_id") or f"TOMA-{row_idx + 1}"),
                str(meta.get("project_name") or ""),
                verdict,
                f"{tp} Mbps",
                f"{phy_c} / {phy_s} Mbps",
                f"{conn.get('rtt_avg_ms', '—')} ms ({conn.get('packet_loss_pct', 0)}%)",
            ]
            for col_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if col_idx == 2 and verdict in verdict_colors:
                    item.setForeground(verdict_colors[verdict])
                self.table.setItem(row_idx, col_idx, item)

        v_lay.addWidget(self.table)
        btn_row = QHBoxLayout()
        btn_del = QPushButton("Eliminar seleccionada", self)
        btn_del.setObjectName("DangerBtn")
        btn_del.clicked.connect(self._delete_selected)

        btn_close = QPushButton("Cerrar", self)
        btn_close.clicked.connect(self.accept)

        btn_row.addWidget(btn_del)
        btn_row.addStretch(1)
        btn_row.addWidget(btn_close)
        v_lay.addLayout(btn_row)

    def _delete_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._session_reports):
            return
        removed = self._on_delete(row)
        if removed is None:
            return
        self.table.removeRow(row)
        self.setWindowTitle(f"Tomas en el lote actual ({len(self._session_reports)})")
