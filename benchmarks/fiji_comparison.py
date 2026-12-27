"""
As mesmas fotos medidas no Rec3D e no Fiji.

Uso: python benchmarks/fiji_comparison.py PASTA_DO_FIJI PASTA_NIST SAIDA.npz

PASTA_DO_FIJI tem jars/ e plugins/. No Fiji, a conta é a de um usuário comum: 3D Objects Counter para
os objetos e o volume, e o histograma para a área escura de cada foto. O Fiji aceita uma só
espessura por pilha: com passos desiguais, ele recebe a média deles. Precisa de Java e de tela (no
Linux, xvfb-run). REC3D_PILHA, se existir, é uma pasta com fotos reais do mesmo tamanho para comparar
a contagem; as alturas não entram.
"""
import csv
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
import tifffile

from reliability_study import EVERYTHING, table
import public_data_study as public
import sectioning_study as sectioning
from depth_processing import thicknesses
from known_shapes import SHAPES, irregular_positions, photographs
from pores import Settings, analyse

SEEDS = 6       # Sorteios de passos para cada forma
MACRO = '''
folder = getArgument();
list = getFileList(folder);
setBatchMode(true);
print("[versao] " + getVersion());
for (i = 0; i < list.length; i++) {
    if (!endsWith(list[i], ".tif")) continue;
    name = replace(list[i], ".tif", "");
    values = split(File.openAsString(folder + name + ".txt"), " ");
    limit = parseInt(values[0]); smallest = values[1]; pixel = values[2]; depth = values[3];
    open(folder + list[i]);
    Stack.getDimensions(width, height, channels, slices, frames);
    n = nSlices;
    run("Properties...", "channels=1 slices=" + n + " frames=1 unit=um pixel_width=" + pixel + " pixel_height=" + pixel + " voxel_depth=" + depth);
    id = getImageID();
    // Area escura de cada foto
    run("Set Measurements...", "area redirect=None decimal=9");
    f = File.open(folder + name + ".areas.csv");
    for (k = 1; k <= n; k++) {
        setSlice(k);
        getRawStatistics(count, mean, min, max, std, histogram);
        dark = 0;
        for (t = 0; t < limit; t++) dark += histogram[t];
        print(f, d2s(dark / count, 12));
    }
    File.close(f);
    // O 3D Objects Counter mede o claro: tom < limite vira tom >= 256 - limite
    run("Invert", "stack");
    run("3D OC Options", "volume nb_of_obj._voxels centroid bounding_box dots_size=5 font_size=10 redirect_to=none");
    start = getTime();
    run("3D Objects Counter", "threshold=" + (256 - limit) + " slice=1 min.=" + smallest + " max.=" + (width * height * n) + " statistics");
    print("[tempo] " + name + " " + (getTime() - start) / 1000);
    saveAs("Results", folder + name + ".fiji.csv");
    run("Clear Results");
    selectImage(id); close();
}
eval("script", "System.exit(0);");
'''


def write(folder, name, volume, threshold, smallest, pixel, depth):
    tifffile.imwrite(folder / f'{name}.tif', volume, imagej=True, metadata={'axes': 'ZYX'})
    (folder / f'{name}.txt').write_text(f'{threshold} {smallest} {pixel!r} {depth!r}')


def run_fiji(app, folder):
    """Mede todas as pilhas da pasta. Devolve o que a macro escreveu na saída."""
    (folder / 'medir.ijm').write_text(MACRO, encoding='utf-8')
    jars = os.pathsep.join(str(p) for sub in ('jars', 'plugins') for p in sorted((app / sub).glob('*.jar')))
    done = subprocess.run(['java', '-Xmx9g', f'-Dplugins.dir={app}', f'-Dij.dir={app}', '-cp', jars, 'ij.ImageJ', '-batch',
                           str(folder / 'medir.ijm'), f'{folder}{os.sep}'], capture_output=True, text=True, timeout=550)
    return done.stdout + done.stderr


def read_fiji(folder, name):
    """(voxels, volume, x, y, z) de cada objeto, e a fração escura de cada foto."""
    with open(folder / f'{name}.fiji.csv', encoding='utf-8', errors='replace') as file:
        rows = list(csv.DictReader(file))
    column = lambda start: next(k for k in rows[0] if k.startswith(start))
    names = [column(s) for s in ('Nb of obj. voxels', 'Volume', 'X', 'Y', 'Z')] if rows else []
    objects = np.array([[float(r[n]) for n in names] for r in rows]).reshape(-1, 5)
    return objects, np.loadtxt(folder / f'{name}.areas.csv', ndmin=1)


