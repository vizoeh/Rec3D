"""Cores dos modos claro e escuro. As fotos e os tons de cinza nunca são alterados aqui."""
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication

LIGHT = SimpleNamespace(
    dark=False, surface='#ffffff', panel='#eceeed', frame='#dfe3e1', viewer='#d9dbdb',
    accent='#0b5563', accent_text='#0b5563', text='#1b2321', muted='#505a56',
    line='#cfd5d2', border='#a9b1ae', warning='#a34a00', danger='#b3261e', layer_a='#0b5563', layer_b='#3f8794')
DARK = SimpleNamespace(
    dark=True, surface='#2f3634', panel='#262c2a', frame='#1f2422', viewer='#191d1c',
    accent='#17697a', accent_text='#6fc3d4', text='#e6eae8', muted='#a9b4b0',
    line='#39413e', border='#59645f', warning='#f2a55c', danger='#c2453c', layer_a='#256c7a', layer_b='#3a93a4')

ASSETS = Path(__file__).parent / 'assets'

# Âmbar: camada atual e desenhos sobre a foto, visíveis em fundo claro e escuro
MARK = '#ffb71b'
MARK_OUTLINE = '#1b2321'

current = LIGHT


def pixel_ratio():
    """Px reais da tela para cada px do Qt: 1,5 com o Windows em 150%."""
    return QApplication.primaryScreen().devicePixelRatio()


def px(size):
    """Tamanho corrigido pela letra do sistema. O zoom do Windows (125%, 150%...) já é aplicado pelo Qt."""
    return round(size * max(1.0, QApplication.primaryScreen().logicalDotsPerInch() / 96))


