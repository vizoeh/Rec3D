"""O relatório, com a janela real: os números, as casas, as unidades, o que muda com o projeto, o PDF e o Word."""
import os
import re
import sys

import numpy as np
import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QFileDialog, QMessageBox

import main
import preferences
import report
import report_area
import report_charts
from functions import Function, Value
from known_shapes import SHAPES, photographs
from report import (CHART, COLUMN, LAYERS, MEASURES, OBJECTS, PARAMETERS, PHOTO_BLOCK, RESULTS, SAMPLE, SUMMARY, TEXT, VIEW,
                    Paragraph, Picture, Table, new_block)
from test_robustness import save, warnings  # noqa: F401
from test_window import app, window  # noqa: F401

PIXEL = 0.5


@pytest.fixture
def page(window, tmp_path):
    """Uma esfera escura em 41 fotos, já com escala e alturas."""
    shape = SHAPES['esfera']()
    positions = np.linspace(0, shape.height, 41).round(4)
    images, volume = window.page_images, window.page_volume
    assert images.open_folder(save(tmp_path / 'esfera', photographs(shape, positions, PIXEL)))
    images.combo_strategy.setCurrentIndex(images.combo_strategy.findData('centerAvg'))
    images.heights.update(zip(images.names(), map(str, positions)))
    images.unitCombo.setCurrentIndex(images.unitCombo.findData('μm'))
    images.on_heights_changed()
    volume.set_pixel_size(PIXEL, 'μm')
    volume.threshold_spin.setValue(110)
    window.sphere = shape
    window.show_area(main.REPORT)
    return window.page_report


def content(page, block):
    """O que o bloco mostra."""
    page.state['blocks'] = [block]
    page.fill_blocks(0)
    page.measure()
    page.refresh()
    return page.parts[1]


def only(items, kind):
    found, = [item for item in items if isinstance(item, kind)]
    return found


def cells(table):
    return {row[0]: row[1] for row in table.rows}


def value(text):
    return float(re.match(r'[-\d,]+', text)[0].replace(',', '.'))


# Números

def test_resumo_traz_o_volume_medido_e_a_confianca(window, page):
    block = new_block(SUMMARY)
    items = content(page, block)
    table = only(items, Table)
    assert table.header == ['Medida', 'Valor', 'Confiança']
    assert value(cells(table)['Volume médio']) == pytest.approx(window.sphere.volume, rel=0.03)
    assert {row[0]: row[2] for row in table.rows}['Porosidade']
    note = next(i.text for i in items if isinstance(i, Paragraph) and i.kind == 'note')
    assert 'menor que 110' in note and '41 fatias' in note

    block['items'] = {'mean_volume': {'unit': 'mm³', 'digits': 8}, 'porosity': {'digits': 0}, 'count': {'on': False}}
    table = cells(only(content(page, block), Table))
    assert re.fullmatch(r'0,\d{8} mm³', table['Volume médio'])
    assert value(table['Volume médio']) == pytest.approx(window.sphere.volume * 1e-9, rel=0.03)
    assert re.fullmatch(r'\d+ %', table['Porosidade']) and 'Poros' not in table


def test_acompanha_o_limiar_sem_medir_a_toa(window, page, monkeypatch):
    calls = []
    measure = report_area.phases.measure
    monkeypatch.setattr(report_area.phases, 'measure', lambda *args: calls.append(1) or measure(*args))
    content(page, new_block(SUMMARY))
    page.results.clear()
    window.show_area(main.IMAGES)
    window.show_area(main.REPORT)
    window.show_area(main.VOLUME)
    window.pores_state['phases'][0]['name'] = 'Vazios'      # Só o nome: não mede de novo
    window.show_area(main.REPORT)
    assert len(calls) == 1 and cells(only(page.parts[1], Table))['Vazios'] == '1'
    window.page_volume.threshold_spin.setValue(90)
    window.show_area(main.REPORT)
    assert len(calls) == 2 and any('menor que 90' in i.text for i in page.parts[1] if isinstance(i, Paragraph))