def matched(result, objects):
    """
    Quantos objetos têm, nos dois programas, o mesmo número de voxels e o mesmo centro (até 0,01 px).

    O centro dos objetos enormes difere: o 3D Objects Counter soma as posições em 32 bits, e o
    arredondamento chega a 1 px. Uma soma de 32 bits feita à parte reproduz os números dele.
    """
    ours = np.column_stack([result.pores['voxels'], result.pores['x'] / result.pixel[0], result.pores['y'] / result.pixel[1]])
    left, same = {}, 0
    for voxels, x, y in ours:
        left.setdefault(int(voxels), []).append((x, y))
    for voxels, _, x, y, _ in objects:
        options = left.get(int(voxels), [])
        near = [i for i, (a, b) in enumerate(options) if abs(a - x - .5) < .01 and abs(b - y - .5) < .01]
        if near:
            options.pop(near[0])
            same += 1
    return same


def stacks(nist):
    """{nome: (fotos, limiar, mínimo, px, alturas)}"""
    scan = public.read_slices(nist / 'r3.zip')[380:620, 130:830, 130:830].copy()
    result = {'nist': (scan, 123, 20, 1.0, np.arange(len(scan), dtype=float))}
    sample = sectioning.Sample(0)
    done, treated, _ = sectioning.reconstruct(sample, len(sectioning.STAGES) - 1)
    result['seccionamento'] = treated, done.settings.threshold, 20, sectioning.PIXEL, sample.heights
    if os.environ.get('REC3D_PILHA'):
        files = sorted(p for p in Path(os.environ['REC3D_PILHA']).iterdir() if p.suffix.lower() in ('.png', '.tif', '.jpg'))
        real = np.stack([cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE) for p in files])
        result['real'] = real, int(np.median(real)) // 2, 20, 1.0, np.arange(len(real), dtype=float)
    for name, make in SHAPES.items():
        for seed in range(SEEDS):
            shape = make()
            heights = irregular_positions(shape.height, 30, np.random.default_rng(seed))
            result[f'forma {name} {seed}'] = photographs(shape, heights, 0.5), 110, 1, 0.5, heights
    return result


def compare(app, nist):
    found = {}
    with tempfile.TemporaryDirectory() as folder:
        folder, data = Path(folder), stacks(nist)
        for name, (volume, threshold, smallest, pixel, heights) in data.items():
            write(folder, name, volume, threshold, smallest, pixel, float(np.mean(np.diff(heights))))
        log = run_fiji(app, folder)
        print('\n'.join(line for line in log.splitlines() if line.startswith('[')), file=sys.stderr)
        for name, (volume, threshold, smallest, pixel, heights) in data.items():
            try:
                objects, areas = read_fiji(folder, name)
            except FileNotFoundError:
                sys.exit(f"O Fiji não mediu {name}:\n{log[-3000:]}")
            result = analyse(volume, thicknesses(heights, 'centerAvg'), (pixel, pixel), Settings(threshold, min_voxels=smallest, **EVERYTHING))
            # O centro depende das espessuras; para compará-lo, o Rec3D usa a média, como o Fiji
            equal = analyse(volume, np.ones(len(volume)), (pixel, pixel), Settings(threshold, min_voxels=smallest, **EVERYTHING))
            ours = np.array([len(i) for i in result.index]) / volume[0].size       # Sem os objetos pequenos demais
            darks = (volume < threshold).mean(axis=(1, 2))
            found[name] = dict(rec3d=len(result), fiji=len(objects), same=matched(equal, objects), voxels=int(result.pores['voxels'].sum()),
                               fiji_voxels=int(objects[:, 0].sum()), volume=float(result.pores['volume'].sum()), fiji_volume=float(objects[:, 1].sum()),
                               area_difference=float(np.abs(areas - darks).max()), porosity=result.summary()['porosity'], kept=float(ours.mean()),
                               ours=np.column_stack([equal.pores[k] for k in ('voxels', 'x', 'y')]), theirs=objects[:, [0, 2, 3]], pixel=pixel)
    return found


if __name__ == '__main__':
    found = compare(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
    if len(sys.argv) > 3:
        np.savez(sys.argv[3], found=np.array(found, dtype=object))
    titles = {'nist': "Tomografia simulada do NIST, 240 fatias", 'seccionamento': "Seccionamento simulado, 15 fotos", 'real': "Fotos reais de metalografia"}
    table("Objeto por objeto", ['Fotos', 'Rec3D', 'Fiji', 'Iguais nos dois', 'Voxels Rec3D', 'Voxels Fiji', 'Maior diferença na área escura de uma foto'],
          [[t, *(found[n][k] for k in ('rec3d', 'fiji', 'same', 'voxels', 'fiji_voxels')), f"{found[n]['area_difference']:.1e}"]
           for n, t in titles.items() if n in found])
    rows = []
    for name, make in SHAPES.items():
        exact = make().volume
        errors = np.array([[found[f'forma {name} {s}'][k] / exact - 1 for k in ('volume', 'fiji_volume')] for s in range(SEEDS)])
        rows.append([name, *(f"{100 * np.abs(errors[:, k]).max():.1f}%" for k in (0, 1))])
    table("Maior erro no volume de formas exatas, 30 fotos com passos desiguais, 6 sorteios", ['Forma', 'Rec3D, cada foto com a sua espessura', 'Fiji, com o passo médio'], rows)
