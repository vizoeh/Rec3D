"""
Leitura e gravação das fotos.

As fotos de trabalho ficam na memória: um tratamento usa a versão que o anterior acabou de
gerar, sem reler o disco, e a gravação acontece em segundo plano. Quem lê o arquivo sem passar
por aqui (salvar o projeto, copiar) precisa chamar flush() antes.
"""
import re
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path

import cv2
import numpy as np

from i18n import tr

VALID_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
MEMORY_LIMIT = 1024 ** 3        # Bytes de fotos guardadas; acima disso, as mais antigas saem
WORKERS = 4                     # O OpenCV libera o Python enquanto lê, grava e trata

# Mantém 16 bits e 1 canal quando o arquivo tem; descarta a transparência
READ_FLAGS = cv2.IMREAD_ANYCOLOR | cv2.IMREAD_ANYDEPTH | cv2.IMREAD_IGNORE_ORIENTATION


_order = {}     # Nome da foto -> posição, quando a ordem escolhida não é a dos nomes


def natural_key(name):
    """Para ordenar nomes como o Explorador de Arquivos: os números pelo valor, 2 antes de 10."""
    parts = re.split(r'([0-9]+)', Path(name).stem.casefold())
    return [int(part) if i % 2 else part for i, part in enumerate(parts)], str(name)


def set_order(names):
    """Ordem das fotos em list_photos(), para todo o programa. Vazia: a dos nomes."""
    global _order
    _order = {name: i for i, name in enumerate(names)}


def list_photos(folder):
    """As fotos da pasta, na ordem escolhida. Uma que não está nela vai para o fim."""
    order, last = _order, len(_order)
    return sorted((f for f in Path(folder).iterdir() if f.suffix.lower() in VALID_EXTENSIONS),
                  key=lambda f: (order.get(f.name, last), natural_key(f.name)))


def bit_depth(peak):
    """Menor profundidade de bits usual que contém o valor. Câmeras de 12 bits salvam em 16."""
    return next(b for b in (8, 10, 12, 14, 16, 32, 64) if peak < 2 ** b)


def to_uint8(image, bits=None):
    """
    Converte para 8 bits com uma única escala para tudo o que está no array.

    bits: profundidade real das imagens de 10 a 16 bits; se omitida, é a menor que contém
        o maior valor. Para tratar fotos uma a uma, use a do stack (stack_bits).
    """
    if image.dtype == np.uint8:
        return image
    if image.dtype == bool:
        return image.astype(np.uint8) * 255
    if np.issubdtype(image.dtype, np.integer) and image.min() >= 0:
        bits = bits or bit_depth(image.max())
        return (image >> (bits - 8)).astype(np.uint8)
    # Ponto flutuante: usa a faixa de valores do próprio array
    low = image.min()
    return ((image - low) * (255 / max(image.max() - low, 1e-12))).round().astype(np.uint8)


def decode(path):
    """Lê o arquivo do disco. ValueError se o OpenCV não consegue."""
    # No Windows, cv2.imread não abre caminhos com acento; ler os bytes à parte resolve
    data = np.fromfile(str(path), np.uint8)
    image = cv2.imdecode(data, READ_FLAGS) if data.size else None
    if image is None:
        raise ValueError(tr("Não foi possível ler a imagem {name}", name=Path(path).name))
    return image


def _encode(path, image):
    """
    Grava sem perda. Uma foto .jpg mantém o nome, que a identifica nas alturas, no CSV e no
    projeto, mas passa a ter conteúdo PNG: regravar em JPG perderia qualidade a cada vez.
    Os programas identificam o formato pelo conteúdo.
    """
    suffix = Path(path).suffix.lower()
    done, data = cv2.imencode('.png' if suffix in {'.jpg', '.jpeg'} else suffix, image)
    if not done:
        raise OSError(tr("Não foi possível gravar a imagem {name}", name=Path(path).name))
    data.tofile(str(path))


def _disk_stamp(path):
    try:
        info = Path(path).stat()
        return info.st_size, info.st_mtime_ns
    except OSError:
        return None


class _Entry:
    """O que se sabe de um arquivo. image é None quando ela saiu da memória."""
    def __init__(self, image, revision, disk):
        self.image = image
        self.shape, self.dtype = image.shape, image.dtype
        self.revision = revision
        self.disk = disk        # Tamanho e data do arquivo; None enquanto falta gravar


