"""
O programa contra tomografias e microscopias públicas em que a resposta é conhecida.

Uso: python benchmarks/public_data_study.py PASTA nist|celulas

PASTA tem os arquivos baixados, sem descompactar:

NIST, "Simulated X-ray computed tomography (XCT) and ground truth images of cylindrical sample
with randomly distributed spherical pores", Kim, Pintar, Scott e Garboczi, 2023,
https://doi.org/10.18434/mds2-2846 : gt.zip (Ground Truth), r1.zip e r3.zip (Reconstruction 1 e 3).

BBBC024v1, Svoboda, Kozubek e Stejskal, Cytometry Part A 75A (2009), Broad Bioimage Benchmark
Collection, licença CC BY 3.0, https://bbbc.broadinstitute.org/BBBC024 : os zips de "images (TIFF)",
com os nomes originais. Cada um traz também o gabarito.
"""
import os
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ.setdefault('QT_API', 'pyside6')
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'benchmarks')]

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage

from photos import to_uint8
from pores import Settings, analyse, reliability
from reliability_study import parallel, percent, table

VOXEL = 0.1238  # Lado do voxel das células, em μm
TRIM = 150      # Fotos tiradas de cada ponta da tomografia, onde o feixe cônico borra a peça
SOLID = 31      # Tom do metal no gabarito do NIST; 1 a 21 são os poros, por tamanho


def read_slices(path, step=1):
    """As fotos de um zip, em ordem, em um array (camadas, altura, largura)."""
    with zipfile.ZipFile(path) as package:
        names = sorted(n for n in package.namelist() if n.lower().endswith(('.tif', '.tiff')))[::step]
        first = cv2.imdecode(np.frombuffer(package.read(names[0]), np.uint8), cv2.IMREAD_UNCHANGED)
        result = np.empty((len(names), *first.shape), np.uint8)
        # Um lote por vez: descompactar é em série, decodificar é em paralelo
        with ThreadPoolExecutor(4) as pool:
            for start in range(0, len(names), 64):
                data = [package.read(n) for n in names[start:start + 64]]
                for i, image in enumerate(pool.map(lambda d: cv2.imdecode(np.frombuffer(d, np.uint8), cv2.IMREAD_UNCHANGED), data), start):
                    result[i] = to_uint8(image, 16)     # Como o programa faz ao carregar 16 bits
    return result


def nist(folder):
    truth = read_slices(folder / 'gt.zip')
    label, count = ndimage.label((truth > 0) & (truth < SOLID), np.ones((3, 3, 3)))
    objects = ndimage.find_objects(label)
    true_size = np.bincount(label.ravel(), minlength=count + 1)
    kind = np.array([0] + [truth[o][label[o] == i].max() for i, o in enumerate(objects, 1)])
    label = label.astype(np.uint16)     # De 4 GB para 2 GB
    print(f"Gabarito: {count} poros; porosidade {100 * true_size[1:].sum() / np.count_nonzero(truth):.4f}%")

    # Distância até o lado de fora da peça, por camada e nas pontas, em px (0 = fora)
    depth = np.zeros(truth.shape, np.uint8)
    solid_layers = np.flatnonzero(truth.reshape(len(truth), -1).any(axis=1))
    for k in solid_layers:
        inside = cv2.distanceTransform((truth[k] > 0).astype(np.uint8), cv2.DIST_L2, 5)
        depth[k] = np.minimum(inside, min(k - solid_layers[0], solid_layers[-1] - k) + 1).clip(0, 255)

    def compare(volume, step, threshold, name, trim=0, **settings):
        layers = np.arange(0, len(truth), step)
        box = ((trim, len(truth) - trim), (0, truth.shape[1]), (0, truth.shape[2])) if trim else None
        result = analyse(volume, np.full(len(layers), float(step)), (1, 1), Settings(threshold, **settings), box)
        layers = layers[result.layers]
        # Poro do programa que mais cobre cada poro do gabarito
        cover = {}
        touched = np.zeros(len(result) + 1, bool)
        for i, k in enumerate(layers):
            flat = label[k].ravel()[result.index[i]]
            hit = flat > 0
            touched[result.label[i][hit]] = True
            for pair, n in _pairs(flat[hit], result.label[i][hit]):
                cover.setdefault(pair[0], {}).setdefault(pair[1], 0)
                cover[pair[0]][pair[1]] += n
        rows, summary = [], result.summary()
        found = np.zeros(count + 1)
        used = set()
        for pore, options in cover.items():
            best = max(options, key=options.get)
            found[pore] = result.pores['volume'][best - 1]
            used.add(best)
        for k in range(1, 22):
            own = np.flatnonzero(kind == k)
            seen = own[found[own] > 0]
            errors = found[seen] / true_size[seen] - 1
            rows.append([f"{2 * k - 1}", len(own), len(seen), percent(np.median(errors)) if len(seen) else "-"])
        false = np.flatnonzero(~touched[1:])
        if len(false):          # A que distância da superfície da peça ficam os poros que não existem?
            pores = result.pores
            z, y, x = (np.minimum((pores[a][false] / s).astype(int), n - 1) for a, s, n in zip('zyx', (step, 1, 1), truth.shape))
            size = pores['volume'][false]
            print(f"\n{name}, poros falsos: {100 * size.sum() / result.summary()['analysed_volume']:.4f}% do volume; "
                  f"na superfície (até 5 px): {np.count_nonzero(depth[z, y, x] <= 5)} de {len(false)}, com "
                  f"{100 * size[depth[z, y, x] <= 5].sum() / size.sum():.0f}% do volume deles; maior: {size.max():.0f} px³")
        false = len(false)
        lost = found[1:] == 0
        shared = len(cover) - len(used)
        print(f"\n{name}: porosidade {100 * summary['porosity']:.4f}%, {len(result)} poros, {false} falsos, "
              f"{lost.sum()} perdidos, {shared} juntados a outro, {100 * summary['excluded']:.1f}% fora da análise, "
              f"confiabilidade {[reliability(result, summary)[k] for k in ('porosity', 'volume', 'shape')]}")
        return rows

    exact = np.where(truth == SOLID, 200, 20).astype(np.uint8)
    results = [compare(exact[::s], s, 110, f"Gabarito, uma foto a cada {s}") for s in (1, 5, 10)]
    del exact
    # Limiar no meio entre os picos do ar (13000) e do metal (50000), que vêm no texto do conjunto
    middle = (13000 + 50000) // 2 // 256
    for name, file in (("3 (menos ruído)", 'r3.zip'), ("1 (mais ruído)", 'r1.zip')):
        volume = read_slices(folder / file)
        results.append(compare(volume, 1, middle, f"Tomografia {name}, limiar {middle}"))
        ends = truth[TRIM:-TRIM]
        compare(volume, 1, middle, f"Tomografia {name}, sem {TRIM} fotos em cada ponta (certo: "
                f"{100 * np.count_nonzero((ends > 0) & (ends < SOLID)) / np.count_nonzero(ends):.4f}%)", trim=TRIM)
        for i in range(len(volume)):        # O mesmo filtro de mediana do programa
            volume[i] = cv2.medianBlur(volume[i], 3)
        results.append(compare(volume, 1, middle, f"Tomografia {name}, mediana 3"))
    titles = ["gabarito", "a cada 5", "a cada 10", "tomografia 3", "3 com mediana", "tomografia 1", "1 com mediana"]
    table("Poros achados e erro mediano no volume, por diâmetro", ['Diâmetro (px)', 'Poros'] + [f"{t}: {w}" for t in titles for w in ('achados', 'erro')],
          [[results[0][k][0], results[0][k][1], *(v for r in results for v in (r[k][2], r[k][3]))] for k in range(21)])


