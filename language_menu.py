"""Botão que troca o idioma, e os textos que o próprio Qt escreve (Salvar, Cancelar, Copiar...)."""
from PySide6.QtCore import QCoreApplication, QLocale, QTranslator, Signal
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QMenu, QToolButton

import i18n
from i18n import mark, tr

QT_TEXTS = {
    'OK': mark("OK"), 'Save': mark("Salvar"), 'Discard': mark("Descartar"), "Don't Save": mark("Não salvar"),
    'Cancel': mark("Cancelar"), 'Close': mark("Fechar"), '&Yes': mark("Sim"), '&No': mark("Não"),
    '&Undo': mark("Desfazer"), '&Redo': mark("Refazer"), 'Cu&t': mark("Recortar"), '&Copy': mark("Copiar"),
    '&Paste': mark("Colar"), 'Delete': mark("Apagar"), 'Select All': mark("Selecionar tudo"),
    '&Step up': mark("Aumentar"), 'Step &down': mark("Diminuir"),
}


class QtTexts(QTranslator):
    """Assim um idioma novo fica completo só com o arquivo .json, sem os arquivos .qm do Qt."""

    def isEmpty(self):
        return False

    def translate(self, context, source, disambiguation=None, n=-1):
        text = QT_TEXTS.get(source)
        return tr(text) if text else None


_qt_texts = None


def apply_language(code):
    """Idioma dos próximos textos e do separador decimal dos campos."""
    global _qt_texts
    i18n.use(code)
    # Sem o país, o Qt usaria o de Portugal
    QLocale.setDefault(QLocale('pt_BR' if i18n.current() == 'pt' else i18n.current()))
    if _qt_texts is None:
        _qt_texts = QtTexts()
        QCoreApplication.installTranslator(_qt_texts)


class LanguageButton(QToolButton):
    chosen = Signal(str)

    def __init__(self):
        super().__init__()
        available = i18n.languages()
        self.setText(available[i18n.current()]['name'])
        self.setToolTip("Idioma / Language")
        self.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self)
        group = QActionGroup(menu)
        for code, language in available.items():
            action = menu.addAction(language['name'])
            action.setCheckable(True)
            action.setChecked(code == i18n.current())
            action.triggered.connect(lambda _, code=code: self.chosen.emit(code))
            group.addAction(action)
        self.setMenu(menu)
