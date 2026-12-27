# Abrir fotos e importar alturas

Correções de 27/12/2026, para os quatro erros achados em `testes-de-confiabilidade.md`.

| Problema | Antes | Agora |
|---|---|---|
| Fotos `1`, `2`, `10` | Entravam como 1, 10, 2 | Entram como 1, 2, 10, igual ao Explorador de Arquivos |
| TIFF de várias páginas | Só a primeira página, sem aviso | Cada página vira uma foto |
| Foto cortada ou danificada | A abertura falhava sem mensagem | Fica de fora, e o aviso diz o nome dela |
| CSV com `00.png,12,7` | A altura virava 12 | Vira 12,7 se o cabeçalho deixa claro. Se não deixa, nada é importado, e o programa explica o que mudar |

## Ordem das fotos
- **Projetos já salvos** abrem na ordem que tinham, com as mesmas alturas. Para trocar, use **Ordenar pelo nome** no menu da lista.
- Se a altura está no nome com casas decimais, como `0.5.png` e `0.25.png`, a ordem sai errada: 5 vem antes de 25. Use o mesmo número de casas: `0.50.png`.

## TIFF de várias páginas
- `stack.tif` vira `stack_p001.tif`, `stack_p002.tif` e assim por diante. O arquivo original não muda.
- Miniaturas guardadas dentro do arquivo são ignoradas.
- O programa avisa quando há páginas de outro tamanho, quando o Fiji gravou mais de 4 GB em um formato que não dá para ler inteiro, e quando há mais de um canal ou instante.
- Se uma página está danificada, o arquivo todo fica de fora. Sem ela, faltaria uma camada no meio.
- O tamanho do pixel e a distância entre fatias gravados pelo Fiji **não** são lidos. Defina a escala e o passo no programa.

## CSV de alturas
O arquivo só é ambíguo quando a vírgula separa as colunas **e** as casas decimais:

| Cabeçalho | Linha | Resultado |
|---|---|---|
| `Arquivo,Altura` | `00.png,12,7` | 12,7 |
| `Arquivo,Altura,Diagonal` | `00.png,12,7` | 12 (o 7 é a diagonal) |
| Nenhum | `00.png,12,7` | Não importa e explica |

Com `;` ou tabulação entre as colunas, nunca há dúvida.

## Benchmark
`python benchmarks/benchmark_import.py PASTA`, mediana de 5 execuções, no Linux. As 100 fotos são as do Maraging repetidas.

| Caso | Tempo até tudo estar na memória |
|---|---|
| 100 fotos, antes | 1,16 s |
| 100 fotos, agora | 2,62 s |
| TIFF de 500 páginas de 1000 x 1000 px | 1,92 s |

Abrir ficou mais lento, cerca de 0,015 s por foto. É o custo de ler cada foto por inteiro para saber se está boa.

## Para o código
- `photo_import.py` faz a cópia, sem interface. `photos.natural_key` é a ordem dos nomes.
- O projeto salvo tem `natural_order`. Sem ele, e sem uma ordem escolhida, vale a ordem alfabética antiga.
- Testes: `tests/test_photo_import.py`. Nada foi testado no Windows.
