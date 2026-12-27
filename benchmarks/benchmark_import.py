"""
Tempo para copiar as fotos ao abrir uma pasta, com e sem conferir cada uma por inteiro.

    python benchmarks/benchmark_import.py PASTA

Repete as fotos da pasta até 100 e cria um TIFF de 500 páginas de 1000 x 1000 px. Mostra a
mediana de 5 execuções, com os arquivos já no cache do sistema.
"""
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import photo_import
import photos


def before(files, target, progress):
    """Como era: só o cabeçalho era conferido, e a leitura ficava para a tela."""
    for i, file in enumerate(files, 1):
        with Image.open(file):
            shutil.copy2(file, target / file.name)
        progress(i, len(files))


def measure(copy, files):
    """(tempo até copiar, tempo até ter lido tudo), em segundos."""
    times = []
    for _ in range(5):
        with tempfile.TemporaryDirectory() as folder:
            photos.store._entries.clear()
            start = time.perf_counter()
            copy(files, Path(folder), lambda done, total: None)
            copied = time.perf_counter() - start
            photos.for_each(photos.list_photos(folder), photos.read)
            times.append((copied, time.perf_counter() - start))
            photos.flush()
    return [statistics.median(column) for column in zip(*times)]


def main(source):
    with tempfile.TemporaryDirectory() as temp:
        many, stack = Path(temp, 'fotos'), Path(temp, 'stack')
        many.mkdir()
        stack.mkdir()
        originals = photos.list_photos(source)
        for i in range(100):
            file = originals[i % len(originals)]
            shutil.copy2(file, many / f'{i}{file.suffix}')
        rng = np.random.default_rng(0)
        pages = [Image.fromarray(rng.integers(0, 256, (1000, 1000), np.uint8)) for _ in range(500)]
        pages[0].save(stack / 'stack.tif', save_all=True, append_images=pages[1:])
        for name, copy, folder in (("100 fotos, antes", before, many), ("100 fotos, agora", photo_import.copy_in, many),
                                   ("TIFF de 500 páginas", photo_import.copy_in, stack)):
            copied, ready = measure(copy, photos.list_photos(folder))
            print(f"{name}: {copied:.2f} s para copiar, {ready:.2f} s até tudo estar na memória")


if __name__ == '__main__':
    main(Path(sys.argv[1]))
