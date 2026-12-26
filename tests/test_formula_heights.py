"""Alturas calculadas de medidas, com a janela real."""
import csv
import os
import sys

import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PySide6.QtWidgets import QDialog, QFileDialog

import main
from depth_processing import load_csv_data
from formula_dialog import FormulaDialog
from formula_heights import NEW, VALUES
from height_formulas import HEIGHT, REMAINING, REMOVED, VICKERS, Formula
from i18n import tr
from test_images_area import drag
from test_window import app, open_folder, source, window  # noqa: F401 (fixtures)

D1, D2 = (VALUES, 'd1'), (VALUES, 'd2')


@pytest.fixture
def page(window, source):  # noqa: F811
    open_folder(window, source)
    window.page_images.set_formula(VICKERS)
    return window.page_images


def type_values(page, *photos):
    """Digita d1 e d2 de cada foto, com Enter, a partir da primeira."""
    page.imageList.setCurrentRow(0)
    for photo in photos:
        for key, text in zip((D1, D2), photo):
            page.valueFields[key].setText(text)
            page.valueFields[key].returnPressed.emit()


def warnings(page):
    return [page.imageList.item(i).toolTip() for i in range(page.imageList.count())]


def test_vickers_digitado_chega_ao_volume(window, page):  # noqa: F811
    page.unitCombo.setCurrentIndex(page.unitCombo.findData('μm'))
    type_values(page, ('70', '70'), ('63', '63'), ('56,0', '55.9'))
    assert page.height_values() == pytest.approx([10, 9, 7.99286], abs=1e-4)
    assert page.height_texts()[:2] == ['10', '9'] and page.heightEdit.isReadOnly()
    window.show_area(main.VOLUME)
    volume = window.page_volume
    assert volume.manager.z_thicknesses * volume.scale_manager.z_step == pytest.approx([1, 1.00714, 1.00714], abs=1e-4)
    assert window.heightsLabel.text() == '3 de 3 alturas'


def test_valores_que_faltam_ou_estranhos_sao_avisados(page):
    type_values(page, ('70', '80'), ('abc', '63'), ('56', '56'))
    assert page.photo_values['01.png'][VALUES] == {'d2': {'text': '63'}}      # abc foi recusado
    found = warnings(page)
    assert '5%' in found[0] and 'Falta medir: d1' in found[1] and '\n' not in found[2]
    assert page.height_values()[1] is None


def test_medir_na_foto_em_serie(window, page):  # noqa: F811
    window.page_volume.set_pixel_size(0.5, 'μm')
    page.valueButtons[D1].click()
    assert page.valueButtons[D1].isChecked()
    drag(page.view, (200, 200), (480, 200))
    assert page.target == D2 and page.unitCombo.currentData() == 'μm'
    drag(page.view, (340, 100), (340, 380))
    assert page.target is None and page.view.tool == 'select'
    assert page.height_values()[0] == pytest.approx(20, abs=0.3)
    assert [text.split(':')[0] for _, _, text in page.view.named_lines] == ['d1', 'd2'] and not page.measurements

    page.imageList.setCurrentRow(1)                 # A série continua na próxima foto
    assert page.target == D1 and page.view.tool == 'measure'
    page.set_tool('measure')                        # Medir, da barra, volta às medidas comuns
    drag(page.view, (200, 200), (300, 200))
    assert page.measurements['01.png'] and '01.png' not in page.photo_values
    page.imageList.setCurrentRow(2)
    assert page.target is None


def test_medida_na_foto_acompanha_escala_unidade_e_tratamentos(window, page):  # noqa: F811
    window.page_volume.set_pixel_size(0.5, 'μm')
    page.start_measuring_value(D1)
    drag(page.view, (200, 200), (480, 200))
    page.set_value('00.png', D2, dict(page.photo_values['00.png'][VALUES]['d1']))
    height = page.height_values()[0]
    page.downsample(0.5)
    assert page.height_values()[0] == pytest.approx(height)
    page.change_crop((20, 20, 200, 200))
    assert page.height_values()[0] == pytest.approx(height)
    page.unitCombo.setCurrentIndex(page.unitCombo.findData('mm'))
    assert page.height_values()[0] == pytest.approx(height / 1000)
    page.unitCombo.setCurrentIndex(0)
    assert page.height_values()[0] is None and 'unidade' in warnings(page)[0]
    page.unitCombo.setCurrentIndex(page.unitCombo.findData('μm'))
    window.page_volume.set_pixel_size(2.0, 'μm')    # O px atual é 1 μm, depois da redução
    assert page.height_values()[0] == pytest.approx(2 * height)
    assert page.imageList.item(0).data(257) == page.height_texts()[0]     # A lista também


def test_passar_pelo_campo_nao_arredonda_a_medida(window, page):  # noqa: F811
    window.page_volume.set_pixel_size(0.5, 'μm')
    page.start_measuring_value(D1)
    drag(page.view, (200, 200), (477, 231))
    page.valueFields[D1].editingFinished.emit()
    assert 'line' in page.photo_values['00.png'][VALUES]['d1']
    page.valueFields[D1].setText('')
    page.store_height()
    assert 'd1' not in page.photo_values['00.png'][VALUES]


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
    page.imageList.setCurrentRow(1)
    page.switchCheck.click()                        # Desmarcar não apaga o que foi medido
    page.switchCheck.click()
    assert page.height_values() == pytest.approx([10, 3, 2])


