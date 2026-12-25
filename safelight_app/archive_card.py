"""Loaded roll covers share one strip for status and archive actions."""

import qtawesome as qta
from PyQt6.QtCore import QDate, QLocale, QRectF, Qt
from PyQt6.QtGui import QPainter, QPainterPath, QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from negpy.desktop.view.styles import templates
from negpy.kernel.system.i18n import language, tr
from .controls import EDGE, FOCUS, control, text
from .import_status import failed_count

WARNING = "#ffdda0"


def _rounded(source, width):
    height = width * 2 // 3
    target = QPixmap(width * 2, height * 2)
    target.setDevicePixelRatio(2)
    target.fill(Qt.GlobalColor.transparent)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, width, height), 8, 8)
    with QPainter(target) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setClipPath(path)
        painter.fillPath(path, Qt.GlobalColor.black)
        if source and not source.isNull():
            image = source.scaled(target.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            crop = image.copy(
                (image.width() - target.width()) // 2, (image.height() - target.height()) // 2, target.width(), target.height()
            )
            crop.setDevicePixelRatio(2)
            painter.drawPixmap(0, 0, crop)
            band = QPainterPath()
            band.addRoundedRect(QRectF(8, 8, width - 16, 42), 7, 7)
            painter.setClipPath(band)
            blur = crop.copy(16, 16, target.width() - 32, 84).scaledToWidth(44, Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap(8, 8, width - 16, 42, blur)
    return target


def cover_widget(roll, source, width, open_roll, failures, unload, *, enabled, can_unload):
    cover = QWidget()
    cover.setFixedSize(width, width * 2 // 3)
    image = QLabel(cover)
    image.setGeometry(cover.rect())
    image.setPixmap(_rounded(source, width))
    tile = templates.labeled_action("", "", tr("Open “{title}”", title=roll.title))
    tile.setParent(cover)
    tile.setObjectName("tile")
    tile.setAccessibleName(roll.title)
    tile.setFixedSize(cover.size())
    tile.setCursor(Qt.CursorShape.PointingHandCursor)
    tile.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    tile.setStyleSheet(f"""
        QPushButton {{border:2px solid transparent;border-radius:8px;background:transparent}}
        QPushButton:focus {{border-color:{FOCUS}}}
    """)
    tile.setEnabled(enabled)
    tile.clicked.connect(lambda: open_roll())
    strip = QFrame(cover)
    strip.setObjectName("rollStrip")
    strip.setGeometry(8, 8, width - 16, 42)
    strip.setStyleSheet(f"QFrame#rollStrip {{background:rgba(18,18,18,196);border:1px solid {EDGE};border-radius:7px}}")
    row = QHBoxLayout(strip)
    row.setContentsMargins(5, 1, 5, 1)
    if roll.failed:
        warn = control("failed_scans", failures, caption=failed_count(roll.failed))
        warn.setIcon(qta.icon("mdi6.alert-outline", color=WARNING))
        warn.setStyleSheet(warn.styleSheet() + f"QPushButton {{color:{WARNING}}}")
        warn.setEnabled(enabled)
        row.addWidget(warn)
    else:
        frames = tr("1 frame") if roll.total == 1 else tr("{count} frames", count=roll.total)
        row.addSpacing(5)
        row.addWidget(text(frames, "background:transparent;font-weight:500"))
    row.addStretch()
    button = control("unload", unload, glyph="archive", caption="")
    button.setAccessibleName(tr("Unload…") + " " + roll.title)
    button.setEnabled(can_unload)
    row.addWidget(button)
    return cover


def roll_caption(roll):
    date = QDate.fromString(roll.date, Qt.DateFormat.ISODate)
    parts = []
    if date.isValid():
        locale = QLocale(language())
        fmt = "MMM d, yyyy" if language() == "en" else locale.dateFormat(QLocale.FormatType.ShortFormat)
        parts.append(locale.toString(date, fmt))
    if roll.failed:
        parts.append(tr("1 frame") if roll.total == 1 else tr("{count} frames", count=roll.total))
    parts.append(tr("{kept} keepers · {left} unreviewed", kept=roll.kept, left=roll.unreviewed))
    return " · ".join(parts)
