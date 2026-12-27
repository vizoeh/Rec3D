"""Área Relatório: à esquerda, as páginas como vão sair; à direita, os blocos e as opções do bloco escolhido."""
import base64
import hashlib
import json
import uuid
from pathlib import Path

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFontComboBox, QFrame,
                               QHBoxLayout, QHeaderView, QLineEdit, QListWidget, QMenu, QMessageBox, QPlainTextEdit,
                               QProgressDialog, QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

import phases
import preferences
import report
import theme
from i18n import tr
from panel import PanelMixin
from pores import PoresCancelled
from report import (ALL_PHASES, CHART, CHARTS, COLUMN, KINDS, MEASURES, OBJECTS, PHOTO_BLOCK, SIZES, SUMMARY, TEXT, VIEW)
from report_writers import WriteError, lay_out, write_docx, write_pdf

DELAY = 250             # Milissegundos sem mudanças antes de refazer as páginas
AUTO = -1               # No campo de casas decimais


class PagesView(QScrollArea):
    """As páginas, uma embaixo da outra. Cada uma é desenhada só quando aparece."""
    clicked = Signal(int, float)        # Página e altura nela, em px de impressão

    def __init__(self):
        super().__init__()
        self.setObjectName('viewer')
        self.setAlignment(Qt.AlignHCenter)
        self.pages, self.zoom, self.drawn = None, None, {}      # zoom None: a largura da área
        self.mark = None                # ((página, y), (página, y)) do bloco escolhido
        self.sheet = QWidget()
        self.sheet.paintEvent = self._paint
        self.sheet.mousePressEvent = self._press
        self.setWidget(self.sheet)

    def set_pages(self, pages):
        self.pages, self.drawn = pages, {}
        self._resize()

    def scale(self):
        if self.zoom:
            return self.zoom
        room = self.viewport().width() - 2 * theme.px(24)
        return max(0.05, min(room, theme.px(900)) / self.pages.size[0])

    def _resize(self):
        if self.pages is None:
            return
        self.drawn = {}
        scale, gap = self.scale(), theme.px(18)
        width, height = (side * scale for side in self.pages.size)
        self.sheet.resize(round(width) + 2 * gap, round(self.pages.count * (height + gap)) + gap)
        self.sheet.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.zoom is None:
            self._resize()

    def wheelEvent(self, event):
        if not event.modifiers() & Qt.ControlModifier or self.pages is None:
            super().wheelEvent(event)
            return
        self.zoom = min(max(self.scale() * 1.2 ** (event.angleDelta().y() / 120), 0.05), 1.0)
        self._resize()
        event.accept()

    def fit(self):
        self.zoom = None
        self._resize()

    def _top(self, page):
        gap = theme.px(18)
        return gap + page * (self.pages.size[1] * self.scale() + gap)

    def _pixmap(self, page, width, height):
        if page not in self.drawn:
            ratio = self.devicePixelRatioF()
            pixmap = QPixmap(round(width * ratio), round(height * ratio))
            pixmap.fill(Qt.white)
            painter = QPainter(pixmap)
            painter.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
            painter.scale(self.scale() * ratio, self.scale() * ratio)
            self.pages.paint(painter, page)
            painter.end()
            pixmap.setDevicePixelRatio(ratio)
            self.drawn[page] = pixmap
        return self.drawn[page]

    def _paint(self, event):
        painter = QPainter(self.sheet)
        painter.fillRect(event.rect(), QColor(theme.current.viewer))
        if self.pages is None:
            return
        scale, left = self.scale(), theme.px(18)
        width, height = (side * scale for side in self.pages.size)
        for page in range(self.pages.count):
            area = QRectF(left, self._top(page), width, height)
            if not area.intersects(QRectF(event.rect())):
                continue
            painter.drawPixmap(area.topLeft(), self._pixmap(page, width, height))
            painter.setPen(QColor(theme.current.line))
            painter.drawRect(area)
            if self.mark:
                (first, top), (last, bottom) = self.mark
                if first <= page <= last:
                    y0, y1 = top if page == first else 0, bottom if page == last else self.pages.size[1]
                    painter.fillRect(QRectF(left, area.top() + y0 * scale, theme.px(4), max(theme.px(12), (y1 - y0) * scale)),
                                     QColor(theme.MARK))

    def _press(self, event):
        if self.pages is None or event.button() != Qt.LeftButton:
            return
        for page in range(self.pages.count):
            y = event.position().y() - self._top(page)
            if 0 <= y < self.pages.size[1] * self.scale():
                self.clicked.emit(page, y / self.scale())

    def show_mark(self, mark, scroll=False):
        self.mark = mark
        self.sheet.update()
        if mark and scroll and self.pages:
            page, y = mark[0]
            self.ensureVisible(0, round(self._top(page) + y * self.scale()), 0, self.viewport().height() // 3)


class ReportArea(PanelMixin, QWidget):
    """
    state: dict guardado no projeto (ver report.load_state).

    volume e images: o VolumeWidget e a ImagesArea. get_phases: função que dá o estado das fases.
    get_name: função que dá o nome do projeto. on_volume: função que mostra o volume, já atualizado, roda o
    que recebe e volta para cá.
    """
    message = Signal(str)

    def __init__(self, volume, images, get_phases, get_name, on_volume):
        super().__init__()
        self.volume, self.images, self.get_phases = volume, images, get_phases
        self.get_name, self.on_volume = get_name, on_volume
        self.results = {}               # {posição da fase: (o que a define, Result)}
        self.pictures, self.stamps = {}, {}     # {id da vista: imagem} e o que valia quando ela foi feita
        self.state, self.pages, self.parts = report.load_state(), None, []
        self.timer = QTimer(self, interval=DELAY, singleShot=True)
        self.timer.timeout.connect(self.refresh)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.view = PagesView()
        self.view.clicked.connect(self.choose_at)
        layout.addWidget(self.view, stretch=1)
        layout.addWidget(self._build_panel())
        self.reset()

    # Construção da tela

    def _build_panel(self):
        self.panel = QScrollArea()
        self.panel.setObjectName('panel')
        self.panel.setWidgetResizable(True)
        self.panel.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.panel.setFixedWidth(theme.px(340))
        body = QFrame()
        body.setObjectName('panelBody')
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)

        section = self._section(column, tr("Relatório"))
        self.titleEdit, self.authorEdit = QLineEdit(), QLineEdit()
        self.titleEdit.setPlaceholderText(tr("Vazio: o nome do projeto"))
        self.titleEdit.textEdited.connect(lambda text: self.change_report('title', text))
        self.authorEdit.textEdited.connect(lambda text: self.change_report('author', text))
        self._row(section, tr("Título"), self.titleEdit)
        self._row(section, tr("Autor"), self.authorEdit)
        self.noteLabel = self._note(section, 'warning')
        self.updateButton = self._button(tr("Atualizar"), self.update_all,
                                         tr("Mede de novo o que mudou e refaz as vistas 3D antigas."))
        self._row(section, self.updateButton, stretch=True)
        self.pdfButton = self._button(tr("Exportar PDF…"), lambda: self.export('pdf'), name='primary')
        self.wordButton = self._button(tr("Exportar Word…"), lambda: self.export('docx'))
        self._row(section, self.pdfButton, self.wordButton, stretch=True)

        section = self._section(column, tr("Blocos"))
        self.blockList = QListWidget()
        self.blockList.setDragDropMode(QAbstractItemView.InternalMove)
        self.blockList.setFixedHeight(theme.px(190))
        self.blockList.setToolTip(tr("Arraste para mudar a ordem."))
        self.blockList.currentRowChanged.connect(self.show_block)
        self.blockList.model().rowsMoved.connect(self.reorder)
        section.addWidget(self.blockList)
        self.addButton = self._button(tr("Adicionar…"), lambda: None, tr("O bloco entra depois do escolhido."))
        menu = QMenu(self.addButton)
        for kind, name in KINDS.items():
            menu.addAction(tr(name), lambda kind=kind: self.add_block(kind))
        self.addButton.setMenu(menu)
        self.deleteButton = self._trash_button(self.ask_delete_block, tr("Tirar o bloco do relatório"))
        self._row(section, self.addButton, self.deleteButton)

        self.options = QWidget()        # Refeito a cada bloco escolhido
        self.optionsLayout = QVBoxLayout(self.options)
        self.optionsLayout.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.options)

        section = self._section(column, tr("Página"))
        self.paperCombo = QComboBox()
        self.paperCombo.addItems(list(report.PAPERS))
        self.paperCombo.currentTextChanged.connect(lambda text: self.change_page('paper', text))
        self.landscapeCheck = QCheckBox(tr("Deitada"))
        self.landscapeCheck.toggled.connect(lambda on: self.change_page('landscape', on))
        self._row(section, tr("Papel"), self.paperCombo, self.landscapeCheck)
        self.fontCombo = QFontComboBox()
        self.fontCombo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.fontCombo.setMinimumContentsLength(8)
        self.fontCombo.currentFontChanged.connect(lambda font: self.change_page('font', font.family()))
        self.sizeSpin = QSpinBox()
        self.sizeSpin.setRange(7, 16)
        self.sizeSpin.valueChanged.connect(lambda size: self.change_page('size', size))
        self._row(section, tr("Letra"), self.fontCombo, self.sizeSpin)
        self.templateButton = self._button(
            tr("Usar em projetos novos"), self.save_template,
            tr("Os próximos projetos começam com estes blocos, casas decimais, unidades e página.\n"
               "O título, os textos e as vistas 3D não vão junto."))
        self._row(section, self.templateButton, stretch=True)
        column.addStretch()
        self.panel.setWidget(body)
        return self.panel

    # Estado

    def reset(self):
        """Outro trabalho: começa com o modelo do usuário, se ele guardou um."""
        self.put_state(preferences.load().get('report'))

    def put_state(self, state, pictures=None, stamps=None):
        self.state = report.load_state(state)
        self.pictures, self.stamps, self.results = dict(pictures or {}), dict(stamps or {}), {}
        page = self.state['page']
        for widget, put in ((self.titleEdit, lambda w: w.setText(self.state['title'])),
                            (self.authorEdit, lambda w: w.setText(self.state['author'])),
                            (self.paperCombo, lambda w: w.setCurrentText(page['paper'])),
                            (self.landscapeCheck, lambda w: w.setChecked(page['landscape'])),
                            (self.fontCombo, lambda w: w.setCurrentFont(QFont(page['font']))),
                            (self.sizeSpin, lambda w: w.setValue(page['size']))):
            with QSignalBlocker(widget):
                put(widget)
        self.fill_blocks(0)
        self.changed()

    def saved_pictures(self):
        """As vistas para o arquivo do projeto: {id: {'png', 'current'}}."""
        used, found = {b['picture'] for b in self.state['blocks'] if b['kind'] == VIEW}, {}
        for key in used & set(self.pictures):
            data = QByteArray()
            buffer = QBuffer(data)
            buffer.open(QIODevice.WriteOnly)
            self.pictures[key].save(buffer, 'PNG')
            found[key] = {'png': base64.b64encode(bytes(data)).decode('ascii'), 'current': key not in self.old_views()}
        return found

    def load_pictures(self, saved):
        """Depois de o volume do projeto estar pronto: é com ele que as vistas em dia são comparadas."""
        stamp = self.view_stamp()
        for key, entry in (saved or {}).items():
            image = QImage.fromData(base64.b64decode(entry['png']), 'PNG')
            if not image.isNull():
                self.pictures[key] = image
                self.stamps[key] = stamp if entry['current'] else ""

    def save_template(self):
        preferences.save(report=report.template(self.state))
        self.message.emit(tr("Os próximos projetos começam com este relatório"))

    # O que cada número e cada vista usou

    def _stamp(self, *values):
        files = [(f.name, report.photos.stamp(f)) for f in self.images.files()]
        volume, scale = self.volume, self.volume.scale_manager
        common = [files, self.images.layers(), volume.threshold_spin.value(), volume.own_thresholds,
                  scale.scale_x, scale.unit_x, scale.scale_y, scale.unit_y, scale.height_unit]
        return hashlib.sha1(json.dumps([common, values], sort_keys=True).encode()).hexdigest()

    def phase_stamp(self, index):
        state = self.get_phases()
        phase = {key: value for key, value in state['phases'][index].items() if key not in ('name', 'kind')}
        others = {key: value for key, value in state.items() if key != 'phases'}
        dark = any(p['select'] == phases.DARK for p in state['phases'])     # Muda a busca de indentações
        return self._stamp(self.volume.cut_ranges, phase, others, dark)

    def view_stamp(self):
        return self._stamp(self.volume.scale_manager.exaggeration, self.volume.resolution_spin.value())

    def old_views(self):
        stamp = self.view_stamp()
        return {key for key in self.pictures if self.stamps.get(key) != stamp}

    def current_results(self):
        """{posição: Result} das fases medidas que ainda valem."""
        count = len(self.get_phases()['phases'])
        return {i: result for i, (stamp, result) in self.results.items() if i < count and stamp == self.phase_stamp(i)}

    def source(self):
        return report.Source(self.images, self.volume, self.get_phases(), self.current_results(), self.pictures,
                             self.old_views(), self.get_name())

    # Atualização

    def enter(self):
        """A área apareceu, com o volume já atualizado."""
        self.measure()
        self.fill_options()
        self.refresh()

    def update_all(self):
        old = self.old_views()
        looks = [b for b in self.state['blocks'] if b['kind'] == VIEW and (b['picture'] in old or b['picture'] not in self.pictures)]
        if looks:
            self.on_volume(lambda: [self.shoot(block, block['look']) for block in looks])
        self.enter()

    def measure(self):
        """Mede as fases que os blocos usam e que ainda não valem."""
        volume, state = self.volume, self.get_phases()
        if volume.manager.volume is None or phases.missing(volume, self.images):
            return
        ready = self.current_results()
        wanted = [i for i in report.needed_phases(self.state, len(state['phases'])) if i not in ready]
        if not wanted:
            return
        progress = QProgressDialog(tr("Medindo…"), tr("Cancelar"), 0, 0, self)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(400)

        def on_progress(done, total):
            progress.setMaximum(total)
            progress.setValue(done)
            QApplication.processEvents()
            return not progress.wasCanceled()

        try:
            for index in wanted:
                phase = state['phases'][index]
                progress.setLabelText(tr("Medindo a fase {name}…", name=phases.phase_title(phase)))
                self.results[index] = self.phase_stamp(index), phases.measure(volume, self.images, state, phase, on_progress)
        except PoresCancelled:
            pass        # O bloco diz que falta medir
        except MemoryError:
            QMessageBox.warning(self, tr("Relatório"), tr("Faltou memória. Recorte ou reduza as fotos."))
        except Exception as error:
            print(f"Erro ao medir: {error!r}")
            QMessageBox.critical(self, tr("Relatório"), tr("Não foi possível medir:\n{error}", error=error))
        finally:
            progress.close()

    def changed(self):
        """Refaz as páginas quando o usuário parar de mexer."""
        self.timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.changed()      # Escondida, a área não refaz as páginas

    def refresh(self):
        self.timer.stop()
        if not self.isVisible():
            return
        self.make_pages()
        self.view.set_pages(self.pages)
        found = report.warnings(self.parts)
        self.noteLabel.setText(found[0] if len(found) == 1 else tr("Há {n} avisos nas páginas.", n=len(found)) if found else "")
        self.noteLabel.setVisible(bool(found))
        self.show_mark()

    def make_pages(self):
        """Também usado sem a tela, para exportar pelo menu."""
        state = self.state
        self.parts = report.build(state, self.source())
        title = self.parts[0][0].text
        self.pages = lay_out(self.parts, state['page'], self.breaks(), title)
        return self.pages

    def breaks(self):
        return {i + 1 for i, block in enumerate(self.state['blocks']) if block['break']}

    # Lista de blocos

    @property
    def block(self):
        row = self.blockList.currentRow()
        return self.state['blocks'][row] if 0 <= row < len(self.state['blocks']) else None

    def block_text(self, block):
        name = tr(KINDS[block['kind']])
        text = block['title'] or (" ".join(block['text'].split())[:40] if block['kind'] == TEXT else
                                  tr(CHARTS[block['chart']]) if block['kind'] == CHART else "")
        return f"{name}: {text}" if text else name

    def fill_blocks(self, row):
        with QSignalBlocker(self.blockList):
            self.blockList.clear()
            for block in self.state['blocks']:
                self.blockList.addItem(self.block_text(block))
                self.blockList.item(self.blockList.count() - 1).setData(Qt.UserRole, id(block))
            self.blockList.setCurrentRow(min(row, len(self.state['blocks']) - 1))
        self.deleteButton.setEnabled(bool(self.state['blocks']))
        self.fill_options()

    def reorder(self, *_):
        """O usuário arrastou um bloco: a lista já está na ordem nova."""
        order = [self.blockList.item(i).data(Qt.UserRole) for i in range(self.blockList.count())]
        self.state['blocks'].sort(key=lambda block: order.index(id(block)))
        self.changed()

    def show_block(self, _):
        self.fill_options()
        self.show_mark(scroll=True)

    def show_mark(self, scroll=False):
        row = self.blockList.currentRow()
        if self.pages is None or not 0 <= row < len(self.pages.starts) - 1:
            self.view.show_mark(None)
            return
        starts = self.pages.starts
        end = starts[row + 2] if row + 2 < len(starts) else (self.pages.count - 1, self.pages.size[1] * 0.93)
        self.view.show_mark((starts[row + 1], end), scroll)

    def choose_at(self, page, y):
        """Um clique na página escolhe o bloco que está ali."""
        rows = [i for i, start in enumerate(self.pages.starts[1:]) if start <= (page, y)]
        if rows:
            self.blockList.setCurrentRow(rows[-1])

    def add_block(self, kind):
        block = report.new_block(kind)
        if kind == VIEW:
            self.on_volume(lambda: self.shoot(block))
        self.insert(block)

    def insert(self, block):
        row = self.blockList.currentRow() + 1
        self.state['blocks'].insert(row, block)
        self.fill_blocks(row)
        self.measure()
        self.refresh()
        self.show_mark(scroll=True)

    def ask_delete_block(self):
        block = self.block
        if block is None:
            return
        answer = QMessageBox.question(self, tr("Tirar o bloco"), tr("Tirar “{name}” do relatório?", name=self.block_text(block)),
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            row = self.blockList.currentRow()
            del self.state['blocks'][row]
            self.fill_blocks(row)
            self.changed()

    # Vistas 3D

    def shoot(self, block, look=None):
        """Fotografa o volume, que deve estar na tela. look None: como ele está agora."""
        volume = self.volume
        if volume.manager.volume is None:
            return
        before = volume.get_look()
        try:
            if look:
                volume.set_look(look)
            image = np.ascontiguousarray(volume.take_picture()[..., :3])
            key = uuid.uuid4().hex[:12]     # Outra imagem: a anterior pode estar em um projeto salvo
            self.pictures[key] = trimmed(image)
            self.stamps[key] = self.view_stamp()
            block.update(picture=key, look=look or before, facts=report.view_facts(volume))
        finally:
            if look:
                volume.set_look(before)

    def add_current_view(self):
        """Do menu, com o volume na tela."""
        block = report.new_block(VIEW)
        self.shoot(block)
        if block['picture']:
            self.state['blocks'].append(block)
            self.fill_blocks(len(self.state['blocks']) - 1)
            self.message.emit(tr("Vista posta no fim do relatório"))

    # Opções do bloco

    def change_report(self, key, value):
        self.state[key] = value
        self.changed()

    def change_page(self, key, value):
        self.state['page'][key] = value
        self.changed()

    def change(self, key, value, rebuild=False):
        """Muda uma opção do bloco escolhido. rebuild: outras opções dependem desta."""
        block = self.block
        if block is None or block[key] == value:
            return
        block[key] = value
        self.blockList.currentItem().setText(self.block_text(block))
        if key in ('phase', 'chart'):
            self.measure()
        if rebuild:
            self.fill_options()
        self.changed()

    def change_item(self, item, key, value):
        self.block['items'].setdefault(item.key, {})[key] = value
        self.changed()

    def _combo(self, choices, value, slot):
        """choices: [(texto, valor)]"""
        combo = QComboBox()
        combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(8)
        for text, data in choices:
            combo.addItem(text, data)
        # findData não compara None nem mistura tipos direito
        combo.setCurrentIndex(next((i for i, (_, data) in enumerate(choices) if data == value), -1))
        combo.currentIndexChanged.connect(lambda i: slot(choices[i][1]))
        return combo

    def fill_options(self):
        self._clear_options()
        block = self.block
        if block is None:
            return
        kind, source = block['kind'], self.source()
        section = self._section(self.optionsLayout, tr(KINDS[kind]))
        title = QLineEdit(block['title'])
        title.setPlaceholderText(tr("Sem título") if kind in (TEXT, CHART, PHOTO_BLOCK, VIEW) else tr(KINDS[kind]))
        title.textEdited.connect(lambda text: self.change('title', text))
        self._row(section, tr("Título"), title)
        fields = {'title': title}

        if kind == TEXT:
            fields['text'] = text = QPlainTextEdit(block['text'])
            text.setPlaceholderText(tr("Cada linha vira um parágrafo."))
            text.setFixedHeight(theme.px(150))
            text.textChanged.connect(lambda: self.change('text', text.toPlainText()))
            section.addWidget(text)
        if kind == CHART:
            fields['chart'] = self._combo([(tr(name), key) for key, name in CHARTS.items()], block['chart'],
                                          lambda value: self.change('chart', value, True))
            self._row(section, tr("Mostra"), fields['chart'])
        if kind == CHART and block['chart'] == COLUMN:
            fields['column'] = self._combo([(item.title, item.key) for item in source.columns()], block['column'],
                                           lambda value: self.change('column', value, True))
            self._row(section, tr("Medida"), fields['column'])
        elif kind in (SUMMARY, OBJECTS, CHART, PHOTO_BLOCK):
            choices = [(phases.phase_title(phase), i) for i, phase in enumerate(self.get_phases()['phases'])]
            if kind == PHOTO_BLOCK:
                choices.insert(0, (tr("nada"), None))
            elif kind == SUMMARY and len(choices) > 1 or block['phase'] == ALL_PHASES:
                choices.insert(0, (tr("Todas as fases"), ALL_PHASES))
            fields['phase'] = self._combo(choices, block['phase'], lambda value: self.change('phase', value))
            self._row(section, tr("Marca em cor") if kind == PHOTO_BLOCK else tr("Fase"), fields['phase'])
        if kind == OBJECTS:
            fields['count'] = count = QSpinBox()
            count.setRange(1, 1000)
            count.setValue(block['count'])
            count.valueChanged.connect(lambda value: self.change('count', value))
            self._row(section, tr("Quantos, do maior ao menor"), count)
        if kind == PHOTO_BLOCK:
            names = [(Path(name).stem, name) for name in source.names]
            fields['photo'] = self._combo(names, block['photo'] or (names[0][1] if names else ''),
                                          lambda value: self.change('photo', value))
            self._row(section, tr("Foto"), fields['photo'])
            fields['bar'] = bar = QCheckBox(tr("Barra de escala"))
            bar.setChecked(block['bar'])
            bar.toggled.connect(lambda on: self.change('bar', on))
            section.addWidget(bar)
        if kind == VIEW:
            fields['again'] = self._button(tr("Refazer a vista"), lambda: self.redo_view(block['look']),
                                           tr("A mesma posição e os mesmos cortes, com o projeto como está agora."))
            fields['now'] = self._button(tr("Usar a vista atual"), lambda: self.redo_view(None),
                                         tr("A posição, os cortes e o modo que estão agora na área Volume."))
            fields['again'].setEnabled(block['look'] is not None)
            self._row(section, fields['again'], fields['now'], stretch=True)
        if 'width' in block:
            fields['width'] = width = QSpinBox()
            width.setRange(20, 100)
            width.setSingleStep(5)
            width.setSuffix(" %")
            width.setValue(block['width'])
            width.valueChanged.connect(lambda value: self.change('width', value))
            self._row(section, tr("Largura na página"), width)

        fields['items'] = self._item_table(section, block, report.block_items(block, source))
        if kind == MEASURES:
            fields['stats'] = stats = QCheckBox(tr("Média e desvio padrão"))
            stats.setChecked(block['stats'])
            stats.toggled.connect(lambda on: self.change('stats', on))
            section.addWidget(stats)
        fields['break'] = new_page = QCheckBox(tr("Começar em página nova"))
        new_page.setChecked(block['break'])
        new_page.toggled.connect(lambda on: self.change('break', on))
        section.addWidget(new_page)
        self.fields = fields

    def _item_table(self, section, block, items):
        """Uma linha por medida: se aparece, com quantas casas decimais e em que unidade."""
        if not items:
            return None
        table = QTableWidget(len(items), 3)
        table.setHorizontalHeaderLabels([tr("Mostrar"), tr("Casas"), tr("Unidade")])
        table.verticalHeader().hide()
        table.setSelectionMode(QAbstractItemView.NoSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for column, size in ((1, 66), (2, 74)):
            table.setColumnWidth(column, theme.px(size))
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for row, item in enumerate(items):
            option = report.choice(block, item)
            name = QTableWidgetItem(item.title)
            name.setToolTip(item.title)
            if block['kind'] == CHART:
                name.setFlags(Qt.ItemIsEnabled)
            else:
                name.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                name.setCheckState(Qt.Checked if option['on'] else Qt.Unchecked)
            table.setItem(row, 0, name)
            if not item.formatted:
                continue
            if block['kind'] != CHART:
                digits = QSpinBox()
                digits.setRange(AUTO, 8)
                digits.setSpecialValueText(tr("auto"))
                digits.setValue(AUTO if option['digits'] is None else option['digits'])
                digits.valueChanged.connect(lambda value, item=item: self.change_item(item, 'digits', None if value == AUTO else value))
                table.setCellWidget(row, 1, digits)
            units = report.unit_choices(item.unit)
            if units:
                current = option['unit'] if option['unit'] in units else item.unit
                table.setCellWidget(row, 2, self._combo([(u, u) for u in units], current, lambda unit, item=item: self.change_item(item, 'unit', unit)))
            else:
                table.setItem(row, 2, QTableWidgetItem(item.unit))
        table.itemChanged.connect(lambda cell: self.change_item(items[cell.row()], 'on', cell.checkState() == Qt.Checked)
                                  if cell.column() == 0 else None)
        height = table.horizontalHeader().sizeHint().height() + sum(table.rowHeight(i) for i in range(len(items))) + 4
        table.setFixedHeight(min(height, theme.px(330)))
        section.addWidget(table)
        return table

    def _clear_options(self):
        self.fields = {}
        while self.optionsLayout.count():
            widget = self.optionsLayout.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()

    def redo_view(self, look):
        block = self.block
        self.on_volume(lambda: self.shoot(block, look))
        self.fill_options()
        self.refresh()

    # Arquivos

    def export(self, kind):
        self.measure()
        self.make_pages()
        found = report.warnings(self.parts)
        if found:
            text = tr("O relatório tem avisos, que vão no arquivo:") + "\n\n" + "\n".join(f"• {t}" for t in dict.fromkeys(found))
            if QMessageBox.question(self, tr("Exportar relatório"), text + "\n\n" + tr("Exportar assim mesmo?")) != QMessageBox.Yes:
                self.refresh()
                return False
        filters = tr("Documento do Word (*.docx)") if kind == 'docx' else "PDF (*.pdf)"
        path, _ = QFileDialog.getSaveFileName(self, tr("Exportar relatório"),
                                              f"{self.get_name() or 'rec3d'}_{tr('relatorio')}.{kind}", filters)
        if not path:
            return False
        path = Path(path)
        if path.suffix.lower() != f'.{kind}':
            path = path.with_name(f"{path.name}.{kind}")
        return self.write(kind, path)

    def write(self, kind, path):
        """Grava as páginas já montadas. Devolve True se deu certo."""
        QApplication.setOverrideCursor(Qt.WaitCursor)
        error, title, page = None, self.parts[0][0].text, self.state['page']
        try:
            if kind == 'pdf':
                write_pdf(path, self.pages, page, title)
            else:
                write_docx(path, self.parts, page, self.breaks(), title)
        except WriteError as problem:
            error = str(problem)
        finally:
            QApplication.restoreOverrideCursor()
        if error:
            QMessageBox.critical(self, tr("Exportar relatório"), error)
            return False
        self.message.emit(tr("Relatório gravado em {name}", name=path.name))
        return True


def trimmed(pixels, margin=0.03):
    """QImage da captura sem a sobra de fundo em volta. pixels: array RGB."""
    used = np.any(np.abs(pixels.astype(np.int16) - pixels[0, -1]) > 6, axis=2)
    rows, columns = np.flatnonzero(used.any(axis=1)), np.flatnonzero(used.any(axis=0))
    if len(rows):
        extra = round(margin * max(pixels.shape[:2]))
        pixels = pixels[max(0, rows[0] - extra):rows[-1] + extra + 1, max(0, columns[0] - extra):columns[-1] + extra + 1]
    pixels = np.ascontiguousarray(pixels)
    height, width = pixels.shape[:2]
    return QImage(pixels.data, width, height, 3 * width, QImage.Format_RGB888).copy()
