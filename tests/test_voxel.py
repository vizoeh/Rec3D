import numpy as np
import pyvista as pv
import pytest

import voxel_native
from voxel_processing import build_voxel_surface, solid_fraction

EDGES = np.array([0, 3, 4, 9])  # espessuras 3, 1 e 5


def full_box(volume, edges=EDGES):
    return (0, int(edges[-1])), (0, volume.shape[1]), (0, volume.shape[2])


def mesh_of(surface):
    points, quads, _ = surface
    return pv.PolyData.from_regular_faces(points, quads)


def random_volume(shape=(3, 8, 9)):
    return np.random.default_rng(1).integers(0, 256, shape).astype(np.uint8)


def test_volume_da_malha_igual_a_contagem_de_pixels():
    volume = random_volume()
    box = full_box(volume)
    mesh = mesh_of(build_voxel_surface(volume, EDGES, box, 128))
    expected = ((volume >= 128).sum(axis=(1, 2)) * np.diff(EDGES)).sum()
    # Volume positivo também garante as normais apontando para fora
    assert mesh.triangulate().volume == pytest.approx(expected)
    assert solid_fraction(volume, EDGES, box, 128) == pytest.approx(expected / (9 * 8 * 9))


def test_so_faces_expostas():
    volume = np.full((3, 4, 5), 255, np.uint8)
    _, quads, _ = build_voxel_surface(volume, EDGES, full_box(volume), 128)
    assert len(quads) == 2 * (4 * 5 + 3 * 5 + 3 * 4)


def test_ultima_camada_aparece():
    volume = np.zeros((3, 4, 5), np.uint8)
    volume[2] = 255
    points, _, _ = build_voxel_surface(volume, EDGES, full_box(volume), 128)
    assert (points[:, 2].min(), points[:, 2].max()) == (4, 9)


def test_recorte_no_meio_das_camadas():
    volume = np.full((3, 8, 9), 255, np.uint8)
    box = (2, 6), (1, 5), (3, 9)
    points, _, _ = build_voxel_surface(volume, EDGES, box, 128, resolution=4)
    assert points.min(axis=0).tolist() == [3, 1, 2]
    assert points.max(axis=0).tolist() == [9, 5, 6]


def test_limite_reduz_a_resolucao_sem_sortear():
    volume = random_volume((3, 40, 40))
    points, quads, resolution = build_voxel_surface(
        volume, EDGES, full_box(volume), 128, max_faces=1000)
    assert len(quads) <= 1000 and resolution > 1
    again = build_voxel_surface(volume, EDGES, full_box(volume), 128, max_faces=1000)
    np.testing.assert_array_equal(points, again[0])


def test_nada_acima_do_threshold():
    volume = np.zeros((3, 4, 5), np.uint8)
    assert build_voxel_surface(volume, EDGES, full_box(volume), 128) is None


def test_fracao_nao_depende_do_fator_z():
    volume = random_volume()
    exact = np.array([1.1, 0.1, 0.25])
    expected = ((volume >= 128).sum(axis=(1, 2)) * exact).sum() / (exact.sum() * 72)
    for factor in (0.01, 1, 50):
        edges = np.concatenate([[0], np.cumsum(exact * factor)])
        box = (0, edges[-1]), (0, 8), (0, 9)
        assert solid_fraction(volume, edges, box, 128) == pytest.approx(expected)
        mesh = mesh_of(build_voxel_surface(volume, edges, box, 128))
        assert mesh.triangulate().volume / factor == pytest.approx(expected * exact.sum() * 72, rel=1e-4)


def test_camada_de_espessura_zero_fica_fora():
    volume = random_volume((4, 8, 9))
    edges, without = [0, 3, 3, 4, 9], [0, 3, 4, 9]
    points, quads, _ = build_voxel_surface(volume, edges, full_box(volume, edges), 128)
    expected = build_voxel_surface(volume[[0, 2, 3]], without, full_box(volume, without), 128)
    np.testing.assert_array_equal(points, expected[0])
    assert solid_fraction(volume, edges, full_box(volume, edges), 128) == \
        solid_fraction(volume[[0, 2, 3]], without, full_box(volume, without), 128)


# A versão em C++ e a de reserva

needs_native = pytest.mark.skipif(not voxel_native.supports(random_volume()), reason='sem a versão em C++')


