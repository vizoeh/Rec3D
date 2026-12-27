"""Cursor de mão sobre tudo o que pode ser clicado."""
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QApplication, QComboBox, QMenu, QMenuBar, QSlider, QTabBar)
from superqt import QRangeSlider

CLICKABLE = (QAbstractButton, QComboBox, QSlider, QRangeSlider, QTabBar, QMenu, QMenuBar)


class _Disabled(QObject):
    """Um botão desativado volta à seta: a mão diria que ele funciona."""

    def eventFilter(self, widget, event):
        if event.type() == QEvent.EnabledChange:
            show_hand(widget)
        return False


_disabled = None


def show_hand(widget):
    widget.setCursor(Qt.PointingHandCursor if widget.isEnabled() else Qt.ArrowCursor)


def make_clickable(widget):
    global _disabled
    if widget.testAttribute(Qt.WA_SetCursor):
        return      # Já tem um cursor próprio
    if _disabled is None:
        _disabled = _Disabled(QApplication.instance())
    show_hand(widget)
    widget.installEventFilter(_disabled)


def apply(window):
    """Põe a mão em cada peça clicável da janela que não tenha um cursor próprio."""
    for widget in window.findChildren(QAbstractButton) + [
            w for kind in CLICKABLE[1:] for w in window.findChildren(kind)]:
        make_clickable(widget)
    for view in window.findChildren(QAbstractItemView):
        make_clickable(view.viewport())


def _on_focus(_, widget):
    if widget is not None:
        apply(widget.window())


def watch():
    """Cobre também as janelas abertas depois, como as mensagens e os diálogos."""
    app = QApplication.instance()
    if not app.property('pointer'):
        app.setProperty('pointer', True)
        app.focusChanged.connect(_on_focus)
