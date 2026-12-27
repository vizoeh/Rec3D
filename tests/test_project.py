import json
import zipfile

import pytest

from project import ProjectError, load_project, save_project


@pytest.fixture
def folders(tmp_path):
    result = [tmp_path / 'image_stack', tmp_path / 'backup', tmp_path / 'uncropped', tmp_path / 'untreated']
    for folder in result:
        folder.mkdir()
        (folder / '00.png').write_bytes(folder.name.encode())
    return result


def test_ida_e_volta(tmp_path, folders):
    path = tmp_path / 'amostra ção.rec3d'
    save_project(path, {'escala': 'μm'}, *folders)
    for folder in folders:
        (folder / '00.png').write_bytes(b'outra')
        (folder / '01.png').write_bytes(b'sobra')
    assert load_project(path, *folders) == {'escala': 'μm'}
    for folder in folders:
        assert [f.name for f in folder.iterdir()] == ['00.png']
        assert (folder / '00.png').read_bytes() == folder.name.encode()


def break_file(path):
    path.write_bytes(path.read_bytes()[:-40])


def corrupt_photo(path):
    path.write_bytes(path.read_bytes().replace(b'image_stack', b'image_stacX'))


def newer_version(path):
    with zipfile.ZipFile(path, 'w') as package:
        package.writestr('project.json', json.dumps({'version': 99, 'state': {}}))


@pytest.mark.parametrize('damage', [break_file, corrupt_photo, newer_version])
def test_arquivo_ruim_nao_apaga_o_trabalho_atual(tmp_path, folders, damage):
    path = tmp_path / 'p.rec3d'
    save_project(path, {}, *folders)
    damage(path)
    with pytest.raises(ProjectError):
        load_project(path, *folders)
    assert (folders[0] / '00.png').read_bytes() == b'image_stack'


def test_falha_ao_salvar_mantem_o_projeto_anterior(tmp_path, folders):
    path = tmp_path / 'p.rec3d'
    save_project(path, {}, *folders)
    before = path.read_bytes()
    with pytest.raises(TypeError):
        save_project(path, {'invalido': object()}, *folders)
    assert path.read_bytes() == before
    assert not list(tmp_path.glob('*.tmp'))


def test_caminho_fora_da_pasta_e_ignorado(tmp_path, folders):
    path = tmp_path / 'p.rec3d'
    save_project(path, {}, *folders)
    with zipfile.ZipFile(path, 'a') as package:
        package.writestr('images/../../fora.png', b'x')
        package.writestr('images/..', b'x')
    load_project(path, *folders)
    assert not (tmp_path.parent / 'fora.png').exists() and not (tmp_path / 'fora.png').exists()
