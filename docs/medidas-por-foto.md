# Medidas por foto e alturas calculadas (dezembro de 2026)

O uso, com todas as funções, prefixos e operadores, está em [funcoes.md](funcoes.md). Aqui ficam as decisões e os detalhes do código.

## Avisos

O triângulo na lista de camadas aparece quando:
- a função da altura não tem resultado na foto, com o motivo;
- as duas diagonais de uma função `(d1 + d2) / 14` diferem mais de 5%;
- a distância até a foto anterior é mais de 5 vezes a distância mediana, o que costuma ser erro de digitação (só com 4 distâncias ou mais);
- a altura inverte o sentido das outras, ou o resultado não é positivo;
- a foto de uma troca de indentação foi apagada do projeto.

Os limites de 5% e de 5 vezes foram escolhidos para este programa, não vêm de uma norma. Estão no início de `height_formulas.py`.

O 14 do Vickers vem da geometria do penetrador de 136°: a profundidade é a diagonal média dividida por 2√2·tan 68° = 7,0006.

## Lista de medidas e valores

- A lista está em `measure_list.py`. Uma medida sem nome é uma linha em `ImagesArea.measurements`. Com nome, ela fica em `photo_values`. Os projetos já salvos não mudam de formato.
- `ImagesArea.measures` guarda a unidade e a descrição de cada nome. Um nome que nenhuma foto, função ou valor usa sai da lista ao ser apagado ou trocado.
- As linhas da tela só são refeitas quando mudam (`shown_rows`), para o campo em uso não perder o foco.
- Os valores estão em `values_tab.py` e em `ImagesArea.values`. No projeto, ficam em `functions.results`, que os projetos antigos não têm. Os primeiros valores guardavam `function` e `inputs` em vez de `text`, e `Value.from_dict` ainda os lê.

## Troca de indentação

Exemplo com 1 μm removido por foto:

| Foto | Antiga | Nova | Altura |
|---|---|---|---|
| 00 | 5 | | 5 |
| 01 | 4 | | 4 |
| 02 | 3 | 10 | 3 |
| 03 | | 9 | 2 |
| 04 | | 8 | 1 |

Sem a marcação, a foto 03 pareceria estar 6 μm acima da 02. Depois da troca, a altura deixa de ser igual à profundidade medida e pode ficar negativa. As espessuras não mudam com isso.

Se faltar a medida antiga ou a nova na foto da troca, as fotos seguintes ficam sem altura, com um aviso. O programa não adivinha quanto foi removido.

## Projetos e arquivos

- A medida feita na foto é guardada em px da foto original.
- Com a unidade das alturas por definir, o programa adota a do resultado da função. Ao voltar para Digitadas com alturas que já existiam, ela volta a ficar por definir.
- Ao voltar para Digitadas sem nenhuma altura digitada, os campos começam com as calculadas. Importar um CSV ou usar **Passo igual** também volta para Digitadas. As medidas ficam guardadas.
- Projetos com as fórmulas da primeira versão (26/12/2026) são convertidos ao abrir. Os mais antigos abrem com as alturas digitadas.
- Uma versão anterior do Rec3D abre os projetos novos, mas mostra só as alturas digitadas.

## Limitações

- As diagonais são marcadas à mão. O programa ainda não localiza a indentação sozinho.
- Não há estimativa de incerteza da altura.
- Se você mudar a ordem das fotos e depois apagar a da troca de indentação, o aviso pode aparecer na foto errada ou não aparecer.
- Testado no Linux, em português e inglês. Falta o teste no Windows.

## Código

| Arquivo | Conteúdo |
|---|---|
| `expressions.py` | Leitura do texto e contas. Lê o texto por conta própria e nunca o executa como código |
| `functions.py` | Medidas, funções, conferência de nomes e ciclos, resultado em cada foto |
| `function_library.py` | Arquivos de `Documentos/Rec3D/CustomFunctions` |
| `height_formulas.py` | Do resultado para a altura, troca de indentação, conversão dos projetos antigos |
| `formula_heights.py` | Parte da área Imagens |
| `formula_dialog.py`, `measure_dialog.py`, `values_table.py` | Janelas |

Para criar uma função pronta, ponha a conta em `FUNCTIONS` ou `GROUPS` (`expressions.py`), a descrição em `REFERENCE` (`functions.py`) e a linha em `funcoes.md`. Um teste confere se todas estão na lista da janela.

Um limite de 200.000 passos por resultado impede que uma função travada no projeto de outra pessoa trave o programa.

## Desempenho

Com 200 fotos, metade das medidas feita sobre a foto (container Linux de 4 núcleos, durante outra execução): 5 a 9 ms para calcular todas as alturas e 95 ms para a tabela inteira, com uma função que usa média e desvio padrão de todas as fotos.
