# Relatório

A área **Relatório** (Ctrl+3) monta um documento com os números do projeto. As páginas na tela são as mesmas do PDF.

## Uso

1. Clique em **Relatório**, no alto da janela. Ele começa com quatro blocos: amostra, resumo dos objetos, gráfico de tamanhos e como os números foram obtidos.
2. Em **Adicionar…**, escolha outros blocos. Arraste na lista para mudar a ordem. Um clique na página escolhe o bloco que está ali.
3. Nas opções do bloco, marque o que aparece e escolha as **casas decimais** e a **unidade** de cada medida.
4. Clique em **Exportar PDF** ou **Exportar Word**.

O PDF fica igual à tela. No Word, as tabelas e os textos podem ser editados, e as quebras de página podem mudar.

### Blocos

| Bloco | O que mostra |
|---|---|
| Texto | Um título e parágrafos escritos por você |
| Amostra | Fotos, pixel, tamanho e volume reconstruído |
| Medidas por foto | Alturas, espessuras, medidas com nome, funções e valores globais, com média e desvio padrão |
| Resultados e valores | Funções do projeto, como médias, e valores de uma foto só |
| Resumo dos objetos | Fração, intervalo de 95 %, quantidade e tamanhos de uma fase ou de todas |
| Lista de objetos | Os maiores objetos, com as colunas que você escolher |
| Gráfico | Objetos por tamanho, fração ao longo da profundidade ou um valor por foto |
| Foto | Uma foto, com barra de escala e, se você quiser, os objetos em cor |
| Vista 3D | O volume como está na área Volume |
| Como os números foram obtidos | Versão, alinhamento, tratamentos, escala, alturas, funções, limiares e como citar |

### Vistas 3D
- Na área Volume, deixe a vista como quer e use **Ferramentas > Pôr a vista do volume no relatório** (Ctrl+Shift+R).
- A vista é uma imagem. Se o projeto mudar, aparece um aviso, e **Atualizar** a refaz na mesma posição e com os mesmos cortes.

### Modelo
**Usar em projetos novos** guarda os blocos, as casas, as unidades e a página. O título, os textos e as vistas 3D não vão junto.

## De onde vêm os números

- **Nada é copiado.** O relatório guarda só as escolhas. Ao abrir a área, ele lê o projeto e mede de novo as fases que mudaram.
- **Cada resultado de objetos diz como foi medido:** limiar, número de fatias e menor tamanho. A confiança vai ao lado, com os mesmos critérios de `medicao-de-poros.md`.
- **O que falta aparece como aviso**, em laranja. O programa lista os avisos antes de exportar.
- **Casas automáticas** são cerca de 4 algarismos nas medidas e 3 nos objetos. Com casas escolhidas, os zeros ficam: 2,50.
- **A altura não tem média**, porque ela é uma posição. A espessura tem.
- O desvio padrão é o da amostra (divide por n - 1).

## Benchmark
`python benchmarks/benchmark_report.py PASTA`, mediana de 5 execuções no Linux, com as 10 fotos do Maraging e todos os blocos (3 páginas). Não inclui a medição dos objetos, que está em `medicao-de-poros.md`.

| Operação | Tempo |
|---|---|
| Refazer as páginas na tela | 0,03 s |
| Gravar o PDF (1,7 MB) | 0,35 s |
| Gravar o Word (1,6 MB) | 0,48 s |
| Refazer uma vista 3D | 0,42 s |
| Conferir se há algo a salvar | 0,5 ms |

## Limitações

- **Nada foi testado no Windows**, nem o arquivo do Word no Microsoft Word. Ele foi aberto no LibreOffice.
- O Word precisa de um pacote novo, `python-docx` (licença MIT): `pip install -r requirements.txt`. Sem ele, o resto do programa funciona, e o botão explica o que instalar.
- **Editar > Desfazer** não vale para o relatório.
- Uma tabela com muitas colunas fica apertada. Marque **Deitada** ou divida em dois blocos.
- A letra escolhida precisa existir no computador de quem abre o Word.

## Para o código

| Arquivo | Papel |
|---|---|
| `report.py` | Os blocos e o conteúdo deles, sem janela |
| `report_charts.py` | Gráficos e fotos, no tamanho de impressão |
| `report_writers.py` | Páginas, PDF e Word |
| `report_area.py` | A tela |

- Bloco novo: `KINDS`, `DEFAULTS` e `BUILDERS`, em `report.py`, e as opções em `ReportArea.fill_options`.
- O estado fica em `state['report']`, e as imagens das vistas, em `state['report_pictures']`, só no arquivo salvo.
- Testes: `tests/test_report.py`.
