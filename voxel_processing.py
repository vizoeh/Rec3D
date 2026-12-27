"""
Geração da malha do modo voxel.

Cada pixel acima do threshold vira um bloco com a espessura real da sua camada.
Só as faces na fronteira entre sólido e vazio entram na malha: as internas nunca
são visíveis e, em amostras densas, são a grande maioria.

A versão em C++ (voxel_native.py) é usada quando está disponível. A versão em NumPy, abaixo,
dá a mesma malha: serve de reserva e de referência nos testes.
"""

import numpy as np

import voxel_native

# Eixos da máscara (z, y, x) -> os dois eixos que varrem a face, na ordem que
# deixa a normal apontando para o sentido positivo do eixo.
_FACE_AXES = {0: (2, 1), 1: (0, 2), 2: (1, 0)}


def solid_fraction(volume, z_edges, box, threshold):
    """
    Fração (0 a 1) do volume recortado com intensidade >= threshold.

    Sempre calculada em resolução total e ponderada pela espessura das camadas,
    para não depender da resolução escolhida para a visualização.
    threshold: um número, ou um por camada do volume.
    """
    layers, edges, (y0, y1), (x0, x1) = _clip_layers(z_edges, box)
    thickness = np.diff(edges)
    thresholds = np.broadcast_to(threshold, len(volume))[layers]
    if voxel_native.supports(volume):
        counts = voxel_native.count_solid(volume, layers, (y0, y1), (x0, x1), thresholds)
    else:
        counts = np.array([np.count_nonzero(volume[i, y0:y1, x0:x1] >= t)
                           for i, t in zip(layers, thresholds)])
    return float((counts * thickness).sum() / ((y1 - y0) * (x1 - x0) * thickness.sum()))


def build_voxel_surface(volume, z_edges, box, threshold, resolution=1, max_faces=2_000_000,
                        merge=False):
    """
    Monta a superfície dos voxels sólidos.

    Args:
        volume: array (camadas, altura, largura) em escala de cinza
        z_edges: fronteiras das camadas em px, com len(volume) + 1 valores
        box: ((z0, z1), (y0, y1), (x0, x1)) do recorte, em px
        threshold: intensidade mínima para o pixel ser sólido; um número, ou um por camada do volume
        resolution: tamanho do voxel no plano da imagem, em px
        max_faces: se a malha passar disso, a resolução é reduzida até caber.
            Nenhum voxel é sorteado ou descartado.
        merge: une faces vizinhas em retângulos, para desenhar mais rápido. A superfície é a
            mesma, mas os vértices não coincidem todos: não use para exportar. A versão em
            NumPy ignora este pedido.

    Returns:
        (points, quads, resolution) com pontos (N, 3) em x, y, z, faces (M, 4) e
        a resolução efetivamente usada; ou None se nada passar do threshold.
    """
    layers, edges_z, (y0, y1), (x0, x1) = _clip_layers(z_edges, box)
    native = voxel_native.supports(volume)
    region = _pick(volume, layers)[:, y0:y1, x0:x1]
    thresholds = np.broadcast_to(threshold, len(volume))[layers]
    same = bool((thresholds == thresholds[0]).all())

    while True:
        ny, nx = (-(-size // resolution) for size in region.shape[1:])
        edges = (
            edges_z,
            np.minimum(y0 + resolution * np.arange(ny + 1), y1),
            np.minimum(x0 + resolution * np.arange(nx + 1), x1),
        )
        smallest = max(ny, nx) == 1     # Não há como reduzir mais
        limit = np.inf if smallest else max_faces
        if native and same:
            points = voxel_native.build_faces(volume, layers, y0, x0, edges, int(thresholds[0]), resolution, merge, limit)
        else:
            solid = region[:, ::resolution, ::resolution] >= thresholds[:, None, None]
            if native:      # O C++ só conhece um limiar: recebe pronto o que é sólido
                points = voxel_native.build_faces(solid.view(np.uint8), range(len(solid)), 0, 0, edges, 1, 1, merge, limit)
            else:
                points = _build_faces(solid, edges, limit)
        if not isinstance(points, int):
            break
        resolution += 1

    if not len(points):
        return None
    return points, np.arange(len(points)).reshape(-1, 4), resolution


def _build_faces(solid, edges, max_faces):
    """Mesma função de voxel_native.build_faces, em NumPy e sem unir faces."""
    boundaries = [_boundary(solid, axis) for axis in range(3)]
    n_faces = sum(int(np.count_nonzero(b)) for b in boundaries)
    if n_faces > max_faces:
        return n_faces

    points = np.empty((n_faces, 4, 3), dtype=np.float32)
    start = 0
    for axis, boundary in enumerate(boundaries):
        index = np.nonzero(boundary)
        end = start + len(index[0])
        u, v = _FACE_AXES[axis]

        # A face olha para o lado positivo quando o sólido está antes dela
        before = index[axis] - 1
        inside = list(index)
        inside[axis] = np.maximum(before, 0)
        positive = (before >= 0) & solid[tuple(inside)]

        corners_u = np.stack([index[u], index[u] + 1, index[u] + 1, index[u]], axis=1)
        corners_v = np.stack([index[v], index[v], index[v] + 1, index[v] + 1], axis=1)
        corners_u[~positive] = corners_u[~positive][:, ::-1]
        corners_v[~positive] = corners_v[~positive][:, ::-1]

        # Eixo k da máscara (z, y, x) corresponde à coluna 2 - k dos pontos (x, y, z)
        block = points[start:end]
        block[:, :, 2 - axis] = edges[axis][index[axis]][:, None]
        block[:, :, 2 - u] = edges[u][corners_u]
        block[:, :, 2 - v] = edges[v][corners_v]
        start = end

    return points.reshape(-1, 3)


def _clip_layers(z_edges, box):
    """
    Camadas que tocam o recorte e as fronteiras delas, limitadas a ele.
    Uma camada de espessura 0 não ocupa espaço e fica de fora.
    """
    (z0, z1), y_range, x_range = box
    z_edges = np.asarray(z_edges)
    layers = np.nonzero((z_edges[1:] > z0) & (z_edges[:-1] < z1) & (np.diff(z_edges) > 0))[0]
    edges = np.clip(np.append(z_edges[layers], z_edges[layers[-1] + 1]), z0, z1)
    return layers, edges, y_range, x_range


def _pick(volume, layers):
    """As camadas escolhidas, sem copiar quando elas são seguidas."""
    if layers[-1] - layers[0] + 1 == len(layers):
        return volume[layers[0]:layers[-1] + 1]
    return volume[layers]


def _boundary(solid, axis):
    """Marca as fronteiras sólido/vazio ao longo de um eixo, incluindo as bordas."""
    shape = list(solid.shape)
    shape[axis] += 1
    boundary = np.empty(shape, dtype=bool)

    def at(s):
        return tuple(s if k == axis else slice(None) for k in range(3))

    boundary[at(slice(0, 1))] = solid[at(slice(0, 1))]
    boundary[at(slice(-1, None))] = solid[at(slice(-1, None))]
    boundary[at(slice(1, -1))] = solid[at(slice(1, None))] != solid[at(slice(None, -1))]
    return boundary