def test_medidas_funcoes_e_valores(window, page):
    images = window.page_images
    images.change_definitions([Function('Dobro', 'height * 2'), Function('Topo', 'max(all.height)', 'project')], [], None)
    images.values = [Value('Metade', 'height / 2'), Value('SoAqui', 'height + 1', '02.png')]
    images.on_heights_changed()
    block = new_block(MEASURES, items={'height': {'digits': 3, 'unit': 'nm'}, 'thickness': {'on': False}})
    table = only(content(page, block), Table)
    assert table.header == ['Foto', 'Altura (nm)', 'Dobro (μm)', 'Metade (μm)']
    heights = images.height_values()
    assert value(table.rows[2][1]) == pytest.approx(heights[2] * 1000) and table.rows[2][1].endswith(',000')
    assert value(table.rows[2][2]) == pytest.approx(2 * heights[2], rel=1e-3)
    assert table.footer == 2 and table.rows[-2][0] == 'Média' and table.rows[-2][1] == ''   # Média de altura não diz nada

    table = cells(only(content(page, new_block(RESULTS)), Table))
    assert value(table['Topo']) == pytest.approx(max(heights), rel=1e-3) and 'SoAqui, na foto 02' in table


def test_media_e_desvio(page, monkeypatch):
    values = [(v, 'μm') if v else None for v in (1, 2, None, 6)] + [None] * 37
    monkeypatch.setattr(report.Source, 'column', lambda self, key: values)
    items = content(page, new_block(MEASURES, items={'height': {'on': False}, 'thickness': {'digits': 2}}))
    assert [row[1] for row in only(items, Table).rows[-2:]] == ['3,00', '2,65']
    assert any('38' in i.text for i in items if isinstance(i, Paragraph) and i.kind == 'warning')


@pytest.mark.parametrize('value, unit, wanted, expected', (
    (1, 'μm³', 'nm³', 1e9), (2, 'mm²', 'cm²', 0.02), (3, '1/μm³', '1/mm³', 3e9), (5, 'μm', 'mm³', 5), (7, '%', 'mm', 7)))
def test_unidades(value, unit, wanted, expected):
    result, own = report.converted(value, unit, wanted)
    assert result == pytest.approx(expected) and own == (wanted if expected != value else unit)


def test_lista_do_maior_ao_menor_sem_os_ignorados(window, page):
    items = content(page, new_block(OBJECTS, count=3))
    assert len(only(items, Table).rows) == 1
    window.open_pores()
    pores = window.pores_window
    pores.measure()
    pores.table.selectRow(0)
    pores.set_ignored(True)
    window.show_area(main.REPORT)
    assert only(page.parts[1], Table).rows == [] and 'ignorados: 1' in page.parts[1][-1].text


def test_parametros_dizem_tudo(window, page):
    images = window.page_images
    images.add_step('blur', size=3)
    window.page_volume.set_own_threshold('20.png', 90)
    window.page_volume.put_cuts({'x': (0, 100), 'y': (0, 100), 'z': (10, 90)})
    page.state['blocks'] = [new_block(PARAMETERS), new_block(SUMMARY)]
    window.show_area(main.REPORT)
    rows = cells(only(page.parts[1], Table))
    assert rows['Programa'] == f'Rec3D {main.VERSION}' and rows['Tamanho do pixel'] == '0,5 μm'
    assert '3 px' in rows['Tratamento 1'] and rows['Limiares próprios'] == '20: 90' and rows['Alinhamento'] == 'não feito'
    assert rows['Espessura: cada foto vai'] == 'média central' and 'Z de 10 a 90 %' in rows.values()


# O que falta aparece escrito, nunca um número antigo

def test_sem_escala_explica_e_o_resto_continua(window, page):
    window.page_volume.set_pixel_size(1, 'px')
    page.state['blocks'] = [new_block(SUMMARY), new_block(CHART), new_block(SAMPLE), new_block(PHOTO_BLOCK)]
    window.show_area(main.REPORT)
    assert not page.results or not page.current_results()
    assert 'o tamanho do pixel' in page.parts[1][-1].text and 'o tamanho do pixel' in page.parts[2][-1].text
    assert cells(only(page.parts[3], Table))['Fotos'] == '41' and only(page.parts[4], Picture)
    assert page.noteLabel.isVisible()


def test_fase_ou_medida_apagada(page):
    assert 'apagada' in only(content(page, new_block(SUMMARY, phase=4)), Paragraph).text
    items = content(page, new_block(CHART, chart=COLUMN, column='v:Sumiu'))
    assert only(items, Paragraph).kind == 'warning'


