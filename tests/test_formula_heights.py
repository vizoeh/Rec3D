"""Medidas com nome, funções e alturas calculadas, com a janela real."""
import csv
import os
import sys

import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QHelpEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QToolTip

import formula_heights
import function_library
import main
from depth_processing import load_csv_data
from formula_dialog import FunctionDialog
from functions import CONSTANT, NEW, OWN, PROJECT, Function, Measure, Value
from height_formulas import HEIGHT, REMAINING, REMOVED
from measure_dialog import MeasureDialog
from test_images_area import drag
from test_window import app, open_folder, source, type_heights, window  # noqa: F401 (fixtures)
from value_dialog import ValueDialog
from values_table import ValuesTable

D1, D2 = (OWN, 'd1'), (OWN, 'd2')


@pytest.fixture
def page(window, source):  # noqa: F811
    open_folder(window, source)
    window.page_images.choose_height(formula_heights.VICKERS)
    return window.page_images


def test_projeto_novo_ja_oferece_as_origens(window, source):  # noqa: F811
    page = window.page_images
    open_folder(window, source)
    assert page.formulaCombo.currentData() == formula_heights.TYPED
    row = page.formulaCombo.findData(formula_heights.VICKERS)
    assert row > 0
    page.formulaCombo.setCurrentIndex(row)
    page.formulaCombo.activated.emit(row)                         # Como no clique
    assert page.height_function == 'prof' and page.formulaCombo.currentData() == 'prof'


def type_values(page, *photos):
    """Digita d1 e d2 de cada foto, com Enter, a partir da primeira."""
    page.imageList.setCurrentRow(0)
    for photo in photos:
        for key, text in zip((D1, D2), photo):
            page.valueFields[key].setText(text)
            page.valueFields[key].returnPressed.emit()


def warnings(page):
    return [page.imageList.item(i).toolTip() for i in range(page.imageList.count())]


def define(page, *functions, measures=(), height=None):
    page.change_definitions([*page.functions, *functions], [*page.measures, *measures], height or page.height_function)


def test_vickers_digitado_chega_ao_volume(window, page):  # noqa: F811
    assert page.functions[0].text == '(d1 + d2) / 14' and page.height_function == 'prof'
    assert [m.name for m in page.measures] == ['d1', 'd2'] and page.formulaCombo.currentData() == 'prof'
    type_values(page, ('70', '70'), ('63', '63'), ('56,0', '55.9'))
    assert page.height_values() == pytest.approx([10, 9, 7.99286], abs=1e-4) and page.height_unit() == 'μm'
    assert page.height_texts()[:2] == ['10', '9'] and page.heightEdit.isReadOnly()
    window.show_area(main.VOLUME)
    volume = window.page_volume
    assert volume.manager.z_thicknesses * volume.scale_manager.z_step == pytest.approx([0.5, 1.00357, 0.50357], abs=1e-4)
    assert window.heightsLabel.text() == '3 de 3 alturas'


def test_valores_que_faltam_ou_estranhos_sao_avisados(page):
    type_values(page, ('70', '80'), ('abc', '63'), ('56', '56'))
    assert page.photo_values['01.png'][OWN] == {'d2': {'text': '63'}}      # abc foi recusado
    found = warnings(page)
    assert '5%' in found[0] and 'Falta medir d1.' in found[1] and '\n' not in found[2]
    assert page.height_values()[1] is None


def test_medir_na_foto_em_serie(window, page):  # noqa: F811
    window.page_volume.set_pixel_size(0.5, 'μm')
    page.valueButtons[D1].click()
    assert page.valueButtons[D1].isChecked()
    drag(page.view, (200, 200), (480, 200))
    assert page.target == D2
    drag(page.view, (340, 100), (340, 380))
    assert page.target is None and page.view.tool == 'select' and page.height_unit() == 'μm'
    assert page.height_values()[0] == pytest.approx(20, abs=0.3)
    assert [text.split(':')[0] for _, _, text in page.view.named_lines] == ['d1', 'd2'] and not page.measurements

    page.imageList.setCurrentRow(1)                 # A série continua na próxima foto
    assert page.target == D1 and page.view.tool == 'measure'
    page.set_tool('measure')                        # Medir, da barra, volta às medidas comuns
    drag(page.view, (200, 200), (300, 200))
    assert page.measurements['01.png'] and '01.png' not in page.photo_values
    page.imageList.setCurrentRow(2)
    assert page.target is None