def _pairs(a, b):
    pairs, counts = np.unique(a.astype(np.int64) << 32 | b, return_counts=True)
    return [((int(p >> 32), int(p & 0xffffffff)), int(n)) for p, n in zip(pairs, counts)]


def read_pages(package, name):
    with package.open(name) as file, Image.open(file) as image:
        pages = []
        for k in range(image.n_frames):
            image.seek(k)
            pages.append(np.array(image))
    return np.stack(pages)


def _celulas(item):
    """(núcleos contados, erro no volume total) de um volume."""
    path, image, mask = item
    with zipfile.ZipFile(path) as package:
        volume, truth = to_uint8(read_pages(package, image)), read_pages(package, mask)
    threshold = int(cv2.threshold(volume.reshape(len(volume), -1), 0, 255, cv2.THRESH_OTSU)[0]) + 1
    result = analyse(volume, np.full(len(volume), VOXEL), (VOXEL, VOXEL), Settings(threshold, bright=True, min_voxels=2000))
    assert len(np.unique(truth)) - 1 == 20
    return len(result), result.pores['volume'].sum() / (np.count_nonzero(truth) * VOXEL ** 3) - 1


def celulas(folder, quantity=6):
    """20 núcleos por volume. O programa mede o claro, com o limiar de Otsu de cada volume."""
    rows = []
    for subset, title in (('c00_highSNR', "Separadas, pouco ruído"), ('c00_lowSNR', "Separadas, muito ruído"),
                          ('c75_highSNR', "Encostadas (75%), pouco ruído")):
        path = folder / f'BBBC024_v1_{subset}_images_TIFF.zip'
        with zipfile.ZipFile(path) as package:
            names = sorted(package.namelist(), key=lambda n: Path(n).name)
        images, masks = ([n for n in names if Path(n).name.startswith(start)][:quantity] for start in ('image-final', 'image-labels'))
        counts, errors = zip(*parallel(_celulas, [(path, *pair) for pair in zip(images, masks)]))
        rows.append([title, len(counts), 20, f"{np.mean(counts):.1f} ({min(counts)} a {max(counts)})", percent(np.mean(errors)),
                     f"{percent(min(errors))} a {percent(max(errors))}"])
    table("Núcleos celulares simulados (BBBC024)",
          ['Volumes', 'Quantos', 'Núcleos em cada', 'Contados pelo programa', 'Erro médio no volume total', 'Faixa'], rows)


if __name__ == '__main__':
    {'nist': nist, 'celulas': celulas}[sys.argv[2]](Path(sys.argv[1]))
