"""Gravação do volume, da malha e das tabelas em formatos que outros programas abrem."""
import csv
from pathlib import Path

import numpy as np
import pyvista as pv
from PIL import Image

from i18n import tr
from voxel_processing import build_voxel_surface

TIFF_LIMIT = 4_000_000_000      # Acima disto o TIFF comum não tem como endereçar os dados
# Nome da unidade que o ImageJ reconhece
IMAGEJ_UNITS = {'μm': 'micron', 'px': 'pixel'}


class ExportError(Exception):
    """Erro com mensagem pronta para mostrar na tela."""


# Volume

def uniform_slices(thickness, step):
    """
    Fatias de passo igual que cobrem as mesmas camadas.

    Returns:
        (centros das fatias, passo exato, camada de cada fatia). O passo é ajustado para
        caber um número inteiro de vezes na altura total.
    """
    edges = np.concatenate([[0], np.cumsum(thickness)])
    count = max(1, round(edges[-1] / step))
    step = edges[-1] / count
    centres = (np.arange(count) + 0.5) * step
    layers = np.clip(np.searchsorted(edges, centres, side='right') - 1, 0, len(thickness) - 1)
    return centres, step, layers


def slice_pages(volume, thickness, step, smooth=False):
    """Gera cada fatia de passo igual. smooth: média proporcional entre as duas camadas vizinhas."""
    centres, _, layers = uniform_slices(thickness, step)
    if not smooth or len(volume) < 2:
        for layer in layers:
            yield volume[layer]
        return
    thickness = np.asarray(thickness, float)
    # Camadas sem espessura não ocupam lugar e teriam dois centros iguais
    used = np.flatnonzero(thickness > 0)
    middle = (np.cumsum(thickness) - thickness / 2)[used]
    for z in centres:
        position = np.interp(z, middle, np.arange(len(used)))
        before = int(position)
        weight = np.float32(position - before)
        if weight == 0:
            yield volume[used[before]]
            continue
        mix = volume[used[before]] * (1 - weight) + volume[used[before + 1]] * weight
        yield np.rint(mix).astype(np.uint8)


def write_tiff(path, pages, count, shape, dtype, pixel, spacing, unit):
    """
    TIFF de várias páginas com o tamanho do voxel no formato do ImageJ/Fiji.

    Args:
        pages: gerador de arrays 2D (ou RGB), um por página
        count: número de páginas
        shape: forma de cada página
        pixel: (largura, altura) do pixel; spacing: distância entre páginas
    """
    if count * np.prod(shape, dtype=np.int64) * np.dtype(dtype).itemsize > TIFF_LIMIT:
        raise ExportError(tr("O arquivo passaria de 4 GB, o limite do TIFF. Use um passo maior."))
    description = (f"ImageJ=1.53t\nimages={count}\nslices={count}\nunit={IMAGEJ_UNITS.get(unit, unit)}\n"
                   f"spacing={spacing:.9g}\nloop=false\n")
    # 270 descrição, 282 e 283 px por unidade em X e Y, 296 sem unidade de comprimento padrão
    tags = {270: description, 282: 1 / pixel[0], 283: 1 / pixel[1], 296: 1}
    images = (Image.fromarray(np.ascontiguousarray(page)) for page in pages)
    first = next(images)
    _replace(path, lambda temp: first.save(temp, format='TIFF', save_all=True, append_images=images, tiffinfo=tags))


def label_pages(analysis, step, ignored=()):
    """Fatias de passo igual com o número do poro em cada px, 0 fora deles."""
    number = np.arange(len(analysis) + 1)
    number[list(ignored)] = 0
    dtype = np.uint16 if len(analysis) < 2 ** 16 else np.int32
    number = number.astype(dtype)
    previous, page = None, None
    for layer in uniform_slices(analysis.thickness, step)[2]:
        if layer != previous:
            previous, page = layer, number[analysis.labels(layer)]
        yield page


# Malha

def solid_mesh(volume, thickness, pixel, box, threshold, resolution=1, max_faces=1_000_000):
    """
    Superfície do que está acima do limiar, em unidades reais e na orientação da área Volume.

    Args:
        box: ((z0, z1), (y0, y1), (x0, x1)), z na unidade da espessura
        threshold: um número, ou um por camada

    Returns:
        (malha, resolução usada em px) ou None se nada passa do limiar
    """
    edges = np.concatenate([[0], np.cumsum(thickness)])
    surface = build_voxel_surface(volume, edges, box, threshold, resolution, max_faces)
    if surface is None:
        return None
    points, quads, resolution = surface
    points = points.astype(np.float64) * (pixel[0], pixel[1], 1)
    points[:, 0] = volume.shape[2] * pixel[0] - points[:, 0]
    points[:, 2] = edges[-1] - points[:, 2]
    return pv.PolyData.from_regular_faces(points.astype(np.float32), quads), resolution


def pore_mesh(analysis, ignored=(), resolution=1, max_faces=1_000_000):
    """Superfície dos poros medidos, sem os ignorados. Mesmo retorno de solid_mesh."""
    keep = np.ones(len(analysis) + 1, np.uint8)
    keep[0] = 0
    keep[list(ignored)] = 0
    mask = np.zeros((len(analysis.layers), *analysis.shape), np.uint8)
    for i, page in enumerate(mask):
        page.ravel()[analysis.index[i]] = keep[analysis.label[i]]
    h, w = analysis.shape
    box = ((0, analysis.thickness.sum()), (0, h), (0, w))
    return solid_mesh(mask, analysis.thickness, analysis.pixel, box, 1, resolution, max_faces)


def write_mesh(path, mesh):
    """STL ou PLY, conforme a extensão. Os dois são binários e em triângulos."""
    mesh = mesh.triangulate()
    if Path(path).suffix.lower() == '.ply':
        mesh = mesh.clean()     # No PLY os vértices são compartilhados; no STL não há como
    _replace(path, lambda temp: mesh.save(temp))


# Tabelas

def write_table(path, header, rows, decimal):
    """
    CSV que abre direto no Excel: com vírgula decimal, as colunas são separadas por ";".
    O BOM no início faz o Excel ler os acentos.
    """
    def text(value):
        if value is None or (isinstance(value, (float, np.floating)) and not np.isfinite(value)):
            return ""
        if isinstance(value, (float, np.floating)):
            return f"{value:.6g}".replace('.', decimal)
        return value

    def save(temp):
        with open(temp, 'w', newline='', encoding='utf-8-sig') as file:
            writer = csv.writer(file, delimiter=';' if decimal == ',' else ',')
            writer.writerow(header)
            writer.writerows([text(value) for value in row] for row in rows)
    _replace(path, save)


def _replace(path, save):
    """Grava ao lado e troca no fim: um erro no meio não estraga o arquivo que já existia."""
    path = Path(path)
    temp = path.with_name(f"~{path.stem}{path.suffix}")
    try:
        save(str(temp))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
