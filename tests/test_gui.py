"""Testes com a janela real. No Linux sem tela, rode com xvfb-run."""
import os
import sys

import numpy as np
import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

import vtk
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import main

LAYERS, HEIGHT, WIDTH, THICKNESS = 10, 120, 160, 10
DEPTH = LAYERS * THICKNESS


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication(['rec3d'])


@pytest.fixture
def widget(app):
    w = main.VolumeWidget()
    w.resize(1000, 700)
    w.show()
    app.processEvents()
    yield w
    w.plotter.close()
    w.close()
    CLOSED.append(w)    # O VTK pode travar quando o Python apaga uma janela 3D já fechada


CLOSED = []


def load(widget, volume):
    m = widget.manager
    m.volume, m.dims, m.is_grayscale = volume, volume.shape[:3], volume.ndim == 3
    m.set_layer_data([(i * THICKNESS, THICKNESS) for i in range(LAYERS)])


def position_volume():
    """Volume em que a cor de cada ponto codifica a posição dele (x, y, z)."""
    ramp = [np.linspace(20, 220, n) for n in (LAYERS, HEIGHT, WIDTH)]
    z, y, x = np.meshgrid(*ramp, indexing='ij')
    return np.stack([x, y, z], axis=-1).astype(np.uint8)


def read_faces(widget):
    """Para pontos de cada face: posição no espaço 3D e posição lida na cor."""
    plotter = widget.plotter
    plotter.enable_parallel_projection()
    for name, actor in widget.actors.items():
        bounds = np.array(actor.GetBounds()).reshape(3, 2)
        centre = bounds.mean(axis=1)
        axis = int(np.argmin(np.ptp(bounds, axis=1)))
        volume_centre = np.mean([np.array(a.GetBounds()).reshape(3, 2).mean(axis=1)
                                 for a in widget.actors.values()], axis=0)
        eye = centre.copy()
        eye[axis] += 600 * np.sign(centre[axis] - volume_centre[axis])
        plotter.camera_position = [tuple(eye), tuple(centre), (0, 1, 0) if axis == 2 else (0, 0, 1)]
        plotter.camera.parallel_scale = 110
        plotter.reset_camera_clipping_range()
        plotter.render()
        image = plotter.screenshot(return_img=True)
        others = [i for i in range(3) if i != axis]
        for fu in (.2, .8):
            for fv in (.2, .8):
                point = centre.copy()
                for i, f in zip(others, (fu, fv)):
                    point[i] = bounds[i, 0] + f * np.ptp(bounds[i])
                coordinate = vtk.vtkCoordinate()
                coordinate.SetCoordinateSystemToWorld()
                coordinate.SetValue(*point)
                px, py = coordinate.GetComputedDisplayValue(plotter.renderer)
                color = image[image.shape[0] - 1 - py, px, :3].astype(float)
                yield name, point, (color - 20) / 200 * (WIDTH, HEIGHT, DEPTH)


@pytest.mark.parametrize('cuts', [
    {},
    {'x': (0, 50)},
    {'x': (25, 75), 'y': (10, 60), 'z': (30, 70)},
])
def test_planos_mostram_o_dado_na_posicao_certa(widget, cuts):
    load(widget, position_volume())
    widget.cut_ranges.update(cuts)
    widget.update_volume_view()
    assert len(widget.actors) == 6
    for name, (x, y, z), data in read_faces(widget):
        # Tolerâncias: ~2 px no plano e uma camada em Z
        error = np.abs(data - (WIDTH - x, y, DEPTH - z))
        assert (error <= (3, 3, THICKNESS)).all(), (name, (x, y, z), data)


def test_voxels_na_mesma_orientacao_dos_planos(widget):
    volume = np.zeros((LAYERS, HEIGHT, WIDTH), np.uint8)
    volume[8:, 10:30, 100:150] = 255  # inclui a última camada
    load(widget, volume)
    widget.voxel_resolution = 1
    mesh, stats = widget._generate_voxel_mesh()
    assert np.allclose(mesh.bounds, (WIDTH - 150, WIDTH - 100, 10, 30, 0, 20))
    assert stats['solid'] == pytest.approx(2 * 20 * 50 / (LAYERS * HEIGHT * WIDTH))


def test_porcentagem_nao_depende_da_resolucao(widget):
    load(widget, np.random.default_rng(0).integers(0, 256, (LAYERS, HEIGHT, WIDTH)).astype(np.uint8))
    fractions = []
    for widget.voxel_resolution in (1, 2, 5):
        fractions.append(widget._generate_voxel_mesh()[1]['solid'])
    assert len(set(fractions)) == 1


