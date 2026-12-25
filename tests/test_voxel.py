import numpy as np
import pyvista as pv
import pytest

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
