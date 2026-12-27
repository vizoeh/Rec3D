"""
Cópia das fotos do usuário para a pasta de trabalho. Os arquivos originais nunca são alterados.

Uma foto danificada fica de fora, e um TIFF de várias páginas vira uma foto por página, com o
nome do arquivo e o número da página: stack_p001.tif, stack_p002.tif... Não usa a interface.
"""
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, UnidentifiedImageError

import photos
from i18n import tr

_CHUNK = 16             # Páginas lidas de cada vez, para um stack grande não ocupar a memória toda
_SUBFILE_TYPE = 254     # Tag do TIFF; o primeiro bit marca uma cópia reduzida de outra página
_REDUCED = 1


@dataclass
class Result:
    damaged: list = field(default_factory=list)     # Nomes que ficaram de fora
    expanded: dict = field(default_factory=dict)    # Arquivo -> quantas fotos saíram dele
    notes: list = field(default_factory=list)       # Avisos sobre arquivos lidos só em parte


def is_readable(file):
    """False se o arquivo está danificado, foi cortado ou não é uma imagem, apesar da extensão."""
    try:
        try:
            with Image.open(file) as image:
                image.load()    # O OpenCV aceita um JPG cortado e completa com cinza; o Pillow acusa
            return True
        except (UnidentifiedImageError, Image.DecompressionBombError):
            photos.decode(file)     # O Pillow não lê RGB de 16 bits nem fotos enormes; o OpenCV, sim
            return True
    except Exception:       # O Pillow levanta erros de vários tipos, conforme onde está o dano
        return False


def _tiff_pages(file):
    """
    (páginas do stack, quantas ficaram de fora, descrição) de um TIFF.
    As cópias reduzidas que microscópios e editores guardam no arquivo não contam como páginas.
    """
    try:
        with Image.open(file) as image:
            description = str(image.tag_v2.get(270, ""))
            sizes = {}
            for i in range(getattr(image, 'n_frames', 1)):
                image.seek(i)
                if i == 0 or not image.tag_v2.get(_SUBFILE_TYPE, 0) & _REDUCED:
                    sizes[i] = image.size
    except UnidentifiedImageError:
        done, pages = cv2.imdecodemulti(np.fromfile(str(file), np.uint8), photos.READ_FLAGS)
        description, sizes = "", {i: page.shape[:2] for i, page in enumerate(pages if done else ())}
    pages = [i for i, size in sizes.items() if size == sizes[0]]
    return pages, len(sizes) - len(pages), description


def _notes(file, pages, other_sizes, description):
    if other_sizes:
        yield tr("{name}: {n} páginas de outro tamanho ficaram de fora", name=file.name, n=other_sizes)
    if not description.startswith('ImageJ='):
        return
    # O ImageJ e o Fiji descrevem o stack em linhas chave=valor
    said = {key: int(n) for key, n in re.findall(r'^(images|channels|frames)=(\d+)', description, re.M)}
    if said.get('images', 1) > len(pages) + other_sizes:
        yield tr("{name}: o arquivo diz ter {total} imagens, mas só {n} puderam ser lidas. "
                 "No Fiji, salve como sequência de imagens.", name=file.name, total=said['images'], n=len(pages))
    if len(pages) > 1 and max(said.get('channels', 1), said.get('frames', 1)) > 1:
        yield tr("{name}: há mais de um canal ou instante, e cada um virou uma camada. "
                 "Separe-os no Fiji antes de abrir.", name=file.name)


def _page_names(file, count, taken):
    """Um nome por página, diferente dos nomes das outras fotos da pasta."""
    digits, mark = max(3, len(str(count))), "_p"
    while True:
        names = [f"{file.stem}{mark}{n:0{digits}}.tif" for n in range(1, count + 1)]
        if taken.isdisjoint(name.casefold() for name in names):
            taken.update(name.casefold() for name in names)
            return names
        mark = "_" + mark


def _expand(file, pages, targets, progress):
    """Grava cada página em um arquivo de targets, com os tons e a profundidade de bits que tem."""
    # O arquivo é lido aos poucos: um de tomografia pode ter vários GB
    data = np.asarray(np.memmap(file, np.uint8, 'r'))
    targets, done = dict(zip(pages, targets)), 0
    for start in range(0, pages[-1] + 1, _CHUNK):
        stop = min(start + _CHUNK, pages[-1] + 1)
        read, images = cv2.imdecodemulti(data, photos.READ_FLAGS, range=(start, stop))
        if not read or len(images) != stop - start:
            raise ValueError(tr("Não foi possível ler a imagem {name}", name=file.name))
        for i in range(start, stop):
            if i in targets:
                photos.write(targets[i], images[i - start])
                done += 1
                progress(done)


def copy_in(files, target, progress):
    """Copia as fotos para target, que deve estar vazia. progress: função(feitas, total)."""
    files, target, result = list(files), Path(target), Result()
    single, stacks = [], []
    for file in files:
        try:
            pages, other_sizes, description = (_tiff_pages(file) if file.suffix.lower() in {'.tif', '.tiff'}
                                               else ([0], 0, ""))
        except Exception:       # Um TIFF cortado faz o Pillow levantar erros de vários tipos
            pages = []
        if not pages:
            result.damaged.append(file.name)
            continue
        result.notes += _notes(file, pages, other_sizes, description)
        if len(pages) > 1:
            stacks.append((file, pages))
        else:
            single.append(file)
    total = len(single) + sum(len(pages) for _, pages in stacks)

    def copy(file):
        if not is_readable(file):
            return False
        shutil.copy2(file, target / file.name)
        try:
            photos.read(target / file.name)     # Já fica na memória para a tela
        except (ValueError, cv2.error):
            (target / file.name).unlink()
            return False
        return True

    good = photos.for_each(single, copy, lambda done, _: progress(done, total))
    result.damaged += [file.name for file, ok in zip(single, good) if not ok]
    finished, taken = len(single), {file.name.casefold() for file in files}
    for file, pages in stacks:
        targets = [target / name for name in _page_names(file, len(pages), taken)]
        try:
            _expand(file, pages, targets, lambda done, before=finished: progress(before + done, total))
            result.expanded[file.name] = len(pages)
        except (OSError, ValueError, cv2.error):
            photos.flush()      # Uma página danificada invalida o arquivo: faltaria uma camada no meio
            for written in targets:
                written.unlink(missing_ok=True)
            result.damaged.append(file.name)
        finished += len(pages)
    photos.flush()              # A lista de fotos é a dos arquivos da pasta
    result.damaged.sort(key=photos.natural_key)
    return result
