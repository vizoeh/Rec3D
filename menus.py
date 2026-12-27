"""Barra de menus da janela: um segundo caminho para o que está nos painéis, com os atalhos escritos."""
from dataclasses import dataclass
from typing import Callable, Optional

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QMenu

import help_window
import theme
from i18n import tr
from language_menu import LanguageMenu
from photo_view import CROP, MEASURE, SCALE, SELECT

IMAGES, VOLUME, REPORT = 0, 1, 2       # Páginas de MainWindow.areas

# Vistas do volume: de onde a câmera olha e o que fica para cima. A de topo mostra a primeira
# foto na mesma posição da área Imagens; frente é o lado de baixo da foto
VIEWS = {
    'top': ((0, 0, 1), (0, -1, 0)), 'bottom': ((0, 0, -1), (0, -1, 0)),
    'front': ((0, 1, 0), (0, 0, 1)), 'back': ((0, -1, 0), (0, 0, 1)),
    'left': ((1, 0, 0), (0, 0, 1)), 'right': ((-1, 0, 0), (0, 0, 1)),
    'corner': ((1, 1, 1), (0, 0, 1)),
}


@dataclass
class Item:
    text: str
    run: Callable
    shortcut: str = ""
    available: Callable = lambda: True              # Pode ser usado agora?
    checked: Optional[Callable] = None              # Está ligado? None: não é de ligar e desligar
    title: Optional[Callable] = None                # Texto que muda, escrito ao abrir o menu


