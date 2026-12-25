"""Read-only controls for a saved print version."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from negpy.desktop.view.widgets.elided_label import ElidedLabel
from negpy.kernel.system.i18n import tr
from safelight_app.controls import FOCUS, version_selector, text, separator
from safelight_app.profiles import Profile
from safelight_engine import controls
from safelight_view import SECONDARY, SafelightDialog

from .scale import signed


class PrintDetails(SafelightDialog):
    def __init__(self, parent, frame, desk):
        super().__init__(parent, tr("Print Settings"), width=self.LIST, scroll=True)
        self.frame = frame
        self.filename = ElidedLabel()
        self.filename.setTextFormat(Qt.TextFormat.PlainText)
        self.filename.setStyleSheet(f"font:12px Menlo;color:{SECONDARY}")
        self.body.addWidget(self.filename)
        history = frame["history"]
        self.versions = version_selector(history)
        self.versions.setCurrentIndex(len(history) - 1)
        self.body.addWidget(self.versions)
        self.profile = text("")
        self.profile.setWordWrap(True)
        profile = QHBoxLayout()
        profile.addWidget(text(tr("Print Profile")))
        profile.addStretch()
        profile.addWidget(self.profile)
        self.body.addLayout(profile)
        self.body.addWidget(separator())
        columns = QHBoxLayout()
        columns.setSpacing(24)
        self.body.addLayout(columns)
        sides = [QVBoxLayout(), QVBoxLayout()]
        for side in sides:
            columns.addLayout(side, 1)
            side.setSpacing(14)
        self.values = {}
        self.color = None
        for group, title in desk.groups.items():
            section = QWidget()
            section.setStyleSheet("QWidget {background:transparent}")
            layout = QVBoxLayout(section)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(7)
            layout.addWidget(text(title.upper(), f"font:12px Menlo;color:{FOCUS}"))
            names = dict.fromkeys(key for page in desk.pages[group] for key in page)
            for key in names:
                line = QHBoxLayout()
                name = text(desk.dials[key].title)
                name.setWordWrap(True)
                line.addWidget(name, 1)
                self.values[key] = text("", "font:13px Menlo")
                line.addWidget(self.values[key])
                layout.addLayout(line)
                layout.addWidget(separator())
            if group == "color":
                self.color = section
            sides[0 if group == "print" else 1].addWidget(section)
        for side in sides:
            side.addStretch()
        self.footer(tr("Close"), cancel=False, quiet=True).clicked.connect(self.accept)
        self.versions.currentIndexChanged.connect(self.show_version)
        self.show_version(self.versions.currentIndex())

    def show_version(self, index):
        saved = self.frame["history"][index]["settings"]
        profile = Profile.read(self.frame, saved)
        self.filename.setText(self.frame["asset"]["name"] + f"  /  V{index}")
        self.profile.setText(profile.title)
        if self.color is not None:
            self.color.setVisible(not profile.mono)
        settings = controls(self.frame, saved)
        for key, label in self.values.items():
            label.setText(signed(round(getattr(settings, key), 2)))
        self.fit()
