"""Linguagem das funções, sem interface."""
import math
import re
import time
from pathlib import Path

import pytest

import function_library
from expressions import RESERVED, FormulaError, check_name, rename
from functions import CONSTANT, OWN, PROJECT, REFERENCE, Evaluator, Function, Measure, Registry, with_dependencies
from height_formulas import REMAINING, VICKERS_TEXT, is_vickers, upgrade


class Host:
    """Três fotos com d1 = 14, 7, 21 e NM só na 00."""
    pixel = (0.5, 0.5, 'μm')

    def __init__(self, photos=('00.png', '01.png', '1_1 (2).png'), **measures):
        self.photos = list(photos)
        self.values = {'d1': [14, 7, 21], 'NM': [50, None, None], **measures}
        self.units = {'d1': 'μm', 'NM': 'μm', 'lado': 'px', 'mm': 'mm', 'n': ''}
        self.typed_heights = [10, 8, 5]

    def names(self):
        return self.photos

    def measure(self, measure, photo, group):
        name = measure.name
        value = self.values[name][self.photos.index(photo)] if group == OWN else None
        return None if value is None else (float(value), self.units.get(name, 'μm'))

    def measure_pixels(self, name, photo, group):
        return None

    def height_unit(self):
        return 'μm'

    def heights_for(self, evaluator):
        return self.typed_heights

    def thicknesses_for(self, evaluator):
        return [2, 2.5, 3]


def evaluator(*functions, host=None, height=None):
    host = host or Host()
    return Evaluator(Registry(functions, [Measure(n, host.units.get(n, 'μm')) for n in host.values], height), host)


def value(text, index=0, host=None, **options):
    return evaluator(Function('f', text, **options), host=host).result('f', index)


@pytest.mark.parametrize('text, expected', [
    ('d1 / 7,5 * 7.5', 14), ('2 ^ 3 + d1', 22), ('-d1 + 20', 6), ('-2 ^ 2 + d1', 10), ('2 ^ 3 ^ 2', 512), ('2 ^ -1', 0.5),
    ('max(d1; 2,5; 20)', 20), ('average(d1; 5)', 9.5), ('median(1; 9; 2)', 2), ('std(1; 2; 3)', 1), ('min(3; 2)', 2),
    ('sum(1; 2; 3)', 6), ('count(1; 2; 3)', 3), ('sqrt(d1 + 2)', 4), ('tan(45)', 1), ('sin(30)', 0.5), ('cos(60)', 0.5),
    ('asin(1) + acos(1) + atan(1)', 135), ('pi', math.pi), ('exp(1)', math.e), ('ln(exp(2))', 2), ('log10(1000)', 3),
    ('abs(5 - d1)', 9), ('round(2,5)', 3), ('round(-2,5)', -3), ('round(2,345; 2)', 2.35), ('round(1,005; 2)', 1.01),
    ('1e3 + 1,5E-1', 1000.15), ('8 / 2 / 2', 2), ('d1 × 2 ÷ 4 − 1', 6),
    ('if(d1 > 10; 1; 2)', 1), ('if(d1 > 10 and not d1 = 14; 1; 2)', 2), ('if(d1 < 1 or d1 >= 14; 1; 2)', 1),
    ('if(0,1 + 0,2 = 0,3; 1; 2)', 1), ('if(d1 <> 14; 1/0; 2)', 2),
    ('media = (d1 + 6) / 2\n# comentário\nmedia / 5  # fim', 2), ('f = d1 / 14', 1), ('grande = d1 > 3\nif(grande; 1; 2)', 1),
    ('max(d1;\n  3;\n  99)', 99), ('d1 = d1 * 2\nd1 / 28', 1),
    ('next.d1', 7), ('next(2).d1', 21), ('01.d1', 7), ('[01].d1', 7), ('[01.png].d1', 7), ('[1_1 (2)].d1', 21),
    ('top.d1 + bot.d1', 35), ('average(all.d1)', 14), ('average(all.d1; 0)', 10.5), ('count(all.NM)', 1), ('sum(all.NM)', 50),
    ('px(d1)', 28), ('px(top.NM)', 100), ('px(d1 * 2)', 56), ('100 / px(00.NM)', 1), ('max(px(all.d1); 0)', 42),
    ('index', 0), ('height', 10), ('top.height - bot.height', 5), ('next.thickness', 2.5), ('pixel * 2', 1)])