def test_medida_que_nenhuma_foto_precisa_nao_entra_na_serie(window, page):  # noqa: F811
    define(page, Function('px_real', '100 / px(00.NM)', PROJECT), measures=[Measure('NM')])
    assert (OWN, 'NM') not in page.valueFields and page.suggested_names('00.png')[-1] == 'NM'
    page.start_measuring_value((OWN, 'NM'))
    drag(page.view, (200, 200), (400, 200))
    assert page.target is None and page.view.tool == 'select'
    page.imageList.setCurrentRow(1)
    assert page.target is None
    (_, value, _, _), = page.project_results()      # Sem escala, vale o comprimento em px
    assert value[0] == pytest.approx(100 / page.measure_pixels('NM', '00.png', OWN))
    assert (OWN, 'NM') not in page.valueFields      # Na outra foto, o nome só é sugerido
    page.imageList.setCurrentRow(0)
    page.valueFields[OWN, 'NM'].setText('3')
    page.valueFields[OWN, 'NM'].returnPressed.emit()
    assert page.layer_panel.row() == 0 and page.photo_values['00.png'][OWN] == {'NM': {'text': '3'}}


def test_medida_na_foto_acompanha_escala_unidade_e_tratamentos(window, page):  # noqa: F811
    page.start_measuring_value(D1)
    drag(page.view, (200, 200), (480, 200))
    assert page.valueFields[D1].text().endswith(' px') and 'escala' in warnings(page)[0]
    window.page_volume.set_pixel_size(0.5, 'μm')
    page.set_value('00.png', D2, dict(page.photo_values['00.png'][OWN]['d1']))
    page.on_heights_changed()
    height = page.height_values()[0]
    page.downsample(0.5)
    assert page.height_values()[0] == pytest.approx(height)
    page.change_crop((20, 20, 200, 200))
    assert page.height_values()[0] == pytest.approx(height)
    page.unitCombo.setCurrentIndex(page.unitCombo.findData('mm'))
    assert page.height_values()[0] == pytest.approx(height / 1000)
    page.change_measure('d1', Measure('d1', 'nm'))
    assert page.height_values()[0] is None and 'mistura' in warnings(page)[0]
    page.change_measure('d1', Measure('d1', 'px'))
    page.change_measure('d2', Measure('d2', 'px'))
    assert 'em px' in warnings(page)[0]
    for name in ('d1', 'd2'):
        page.change_measure(name, Measure(name, 'nm'))
    assert page.height_values()[0] == pytest.approx(height / 1000)
    window.page_volume.set_pixel_size(2.0, 'μm')    # O px atual é 1 μm, depois da redução
    assert page.height_values()[0] == pytest.approx(2 * height / 1000)
    assert page.imageList.item(0).data(257) == page.height_texts()[0]     # A lista também


def test_passar_pelo_campo_nao_arredonda_a_medida(window, page):  # noqa: F811
    window.page_volume.set_pixel_size(0.5, 'μm')
    page.start_measuring_value(D1)
    drag(page.view, (200, 200), (477, 231))
    page.valueFields[D1].editingFinished.emit()
    assert 'line' in page.photo_values['00.png'][OWN]['d1']
    page.valueFields[D1].setText('')
    page.store_height()
    assert 'line' in page.photo_values['00.png'][OWN]['d1'] and page.valueFields[D1].text()    # Só a lixeira apaga
    page.remove_value(D1)
    assert 'd1' not in page.photo_values['00.png'][OWN] and page.valueButtons[D1].isEnabled()


def test_troca_de_indentacao(page):
    type_values(page, ('70', '70'), ('21', '21'), ('77', '77'))
    assert page.height_values() == pytest.approx([10, 3, 11])
    assert any('inverte' in w for w in warnings(page))
    page.imageList.setCurrentRow(1)
    page.switchCheck.click()
    assert page.height_values()[2] is None and 'nova' in warnings(page)[1] and 'anterior' in warnings(page)[2]
    for variable in ('d1', 'd2'):
        page.valueFields[NEW, variable].setText('84')
        page.valueFields[NEW, variable].returnPressed.emit()
    assert page.layer_panel.row() == 2              # Enter passou pelos quatro campos
    assert page.height_values() == pytest.approx([10, 3, 2])
    assert not any('\n' in w for w in warnings(page))
    define(page, Function('removido', 'prev.height - height'))
    assert page.evaluator().result('removido', 2) == (pytest.approx(1), 'μm')
    page.imageList.setCurrentRow(1)
    page.switchCheck.click()                        # Desmarcar não apaga o que foi medido
    page.switchCheck.click()
    assert page.height_values() == pytest.approx([10, 3, 2])


