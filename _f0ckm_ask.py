"""The dialog f0ckm.py shows before an upload, as a program of its own.

stdin:  {"path", "site", "ask": [names], "values": {name: value}, "choices": {name: [[value, label]]}, "error"}
stdout: {name: value}, or null when it was cancelled.
"""

import json
import os
import sys

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QIcon, QImageReader, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
                             QLineEdit, QPlainTextEdit, QVBoxLayout)

LABELS = {"title": "Title", "tags": "Tags", "rating": "Rating", "is_oc": "Original content",
          "visibility": "Visibility", "expiry": "Delete after", "burn": "Burn after read (never public)",
          "comment": "Comment"}
PREVIEW = QSize(440, 200)


def preview(path, ratio):
    """A small version of an image, or None (videos, broken files)."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    img = reader.read()
    if img.isNull():
        return None
    box = PREVIEW * ratio
    if img.width() > box.width() or img.height() > box.height():
        img = img.scaled(box, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    pix = QPixmap.fromImage(img)
    pix.setDevicePixelRatio(ratio)
    return pix


class Ask(QDialog):
    def __init__(self, data):
        super().__init__()
        self.setWindowTitle(f"Upload to {data['site']}")
        self.setWindowIcon(QIcon.fromTheme("cloud-upload"))
        self.setMinimumWidth(480)
        v = QVBoxLayout(self)

        pix = preview(data["path"], self.devicePixelRatioF())
        if pix:
            picture = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
            picture.setPixmap(pix)
            v.addWidget(picture)
        v.addWidget(self._text(os.path.basename(data["path"]), Qt.AlignmentFlag.AlignCenter))
        if data.get("error"):
            error = self._text(data["error"])
            error.setObjectName("error")
            error.setStyleSheet("color: #da4453;")
            v.addWidget(error)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.widgets, self._get = {}, {}
        for name in data["ask"]:
            w, self._get[name] = self._widget(name, data["values"].get(name), data["choices"])
            self.widgets[name] = w
            form.addRow("" if isinstance(w, QCheckBox) else LABELS[name] + ":", w)
        v.addLayout(form)

        B = QDialogButtonBox.StandardButton
        buttons = QDialogButtonBox(B.Ok | B.Cancel)
        ok = buttons.button(B.Ok)
        ok.setText("Upload")
        ok.setIcon(QIcon.fromTheme("cloud-upload"))
        ok.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        for keys in ("Ctrl+Return", "Ctrl+Enter"):      # plain Enter makes a new line in the comment
            QShortcut(QKeySequence(keys), self, activated=self.accept)
        if data["ask"]:
            self.widgets[data["ask"][0]].setFocus()

    @staticmethod
    def _text(text, align=Qt.AlignmentFlag.AlignLeft):
        label = QLabel(alignment=align)
        label.setTextFormat(Qt.TextFormat.PlainText)     # file names and server messages aren't markup
        label.setWordWrap(True)
        label.setText(text)
        return label

    @staticmethod
    def _widget(name, value, choices):
        """-> (widget, get value)"""
        if name in choices:
            w = QComboBox()
            for data, text in choices[name]:
                w.addItem(text, data)
            w.setCurrentIndex(max(0, w.findData(value)))
            return w, w.currentData
        if isinstance(value, bool):
            w = QCheckBox(LABELS[name])
            w.setChecked(value)
            return w, w.isChecked
        if name == "comment":
            w = QPlainTextEdit(value or "")
            w.setTabChangesFocus(True)
            w.setFixedHeight(90)
            return w, lambda: w.toPlainText().strip()
        w = QLineEdit(value or "")
        if name == "title":
            w.setMaxLength(500)       # the server cuts longer ones
        if name == "tags":
            w.setPlaceholderText("tag, another tag")
        return w, lambda: w.text().strip()

    def answers(self):
        return {name: get() for name, get in self._get.items()}


def main():
    data = json.loads(sys.stdin.buffer.read())
    app = QApplication(sys.argv[:1])
    app.setApplicationName("snappie")
    app.setDesktopFileName("snappie")      # Snappie's icon in the task bar
    dialog = Ask(data)
    ok = dialog.exec() == QDialog.DialogCode.Accepted
    print(json.dumps(dialog.answers() if ok else None), flush=True)


if __name__ == "__main__":
    main()