def test_contas(text, expected):
    assert value(text)[0] == pytest.approx(expected)


def test_prefixos_seguem_a_lista_e_o_nome_segue_a_foto():
    host = Host(photos=('01.png', '00.png', '02.png'))
    assert value('prev.d1', 1, host)[0] == 14 and value('00.d1', 0, host)[0] == 7
    assert value('prev(2).d1', 2, host)[0] == 14


@pytest.mark.parametrize('text, index, message', [
    ('prev.d1', 0, 'Não há foto anterior'), ('next.d1', 2, 'Não há foto seguinte'), ('prev(2).d1', 1, '2 posições antes'),
    ('d9 + 1', 0, 'chamada d9'), ('NM', 1, 'Falta medir NM.'), ('prev.NM', 2, 'Falta medir NM na foto 01'),
    ('07.d1', 0, 'Não há foto chamada 07'), ('all.d1', 0, 'all só pode'), ('d1 + all.d1', 0, 'all só pode'),
    ('max(d1, 2)', 0, 'ponto e vírgula'), ('max(3,4)', 0, 'ponto e vírgula'), ('max(d1)', 0, 'all'), ('(d1', 0, 'incompleta'),
    ('d1 +', 0, 'incompleta'), ('d1 2', 0, '“2”'), ('d1)', 0, '“)”'), ('', 0, 'Escreva'), ('sqrt', 0, 'sqrt(…)'),
    ('sqrt(1; 2)', 0, 'quantos'), ('if(d1; 1; 2)', 0, 'comparação'), ('d1 > 2', 0, 'if'), ('(d1 > 2) + 1', 0, 'if'),
    ('1 / 0', 0, 'não tem resultado'), ('sqrt(-1)', 0, 'não tem resultado'), ('(-8) ^ 0,5', 0, 'não tem resultado'),
    ('9^9^9^9', 0, 'não tem resultado'), ('ln(0)', 0, 'não tem resultado'), ('1e999', 0, 'não tem resultado'),
    ('error("Confira d1")', 0, 'Confira d1'), ('"a"', 0, 'aspas'), ('error(d1)', 0, 'aspas'), ('prev + 1', 0, 'prev.d1'),
    ('prev(0).d1', 0, 'inteiro'), ('prev(1,5).d1', 0, 'inteiro'), ('prev.f2(d1)', 0, 'prefixo vai dentro'),
    ('d1 / 2\nd1 / 3', 0, 'última linha'), ('max = 2\nmax', 0, 'palavra do programa'), ('px(3)', 0, 'sem unidade'),
    ('std(all.NM)', 0, 'Faltam valores'), ('average(all.d1) $ 2', 0, 'Não entendi'), ('round(2; 1,5)', 0, 'inteiro'),
    ('zz(d1)', 0, 'chamada zz'), ('d1(2)', 0, 'não recebe'), ('f + 1', 0, 'circular: f > f'), ('index(1)', 0, 'não recebe'),
    ('2,5.d1', 0, '“.”'), ('1 < 2 < 3', 0, 'Não esperava')])
def test_erros_dizem_o_que_houve(text, index, message):
    with pytest.raises(FormulaError, match=None) as error:
        value(text, index)
    assert message in str(error.value)


@pytest.mark.parametrize('text', [
    '__import__("os").system("x")', 'd1.__class__', 'd1[0]', 'lambda: d1', '[d1 for d1 in (1; 2)]', 'd1 if d1 else 2', 'd1 % 2',
    'd1 // 2', '(' * 200 + 'd1' + ')' * 200, '-' * 500 + 'd1', 'not ' * 500 + 'd1', '2^' * 500 + '1', 'd1 + ' * 2000 + '1', 'd1\x00',
    "eval('1')", '{d1}', 'd1;d1', 'd1 := 3', '0x10', '1_000'])