def test_medidas_acompanham_a_foto_que_muda_de_lugar_ou_sai(page):
    type_values(page, ('70', '70'), ('56', '56'), ('63', '63'))
    define(page, Function('anterior', 'prev.prof'))
    page.move_photo('02.png', 1)
    assert page.names() == ['00.png', '02.png', '01.png'] and page.height_values() == [10, 9, 8]
    assert page.evaluator().result('anterior', 2) == (9, 'μm')
    page.imageList.setCurrentRow(1)
    page.switchCheck.click()
    page.delete_photo('02.png')
    assert page.height_values() == [10, 8] and not any('apagada' in w for w in warnings(page))
    page.photo_values['00.png']['switched'] = True
    page.delete_photo('00.png')
    assert page.height_values() == [8] and 'apagada' in warnings(page)[0]


def test_espessura_removida_comeca_na_segunda_foto(page):
    define(page, Function('micrometro', 'e'), measures=[Measure('e')])
    page.choose_height('micrometro')
    page.kindCombo.setCurrentIndex(page.kindCombo.findData(REMOVED))
    page.kindCombo.activated.emit(0)
    assert '\n' not in warnings(page)[0]
    page.set_value('01.png', (OWN, 'e'), {'text': '2'})
    page.set_value('02.png', (OWN, 'e'), {'text': '1,5'})
    page.on_heights_changed()
    assert page.height_values() == [0, 2, 3.5] and page.switchCheck.isHidden()


def test_voltar_a_digitar_parte_das_alturas_calculadas(page):
    type_values(page, ('70', '70'), ('63', '63'), ('56', '56'))
    page.formulaCombo.setCurrentIndex(0)
    page.formulaCombo.activated.emit(0)
    assert page.height_function is None and list(page.heights.values()) == ['10', '9', '8']
    assert not page.heightEdit.isReadOnly() and page.kindBox.isHidden() and page.height_unit() == 'μm'
    page.heights['00.png'] = '50'
    page.set_height_unit('')
    page.set_height_function('prof')
    assert page.height_values() == [10, 9, 8] and page.height_unit() == 'μm'
    page.set_height_function(None)
    assert page.heights['00.png'] == '50' and page.height_unit() == ''    # O que foi digitado não muda


def test_altura_nao_pode_depender_dela_mesma(page):
    define(page, Function('ciclo', 'height / 2'))
    page.choose_height('ciclo')
    assert page.height_function == 'prof' and page.formulaCombo.currentData() == 'prof'


def test_projeto_guarda_funcoes_e_medidas(window, page, source, tmp_path):  # noqa: F811
    window.page_volume.set_pixel_size(0.5, 'μm')
    define(page, Function('rampa', 'w * tan(k)', unit='mm', description='Rampa'), Function('k', '30', CONSTANT),
           measures=[Measure('w', 'μm', 'Largura')])
    page.choose_height('rampa')
    key = (OWN, 'w')
    page.start_measuring_value(key)
    drag(page.view, (200, 200), (480, 200))
    page.set_value('01.png', key, {'text': '100'})
    page.on_heights_changed()
    before, functions, path = page.height_values(), page.functions, tmp_path / 'p.rec3d'
    assert page.height_unit() == 'mm' and before[1] == pytest.approx(0.057735)
    window.show_area(main.VOLUME)
    state = window.get_state()
    window.project_path = str(path)
    assert window.save()
    page.set_height_function(None)
    page.change_definitions([], [], None)
    page.photo_values = {}
    window.page_volume.set_pixel_size(3, 'μm')
    assert window.open_project(str(path))
    assert page.functions == functions and page.measures[-1].description == 'Largura' and page.height_values() == before
    assert window.get_state()['depth'] == state['depth']
    assert window.volume_layers == page.layers()    # O volume foi montado com a escala do projeto
    open_folder(window, source)                     # A mesma pasta não perde as medidas
    assert page.photo_values


def test_projetos_antigos(window, page):  # noqa: F811
    type_values(page, ('70', '70'), ('63', '63'), ('56', '56'))
    state = {**window.get_state(), 'camera': None}
    photos = state['depth'].pop('functions')['photos']
    state['depth']['height_unit'] = ''
    state['depth']['formula'] = {'used': 'vickers', 'builtin': True, 'saved': [], 'photos': photos}
    window.restore_state(state)
    assert page.height_values() == [10, 9, 8] and page.height_unit() == '' and page.height_function == 'prof'
    del state['depth']['formula']                   # De antes das fórmulas
    window.restore_state(state)
    assert page.height_function is None and page.functions == page.measures == [] and page.photo_values == {}


