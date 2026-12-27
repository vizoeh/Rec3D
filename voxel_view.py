"""Cálculo da malha de voxels para a tela, em segundo plano quando ela é grande."""
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

import numpy as np
import pyvista as pv
from PySide6.QtCore import QObject, QTimer, Signal

from voxel_processing import build_voxel_surface, solid_fraction

DIRECT_CELLS = 1_000_000    # Até este número de voxels, a malha sai na hora
WAIT = 150                  # Milissegundos sem mudanças antes de calcular a malha completa


@dataclass(frozen=True)
class VoxelRequest:
    """Tudo o que define a malha, para o cálculo não depender do que mudar na janela."""
    volume: np.ndarray      # (camadas, altura, largura)
    z_edges: np.ndarray
    box: tuple
    threshold: int          # Ou um por camada
    resolution: int
    limit: int

    def cells(self):
        """Quantos voxels o recorte tem nesta resolução."""
        (z0, z1), (y0, y1), (x0, x1) = self.box
        layers = np.count_nonzero((self.z_edges[1:] > z0) & (self.z_edges[:-1] < z1))
        return layers * (y1 - y0) * (x1 - x0) / self.resolution ** 2

    def preview(self):
        """O mesmo recorte com voxels grandes o bastante para sair na hora."""
        factor = int(np.ceil(np.sqrt(self.cells() / DIRECT_CELLS)))
        return replace(self, resolution=self.resolution * max(2, factor))


def build_mesh(request, with_stats=True):
    """(malha, dados para o painel). A malha é None se nada passa do threshold."""
    surface = build_voxel_surface(request.volume, request.z_edges, request.box, request.threshold,
                                  request.resolution, request.limit, merge=True)
    stats = {
        'solid': solid_fraction(request.volume, request.z_edges, request.box, request.threshold),
        'faces': len(surface[1]) if surface else 0,
        'resolution': surface[2] if surface else request.resolution,
    } if with_stats else None
    if surface is None:
        return None, stats
    points, quads, _ = surface
    # Mesma orientação do modo de planos (X e Z invertidos)
    points[:, 0] = request.volume.shape[2] - points[:, 0]
    points[:, 2] = request.z_edges[-1] - points[:, 2]
    return pv.PolyData.from_regular_faces(points, quads), stats


class VoxelBuilder(QObject):
    """
    Calcula a malha do último pedido. Um pedido novo descarta o anterior: arrastar um corte
    não acumula cálculos.
    """
    ready = Signal(object, object)      # Malha completa e dados para o painel, ou None e o erro
    _finished = Signal(object, object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._request = None                # Pedido que ainda falta mostrar
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='voxels')
        self._timer = QTimer(self, interval=WAIT, singleShot=True)
        self._timer.timeout.connect(self._submit)
        self._finished.connect(self._deliver)

    def start(self, request):
        """
        Devolve o que mostrar agora: a malha completa, se ela é pequena, ou uma prévia, com
        os dados em None. Nesse caso, a completa vem depois, por ready.
        """
        self.cancel()
        if request.cells() <= DIRECT_CELLS:
            return build_mesh(request)
        self._request = request
        self._timer.start()
        return build_mesh(request.preview(), with_stats=False)

    def cancel(self):
        self._timer.stop()
        self._request = None

    def is_busy(self):
        return self._request is not None

    def wait(self, process_events, timeout=30):
        """Espera a malha pendente. Para testes e medições."""
        limit = time.monotonic() + timeout
        while self.is_busy() and time.monotonic() < limit:
            process_events()
            time.sleep(0.001)

    def _submit(self):
        request = self._request

        def work():
            if self._request is not request:
                return
            try:
                result = build_mesh(request)
            except Exception as error:
                result = None, error
            self._finished.emit(request, *result)

        self._pool.submit(work)

    def _deliver(self, request, mesh, stats):
        if self._request is not request:
            return      # Já há um pedido mais novo
        self._request = None
        self.ready.emit(mesh, stats)
