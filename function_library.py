"""
Funções guardadas para todos os projetos, em Documentos/Rec3D/CustomFunctions.

Cada uma é um arquivo de texto, que pode ser copiado para outro computador:

    name: prof
    type: photo
    unit: μm
    arguments:
    description: Profundidade da indentação
    ---
    (d1 + d2) / 14
"""
import os
import re
import tempfile
from pathlib import Path

from expressions import FormulaError, check_name
from functions import Function

FIELDS = ('name', 'type', 'unit', 'arguments', 'description')
MAX_SIZE = 100_000
# Nomes que o Windows não aceita em arquivos
DEVICES = re.compile(r'(con|prn|aux|nul|com\d|lpt\d)', re.IGNORECASE)


def folder():
    return Path.home() / 'Documents' / 'Rec3D' / 'CustomFunctions'


def write(function):
    """O texto do arquivo."""
    values = {**function.as_dict(), 'arguments': '; '.join(function.arguments),
              'description': ' '.join(function.description.split())}
    return ''.join(f"{field}: {values[field]}".rstrip() + '\n' for field in FIELDS) + f"---\n{function.text}\n"


def read(text):
    """Função do texto de um arquivo. ValueError se não for uma."""
    head, line, body = text.replace('\r\n', '\n').partition('\n---\n')
    if not line:
        raise ValueError("falta a linha ---")
    values = {}
    for row in head.splitlines():
        key, _, value = row.partition(':')
        values[key.strip().lower()] = value.strip()
    if not values.get('name'):
        raise ValueError("falta o nome")
    check_name(values['name'])
    arguments = [a.strip() for a in values.get('arguments', '').split(';') if a.strip()]
    return Function.from_dict({**values, 'type': values.get('type') or 'photo', 'arguments': arguments,
                               'text': body.strip('\n')})


def _files():
    """[(arquivo, função)] em ordem alfabética. Um arquivo com erro é ignorado."""
    found = []
    for path in sorted(folder().glob('*.txt')):
        try:
            if path.stat().st_size > MAX_SIZE:
                raise ValueError("grande demais")
            found.append((path, read(path.read_text(encoding='utf-8-sig'))))    # O Bloco de Notas pode gravar o BOM
        except (OSError, ValueError, FormulaError) as error:
            print(f"Função ignorada, {path.name}: {error}")
    return found


def load():
    """As funções da biblioteca, uma por nome."""
    return list({function.name: function for _, function in _files()}.values())


def save(function):
    """Grava a função, no lugar da que tem o mesmo nome. OSError se não der."""
    target = next((path for path, saved in _files() if saved.name == function.name), None)
    folder().mkdir(parents=True, exist_ok=True)
    if target is None:
        stem = f"{function.name}_" if DEVICES.fullmatch(function.name) else function.name
        # No Windows, NM.txt e nm.txt são o mesmo arquivo
        taken = {path.stem.casefold() for path in folder().glob('*.txt')}
        names = (stem if n == 1 else f"{stem} ({n})" for n in range(1, len(taken) + 2))
        target = folder() / f"{next(name for name in names if name.casefold() not in taken)}.txt"
    handle, temp = tempfile.mkstemp(suffix='.tmp', dir=folder())
    try:
        with open(handle, 'w', encoding='utf-8') as file:
            file.write(write(function))
        os.replace(temp, target)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def delete(name):
    for path, function in _files():
        if function.name == name:
            path.unlink(missing_ok=True)
