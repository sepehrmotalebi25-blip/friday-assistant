"""Conversation surface with distinct user, assistant and system message cards."""
from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import theme

_ROLES = {
    "you": ("YOU", theme.ACCENT),
    "friday": ("F.R.I.D.A.Y.", theme.TEXT),
    "alert": ("SYSTEM ALERT", theme.WARN),
    "system": ("SYSTEM", theme.TEXT_MUTED),
    "error": ("ATTENTION", theme.DANGER),
}


class ChatPanel(QWidget):
    submitted = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ChatPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.transcript = QTextBrowser()
        self.transcript.setOpenExternalLinks(False)
        self.transcript.setObjectName("Transcript")
        self.transcript.setStyleSheet(
            f"background-color: {theme.BG_ALT}; border: 1px solid {theme.BORDER_SOFT}; border-radius: 1px;"
        )
        self.transcript.setFrameShape(QFrame.Shape.NoFrame)
        self.transcript.document().setDocumentMargin(12)
        layout.addWidget(self.transcript, 1)

        composer = QFrame()
        composer.setObjectName("Composer")
        row = QHBoxLayout(composer)
        row.setContentsMargins(9, 7, 7, 7)
        row.setSpacing(8)
        self.input = QLineEdit()
        self.input.setObjectName("ChatInput")
        self.input.setPlaceholderText("Type in English or Persian · Enter to send")
        self.input.textChanged.connect(self._sync_input_direction)
        self.input.returnPressed.connect(self._submit)
        self.send = QPushButton("Send  →")
        self.send.setObjectName("Primary")
        self.send.setMinimumWidth(86)
        self.send.clicked.connect(self._submit)
        row.addWidget(self.input, 1)
        row.addWidget(self.send)
        layout.addWidget(composer)

    def _sync_input_direction(self, text: str) -> None:
        rtl = any("\u0600" <= char <= "\u06ff" for char in text)
        self.input.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
        )

    def _submit(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self.submitted.emit(text)

    def set_busy(self, busy: bool) -> None:
        self.send.setEnabled(not busy)
        self.input.setEnabled(not busy)
        self.send.setText("Working…" if busy else "Send  →")

    def focus_input(self) -> None:
        self.input.setFocus(Qt.FocusReason.OtherFocusReason)

    def add(self, role: str, text: str) -> None:
        label, colour = _ROLES.get(role, ("F.R.I.D.A.Y.", theme.TEXT))
        safe = html.escape(text).replace("\n", "<br>")
        rtl = any("\u0600" <= char <= "\u06ff" for char in text)
        text_dir = "rtl" if rtl else "ltr"
        text_align = "right" if rtl else "left"

        if role == "you":
            block = (
                '<table width="100%" cellspacing="0" cellpadding="0"><tr><td align="right">'
                f'<div style="margin:12px 4px 2px 4px; color:{colour}; font-size:8pt; '
                'font-weight:600; letter-spacing:1.2px;">YOU</div>'
                f'<table cellspacing="0" cellpadding="0"><tr><td style="background:#062b37; '
                f'border:1px solid #0d6577; border-radius:1px; padding:10px 13px; color:{theme.TEXT}; '
                f'text-align:{text_align}; direction:{text_dir};">{safe}</td></tr></table>'
                '</td></tr></table>'
            )
        else:
            accent = colour if role in ("alert", "error") else theme.ACCENT
            background = "#182630" if role in ("friday", "system") else "#2a2520"
            block = (
                f'<div style="margin:13px 4px 3px 4px; color:{colour}; font-size:8pt; '
                'font-weight:650; letter-spacing:1.2px;">'
                f'{label}</div>'
                f'<table width="100%" cellspacing="0" cellpadding="0"><tr><td style="background:{background}; '
                f'border:1px solid {theme.BORDER_SOFT}; border-left:3px solid {accent}; '
                f'border-radius:1px; padding:10px 13px; color:{theme.TEXT}; '
                f'text-align:{text_align}; direction:{text_dir};">{safe}</td></tr></table>'
            )
        self.transcript.append(block)
        bar = self.transcript.verticalScrollBar()
        bar.setValue(bar.maximum())

    def clear(self) -> None:
        self.transcript.clear()

    def welcome(self, text: str) -> None:
        safe = html.escape(text).replace("\n", "<br>")
        self.transcript.setHtml(
            f'<div style="margin:8px 4px 16px 4px; padding:15px 16px; '
            f'background:#031822; border:1px solid #0d5262; border-radius:13px;">'
            f'<div style="color:{theme.ACCENT};font-size:8pt;font-weight:650;letter-spacing:1.4px;">'
            'CONNECTION ESTABLISHED</div>'
            f'<div style="color:{theme.TEXT};font-size:10pt;line-height:155%;margin-top:8px;">{safe}</div>'
            '</div>'
        )