def test_um_desenho_por_passo_do_slider(widget):
    load(widget, position_volume())
    widget.update_volume_view()
    renders = []
    widget.plotter.render_window.AddObserver('EndEvent', lambda *_: renders.append(1))
    widget.update_range((0, 80), 'x')
    assert len(renders) == 1


def test_slider_no_modo_voxel_nao_mostra_planos(widget):
    load(widget, np.full((LAYERS, HEIGHT, WIDTH), 200, np.uint8))
    widget.btn_voxel_mode.setEnabled(True)
    widget.btn_voxel_mode.click()
    assert widget.voxel_resolution == widget.resolution_spin.value()
    widget.update_range((0, 50), 'x')
    assert not widget.actors
    assert np.allclose(widget.voxel_actor.GetBounds()[:2], (80, 160))


def test_interpolacao_atualiza_a_tela(widget):
    load(widget, position_volume())
    widget.update_volume_view()
    before = widget.faces['Left'].key
    widget.interpolCombo.setCurrentIndex(1)
    assert widget.manager.interpolation_mode == 'adaptive'
    assert widget.faces['Left'].key != before


def test_medicao_usa_a_escala(widget):
    """171 px na escala da foto do Maraging (100 µm / 171 px) medem 100 µm."""
    widget.scale_x_spin.setValue(100 / 171)
    widget.unit_x_combo.setCurrentText('μm')
    value, unit = widget.scale_manager.measure(171, 0, 0)['x']
    assert value == pytest.approx(100, abs=0.1) and unit == 'μm'


def pick(widget, *points):
    """Clica em pontos dados em px internos do volume, onde eles estão desenhados."""
    widget.start_measurement()
    for x, y, z in points:
        widget.measurement_tool.on_point_picked((x, y, z * widget.scale_manager.z_factor()))
    return widget.measurement_tool.result()


def test_exagero_muda_o_desenho_e_nao_a_medida(widget):
    load(widget, position_volume())
    widget.set_pixel_size(0.5, 'μm')
    widget.set_heights(0.02, 'mm')                                # 100 px internos = 2 mm = 4000 px da foto
    widget.set_exaggeration(1)
    widget.update_volume_view()
    assert widget.actors['Left'].GetBounds()[4:] == pytest.approx((0, 4000))
    before = pick(widget, (0, 0, 0), (60, 80, 100))
    assert before['total'] == (pytest.approx(np.hypot(50, 2000)), 'μm')
    assert before['z'] == (pytest.approx(2), 'mm')

    widget.exaggerationSpin.setValue(0.1)
    assert widget.actors['Left'].GetBounds()[4:] == pytest.approx((0, 400))
    assert widget.measurement_tool.result()['total'] == before['total']   # A linha antiga acompanha
    line = widget.plotter.actors['measure_line']
    assert line.GetBounds()[4:] == pytest.approx((0, 400))
    again = pick(widget, (0, 0, 0), (60, 80, 100))
    assert again['total'][0] == pytest.approx(before['total'][0])

    widget.update_range((0, 50), 'x')                             # Redesenhar mantém o exagero
    assert widget.actors['Left'].GetBounds()[4:] == pytest.approx((0, 400))
    dx, dy, sizes, unit = widget.real_geometry()
    assert (dx, dy, unit) == (0.5, 0.5, 'μm') and sizes == pytest.approx([200] * LAYERS)


def test_medir_no_mesmo_plano_sem_unidades(widget):
    """Antes, a tela mostrava 0: sem as unidades, só a distância em Z ia para a reta."""
    load(widget, position_volume())
    label = widget.measurement_tool.label
    result = pick(widget, (10, 10, 50), (40, 50, 50))
    assert result['total'] == (pytest.approx(50), 'px') and label(result) == '50 px'
    result = pick(widget, (10, 10, 20), (40, 50, 50))              # Em planos diferentes, não dá para somar
    assert result['total'] is None and label(result) == '50 px no plano XY'
    assert label(pick(widget, (10, 10, 20), (10, 10, 50))) == '30 em Z'
    widget.set_pixel_size(2, 'μm')                                 # Só a escala da foto
    assert label(pick(widget, (10, 10, 50), (40, 50, 50))) == '100 μm'
    scale = widget.scale_manager
    scale.set_scale('y', 0.002, 'mm')                              # A mesma escala em outra unidade
    assert scale.measure(30, 40, 0)['total'] == (pytest.approx(100), 'μm')


