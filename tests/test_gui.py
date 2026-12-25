"""Testes com a janela real. No Linux sem tela, rode com xvfb-run."""
import os
import sys

import numpy as np
import pytest

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
    pytest.skip('sem tela disponível', allow_module_level=True)

import vtk
from PyQt5.QtWidgets import QApplication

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
    before = dict(widget.actors)
    widget.interpolCheck.setChecked(True)
    assert widget.manager.interpolation_mode == 'adaptive'
    assert widget.actors['Left'] is not before['Left']


def test_medicao_usa_a_escala(widget):
    """171 px na escala da foto do Maraging (100 µm / 171 px) medem 100 µm."""
    widget.scale_x_spin.setValue(100 / 171)
    widget.unit_x_combo.setCurrentText('μm')
    result = widget.scale_manager.format_distance(171, 0, 0)
    assert float(result['x'].split()[0]) == pytest.approx(100, abs=0.1)