def test_so_contas_sao_aceitas(text):
    with pytest.raises(FormulaError):
        value(text)


def test_funcao_que_demoraria_para_sempre_para():
    functions = [Function('g0', 'a + 1', arguments=('a',))]
    functions += [Function(f'g{i}', f'g{i - 1}(a) + g{i - 1}(a)', arguments=('a',)) for i in range(1, 35)]
    start = time.perf_counter()
    with pytest.raises(FormulaError, match='demais'):
        evaluator(*functions, Function('f', 'g34(1)')).result('f', 0)
    assert time.perf_counter() - start < 20
    chain = [Function('h0', 'd1')] + [Function(f'h{i}', f'h{i - 1} + 1') for i in range(1, 2000)]
    with pytest.raises(FormulaError):
        evaluator(*chain).result('h1999', 0)


def test_unidades():
    host = Host(mm=[1, 1, 1], lado=[3, 3, 3], n=[2, 2, 2])
    assert value('d1 / 14', host=host) == (1, 'μm') and value('d1 / d1', host=host) == (1, '')
    assert value('d1 * n + 1', host=host) == (29, 'μm') and value('sqrt(d1 * d1)', host=host) == (14, '')
    assert value('d1', host=host, unit='mm') == (pytest.approx(0.014), 'mm')
    assert value('index', host=host, unit='mm') == (0, 'mm')
    assert value('px(d1) + lado', host=host) == (31, 'px')
    for text in ('d1 + lado', 'd1 + mm', 'd1 / mm', 'max(d1; mm)', 'if(d1 > mm; 1; 2)'):
        with pytest.raises(FormulaError, match='mistura'):
            value(text, host=host)
    with pytest.raises(FormulaError, match='deveria estar em μm'):
        value('lado', host=host, unit='μm')


def test_sem_escala_px_e_pixel_avisam():
    host = Host()
    host.pixel = (1, 1, 'px')
    for text in ('px(d1)', 'pixel'):
        with pytest.raises(FormulaError, match='escala'):
            value(text, host=host)
    host.measure_pixels = lambda name, photo, group: (33.0)     # Medida feita sobre a foto
    assert value('px(d1)', host=host) == (33, 'px') and value('px(next(2).d1)', host=host) == (33, 'px')
    host.pixel = (1, 2, 'μm')
    with pytest.raises(FormulaError, match='X e Y'):
        value('pixel', host=host)


def test_funcoes_que_usam_funcoes():
    functions = [Function('vickers', '(a + b) / 14', arguments=('a', 'b')), Function('prof', 'vickers(d1; d1)'),
                 Function('removido', 'prev.prof - prof'), Function('soma', 'sum(all.removido)', PROJECT),
                 Function('maior', 'maximo(all.prof)', PROJECT), Function('maximo', 'max(x)', arguments=('x',)),
                 Function('passo', '0,5', CONSTANT, unit='μm'), Function('dobro', 'passo * 2', CONSTANT),
                 Function('nominal', 'index * dobro'), Function('inicio', 'top.prof', PROJECT)]
    e = evaluator(*functions)
    assert not e.registry.errors
    assert e.result('prof', 1) == (1, 'μm') and e.result('removido', 1) == (1, 'μm')
    assert e.result('soma') == (-1, 'μm') and e.partial == {'all.removido': (2, 3)}     # A primeira não tem anterior
    assert e.result('soma') == (-1, 'μm') and e.partial == {'all.removido': (2, 3)}     # Também na segunda vez
    assert e.result('maior') == (3, 'μm') and not e.partial
    assert e.result('nominal', 2) == (2, 'μm') and e.result('inicio') == (2, 'μm')
    with pytest.raises(FormulaError, match='foto anterior'):
        e.result('removido', 0)
    assert e.registry.own_measures('removido') == ['d1']