def test_inverter_os_voxels_mostra_os_poros(widget):
    """O mesmo que inverter as fotos, sem mexer nelas."""
    random = np.random.default_rng(1)
    volume = random.integers(0, 256, (LAYERS, HEIGHT, WIDTH), np.uint8)
    original = volume.copy()
    load(widget, volume)
    widget.btn_voxel_mode.setEnabled(True)
    widget.set_voxel_mode(True)
    for threshold in (0, 1, 100, 255):
        widget.threshold_spin.setValue(threshold)
        widget.invertCheck.setChecked(False)
        bright = widget._generate_voxel_mesh()[1]['solid']
        widget.invertCheck.setChecked(True)
        mesh, stats = widget._generate_voxel_mesh()
        dark = (volume < threshold).mean()
        assert stats['solid'] == pytest.approx(dark) and bright == pytest.approx(1 - dark)
        assert widget.belowValue.text() == f"{main.number(dark * 100, 2)}%"      # Os rótulos não trocam
        expected = main.build_mesh(main.VoxelRequest(
            (volume < threshold).astype(np.uint8), widget.manager.z_edges, widget.get_cut_box(), 1, 2, 2000000))[0]
        assert (mesh is None) == (expected is None) == (threshold == 0)
        if mesh is not None:
            assert np.array_equal(mesh.points, expected.points)
    assert np.array_equal(volume, original)
    state = widget.get_state()
    assert state['voxel_inverted'] and widget.histogram.inverted
    # Medir pega a superfície dos poros, que é o que está na tela
    assert widget.voxel_actor is not None
    widget.invertCheck.setChecked(False)
    assert widget._voxel_request().volume is volume


def test_exagero_automatico():
    scale = main.ScaleManager()
    scale.set_scale('x', 0.5, 'μm')
    scale.height_unit = 'μm'
    assert scale.auto_exaggeration(100, 100) == 1                 # Já dá para ver: proporção real
    assert scale.auto_exaggeration(1, 1000) == 100                # 2 px em 1000
    scale.height_unit = ''
    assert scale.measure(3, 4, 5)['total'] is None and scale.real_sizes([1]) is None


def test_medir_de_novo_e_limpar_desligam_a_medicao(widget):
    load(widget, position_volume())
    widget.update_volume_view()
    widget.btn_measure.click()
    widget.btn_measure.click()                                    # Clicar de novo em Medir desiste
    assert not widget.measurement_tool.measuring and not widget.btn_measure.isChecked()
    widget.btn_measure.click()
    widget.btn_clear_measure.click()
    assert not widget.measurement_tool.measuring
    pick(widget, (0, 0, 0), (10, 0, 0))
    widget.btn_clear_measure.click()
    assert 'measure_line' not in widget.plotter.actors and widget.measureValues.isHidden()


def click(widget, position, button=Qt.LeftButton, drag=(0, 0)):
    """Clique de verdade na vista 3D, em px de tela; com drag, aperta num ponto e solta em outro."""
    QTest.mousePress(widget.plotter, button, pos=position)
    QTest.mouseRelease(widget.plotter, button, pos=position + QPoint(*drag))