def test_csv_leva_medidas_e_funcoes_e_a_importacao_volta_ao_digitado(page, tmp_path, monkeypatch):
    type_values(page, ('70', '70'), ('63', '63'), ('56', '56'))
    define(page, Function('media', 'average(all.prof)', PROJECT))
    path = tmp_path / 'a.csv'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(path), ''))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a: (str(path), ''))
    page.export_csv()
    rows = list(csv.reader(path.open(encoding='utf-8')))
    assert rows[0] == ['Arquivo', 'Valor', 'd1 (μm)', 'd2 (μm)', 'prof (μm)']
    assert rows[2] == ['01.png', '9.0', '63.0', '63.0', '9.0'] and rows[-1] == ['media (μm)', '9.0']
    assert load_csv_data(path)['01.png'] == 9
    page.import_csv()
    assert page.height_function is None and page.height_values() == [10, 9, 8]


def name_line(page, index, name):
    field = page.nameFields[index]
    field.setText(name)
    field.editingFinished.emit()


def answer(monkeypatch, button):
    """Responde às perguntas e guarda o texto delas."""
    asked = []
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: asked.append(a[2]) or button)
    return asked


def test_nomear_na_lista_e_sugerir_na_outra_foto(window, source, monkeypatch):  # noqa: F811
    open_folder(window, source)
    page, said = window.page_images, []
    page.message.connect(said.append)
    page.set_tool('measure')
    drag(page.view, (200, 200), (400, 200))
    drag(page.view, (200, 300), (400, 300))
    first, second = page.measurements['00.png']
    assert list(page.nameFields) == [0, 1] and page.nameFields[1].placeholderText() == 'Medida 2'
    name_line(page, 0, 'largura')
    assert page.photo_values['00.png'][OWN] == {'largura': {'line': first}} and page.measurements['00.png'] == [second]
    assert page.measures == [Measure('largura')] and list(page.nameFields) == ['largura', 0]
    name_line(page, 0, '2x')
    assert 'começa com uma letra' in said[-1] and page.nameFields[0].text() == ''

    page.imageList.setCurrentRow(1)                 # O nome não aparece, mas é sugerido
    assert not page.nameFields
    drag(page.view, (100, 100), (300, 100))
    assert page.nameFields[0].names.stringList() == ['largura']
    name_line(page, 0, 'largura')
    assert len(page.measures) == 1 and 'line' in page.photo_values['01.png'][OWN]['largura']

    page.imageList.setCurrentRow(0)                 # Outro nome, só nesta foto
    name_line(page, 'largura', 'altura_2')
    assert list(page.photo_values['00.png'][OWN]) == ['altura_2'] and list(page.photo_values['01.png'][OWN]) == ['largura']
    asked = answer(monkeypatch, QMessageBox.Cancel)
    name_line(page, 0, 'altura_2')
    assert asked and page.measurements['00.png'] == [second]
    answer(monkeypatch, QMessageBox.Yes)
    name_line(page, 0, 'altura_2')
    assert page.photo_values['00.png'][OWN] == {'altura_2': {'line': second}} and not page.measurements
    name_line(page, 'altura_2', '')                 # Sem nome de novo, e o nome deixa de existir
    assert page.measurements['00.png'] == [second] and page.measures == [Measure('largura')]


def test_escolher_o_nome_pelo_teclado_ou_na_lista(window, page, app):  # noqa: F811
    page.show_image_tab()
    page.set_tool('measure')
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    drag(page.view, (200, 200), (400, 200))
    field = page.nameFields[0]
    assert field.hasFocus()                         # Pronto para escrever, sem abrir nada por cima da foto
    QTest.keyClicks(field, 'D')
    popup = field.completer().popup()
    assert popup.isVisible() and popup.model().rowCount() == 2
    QTest.keyClick(popup, Qt.Key_Down)
    QTest.keyClick(popup, Qt.Key_Return)
    QTest.qWait(20)
    assert list(page.photo_values['00.png'][OWN]) == ['d1'] and not page.measurements
    drag(page.view, (200, 300), (400, 300))
    field = page.nameFields[0]
    QTest.mouseClick(field, Qt.LeftButton)          # Um clique no campo vazio mostra os nomes que faltam
    popup = field.completer().popup()
    assert popup.isVisible() and popup.model().rowCount() == 1
    QTest.mouseClick(popup.viewport(), Qt.LeftButton, pos=popup.visualRect(popup.model().index(0, 0)).center())
    QTest.qWait(20)
    assert list(page.photo_values['00.png'][OWN]) == ['d1', 'd2']