def test_bloco_com_erro_nao_derruba_os_outros(page, monkeypatch):
    monkeypatch.setitem(report.BUILDERS, SAMPLE, lambda *args: 1 / 0)
    page.state['blocks'] = [new_block(SAMPLE), new_block(TEXT, text='Olá')]
    page.refresh()
    assert page.parts[1][-1].kind == 'warning' and page.parts[2][-1].text == 'Olá'


# Gráficos e fotos

def test_escala_dos_eixos():
    assert list(report_charts.nice_ticks(0, 97)) == [0, 20, 40, 60, 80, 100]
    assert report_charts._tick_texts(report_charts.nice_ticks(0, 0.013))[-1] == '0,015'
    assert report_charts.nice_ticks(3, 3)[0] <= 3 <= report_charts.nice_ticks(3, 3)[-1]
    assert report_charts.scale_bar(240, 'μm') == (20, '20 μm')


@pytest.mark.parametrize('block', (
    new_block(CHART), new_block(CHART, chart=LAYERS), new_block(CHART, chart=COLUMN), new_block(PHOTO_BLOCK, phase=0, photo='20.png')))
def test_graficos_e_fotos_tem_o_tamanho_da_pagina(page, block):
    block['width'] = 50
    picture = only(content(page, block), Picture)
    assert picture.image.width() == pytest.approx(report.text_width(page.state['page']) / 2, abs=1) and picture.caption


def test_objetos_marcados_na_foto_certa(window, page):
    content(page, new_block(PHOTO_BLOCK, phase=0))
    result = page.current_results()[0]
    colors, x, y = report.overlay(result, 20)
    photo = window.page_volume.manager.volume[20]
    h, w = colors.shape[:2]
    marked = colors[..., 3] > 0
    assert marked.any() and np.array_equal(marked, photo[y:y + h, x:x + w] < 110)


# Páginas

def test_paginas_quebras_e_clique(page):
    page.state['blocks'] = [new_block(TEXT, title='Um', text='a'), new_block(MEASURES, **{'break': True}), new_block(TEXT, text='fim')]
    page.fill_blocks(0)
    page.refresh()
    starts = page.pages.starts
    assert starts[2][0] == 1 and page.pages.count == 2 and starts == sorted(starts)
    page.choose_at(starts[3][0], starts[3][1] + 1)
    assert page.blockList.currentRow() == 2 and page.fields['text'].toPlainText() == 'fim'


@pytest.mark.parametrize('lines', range(30, 60, 3))
def test_titulo_nunca_fica_sozinho_no_fim(page, lines):
    page.state['blocks'] = [new_block(TEXT, text='linha\n' * lines), new_block(SAMPLE)]
    page.make_pages()
    document = page.pages.document
    height = page.pages.size[1]
    layout = document.documentLayout()

    def page_of(text):
        block = document.begin()
        while block.text() != text:
            block = block.next()
        return int((layout.blockBoundingRect(block).top() + block.layout().lineAt(0).y()) // height)

    assert page_of('Amostra') == page_of('Característica') == page_of('Fotos')


def test_tela_mostra_a_pagina(window, page):
    page.state['blocks'] = [new_block(TEXT, title='Título', text='texto')]
    window.toggle_theme()       # O modo escuro não muda o papel
    page.refresh()
    image = page.view._pixmap(0, 420, 594).toImage()
    window.toggle_theme()
    pixels = np.frombuffer(image.convertToFormat(QImage.Format_Grayscale8).constBits(), np.uint8)
    assert np.median(pixels) == 255 and pixels.min() < 120


# Escolhas na tela

def test_opcoes_do_bloco(window, page, monkeypatch):
    page.state['blocks'] = [new_block(SUMMARY), new_block(TEXT)]
    page.fill_blocks(0)
    table = page.fields['items']
    row = next(i for i in range(table.rowCount()) if table.item(i, 0).text() == 'Volume médio')
    table.item(row, 0).setCheckState(Qt.Unchecked)
    table.cellWidget(row, 1).setValue(2)
    table.cellWidget(row, 2).setCurrentText('mm³')
    assert page.block['items']['mean_volume'] == {'on': False, 'digits': 2, 'unit': 'mm³'}
    table.cellWidget(row, 1).setValue(report_area.AUTO)
    assert page.block['items']['mean_volume']['digits'] is None

    page.blockList.setCurrentRow(1)
    page.fields['text'].setPlainText('Uma observação')
    assert 'Uma observação' in page.blockList.item(1).text()
    page.fields['break'].setChecked(True)
    assert page.state['blocks'][1]['break']
    page.add_block(CHART)
    assert [b['kind'] for b in page.state['blocks']] == [SUMMARY, TEXT, CHART]
    page.fields['chart'].setCurrentIndex(2)
    assert page.block['chart'] == COLUMN and 'column' in page.fields

    page.blockList.insertItem(0, page.blockList.takeItem(2))    # Como ao arrastar
    page.reorder()
    assert [b['kind'] for b in page.state['blocks']] == [CHART, SUMMARY, TEXT]
    page.fill_blocks(0)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.No)
    page.deleteButton.click()
    assert len(page.state['blocks']) == 3
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Yes)
    page.deleteButton.click()
    assert [b['kind'] for b in page.state['blocks']] == [SUMMARY, TEXT]


