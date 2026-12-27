"""Janelas do menu Ajuda: documentação que vem com o programa, atalhos e Sobre."""
import html
import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices, QKeySequence, QPalette, QShortcut, QTextCursor, QTextDocument
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton,
                               QTextBrowser, QVBoxLayout)

import i18n
import pointer
import theme
from i18n import tr

VERSION = "2026.12"
AUTHOR = "Vitor Zoehler"
REPOSITORY = "https://github.com/vizoeh/Rec3D"
LIBRARIES = "PySide6, VTK, PyVista, OpenCV, NumPy, SciPy, python-docx"
DOCS = Path(__file__).resolve().parent / 'docs'


def _browser():
    browser = QTextBrowser()
    browser.setOpenLinks(False)
    palette = browser.palette()     # O azul padrão dos links some no modo escuro
    palette.setColor(QPalette.Link, theme.current.accent_text)
    browser.setPalette(palette)
    return browser


class DocumentWindow(QDialog):
    """Um texto de docs/, com o índice dos títulos ao lado e busca."""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Window)
        self.resize(theme.px(980), theme.px(680))
        layout = QVBoxLayout(self)
        layout.setSpacing(theme.px(8))
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Procurar neste texto (Enter: próxima)"))
        self.search.returnPressed.connect(self.find_next)
        row.addWidget(self.search)
        self.searchNote = QLabel()
        self.searchNote.setObjectName('muted')
        row.addWidget(self.searchNote)
        layout.addLayout(row)
        self.languageNote = QLabel(tr("Este texto só existe em português."))
        self.languageNote.setObjectName('muted')
        self.languageNote.setVisible(i18n.current() != 'pt')
        layout.addWidget(self.languageNote)
        body = QHBoxLayout()
        self.index = QListWidget()
        self.index.setFixedWidth(theme.px(250))
        self.index.currentRowChanged.connect(self.go_to_title)
        body.addWidget(self.index)
        self.browser = _browser()
        self.browser.anchorClicked.connect(self.open_link)
        body.addWidget(self.browser, stretch=1)
        layout.addLayout(body, stretch=1)
        self.titles = []        # Posição de cada título no texto
        QShortcut(QKeySequence.Find, self, self.search.setFocus)
        pointer.apply(self)

    def load(self, name):
        """name: arquivo em docs/. Devolve False se ele não veio com o programa."""
        try:
            text = (DOCS / name).read_text(encoding='utf-8')
        except OSError as error:
            print(f"Documentação não encontrada: {error}")
            return False
        self.browser.document().setMarkdown(text, QTextDocument.MarkdownDialectGitHub)
        self._style()
        self.index.blockSignals(True)
        self.index.clear()
        self.titles = []
        block = self.browser.document().begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            if level == 1 and not self.titles:
                self.setWindowTitle(block.text())
            if 1 <= level <= 3:
                self.index.addItem("    " * (level - 1) + block.text())
                self.titles.append(block.position())
            block = block.next()
        self.index.blockSignals(False)
        self.searchNote.clear()
        self.browser.moveCursor(QTextCursor.Start)
        return True

    def _style(self):
        """O Markdown do Qt sai sem espaço entre as células e sem linhas nas tabelas."""
        for frame in self.browser.document().rootFrame().childFrames():
            table_format = frame.frameFormat()
            if table_format.isTableFormat():
                table_format = table_format.toTableFormat()
                table_format.setCellPadding(theme.px(5))
                table_format.setCellSpacing(0)
                table_format.setBorder(1)
                table_format.setBorderCollapse(True)
                table_format.setBorderBrush(QPalette().color(QPalette.Mid))
                frame.setFormat(table_format)

    def go_to_title(self, row):
        if 0 <= row < len(self.titles):
            cursor = self.browser.textCursor()
            cursor.setPosition(self.titles[row])
            self.browser.setTextCursor(cursor)
            bar = self.browser.verticalScrollBar()
            bar.setValue(bar.value() + self.browser.cursorRect(cursor).top() - theme.px(8))

    def find_next(self):
        text = self.search.text()
        if not text:
            return
        found = self.browser.find(text)
        if not found:       # Recomeça do início
            self.browser.moveCursor(QTextCursor.Start)
            found = self.browser.find(text)
        self.searchNote.setText("" if found else tr("Não encontrado"))

    def open_link(self, url):
        if url.isRelative() and re.fullmatch(r'[\w-]+\.md', url.path()):
            self.load(url.path())
        elif url.scheme() == 'https':
            QDesktopServices.openUrl(url)