def test_lixeira_pergunta_antes(window, page, monkeypatch):  # noqa: F811
    type_values(page, ('70', '70'), ('63', '63'))
    page.imageList.setCurrentRow(0)
    page.add_measurement(QPointF(10, 10), QPointF(60, 10))
    asked = answer(monkeypatch, QMessageBox.Cancel)
    page.trashButtons[D1].click()
    page.trashButtons[0].click()
    assert len(asked) == 2 and 'd1' in asked[0] and page.measurements and page.height_values()[0] == 10
    answer(monkeypatch, QMessageBox.Yes)
    page.trashButtons[0].click()
    window.history.check()
    page.trashButtons[D1].click()
    assert not page.measurements and list(page.photo_values['00.png'][OWN]) == ['d2']
    assert page.height_values()[1] == 9 and D1 in page.valueButtons     # A altura ainda pede d1
    window.undo()
    assert page.height_values()[0] == 10


def test_digitar_renomear_e_apagar_medida(page, monkeypatch):
    def fill(name, unit, value=None):
        def run(dialog):
            dialog.nameEdit.setText(name)
            if value is not None:
                assert not dialog.okButton.isEnabled()      # Falta o valor
                dialog.valueEdit.setText(value)
                assert dialog.okButton.isEnabled()
            dialog.unitCombo.setCurrentIndex(dialog.unitCombo.findData(unit))
            dialog.descriptionEdit.setText('uma descrição')
            return QDialog.Accepted
        monkeypatch.setattr(MeasureDialog, 'exec', run)
    type_values(page, ('70', '70'))
    page.imageList.setCurrentRow(0)
    fill('NM', 'px', '12,5')
    page.typeButton.click()
    assert page.measures[-1] == Measure('NM', 'px', 'uma descrição') and page.valueFields[OWN, 'NM'].text() == '12,5'
    fill('diag', 'μm')
    page.unitButtons['d1'].click()
    assert page.functions[0].text == '(diag + d2) / 14' and page.height_values()[0] == 10
    assert 'uma descrição' in page.nameFields['diag'].toolTip()

    monkeypatch.setattr(MeasureDialog, 'exec', lambda dialog: dialog.delete() or QDialog.Accepted)
    asked = answer(monkeypatch, QMessageBox.Yes)
    page.edit_measure('diag')
    assert 'prof' in asked[0] and page.height_values()[0] is None and 'chamada diag' in warnings(page)[1]


# Valores

def shown_values(page):
    return {value.name: result.text() for value, result, *_ in page.value_rows}


def test_valor_local_e_global(window, page, monkeypatch, tmp_path):  # noqa: F811
    type_values(page, ('70', '70'), ('63', '63'))
    define(page, Function('VDepth', '(a + b) / 14', arguments=('a', 'b')))
    page.imageList.setCurrentRow(0)

    def fill(dialog):
        assert not dialog.okButton.isEnabled() and not dialog.statusLabel.text()
        dialog.textEdit.setText('VDepth(d1; d2')
        assert dialog.nameEdit.text() == 'VDepth1' and 'incompleta' in dialog.statusLabel.text()
        dialog.textEdit.setText('VDepth(d1; d2) * 3')
        assert dialog.statusLabel.text() == '= 30 μm' and dialog.okButton.isEnabled()
        dialog.textEdit.setText('Outra(d1)')
        assert 'chamada Outra' in dialog.statusLabel.text() and not dialog.okButton.isEnabled()
        dialog.textEdit.setText('VDepth(d1; d2)')
        assert dialog.statusLabel.text() == '= 10 μm'
        dialog.nameEdit.setText('d1')
        assert not dialog.okButton.isEnabled()      # É o nome de uma medida
        dialog.nameEdit.setText('prof1')
        return QDialog.Accepted
    monkeypatch.setattr(ValueDialog, 'exec', fill)
    page.newValueButton.click()
    assert page.values == [Value('prof1', 'VDepth(d1; d2)', '00.png')] and shown_values(page) == {'prof1': '10 μm'}
    page.imageList.setCurrentRow(1)
    assert shown_values(page) == {}
    page.imageList.setCurrentRow(0)
    page.value_rows[0][3].click()                   # Global
    page.imageList.setCurrentRow(1)
    assert shown_values(page) == {'prof1': '9 μm'}
    page.imageList.setCurrentRow(2)
    assert shown_values(page) == {'prof1': 'vazio'} and page.value_rows[0][2].text() == 'Falta medir d1.'

    page.put_value(Value('prof1', 'prof', '02.png'))    # O programa impede antes, pela mesma função:
    assert 'global' in page.value_clash(Value('prof1', 'prof', '02.png'))
    page.values = page.values[:1]
    page.change_measure('d1', Measure('diag'))
    assert page.values[0].text == 'VDepth(diag; d2)'
    table = ValuesTable(page)
    assert table.table.horizontalHeaderItem(table.table.columnCount() - 1).text() == 'prof1'
    assert table.table.item(1, table.table.columnCount() - 1).text() == '9 μm'
    table.done(0)
    assert page.csv_table()[1][-1] == 'prof1 (μm)'

    saved, before = tmp_path / 'p.rec3d', page.values
    window.write_project(saved)
    window.history.check()
    asked = answer(monkeypatch, QMessageBox.Yes)
    page.value_rows[0][4].click()
    assert 'todas as fotos' in asked[0] and not page.values and page.functions
    window.undo()
    assert page.values == before
    page.values = []
    assert window.open_project(saved) and page.values == before