class Menus:
    """
    Monta os menus em window.menuBar().

    Um item só é desativado enquanto o menu está aberto; fora disso, quem impede um atalho fora
    de hora é available(), conferido de novo ao usar.
    """

    def __init__(self, window):
        self.window, self.images, self.volume = window, window.page_images, window.page_volume
        self.items = {}         # QAction -> Item
        bar = window.menuBar()
        self.file = self._menu(bar.addMenu(tr("Arquivo")), self._file_items())
        self.edit = self._menu(bar.addMenu(tr("Editar")), self._edit_items())
        self.view = self._menu(bar.addMenu(tr("Exibir")), self._view_items())
        self.tools = self._menu(bar.addMenu(tr("Ferramentas")), self._tool_items())
        self.preferences = self._menu(bar.addMenu(tr("Preferências")), [
            Item(tr("Modo escuro"), window.toggle_theme, checked=lambda: theme.current.dark)])
        self.language = LanguageMenu(self.preferences)
        self.language.chosen.connect(window.change_language)
        self.preferences.addMenu(self.language)
        self.help = self._menu(bar.addMenu(tr("Ajuda")), self._help_items())

    def _menu(self, menu, items):
        """items: Item, None para um separador, ou (título, itens) para um submenu."""
        actions = []
        for item in items:
            if item is None:
                menu.addSeparator()
            elif isinstance(item, tuple):
                menu.addMenu(self._menu(QMenu(item[0], menu), item[1]))
            else:
                action = menu.addAction(item.text)
                if item.shortcut:
                    action.setShortcut(QKeySequence(item.shortcut))
                action.setCheckable(item.checked is not None)
                action.triggered.connect(lambda _, a=action: self._run(a))
                self.items[action] = item
                actions.append(action)
        menu.aboutToShow.connect(lambda: self._sync(actions))
        # Um atalho não passa pelo menu: nenhum item pode continuar desativado por ele
        menu.aboutToHide.connect(lambda: [action.setEnabled(True) for action in actions])
        return menu

    def _sync(self, actions):
        for action in actions:
            item = self.items[action]
            action.setEnabled(bool(item.available()))
            if item.title:
                action.setText(item.title())
            if item.checked:
                action.setChecked(bool(item.checked()))

    def _run(self, action):
        item = self.items[action]
        if item.available():
            item.run()
        if item.checked:        # O clique já trocou a marca, mesmo se nada mudou
            action.setChecked(bool(item.checked()))

    def action(self, text):
        """O item de menu com este texto, no idioma atual."""
        return next(action for action, item in self.items.items() if item.text == text)

    def shortcuts(self):
        """[(atalho, o que faz)], na ordem dos menus."""
        return [(action.shortcut().toString(QKeySequence.NativeText), item.text.rstrip('…'))
                for action, item in self.items.items() if item.shortcut]

    # O que pode ser usado agora

    def has_images(self):
        return bool(self.images.names())

    def on_images(self):
        return self.has_images() and self.window.screens.currentIndex() == 1 and self.window.areas.currentIndex() == IMAGES

    def on_volume(self):
        return (self.window.screens.currentIndex() == 1 and self.window.areas.currentIndex() == VOLUME
                and self.volume.manager.volume is not None)

    def on_report(self):
        return self.window.screens.currentIndex() == 1 and self.window.areas.currentIndex() == REPORT

    def on_work(self):
        return self.on_images() or self.on_volume()

    def on_voxels(self):
        return self.on_volume() and self.volume.btn_voxel_mode.isChecked()

    # Itens

    def _file_items(self):
        window, images, ready = self.window, self.images, self.has_images
        return [
            Item(tr("Novo projeto a partir de uma pasta…"), window.choose_folder, "Ctrl+N"),
            Item(tr("Abrir projeto…"), window.choose_and_open, "Ctrl+O"),
            Item(tr("Salvar projeto"), window.save, "Ctrl+S", ready),
            Item(tr("Salvar como…"), window.save_as, "Ctrl+Shift+S", ready),
            None,
            Item(tr("Importar alturas (CSV)…"), images.import_csv, available=ready),
            Item(tr("Exportar alturas (CSV)…"), images.export_csv, available=ready),
            Item(tr("Exportar GIF das imagens…"), images.open_gif_dialog, available=ready),
            Item(tr("Exportar volume, malha ou imagem…"), window.open_export, available=ready),
            Item(tr("Exportar relatório em PDF…"), lambda: self._in_report('pdf'), available=ready),
            Item(tr("Exportar relatório em Word…"), lambda: self._in_report('docx'), available=ready),
            None,
            Item(tr("Tela inicial"), window.show_start, available=ready),
            Item(tr("Sair"), window.close, "Ctrl+Q"),
        ]

    def _edit_items(self):
        window, history = self.window, self.window.history

        def step(text, steps, redo, shortcut):
            return Item(text, lambda: window.undo(redo), shortcut, lambda: window.note_changes() or steps(),
                        title=lambda: f"{text}: {tr(steps()[-1].label)}" if steps() else text)

        return [step(tr("Desfazer"), lambda: history.undo_steps, False, "Ctrl+Z"),
                step(tr("Refazer"), lambda: history.redo_steps, True, "Ctrl+Y")]

    def _view_items(self):
        window, images, volume = self.window, self.images, self.volume
        names = (('top', tr("Topo (primeira foto)")), ('bottom', tr("Base (última foto)")), ('front', tr("Frente")),
                 ('back', tr("Trás")), ('left', tr("Esquerda")), ('right', tr("Direita")), ('corner', tr("Em perspectiva")))
        views = [Item(text, lambda view=view: volume.view_from(*VIEWS[view]),
                      f"Ctrl+Alt+{i}", self.on_volume) for i, (view, text) in enumerate(names, 1)]
        return [
            Item(tr("Área Imagens"), lambda: window.show_area(IMAGES), "Ctrl+1", self.has_images, self.on_images),
            Item(tr("Área Volume"), lambda: window.show_area(VOLUME), "Ctrl+2", self.has_images, self.on_volume),
            Item(tr("Área Relatório"), lambda: window.show_area(REPORT), "Ctrl+3", self.has_images, self.on_report),
            None,
            Item(tr("Ajustar à tela"), lambda: images.view.fit() if self.on_images() else volume.fit(),
                 "Ctrl+0", self.on_work),
            Item(tr("Tamanho real da foto (100%)"), images.view.zoom_actual, "Ctrl+Shift+0", self.on_images),
            Item(tr("Sobrepor a imagem anterior"), images.overlayButton.click, "Ctrl+B", self.on_images,
                 images.overlayButton.isChecked),
            None,
            Item(tr("Voxels"), lambda: volume.set_voxel_mode(not self.on_voxels()), "Ctrl+Shift+V",
                 lambda: self.on_volume() and volume.btn_voxel_mode.isEnabled(), self.on_voxels),
            Item(tr("Inverter os voxels: ver a parte escura"), volume.invertCheck.click, "Ctrl+I", self.on_voxels,
                 volume.invertCheck.isChecked),
            (tr("Vista do volume"), views),
            Item(tr("Mostrar o volume inteiro, sem cortes"), volume.reset_cuts,
                 available=lambda: self.on_volume() and volume.wholeButton.isEnabled()),
        ]

    def _tool_items(self):
        window, images, ready = self.window, self.images, self.has_images

        def tool(name, text, shortcut):
            return Item(text, lambda: self._in_images(lambda: images.set_tool(name)), shortcut, ready)

        return [
            tool(SCALE, tr("Ler a escala da foto"), "Ctrl+E"),
            Item(tr("Medir distância"), self.measure, "Ctrl+D", ready),
            tool(CROP, tr("Recorte"), "Ctrl+R"),
            tool(SELECT, tr("Mover a foto"), "Ctrl+G"),
            None,
            Item(tr("Alinhar automaticamente…"), lambda: self._in_images(images.run_alignment), "Ctrl+L",
                 lambda: len(images.names()) > 1),
            Item(tr("Ajustar o alinhamento desta imagem…"), lambda: self._in_images(images.adjust_alignment), "Ctrl+J",
                 lambda: len(images.names()) > 1),
            Item(tr("Medir objetos…"), window.open_pores, "Ctrl+M", ready),
            Item(tr("Pôr a vista do volume no relatório"), window.page_report.add_current_view, "Ctrl+Shift+R", self.on_volume),
            None,
            Item(tr("Digitar uma medida…"), lambda: self._in_images(images.create_measure), available=ready),
            Item(tr("Funções…"), lambda: self._in_images(images.open_function_dialog), "Ctrl+F", ready),
            Item(tr("Tabela de medidas e funções…"), lambda: self._in_images(images.open_values_table), "Ctrl+T", ready),
        ]

    def _help_items(self):
        window = self.window
        return [
            Item(tr("Funções: guia completo"), lambda: help_window.show_document(window, 'funcoes.md'), "F1"),
            Item(tr("Como medir objetos"), lambda: help_window.show_document(window, 'medicao-de-poros.md')),
            Item(tr("Atalhos do teclado e do mouse"), lambda: help_window.show_shortcuts(window, self.shortcuts()), "Ctrl+/"),
            None,
            Item(tr("Sobre o Rec3D"), lambda: help_window.AboutDialog(window).exec()),
        ]

    # Ações que dependem da área aberta

    def _in_images(self, run):
        """O que é feito sobre as fotos leva antes à área Imagens."""
        self.window.show_area(IMAGES)
        run()

    def _in_report(self, kind):
        self.window.show_area(REPORT)
        self.window.page_report.export(kind)

    def measure(self):
        """No volume, entre dois pontos dele; fora dele, sobre a foto."""
        if self.on_volume():
            self.volume.start_measurement()
        else:
            self._in_images(lambda: self.images.set_tool(MEASURE))