def test_menus(window, page):
    assert window.page_report.isVisible() and not window.layer_panel.isVisible()
    window.menus.action('Área Imagens').trigger()
    assert window.layer_panel.isVisible() and window.imagesButton.isChecked()
    window.menus.action('Área Relatório').trigger()
    assert window.reportButton.isChecked()


# Vistas 3D

def test_vista_guarda_posicao_e_avisa_quando_fica_velha(window, page):
    volume = window.page_volume
    window.show_area(main.VOLUME)
    volume.set_voxel_mode(True)
    volume.invertCheck.setChecked(True)
    volume.view_from((0, 1, 0), (0, 0, 1))
    page.state['blocks'] = []
    window.menus.action('Pôr a vista do volume no relatório').trigger()
    block, = page.state['blocks']
    camera = block['look']['camera']
    volume.set_voxel_mode(False)
    volume.view_from((1, 1, 1), (0, 0, 1))
    window.show_area(main.REPORT)
    picture = only(page.parts[1], Picture)
    assert picture.image.width() > 50 and '110' in picture.caption and not report.warnings(page.parts)

    volume.threshold_spin.setValue(90)
    window.show_area(main.REPORT)
    assert 'mudou' in report.warnings(page.parts)[0]
    before = volume.get_look()
    page.update_all()
    assert not report.warnings(page.parts) and '90' in only(page.parts[1], Picture).caption
    assert window.areas.currentIndex() == main.REPORT
    assert block['look']['camera'] == camera and block['look']['voxels']
    after = volume.get_look()       # O volume volta a como estava
    assert np.allclose(before.pop('camera'), after.pop('camera')) and before == after


def test_foto_do_volume_nao_muda_a_tela(window, page):
    window.show_area(main.VOLUME)
    background = window.page_volume.plotter.background_color
    image = window.page_volume.take_picture()
    assert tuple(image[0, -1][:3]) == (255, 255, 255)
    assert window.page_volume.plotter.background_color == background
    assert 'exaggeration' in window.page_volume.plotter.actors


# Projeto

def test_salvar_e_abrir(window, page, tmp_path):
    page.titleEdit.setText('Meu relatório')
    page.titleEdit.textEdited.emit('Meu relatório')
    page.change_page('size', 12)
    page.state['blocks'] = [new_block(TEXT, text='ação'), new_block(SUMMARY, items={'porosity': {'digits': 1}})]
    page.fill_blocks(1)
    page.add_block(VIEW)
    window.show_area(main.REPORT)
    text = [getattr(i, 'text', getattr(i, 'rows', None)) for part in page.parts for i in part]
    path = tmp_path / 'a.rec3d'
    assert window.write_project(path) and window.savedLabel.text() == 'salvo'
    page.reset()
    assert window.open_project(path)
    page.timer.stop()
    window.show_area(main.REPORT)
    assert page.titleEdit.text() == 'Meu relatório' and page.sizeSpin.value() == 12
    assert [getattr(i, 'text', getattr(i, 'rows', None)) for part in page.parts for i in part] == text
    assert only(page.parts[-1], Picture) and not page.old_views()
    assert window.signature() == window.saved_signature      # Olhar o relatório não é mudança

    # Uma vista que já estava velha continua velha depois de abrir
    window.page_volume.threshold_spin.setValue(70)
    assert window.write_project(path) and window.open_project(path) and len(page.old_views()) == 1