def test_deixar_de_ser_global_fica_na_foto(page):
    page.put_value(Value('x', 'prof'))
    page.imageList.setCurrentRow(1)
    page.value_rows[0][3].click()
    assert page.values == [Value('x', 'prof', '01.png')]
    page.put_value(Value('x', 'prof', '00.png'))
    page.value_rows[0][3].click()                   # Há outro x na foto 00
    assert page.values[0].photo == '01.png' and not page.value_rows[0][3].isChecked()


def test_medir_o_que_falta_a_partir_do_valor(window, page):  # noqa: F811
    window.page_volume.set_pixel_size(0.5, 'μm')
    page.set_height_function(None)
    page.put_value(Value('x', 'prof'))
    assert not page.valueFields                     # Sem função na altura, nada é pedido na lista
    page.start_measuring_value(D1)                  # O botão Medir d1 da aba Valores
    drag(page.view, (200, 200), (480, 200))
    assert page.target == D2
    drag(page.view, (340, 100), (340, 380))
    assert shown_values(page)['x'] == page.value_rows[0][1].text() != 'vazio'
    page.imageList.setCurrentRow(1)
    assert page.target == D1                        # E continua na próxima foto


def test_campo_da_conta_sugere_e_explica(window, page, app):  # noqa: F811
    define(page, Function('VDepth', 'd / 7', arguments=('d',), description='Profundidade <Vickers>'))
    dialog = ValueDialog(page, parent=window)
    dialog.show()
    dialog.activateWindow()
    assert QTest.qWaitForWindowActive(dialog)
    field = dialog.textEdit
    QTest.keyClicks(field, '2*vd')
    popup = field.words.popup()
    assert popup.isVisible() and popup.model().rowCount() == 1
    QTest.keyClick(popup, Qt.Key_Down)
    QTest.keyClick(popup, Qt.Key_Return)
    assert field.text() == '2*VDepth()' and field.cursorPosition() == 9
    QTest.keyClicks(field, 'd1')
    assert field.text() == '2*VDepth(d1)' and dialog.isVisible() and not popup.isVisible()

    width = field.fontMetrics().horizontalAdvance
    left = field.cursorRect().center().x() - width('2*VDepth(d1')

    def hover(text):
        """A dica com o mouse logo depois de text."""
        QToolTip.hideText()
        point = QPoint(left + width(text) + 3, field.height() // 2)
        app.sendEvent(field, QHelpEvent(QEvent.ToolTip, point, field.mapToGlobal(point)))
        return QToolTip.text()
    assert hover('2*') == '<b>VDepth(d)</b><br>Profundidade &lt;Vickers&gt;'
    assert hover('2*VDepth(') == '<b>d1 (μm)</b><br>Sem descrição.'
    field.setText('average(d1; d2)')
    left = field.cursorRect().center().x() - width(field.text())
    assert 'Média' in hover('')
    dialog.done(QDialog.Rejected)
    page.put_value(Value('v', 'VDepth(d1) * 3'))
    assert 'VDepth(d)' in page.value_tip(page.values[0]) and 'Profundidade' in page.value_tip(page.values[0])


def test_valores_do_primeiro_formato_continuam_abrindo(window, page):  # noqa: F811
    type_values(page, ('70', '70'))
    state = {**window.get_state(), 'camera': None}
    state['depth']['functions']['results'] = [
        {'name': 'a', 'function': 'prof', 'inputs': [], 'photo': None},
        {'name': 'b', 'function': 'VDepth', 'inputs': ['d1', 'prev.d2'], 'photo': '00.png'}]
    window.restore_state(state)
    assert page.values == [Value('a', 'prof'), Value('b', 'VDepth(d1; prev.d2)', '00.png')]
    page.imageList.setCurrentRow(0)
    assert shown_values(page)['a'] == '10 μm'


def test_valor_traz_a_funcao_da_biblioteca(page):
    function_library.save(Function('metade', 'n / 2', arguments=('n',)))
    page.put_value(Value('m', 'metade(novo) * 3'))
    assert page.function('metade') and page.measures[-1] == Measure('novo')
    assert page.value_rows[0][2].text() == 'Falta medir novo.'


def write(dialog, name, text, **options):
    dialog.nameEdit.setText(name)
    dialog.nameEdit.textEdited.emit(name)
    dialog.nameEdit.editingFinished.emit()
    dialog.textEdit.setPlainText(text)
    for key, combo in (('type', dialog.typeCombo), ('unit', dialog.unitCombo)):
        if key in options:
            combo.setCurrentIndex(combo.findData(options[key]))
            combo.activated.emit(0)
    if 'arguments' in options:
        dialog.argumentsEdit.setText(options['arguments'])
        dialog.argumentsEdit.textEdited.emit('')
    dialog.check()


def test_janela_de_funcoes(page, monkeypatch):
    type_values(page, ('70', '70'), ('63', '63'), ('56', '56'))

    def fill(dialog):
        assert dialog.nameEdit.text() == 'prof' and dialog.heightCheck.isChecked()
        assert dialog.results.rowCount() == 3 and dialog.results.item(1, 1).text() == '9 μm'
        write(dialog, 'fundo', 'fundo = (d1 + d2) / 14')            # A altura acompanha o nome
        assert dialog.height_function == 'fundo'
        dialog.add()
        write(dialog, 'd1', '1')
        assert not dialog.saveButton.isEnabled()                    # É o nome de uma medida
        write(dialog, 'removido', 'prev.fundo - fundo')
        assert dialog.saveButton.isEnabled() and dialog.statusLabel.text() == '2 de 3 fotos com resultado'
        assert 'anterior' in dialog.results.item(0, 1).text()
        dialog.add()
        write(dialog, 'taxa', 'average(all.removido) * fator', type=PROJECT)
        assert 'chamada fator' in dialog.statusLabel.text() and dialog.missing == ['fator']
        dialog.add()
        write(dialog, 'fator', '2,5', type=CONSTANT)
        dialog.select('taxa')
        assert dialog.statusLabel.text() == '= 2,5 μm  (all.removido: 2 de 3 fotos)'
        dialog.select('fundo')
        write(dialog, 'prof', '(d1 + d2) / 14')                     # As outras também acompanham
        assert next(f for f in dialog.project if f.name == 'removido').text == 'prev.prof - prof'
        dialog.add()
        write(dialog, 'vickers', '(a + b) / 14', arguments='a; b')
        assert 'vickers(a; b)' in dialog.statusLabel.text() and dialog.heightCheck.isHidden()
        dialog.add()
        write(dialog, 'outra', 'largura')
        dialog.measuresButton.click()
        assert 'Falta medir largura' in dialog.results.item(0, 1).text()
        dialog.textEdit.clear()
        dialog.insert('max()')
        dialog.insert('largura')
        assert dialog.textEdit.toPlainText() == 'max(largura)'
        assert dialog.changed()
        dialog.accept()
        return QDialog.Accepted
    monkeypatch.setattr(FunctionDialog, 'exec', fill)
    page.formulaButton.click()
    assert [f.name for f in page.functions] == ['prof', 'removido', 'taxa', 'fator', 'vickers', 'outra']
    assert page.height_function == 'prof' and page.height_values() == [10, 9, 8]
    assert page.measures[-1] == Measure('largura')
    assert [page.formulaCombo.itemText(i) for i in range(page.formulaCombo.count())] == ['Digitadas', 'prof', 'removido', 'outra']


def test_valor_acompanha_o_nome_da_funcao(page, monkeypatch):
    page.put_value(Value('x', 'prof'))
    monkeypatch.setattr(FunctionDialog, 'exec', lambda d: write(d, 'fundo', d.textEdit.toPlainText()) or d.accept()
                        or QDialog.Accepted)
    page.formulaButton.click()
    assert page.values == [Value('x', 'fundo')] and page.height_function == 'fundo'


def test_apagar_a_funcao_da_altura_deixa_as_alturas_digitadas(page, monkeypatch):
    type_values(page, ('70', '70'), ('63', '63'), ('56', '56'))
    monkeypatch.setattr(FunctionDialog, 'exec', lambda dialog: dialog.delete() or QDialog.Accepted)
    page.formulaButton.click()
    assert not page.functions and page.height_function is None and page.height_values() == [10, 9, 8]


def test_cancelar_pergunta_so_se_algo_mudou(page, monkeypatch):
    asked = []
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: asked.append(a) or QMessageBox.Cancel)
    dialog = FunctionDialog(page)
    dialog.show()
    dialog.reject()
    assert not asked and dialog.isHidden()
    dialog = FunctionDialog(page)
    dialog.show()
    dialog.add()
    dialog.reject()
    assert asked and dialog.isVisible()
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Discard)
    dialog.reject()
    assert len(page.functions) == 1 and dialog.isHidden()


