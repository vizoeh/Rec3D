"""Duas janelas ao mesmo tempo: uma não pode apagar as fotos da outra."""
import subprocess
import sys
from pathlib import Path

import pytest

import workspace
from startup import startup

OTHER_WINDOW = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
Path.home = classmethod(lambda cls: Path(sys.argv[2]))
import workspace
from startup import startup
startup()
print('PRONTA', workspace.root().name, flush=True)
sys.stdin.read()
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    yield tmp_path
    workspace.release()


def open_window(home):
    process = subprocess.Popen(
        [sys.executable, '-c', OTHER_WINDOW, str(Path(workspace.__file__).parent), str(home)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    name = next(line for line in process.stdout if line.startswith('PRONTA')).split(maxsplit=1)[1].strip()
    return process, name


def test_abrir_de_novo_nao_apaga_o_trabalho_da_outra_janela(home):
    first, name = open_window(home)
    assert name == 'Rec3D'
    photo = home / 'Documents' / 'Rec3D' / 'image_stack' / '00.png'
    photo.write_bytes(b'trabalho')
    startup()
    assert workspace.root().name == 'janela 2' and (workspace.root() / 'image_stack').is_dir()
    assert photo.read_bytes() == b'trabalho'
    first.communicate()


def test_pasta_e_reaproveitada_depois_de_fechar_ou_travar(home):
    first, _ = open_window(home)
    second, name = open_window(home)
    assert name == 'janela 2'
    first.kill()                                    # Travou: a trava dela ficou no disco
    first.wait()
    second.communicate()
    photo = home / 'Documents' / 'Rec3D' / 'image_stack' / '00.png'
    photo.write_bytes(b'sobra')
    startup()
    assert workspace.root() == workspace.base() and not photo.exists()
    assert not (workspace.base() / 'janela 2').exists()