def test_projeto_de_antes_do_relatorio(window, page, tmp_path):
    state = window.get_state()
    del state['report']
    window.restore_state({**state, 'camera': None})
    assert [b['kind'] for b in page.state['blocks']] == [SAMPLE, SUMMARY, CHART, PARAMETERS]


def test_modelo_para_projetos_novos(window, page, tmp_path):
    page.state = report.load_state({'title': 'Desta', 'blocks': [
        new_block(TEXT, title='Objetivo', text='Só desta amostra'), new_block(SUMMARY, items={'porosity': {'digits': 3}}), new_block(VIEW)]})
    page.save_template()
    assert preferences.load()['report']
    window.page_images.open_folder(save(tmp_path / 'outra', [np.full((30, 30), 9, np.uint8)] * 2))
    text, summary = page.state['blocks']
    assert text['title'] == 'Objetivo' and not text['text'] and not page.state['title']
    assert summary['items']['porosity']['digits'] == 3


def test_trocar_o_idioma_leva_o_relatorio(window, page):
    page.fill_blocks(3)
    page.add_block(VIEW)
    try:
        window.change_language('en')
        new = window.successor
        report_page = new.page_report
        report_page.refresh()
        assert new.areas.currentIndex() == main.REPORT and not report_page.old_views()
        assert 'Porosity' in cells(only(report_page.parts[2], Table)) and '.' in cells(only(report_page.parts[1], Table))['Pixel size']
        from test_window import CLOSED
        new.page_volume.plotter.close()
        CLOSED.append(new)
    finally:
        main.apply_language('pt')


# Arquivos

@pytest.fixture
def full(window, page):
    page.state['blocks'] = [new_block(kind) for kind in report.KINDS if kind != VIEW]
    page.state['blocks'][0]['text'] = 'Ação & <reação>'
    page.add_block(VIEW)
    return page


def test_pdf(window, full, tmp_path):
    path = tmp_path / 'Relatório ção.pdf'
    full.make_pages()
    assert full.write('pdf', path)
    data = path.read_bytes()
    assert data.startswith(b'%PDF') and len(re.findall(rb'/Type\s*/Page\b', data)) == full.pages.count > 1
    assert [f.name for f in tmp_path.glob('*parcial*')] == []


def test_word(window, full, tmp_path):
    import docx
    path = tmp_path / 'r.docx'
    full.make_pages()
    assert full.write('docx', path)
    document = docx.Document(str(path))
    texts = [p.text for p in document.paragraphs]
    assert 'Ação & <reação>' in texts and 'Como os números foram obtidos' in texts
    tables = [item for part in full.parts for item in part if isinstance(item, Table)]
    assert [[c.text for c in t.rows[0].cells] for t in document.tables] == [t.header for t in tables]
    assert [c.text for c in document.tables[0].rows[1].cells] == tables[0].rows[0]
    assert len(document.inline_shapes) == sum(isinstance(i, Picture) for part in full.parts for i in part)


def test_sem_o_pacote_do_word_explica(window, page, warnings, tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, 'docx', None)
    page.make_pages()
    assert not page.write('docx', tmp_path / 'a.docx')
    assert 'pip install python-docx' in warnings[0]


@pytest.mark.parametrize('kind', ('pdf', 'docx'))
def test_arquivo_aberto_em_outro_programa(window, page, warnings, tmp_path, monkeypatch, kind):
    path = tmp_path / f'a.{kind}'
    path.write_bytes(b'antigo')

    def busy(*args):
        raise PermissionError('em uso')

    monkeypatch.setattr(os, 'replace', busy)
    page.make_pages()
    assert not page.write(kind, path) and 'aberto em outro programa' in warnings[0]
    assert path.read_bytes() == b'antigo' and len(list(tmp_path.glob('a*'))) == 1


def test_exportar_pergunta_se_ha_avisos(window, page, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: asked.append(args[2]) or QMessageBox.No)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(tmp_path / 'r'), ''))
    page.state['blocks'] = [new_block(TEXT, text='ok')]
    assert page.export('pdf') and (tmp_path / 'r.pdf').exists() and not asked
    page.state['blocks'] = [new_block(RESULTS)]
    assert not page.export('pdf') and 'avisos' in asked[0]