def show_document(window, name):
    """Abre o texto em uma janela que pode ficar ao lado do programa. Uma só por janela."""
    viewer = window.document_window
    if viewer is None:
        viewer = window.document_window = DocumentWindow(window)
    if not viewer.load(name):
        window.show_message(tr("A documentação não veio com esta cópia do programa."))
        return
    viewer.show()
    viewer.raise_()
    viewer.activateWindow()


def show_shortcuts(window, shortcuts):
    """shortcuts: [(atalho, o que faz)] dos menus. Os do mouse e os da lista estão aqui."""
    groups = (
        (tr("Menus"), shortcuts),
        (tr("Foto"), (
            (tr("Roda"), tr("Troca de foto")), (tr("Ctrl + roda"), tr("Zoom")),
            (tr("Arrastar com o botão direito ou o do meio"), tr("Move a foto com qualquer ferramenta")),
            (tr("Clique direito"), tr("Apagar ou mudar a foto de lugar")), ("Esc", tr("Desiste da medida começada")))),
        (tr("Lista de camadas"), (
            ("Alt + ↑, Alt + ↓", tr("Troca a foto com a anterior ou a seguinte")),
            ("Del", tr("Apaga a foto do projeto")))),
        (tr("Volume"), (
            (tr("Arrastar"), tr("Gira")), (tr("Shift + arrastar"), tr("Move")), (tr("Roda"), tr("Zoom")))),
    )
    rows = "".join(
        f'<tr><td colspan="2" style="padding-top:{theme.px(10)}px"><b>{html.escape(title)}</b></td></tr>' + "".join(
            f'<tr><td style="padding:3px 24px 3px 0">{html.escape(keys)}</td><td style="padding:3px 0">{html.escape(what)}</td></tr>'
            for keys, what in lines) for title, lines in groups)
    dialog = QDialog(window)
    dialog.setWindowTitle(tr("Atalhos do teclado e do mouse"))
    dialog.resize(theme.px(600), theme.px(620))
    layout = QVBoxLayout(dialog)
    browser = _browser()
    browser.setHtml(f"<table>{rows}</table>")
    layout.addWidget(browser)
    pointer.apply(dialog)
    dialog.exec()


def citation():
    return (f"ZOEHLER, V. Rec3D: {tr('reconstrução 3D a partir de seccionamento serial')}. "
            f"{tr('Versão {version}', version=VERSION)}. {VERSION[:4]}. {tr('Disponível em')}: {REPOSITORY}.")


def bibtex():
    return (f"@software{{rec3d,\n  author  = {{Zoehler, Vitor}},\n"
            f"  title   = {{Rec3D: {tr('reconstrução 3D a partir de seccionamento serial')}}},\n"
            f"  version = {{{VERSION}}},\n  year    = {{{VERSION[:4]}}},\n  url     = {{{REPOSITORY}}}\n}}")


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Sobre o Rec3D"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*[theme.px(20)] * 4)
        layout.setSpacing(theme.px(10))
        brand = QHBoxLayout()
        brand.setSpacing(theme.px(14))
        logo = QLabel()
        logo.setPixmap(theme.logo(theme.px(64)))
        brand.addWidget(logo)
        name = QLabel("Rec3D")
        name.setObjectName('appName')
        brand.addWidget(name)
        brand.addStretch()
        layout.addLayout(brand)
        link = f'<a href="{REPOSITORY}" style="color:{theme.current.accent_text}">{REPOSITORY}</a>'
        for text in (
            tr("Reconstrução 3D a partir de fotos de seccionamento serial."),
            tr("Versão {version}", version=VERSION),
            tr("Autor: {name}. Desenvolvido no LABMA, Unicamp.", name=AUTHOR),
            tr("Licença: GNU AGPL, versão 3. O código é aberto e pode ser usado e modificado sob os termos dela."),
            tr("Usa {libraries}.", libraries=LIBRARIES), link,
        ):
            label = QLabel(text)
            label.setWordWrap(True)
            label.setOpenExternalLinks(True)
            layout.addWidget(label)
        title = QLabel(tr("Como citar"))
        title.setObjectName('title')
        layout.addWidget(title)
        self.citationLabel = QLabel(citation())
        self.citationLabel.setWordWrap(True)
        self.citationLabel.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.citationLabel)
        row = QHBoxLayout()
        for text, content in ((tr("Copiar citação"), citation), (tr("Copiar BibTeX"), bibtex)):
            row.addWidget(QPushButton(text, clicked=lambda _=False, c=content: QApplication.clipboard().setText(c())))
        row.addStretch()
        close = QPushButton(tr("Fechar"), clicked=self.accept)
        close.setDefault(True)
        row.addWidget(close)
        layout.addLayout(row)
        self.setFixedWidth(theme.px(520))
        pointer.apply(self)