@pytest.mark.parametrize('functions, name, message', [
    ([Function('a', 'b'), Function('b', 'c'), Function('c', 'a')], 'a', 'a > b > c > a'),
    ([Function('a', 'prev.a + 1')], 'a', 'circular'),
    ([Function('a', 'height / 2')], 'a', 'a > height > a'), ([Function('a', 'thickness')], 'a', 'circular'),
    ([Function('p', 'd1', PROJECT)], 'p', 'Diga de qual foto vem d1'), ([Function('p', 'height', PROJECT)], 'p', 'top.height'),
    ([Function('p', 'prev.d1', PROJECT)], 'p', 'foto atual'), ([Function('p', 'q', PROJECT), Function('q', 'd1')], 'p', 'vem q'),
    ([Function('p', 'g(1)', PROJECT), Function('g', 'd1 + x', arguments=('x',))], 'p', 'foto atual'),
    ([Function('c', 'd1', CONSTANT)], 'c', 'constante só'), ([Function('c', '1', CONSTANT, ('x',))], 'c', 'não tem argumentos'),
    ([Function('g', 'x', arguments=('x',)), Function('a', 'g')], 'a', 'g(x)'),
    ([Function('g', 'x', arguments=('x',)), Function('a', 'g(1; 2)')], 'a', 'quantos'),
    ([Function('d1', '2')], 'd1', 'Já existe uma medida'), ([Function('g', '1', arguments=('x', 'x'))], 'g', 'mesmo nome'),
    ([Function('all', '1')], 'all', 'palavra do programa')])
def test_funcoes_recusadas(functions, name, message):
    e = evaluator(*functions, height='a')
    with pytest.raises(FormulaError) as error:
        e.result(name, 0)
    assert message in str(error.value)


def test_todas_as_fotos_deixa_de_fora_so_quem_nao_tem_valor():
    e = evaluator(Function('conferida', 'if(d1 > 20; error("Refazer"); d1)'), Function('media', 'average(all.conferida)', PROJECT),
                  Function('ruim', '1 / (index - 1)'), Function('m2', 'average(all.ruim)', PROJECT),
                  Function('nada', 'error("Vazia")'), Function('m3', 'average(all.nada)', PROJECT))
    assert e.result('media')[0] == 10.5 and e.partial == {'all.conferida': (2, 3)}
    with pytest.raises(FormulaError, match='não tem resultado'):    # Um erro na conta não some na média
        e.result('m2')
    with pytest.raises(FormulaError, match='Vazia'):
        e.result('m3')


def test_nomes():
    for name in ('', '1a', 'a b', 'a-b', 'prev', 'PI', 'average', 'if'):
        with pytest.raises(FormulaError):
            check_name(name)
    check_name('média_2')


def test_trocar_o_nome_so_muda_o_nome_de_fora():
    text = 'd = d1 # d1\nprev.d1 + d1x + d + max(d1; 2)'
    assert rename(text, (), 'd1', 'diag') == 'd = diag # d1\nprev.diag + d1x + d + max(diag; 2)'
    assert rename('a + d1', ('a',), 'a', 'z') == 'a + d1' and rename('d1 +', (), 'd1', 'z') == 'd1 +'


def test_toda_palavra_do_programa_esta_na_lista_da_janela():
    listed = {''.join(c for c in text.split('(')[0] if c.isalnum()) for _, items in REFERENCE for text, _ in items}
    assert listed - {'00'} == RESERVED - {'and', 'or', 'not'}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr('pathlib.Path.home', classmethod(lambda cls: tmp_path))
    return tmp_path


def test_biblioteca(home):
    assert function_library.load() == []
    functions = [Function('vickers', '(a + b) / 14', arguments=('a', 'b'), unit='μm', description='Profundidade: diagonal / 7'),
                 Function('NM', 'x = d1\n---\nx'), Function('nm', '1', CONSTANT), Function('con', '2', CONSTANT)]
    for function in functions:
        function_library.save(function)
    assert sorted(function_library.load(), key=lambda f: f.name) == sorted(functions, key=lambda f: f.name)
    files = [p.name for p in function_library.folder().iterdir()]
    assert len({name.lower() for name in files}) == 4 and 'con.txt' not in files
    assert (home / 'Documents' / 'Rec3D' / 'CustomFunctions' / 'vickers.txt').read_text(encoding='utf-8').startswith('name: vickers')
    function_library.save(Function('nm', '3', CONSTANT))
    assert len(function_library.load()) == 4
    function_library.delete('NM')
    assert {f.name for f in function_library.load()} == {'vickers', 'nm', 'con'}