def sorted_faces(surface):
    """Faces como conjunto de cantos em ordem de giro, começando pelo menor."""
    faces = []
    for quad in surface[0].reshape(-1, 4, 3).tolist():
        first = quad.index(min(quad))
        faces.append(quad[first:] + quad[:first])
    return sorted(faces)


CASES = [((3, 8, 9), ((0, 9), (0, 8), (0, 9)), 1), ((3, 31, 17), ((2, 6), (3, 30), (1, 17)), 1),
         ((3, 31, 17), ((0.5, 8.5), (0, 31), (0, 17)), 4), ((3, 1, 1), ((0, 9), (0, 1), (0, 1)), 1)]


@needs_native
@pytest.mark.parametrize('shape, box, resolution', CASES)
def test_cpp_da_a_mesma_malha_do_numpy(shape, box, resolution, monkeypatch):
    volume = random_volume(shape)
    threshold = int(volume.max()) if volume.size < 10 else 128
    native = build_voxel_surface(volume, EDGES, box, threshold, resolution)
    fraction = solid_fraction(volume, EDGES, box, threshold)
    monkeypatch.setattr(voxel_native, 'supports', lambda volume: False)
    reference = build_voxel_surface(volume, EDGES, box, threshold, resolution)
    assert sorted_faces(native) == sorted_faces(reference)
    assert fraction == solid_fraction(volume, EDGES, box, threshold)


@needs_native
@pytest.mark.parametrize('shape, box, resolution', CASES[:3])
def test_unir_faces_mantem_a_superficie(shape, box, resolution):
    # Manchas em vez de ruído, para haver o que unir
    volume = np.repeat(np.repeat(random_volume(shape), 3, axis=1), 3, axis=2)[:, :shape[1], :shape[2]]
    plain = build_voxel_surface(volume, EDGES, box, 128, resolution)
    merged = build_voxel_surface(volume, EDGES, box, 128, resolution, merge=True)
    assert len(merged[1]) < len(plain[1])
    a, b = mesh_of(plain).triangulate(), mesh_of(merged).triangulate()
    assert b.area == pytest.approx(a.area) and b.volume == pytest.approx(a.volume)
    assert b.bounds == a.bounds

    def side_areas(mesh):       # Área virada para cada um dos seis lados
        mesh = mesh.compute_cell_sizes()
        normals = np.rint(mesh.compute_normals(cell_normals=True, point_normals=False, split_vertices=False,
                                               consistent_normals=False).cell_data['Normals'])
        return [mesh.cell_data['Area'][(normals == side).all(axis=1)].sum()
                for side in np.vstack([np.eye(3), -np.eye(3)])]
    assert side_areas(b) == pytest.approx(side_areas(a))


def test_sem_a_biblioteca_usa_o_numpy(monkeypatch, tmp_path):
    monkeypatch.setattr(voxel_native, 'LIBRARY', tmp_path / 'nao_existe.dll')
    monkeypatch.setattr(voxel_native, '_library', voxel_native._load())
    volume = random_volume()
    assert build_voxel_surface(volume, EDGES, full_box(volume), 128, merge=True) is not None


@pytest.mark.parametrize('use_native', (True, False))
def test_um_limiar_por_camada(monkeypatch, use_native):
    """O mesmo que preparar cada camada à mão, com e sem o C++, inclusive em camadas salteadas."""
    if not use_native:
        monkeypatch.setattr(voxel_native, '_library', None)
    rng = np.random.default_rng(3)
    volume = rng.integers(0, 256, (5, 23, 31), np.uint8)
    edges = np.array([0, 1, 3, 3, 4.5, 6])          # A terceira camada não tem espessura
    thresholds = np.array([40, 128, 7, 0, 256])
    solid = (volume >= thresholds[:, None, None]).astype(np.uint8)
    for box in (full_box(volume, edges), ((0.5, 5), (2, 20), (3, 30))):
        for resolution in (1, 3):
            made = build_voxel_surface(volume, edges, box, thresholds, resolution)
            expected = build_voxel_surface(solid, edges, box, 1, resolution)
            assert np.array_equal(made[0], expected[0]) and made[2] == expected[2]
        assert solid_fraction(volume, edges, box, thresholds) == pytest.approx(solid_fraction(solid, edges, box, 1))
    same = np.full(5, 128)
    assert np.array_equal(build_voxel_surface(volume, edges, full_box(volume, edges), same)[0],
                          build_voxel_surface(volume, edges, full_box(volume, edges), 128)[0])
