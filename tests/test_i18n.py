"""Arquivos de idioma: completos, com os mesmos campos e sem derrubar o programa se tiverem erro."""
import json
from pathlib import Path

import pytest

import i18n


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    yield
    monkeypatch.undo()
    i18n.use('pt')


@pytest.fixture
def custom(tmp_path):
    """Grava um idioma na pasta do usuário."""
    folder = tmp_path / 'Documents' / 'Rec3D' / 'idiomas'
    folder.mkdir(parents=True)

    def write(code, content):
        text = content if isinstance(content, str) else json.dumps(content)
        (folder / f'{code}.json').write_text(text, encoding='utf-8')
    return write


@pytest.mark.parametrize('path', sorted(i18n.FOLDER.glob('*.json')), ids=lambda p: p.stem)
def test_arquivo_tem_os_textos_do_codigo(path):
    missing, wrong, unused = i18n.problems(path, i18n.source_texts())
    assert not wrong and not unused, 'rode: python i18n.py atualizar'
    if path.stem == 'en':       # É o que aparece onde falta outra tradução
        assert not missing


def test_texto_sem_traducao_usa_ingles_e_depois_portugues(custom):
    custom('en', {'name': 'English', 'decimal': '.', 'texts': {'um': 'one', 'dois': 'two'}})
    custom('es', {'name': 'Español', 'decimal': ',', 'texts': {'um': 'uno', 'dois': ''}})
    i18n.use('es')
    assert [i18n.tr(t) for t in ('um', 'dois', 'três')] == ['uno', 'two', 'três']
    assert i18n.decimal() == ','


def test_campos(custom):
    custom('xx', {'name': 'X', 'texts': {'{n} fotos': 'photos: {n}', '{n} erros': '{m} errors'}})
    i18n.use('xx')
    assert i18n.tr('{n} fotos', n=3) == 'photos: 3'
    assert i18n.tr('{n} erros', n=3) == '3 erros'       # Campo errado na tradução
    assert i18n.tr('“{text}” inválido', text='a') == '“a” inválido'     # {text} não colide com o argumento
    assert i18n.tr('100% de {algo}') == '100% de {algo}'


def test_arquivo_com_erro_nao_atrapalha(custom):
    custom('aa', '{ sem fim')
    custom('bb', [1, 2])
    custom('cc', {'name': 'C', 'texts': {'um': 5}})
    assert not {'aa', 'bb'} & set(i18n.languages())
    i18n.use('aa')
    assert i18n.current() == 'pt'
    i18n.use('cc')
    assert i18n.tr('um') == 'um'


def test_idioma_ao_abrir():
    assert i18n.choose('pt', 'en_US') == 'pt'
    assert i18n.choose(None, 'pt_BR') == 'pt'
    assert i18n.choose(None, 'en_GB') == 'en'
    assert i18n.choose('removido', 'ja_JP') == 'en'


def test_f_string_e_recusada(tmp_path):
    (tmp_path / 'a.py').write_text('tr(f"{n} fotos")', encoding='utf-8')
    with pytest.raises(ValueError):
        i18n.source_texts(tmp_path)
