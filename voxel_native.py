"""Ligação com nativo/voxel_mesh.cpp, a versão rápida em C++ da malha de voxels."""
import ctypes
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from i18n import tr

_SUFFIX = {'win32': '.dll', 'darwin': '.dylib'}.get(sys.platform, '.so')
LIBRARY = Path(__file__).resolve().parent / f'voxel_mesh{_SUFFIX}'


def _load():
    """A biblioteca, ou None se ela não existe ou não serve para este sistema."""
    try:
        library = ctypes.CDLL(str(LIBRARY))
        pointer, i32, i64 = ctypes.c_void_p, ctypes.c_int32, ctypes.c_int64
        library.rec3d_count.argtypes = pointer, i64, i64, i64, i32
        library.rec3d_count.restype = i64
        library.rec3d_mesh_build.argtypes = (pointer, i64, i32, i32, i32, i32, i32, i32,
                                             pointer, pointer, pointer, ctypes.POINTER(i64))
        library.rec3d_mesh_build.restype = pointer
        library.rec3d_mesh_points.argtypes = pointer, pointer
        library.rec3d_mesh_points.restype = None
        library.rec3d_mesh_free.argtypes = pointer,
        library.rec3d_mesh_free.restype = None
        return library
    except (OSError, AttributeError) as error:
        print(f"Malha em C++ indisponível, usando NumPy: {error}")
        return None


_library = _load()


def supports(volume):
    """True se a versão em C++ pode ser usada com este volume."""
    return _library is not None and volume.dtype == np.uint8 and volume.ndim == 3 and volume.strides[2] == 1 \
        and volume.strides[1] > 0


def _address(volume, layer, y, x):
    return volume.ctypes.data + int(layer) * volume.strides[0] + int(y) * volume.strides[1] + int(x)


def count_solid(volume, layers, y_range, x_range, thresholds):
    """Pixels com valor >= threshold no recorte de cada camada. thresholds tem um valor por camada."""
    (y0, y1), (x0, x1) = y_range, x_range

    def count(layer, threshold):
        return _library.rec3d_count(_address(volume, layer, y0, x0), volume.strides[1], y1 - y0, x1 - x0, int(threshold))

    with ThreadPoolExecutor() as pool:      # O ctypes libera o Python durante a contagem
        return np.array(list(pool.map(count, layers, thresholds)))


def build_faces(volume, layers, y0, x0, edges, threshold, resolution, merge, max_faces):
    """
    Cantos das faces, (4 * n, 3) em x, y, z; ou o número de faces, se passar de max_faces.

    edges: posições das fronteiras dos voxels em z, y e x.
    """
    edges = [np.ascontiguousarray(e, dtype=np.float64) for e in edges]
    addresses = np.array([_address(volume, layer, y0, x0) for layer in layers], dtype=np.uintp)
    count = ctypes.c_int64()
    mesh = _library.rec3d_mesh_build(
        addresses.ctypes.data, volume.strides[1], *(len(e) - 1 for e in edges), resolution, threshold, merge,
        *(e.ctypes.data for e in edges), ctypes.byref(count))
    if not mesh:
        raise MemoryError(tr("Memória insuficiente para a malha de voxels."))
    try:
        if count.value > max_faces:
            return count.value
        points = np.empty((count.value * 4, 3), np.float32)
        _library.rec3d_mesh_points(mesh, points.ctypes.data)
        return points
    finally:
        _library.rec3d_mesh_free(mesh)