def test_arquivo_com_erro_e_ignorado(home):
    function_library.save(Function('boa', '1', CONSTANT))
    for name, text in (('a', 'qualquer coisa'), ('b', 'name: all\n---\n1'), ('c', 'name: c\ntype: outro\n---\n1')):
        (function_library.folder() / f'{name}.txt').write_text(text, encoding='utf-8')
    (function_library.folder() / 'd.txt').write_bytes(b'\xff\xfe\x00')
    (function_library.folder() / 'e.txt').write_bytes('name: e\r\n---\r\nd1 / 2\r\n'.encode('utf-8-sig'))
    assert [f.name for f in function_library.load()] == ['boa', 'e'] and function_library.load()[1].text == 'd1 / 2'


def test_dependencias_da_biblioteca_vem_junto():
    library = [Function('a', 'b + c'), Function('b', 'd'), Function('d', '1'), Function('c', 'a'), Function('e', '1')]
    assert [f.name for f in with_dependencies('a', [Function('b', '2')], library)] == ['a', 'c']


def test_vickers_e_projetos_de_antes():
    assert is_vickers(Function('prof', '(d1+d2)/14')) and is_vickers(Function('prof', ' prof = ' + VICKERS_TEXT))
    assert not is_vickers(Function('prof', '(d1 + d2) / 15'))
    state = upgrade({'used': 'vickers', 'builtin': True, 'photos': {'00.png': {'values': {'d1': {'text': '7'}}, 'new': {}, 'switched': False}},
                     'saved': [{'name': 'Fórmula 1', 'text': 'max(largura, 2) * média(index; raiz(4)) + 1,5', 'kind': 'height'}]}, 'mm')
    assert state['height'] == 'prof' and state['kind'] == REMAINING
    assert state['functions'][0]['name'] == 'Fórmula_1'
    assert state['functions'][0]['text'] == 'max(largura; 2) * average(index_2; sqrt(4)) + 1,5'
    assert {m['name'] for m in state['measures']} == {'largura', 'index_2', 'd1', 'd2'} and state['measures'][0]['unit'] == 'mm'


def test_exemplos_da_documentacao():
    """Toda conta com resultado em docs/funcoes.md dá aquele resultado, e as outras são aceitas."""
    text = (Path(__file__).parent.parent / 'docs' / 'funcoes.md').read_text(encoding='utf-8')
    host = Host(d2=[14, 8, 20], altura_2=[1, 1, 1], largura=[1, 1, 1])
    others = [Function('prof', '(d1 + d2) / 14'), Function('passo', '0,5', CONSTANT), Function('removido', 'prev.height - height'),
              Function('vickers', '(a + b) / 14', arguments=('a', 'b'))]
    checked = 0
    for name, expression, result in re.findall(r'^\| `([^`]+)` \|.*\| `([^`]+)` \| (-?\d+(?:,\d+)?)…? \|$', text, re.MULTILINE):
        got = evaluator(Function('f', expression), *others, host=host).result('f', 0)[0]
        assert got == pytest.approx(float(result.replace(',', '.')), abs=1e-3), expression
        checked += 1
    assert checked >= 24
    examples = re.findall(r'^\| [^|]+ \| (Por foto|Do projeto) \| `([^`]+)` \|$', text, re.MULTILINE)
    assert len(examples) == 9
    for kind, expression in examples:
        kind = PROJECT if kind == 'Do projeto' else 'photo'
        evaluator(Function('f', expression, kind), *others, host=host).result('f', None if kind == PROJECT else 2)
    for word in RESERVED:
        assert f'`{word}' in text, word