def test_biblioteca_leva_a_funcao_para_outro_projeto(window, page, monkeypatch):  # noqa: F811
    define(page, Function('sete', '7', CONSTANT))
    dialog = FunctionDialog(page)
    write(dialog, 'prof', '(d1 + d2) / 2 / sete')
    dialog.shareButton.click()
    assert {f.name for f in function_library.load()} == {'prof', 'sete'}    # O que ela usa vai junto
    assert dialog.libraryLabel.text().startswith('Igual') and not dialog.shareButton.isEnabled()
    write(dialog, 'prof', '1')
    assert 'diferente' in dialog.libraryLabel.text()
    dialog.takeButton.click()
    assert dialog.project[0].text == '(d1 + d2) / 2 / sete'
    dialog.done(QDialog.Rejected)

    page.change_definitions([], [], None)
    assert page.formulaCombo.findText('prof (biblioteca)') > 0
    page.choose_height(formula_heights.LIBRARY + 'prof')
    assert {f.name for f in page.functions} == {'prof', 'sete'} and [m.name for m in page.measures] == ['d1', 'd2']
    type_values(page, ('70', '70'))
    assert page.height_values()[0] == 10

    page.change_definitions([], [], None)
    dialog = FunctionDialog(page)
    dialog.select('prof')
    assert dialog.textEdit.isReadOnly() and 'chamada d1' in dialog.statusLabel.text()
    dialog.takeButton.click()
    assert len(dialog.project) == 2 and dialog.missing == ['d1', 'd2']
    dialog.delete()
    dialog.select('prof')
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Yes)
    dialog.delete()
    assert [f.name for f in function_library.load()] == ['sete']
    dialog.done(QDialog.Rejected)