class PhotoStore:
    def __init__(self, limit=MEMORY_LIMIT):
        self.limit = limit
        self._entries = OrderedDict()   # Da usada há mais tempo à mais recente
        self._changed = threading.Condition(threading.RLock())
        self._revisions = count(1)
        self._writing = set()           # Arquivos sendo gravados agora
        self._error = None
        self._pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix='fotos')

    def _valid(self, path):
        """O registro do arquivo, ou None se ele não existe ou outro programa mudou o arquivo."""
        entry = self._entries.get(str(path))
        if entry and entry.disk and entry.disk != _disk_stamp(path):
            del self._entries[str(path)]
            return None
        return entry

    def _trim(self):
        used = sum(e.image.nbytes for e in self._entries.values() if e.image is not None)
        for entry in self._entries.values():
            if used <= self.limit:
                break
            if entry.image is not None and entry.disk:
                used -= entry.image.nbytes
                entry.image = None
        return used

    def read(self, path):
        """A foto em BGR ou 1 canal, na profundidade de bits do arquivo. Não altere o array."""
        with self._changed:
            entry = self._valid(path)
            if entry and entry.image is not None:
                self._entries.move_to_end(str(path))
                return entry.image
        disk = _disk_stamp(path)
        image = decode(path)
        image.flags.writeable = False
        with self._changed:
            entry = self._valid(path)
            if entry is None:
                self._entries[str(path)] = _Entry(image, next(self._revisions), disk)
            elif entry.disk == disk:
                entry.image = image
            else:       # Outra versão foi gravada enquanto esta era lida
                return self.read(path)
            self._entries.move_to_end(str(path))
            self._trim()
        return image

    def write(self, path, image):
        """Troca a foto. Quem ler por aqui já recebe a nova; o arquivo é gravado em seguida."""
        image = np.ascontiguousarray(image)
        image.flags.writeable = False
        with self._changed:
            entry = _Entry(image, next(self._revisions), None)
            self._entries[str(path)] = entry
            self._entries.move_to_end(str(path))
            self._pool.submit(self._save, str(path), entry)
            # Fotos ainda não gravadas não podem sair da memória: espera a gravação alcançar
            while self._trim() > self.limit and self._pending():
                self._changed.wait()

    def _save(self, path, entry):
        with self._changed:
            self._changed.wait_for(lambda: path not in self._writing)
            if self._entries.get(path) is not entry:
                return      # Já há uma versão mais nova
            self._writing.add(path)
        disk = error = None
        try:
            _encode(path, entry.image)
            disk = _disk_stamp(path)
        except Exception as e:
            error = e
        with self._changed:
            self._writing.discard(path)
            if error:
                self._error = self._error or error
                if self._entries.get(path) is entry:
                    del self._entries[path]
            else:
                entry.disk = disk
            self._changed.notify_all()

    def _pending(self):
        return bool(self._writing) or any(e.disk is None for e in self._entries.values())

    def flush(self):
        """Espera os arquivos ficarem iguais às fotos da memória. Repassa o erro de uma gravação."""
        with self._changed:
            self._changed.wait_for(lambda: not self._pending())
        self.check()

    def check(self):
        """Repassa o erro de uma gravação em segundo plano, se houve algum, sem esperar."""
        with self._changed:
            error, self._error = self._error, None
        if error:
            raise OSError(str(error)) from error

    def info(self, path):
        """(shape, dtype) da foto, sem ler o arquivo se ele já foi lido."""
        with self._changed:
            entry = self._valid(path)
        if entry is None:
            image = self.read(path)
            return image.shape, image.dtype
        return entry.shape, entry.dtype

    def stamp(self, path):
        """Muda sempre que a foto muda. None se o arquivo não existe."""
        with self._changed:
            entry = self._valid(path)
            return [entry.revision] if entry else _disk_stamp(path)


store = PhotoStore()
read, write, flush, check, info, stamp = (
    store.read, store.write, store.flush, store.check, store.info, store.stamp)


def is_gray(path):
    return len(info(path)[0]) == 2


def stack_bits(files):
    """Profundidade de bits real do stack: a que contém o maior valor de todas as fotos."""
    if all(info(f)[1] == np.uint8 for f in files):
        return 8
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return bit_depth(max(pool.map(lambda f: int(read(f).max()), files)))


def for_each(files, task, progress=None):
    """Roda task(arquivo) em paralelo. progress: função(feitos, total). Devolve os resultados."""
    files = list(files)
    results = []
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for result in pool.map(task, files):
            results.append(result)
            if progress:
                progress(len(results), len(files))
    return results