def logo(size):
    """Símbolo do programa para o modo atual. Até 32 px usa o desenho simplificado."""
    kind = 'simbolo-pequeno' if size <= px(32) else 'simbolo'
    pixmap = QPixmap(str(ASSETS / 'marca' / f"{kind}-{'escuro' if current.dark else 'claro'}.png"))
    ratio = pixel_ratio()
    pixmap = pixmap.scaled(round(size * ratio), round(size * ratio), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def trash_icon(size):
    """Lixeira branca, para o botão vermelho de apagar."""
    ratio = pixel_ratio()
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(pixmap.width() / 16, pixmap.height() / 16)
    painter.setPen(QPen(QColor('#ffffff'), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    for points in (((2.5, 4), (13.5, 4)), ((6, 4), (6, 2), (10, 2), (10, 4)), ((4, 4), (4.7, 14), (11.3, 14), (12, 4)),
                   ((6.7, 6.8), (6.9, 11.3)), ((9.3, 6.8), (9.1, 11.3))):
        painter.drawPolyline([QPointF(*p) for p in points])
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return QIcon(pixmap)


def load_fonts():
    """Registra a letra do programa. Se faltar um arquivo, a do sistema é usada."""
    for path in (ASSETS / 'fontes').glob('*.ttf'):
        QFontDatabase.addApplicationFont(str(path))


def _stylesheet(c):
    radius = px(4)
    return f"""
    QWidget {{ color: {c.text}; font-family: "Schibsted Grotesk", "Segoe UI", "Noto Sans", "DejaVu Sans"; font-size: {px(13)}px; }}
    QMainWindow, QDialog, QMessageBox, #panel, #panelBody, #start {{ background: {c.panel}; }}
    #header, #footer, #side, #tools, #tabs {{ background: {c.frame}; }}
    #header {{ border-bottom: 1px solid {c.line}; }}
    #footer {{ border-top: 1px solid {c.line}; }}
    #footer QLabel, #muted {{ color: {c.muted}; font-size: {px(12)}px; }}
    #side {{ border-right: 1px solid {c.line}; }}
    #panel {{ border: none; border-left: 1px solid {c.line}; }}
    #tools, #tabs, #section {{ border: none; border-bottom: 1px solid {c.line}; }}
    #toolOptions {{ background: {c.panel}; border: none; border-bottom: 1px solid {c.line}; }}
    #viewer {{ background: {c.viewer}; border: none; }}
    #title {{ font-size: {px(14)}px; font-weight: 700; }}
    #appName {{ font-size: {px(40)}px; font-weight: 700; }}
    #warning {{ color: {c.warning}; }}
    #layers {{ background: {c.frame}; border: none; }}
    QScrollArea {{ border: none; background: {c.panel}; }}

    QPushButton, QToolButton {{ background: {c.surface}; border: 1px solid {c.border}; border-radius: {radius}px;
        padding: {px(6)}px {px(11)}px; }}
    QPushButton:hover, QToolButton:hover {{ border-color: {c.accent_text}; }}
    QPushButton:focus, QToolButton:focus {{ border: 1px solid {c.accent_text}; }}
    #panelBody QPushButton {{ padding-left: {px(6)}px; padding-right: {px(6)}px; }}
    #panelBody QPushButton#step {{ text-align: left; }}
    QPushButton::menu-indicator {{ image: none; }}
    QPushButton:pressed {{ background: {c.frame}; }}
    QPushButton:checked, QPushButton#primary {{ background: {c.accent}; border-color: {c.accent}; color: #ffffff; }}
    QPushButton#trash, #panelBody QPushButton#trash {{ background: {c.danger}; border-color: {c.danger}; padding: 0; }}
    QPushButton#trash:hover, QPushButton#trash:focus {{ border-color: {c.text}; }}
    QPushButton:disabled {{ color: {c.muted}; background: {c.panel}; border-color: {c.line}; }}
    QPushButton#primary:disabled {{ color: {c.muted}; background: {c.panel}; border-color: {c.line}; }}
    QCheckBox::indicator {{ width: {px(14)}px; height: {px(14)}px; border: 1px solid {c.border}; border-radius: {px(3)}px;
        background: {c.surface}; }}
    QCheckBox::indicator:checked {{ border-color: {c.accent_text}; background: qradialgradient(cx:0.5, cy:0.5,
        radius:0.5, fx:0.5, fy:0.5, stop:0 #ffffff, stop:0.5 #ffffff, stop:0.55 {c.accent}, stop:1 {c.accent}); }}
    QToolButton::menu-indicator {{ image: none; }}
    #tabs QPushButton {{ background: {c.frame}; border: none; border-radius: 0;
        border-bottom: {px(3)}px solid transparent; padding: {px(9)}px {px(6)}px; color: {c.text}; }}
    #tabs QPushButton:checked {{ background: {c.panel}; border-bottom-color: {c.accent_text}; font-weight: 700; }}
    QPushButton#recent {{ text-align: left; padding: {px(8)}px; }}

    QLineEdit {{ background: {c.surface}; border: 1px solid {c.border}; border-radius: {radius}px; padding: {px(5)}px; }}
    QLineEdit:focus {{ border-color: {c.accent_text}; }}
    QAbstractSpinBox, QComboBox {{ min-height: {px(24)}px; }}
    QMenuBar {{ background: {c.panel}; border-bottom: 1px solid {c.line}; padding: {px(1)}px {px(6)}px; }}
    QMenuBar::item {{ padding: {px(5)}px {px(10)}px; background: transparent; }}
    QMenuBar::item:selected {{ background: {c.accent}; color: #ffffff; }}
    QMenu {{ background: {c.surface}; border: 1px solid {c.border}; padding: {px(4)}px; }}
    QMenu::item {{ padding: {px(7)}px {px(26)}px {px(7)}px {px(14)}px; }}
    QMenu::item:selected {{ background: {c.accent}; color: #ffffff; }}
    QMenu::item:disabled {{ color: {c.muted}; background: transparent; }}
    QMenu::separator {{ height: 1px; background: {c.line}; margin: {px(4)}px; }}
    QToolTip {{ background: {c.surface}; color: {c.text}; border: 1px solid {c.border}; padding: {px(4)}px; }}
    """


def apply(dark):
    """Troca as cores do programa inteiro e devolve a paleta usada."""
    global current
    current = c = DARK if dark else LIGHT
    app = QApplication.instance()
    # O estilo do Windows não aceita modo escuro nos campos e controles; o Fusion aceita
    if app.style().objectName().lower() != 'fusion':
        app.setStyle('Fusion')

    palette = QPalette()
    for role, color in (
        (QPalette.Window, c.panel), (QPalette.WindowText, c.text), (QPalette.Base, c.surface),
        (QPalette.AlternateBase, c.panel), (QPalette.Text, c.text), (QPalette.Button, c.surface),
        (QPalette.ButtonText, c.text), (QPalette.BrightText, c.warning), (QPalette.Highlight, c.accent),
        (QPalette.HighlightedText, '#ffffff'), (QPalette.ToolTipBase, c.surface), (QPalette.ToolTipText, c.text),
        (QPalette.Link, c.accent_text), (QPalette.PlaceholderText, c.muted), (QPalette.Mid, c.border),
    ):
        palette.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor(c.muted))
    app.setPalette(palette)
    app.setStyleSheet(_stylesheet(c))
    return c