def test_tabela(page):
    type_values(page, ('70', '70'), ('63', '63'), ('56', ''))
    define(page, Function('media', 'average(all.prof)', PROJECT))
    table = ValuesTable(page)
    cells = [[table.table.item(r, c).text() for c in range(5)] for r in range(3)]
    assert cells[1] == ['01', '9', '63', '63', '9 μm'] and cells[2] == ['02', '', '56', '', '–']
    assert table.projectLabel.text() == 'media = 9,5 μm  (all.prof: 2 de 3 fotos)'
    assert not table.table.item(0, 4).flags() & Qt.ItemIsEditable
    table.table.item(2, 3).setText('56')
    assert table.table.item(2, 4).text() == '8 μm' and page.height_values() == [10, 9, 8]
    table.table.item(2, 3).setText('x')
    assert table.table.item(2, 3).text() == '56'
    table.done(0)


def test_alturas_digitadas_continuam_com_medidas_no_projeto(window, source):  # noqa: F811
    open_folder(window, source)
    page = window.page_images
    define(page, Function('dobro', 'height * 2'), measures=[Measure('w')])
    type_heights(page, '3', '2', '1')
    assert page.height_values() == [3, 2, 1] and page.evaluator().result('dobro', 1) == (4, '')
    page.add_measurement(QPointF(10, 10), QPointF(20, 10))
    assert page.measurements and page.height_kind == REMAINING != HEIGHT