def test_medidas_acompanham_a_foto_que_muda_de_lugar_ou_sai(page):
    type_values(page, ('70', '70'), ('56', '56'), ('63', '63'))
    page.move_photo('02.png', 1)
    assert page.names() == ['00.png', '02.png', '01.png'] and page.height_values() == [10, 9, 8]
    page.imageList.setCurrentRow(1)
    page.switchCheck.click()
    page.delete_photo('02.png')
    assert page.height_values() == [10, 8] and not any('apagada' in w for w in warnings(page))
    page.photo_values['00.png']['switched'] = True
    page.delete_photo('00.png')
    assert page.height_values() == [8] and 'apagada' in warnings(page)[0]


def test_espessura_removida_comeca_na_segunda_foto(page):
    page.formulas = [Formula('Micrômetro', 'e', REMOVED)]
    page.set_formula(page.formulas[0])
    assert not page.valueFields[VALUES, 'e'].isEnabled() and '\n' not in warnings(page)[0]
    page.set_value('01.png', (VALUES, 'e'), {'text': '2'})
    page.set_value('02.png', (VALUES, 'e'), {'text': '1,5'})
    page.on_heights_changed()
    assert page.height_values() == [0, 2, 3.5]


def test_voltar_a_digitar_parte_das_alturas_calculadas(page):
    type_values(page, ('70', '70'), ('63', '63'), ('56', '56'))
    page.formulaCombo.setCurrentIndex(0)
    page.formulaCombo.activated.emit(0)
    assert page.formula is None and list(page.heights.values()) == ['10', '9', '8']
    assert not page.heightEdit.isReadOnly() and page.valuesSection.isHidden()
    page.heights['00.png'] = '50'
    page.set_formula(VICKERS)
    assert page.height_values() == [10, 9, 8]
    page.set_formula(None)
    assert page.heights['00.png'] == '50'           # O que foi digitado não é trocado


def test_projeto_guarda_formulas_e_medidas(window, page, source, tmp_path):  # noqa: F811
    window.page_volume.set_pixel_size(0.5, 'μm')
    page.formulas = [Formula('Rampa', 'w * tan(30)', REMAINING)]
    page.fill_formula_choice()
    page.set_formula(page.formulas[0])
    key = (VALUES, 'w')
    page.start_measuring_value(key)
    drag(page.view, (200, 200), (480, 200))
    page.set_value('01.png', key, {'text': '100'})
    page.on_heights_changed()
    before, path = page.height_values(), tmp_path / 'p.rec3d'
    window.show_area(main.VOLUME)
    state = window.get_state()
    window.project_path = str(path)
    assert window.save()
    page.set_formula(None)
    page.formulas, page.photo_values = [], {}
    window.page_volume.set_pixel_size(3, 'μm')
    assert window.open_project(str(path))
    assert page.formula == Formula('Rampa', 'w * tan(30)', REMAINING) and page.height_values() == before
    assert window.get_state()['depth'] == state['depth']
    assert window.volume_layers == page.layers()    # O volume foi montado com a escala do projeto
    open_folder(window, source)                     # A mesma pasta não perde as medidas
    assert page.photo_values


def test_projeto_antigo_abre_com_alturas_digitadas(window, page):  # noqa: F811
    state = {**window.get_state(), 'camera': None}
    del state['depth']['formula']
    window.restore_state(state)
    assert page.formula is None and page.formulas == [] and page.photo_values == {}


def test_csv_leva_as_medidas_e_a_importacao_volta_ao_digitado(page, tmp_path, monkeypatch):
    type_values(page, ('70', '70'), ('63', '63'), ('56', '56'))
    path = tmp_path / 'a.csv'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(path), ''))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a: (str(path), ''))
    page.export_csv()
    rows = list(csv.reader(path.open(encoding='utf-8')))
    assert rows[0] == ['Arquivo', 'Valor', 'd1', 'd2', 'd1 (nova)', 'd2 (nova)']
    assert rows[2] == ['01.png', '9.0', '63.0', '63.0', '', '']
    assert load_csv_data(path) == {'00.png': 10, '01.png': 9, '02.png': 8}
    page.import_csv()
    assert page.formula is None and page.height_values() == [10, 9, 8]


def test_janela_de_formulas(page, monkeypatch):
    used = []

    def fill(dialog):
        used.append(dialog)
        assert not dialog.nameEdit.isEnabled() and dialog.useButton.isEnabled()     # Vickers é fixo
        dialog.add()
        assert not dialog.useButton.isEnabled()
        for widget, text in ((dialog.nameEdit, 'Vickers'), (dialog.textEdit, 'largura / 2,5')):
            widget.setText(text)
            widget.textEdited.emit(text)
        assert not dialog.useButton.isEnabled()                                     # Nome repetido
        dialog.nameEdit.setText('Largura')
        dialog.nameEdit.textEdited.emit('Largura')
        dialog.kindCombo.setCurrentIndex(dialog.kindCombo.findData(HEIGHT))
        dialog.kindCombo.activated.emit(1)
        assert dialog.useButton.isEnabled() and 'largura' in dialog.statusLabel.text()
        dialog.add()
        dialog.list.setCurrentRow(1)
        assert not dialog.useButton.isEnabled()                                     # A outra está vazia
        dialog.list.setCurrentRow(2)
        dialog.delete()
        dialog.list.setCurrentRow(1)
        return QDialog.Accepted
    monkeypatch.setattr(FormulaDialog, 'exec', fill)
    page.formulaButton.click()
    assert page.formula == Formula('Largura', 'largura / 2,5', HEIGHT) == page.formulas[0]
    assert page.formulaCombo.currentText() == 'Largura' and page.switchCheck.isHidden()
    assert list(page.valueFields) == [(VALUES, 'largura'), (NEW, 'largura')]


def test_modelo_aparece_traduzido():
    assert tr(VICKERS.name) == 'Vickers'