@pytest.mark.parametrize('button', [Qt.LeftButton, Qt.RightButton])
def test_medir_com_cliques_na_tela(widget, button):
    load(widget, position_volume())
    widget.set_exaggeration(3)
    widget.update_volume_view()
    widget.plotter.camera_position = [(80, 60, 2000), (80, 60, 0), (0, 1, 0)]     # De frente para a face de cima
    widget.plotter.render()
    centre = QPoint(widget.plotter.width() // 2, widget.plotter.height() // 2)
    click(widget, centre, button)
    assert not widget.measurement_tool.points                     # Sem apertar Medir, clicar não marca nada

    widget.btn_measure.click()
    assert widget.btn_measure.isChecked()
    click(widget, centre, button, drag=(40, 0))                   # Girar ou aproximar também não
    assert not widget.measurement_tool.points
    widget.plotter.camera_position = [(80, 60, 2000), (80, 60, 0), (0, 1, 0)]
    widget.plotter.render()
    click(widget, QPoint(3, 3), button)                           # Fora do volume
    assert not widget.measurement_tool.points and widget.measurement_tool.missed
    click(widget, centre, button)
    assert widget.measurement_tool.points[0] == pytest.approx((80, 60, DEPTH), abs=2)
    click(widget, centre + QPoint(30, 0), button)
    result = widget.measurement_tool.result()
    assert result['x'][0] > 5 and result['y'][0] < 2
    assert not widget.btn_measure.isChecked() and not widget.measureValues.isHidden()


def test_histograma_bate_com_a_porcentagem_dos_voxels(widget):
    volume = np.random.default_rng(1).integers(0, 256, (LAYERS, HEIGHT, WIDTH)).astype(np.uint8)
    load(widget, volume)
    widget.manager.set_layer_data([(0, 5), (5, 50), (55, 1)] + [(56 + i, 1) for i in range(7)])
    widget.cut_ranges.update({'x': (10, 60), 'z': (5, 80)})
    widget.btn_voxel_mode.setEnabled(True)
    widget.btn_voxel_mode.click()
    widget.update_histogram()
    assert widget.histogram.fraction() == pytest.approx(widget._generate_voxel_mesh()[1]['solid'])
    actor = widget.voxel_actor
    widget.histogram.moved.emit(200)                              # Durante o arraste, só os números
    assert widget.threshold_spin.value() == 200 and widget.voxel_actor is actor
    widget.histogram.released.emit()
    assert widget.voxel_threshold == 200 and widget.voxel_actor is not actor


def test_so_os_controles_do_modo_em_uso(widget):
    load(widget, np.full((LAYERS, HEIGHT, WIDTH), 200, np.uint8))
    assert widget.voxel_box.isHidden() and not widget.faces_box.isHidden()
    widget.btn_voxel_mode.setEnabled(True)
    widget.btn_voxel_mode.click()
    assert widget.faces_box.isHidden() and not widget.voxel_box.isHidden()
    widget.sliders['x'].setValue((0, 50))
    widget.wholeButton.click()
    assert widget.cut_ranges['x'] == (0, 100) and not widget.wholeButton.isEnabled()
    assert np.allclose(widget.voxel_actor.GetBounds()[:2], (0, 160))


def test_medicao_aparece_logo_depois_do_clique(widget):
    """O último desenho do segundo clique já tem a reta por cima do volume, sem precisar girar."""
    offsets = []

    def rendered(*_):
        line = widget.plotter.actors.get('measure_line')
        if line:
            factor, units = vtk.reference(0.0), vtk.reference(0.0)
            line.mapper.GetRelativeCoincidentTopologyLineOffsetParameters(factor, units)
            offsets.append(float(units))

    load(widget, position_volume())
    widget.update_volume_view()
    widget.plotter.render_window.AddObserver('EndEvent', rendered)
    pick(widget, (150, 10, 100), (20, 100, 0))
    assert offsets and offsets[-1] < 0


def big_volume():
    """Grande o bastante para a malha ser calculada em segundo plano."""
    volume = np.zeros((LAYERS, 700, 900), np.uint8)
    volume[2:8, 100:600, 200:700] = 200
    return volume


def test_malha_grande_mostra_previa_e_depois_a_completa(widget, app):
    load(widget, big_volume())
    widget.voxel_resolution = 1
    widget.resolution_spin.setValue(1)
    widget.btn_voxel_mode.setEnabled(True)
    widget.btn_voxel_mode.click()
    assert widget.voxel_builder.is_busy() and widget.voxel_actor is not None
    for end in (80, 70, 60, 50):                    # Só o último corte é calculado por inteiro
        widget.update_range((0, end), 'x')
    delivered = []
    widget.voxel_builder.ready.connect(lambda mesh, stats: delivered.append(stats))
    widget.voxel_builder.wait(app.processEvents)
    assert len(delivered) == 1 and delivered[0]['resolution'] == 1
    assert np.allclose(widget.voxel_actor.GetBounds(), (450, 700, 100, 600, 20, 80))
    assert delivered[0]['solid'] == pytest.approx(6 * 500 * 250 / (LAYERS * 700 * 450))


def test_desligar_os_voxels_descarta_a_malha_pendente(widget, app):
    load(widget, big_volume())
    widget.resolution_spin.setValue(1)
    widget.btn_voxel_mode.setEnabled(True)
    widget.btn_voxel_mode.click()
    widget.btn_planes_mode.click()
    assert not widget.voxel_builder.is_busy()
    for _ in range(50):
        app.processEvents()
    assert widget.voxel_actor is None and len(widget.actors) == 6


def test_corte_anda_de_1_em_1_px(widget):
    load(widget, position_volume())
    widget.fit_sliders()
    for step in (1, 57, WIDTH - 1):
        widget.sliders['x'].setValue((step, WIDTH))
        assert widget.get_cut_box()[2] == (step, WIDTH)


def test_textura_so_muda_quando_precisa(widget):
    load(widget, position_volume())
    widget.update_volume_view()
    textures = {name: face._pixels for name, face in widget.faces.items()}
    widget.update_range((10, 100), 'x')
    changed = {name for name, face in widget.faces.items() if face._pixels is not textures[name]}
    assert changed == {'Left'}
