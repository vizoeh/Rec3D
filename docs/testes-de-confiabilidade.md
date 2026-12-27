# Testes de confiabilidade (dezembro de 2026)

O Rec3D foi testado com materiais de resultado conhecido: formas com volume dado por fórmula, uma tomografia pública do NIST com 420 poros de tamanho conhecido e microscopias públicas com gabarito. Versão testada: a pasta `Rec3D-teste` de 26/12/2026, 21:20 (horário de Brasília), ainda sem commit. Às 22:05, com o alinhamento manual e a lista de tratamentos já incluídos, os testes rápidos, o estudo do alinhamento e o dos tratamentos foram repetidos e deram o mesmo resultado; o código que mede não tinha mudado. Tudo rodou no Linux, não no Windows. Os testes de trincas, falta de fusão e seccionamento completo são da versão de 26/12, 23:10, com a aba Relatório; nela, os testes rápidos foram repetidos e passaram.

| Material | Origem |
|---|---|
| Formas exatas, trincas, falta de fusão, seccionamento completo, filtros e inclinação | **Simulado** por este projeto, com valor exato por fórmula ou por contagem fina |
| Tomografia do NIST e núcleos celulares | **Simulado** por outros grupos e público, com gabarito |
| Moedas | Foto **real** e pública, sem relação com seccionamento serial |
| Movimentos do alinhamento | Fotos **reais** de metalografia do laboratório, movidas por software |
| Comparação com o Fiji | Tomografia do NIST e seccionamento, **simulados**, e 10 fotos **reais** de Maraging do laboratório |

Nenhum teste usa uma amostra real de porosidade conhecida: ainda não há uma.

## Conclusão

**As contas estão certas. O que limita o resultado são as fotos e o preparo delas.** Com fotos perfeitas, o volume e a porosidade batem com o valor exato, e poro a poro com o scikit-image, um programa independente. Os erros aparecem quando o poro é pequeno na foto, quando há poucas fatias ou quando o material tem uma direção.

Para um artigo, estes são os limites que os testes sustentam:

| Para confiar em | É preciso |
|---|---|
| Volume de cada poro, com erro típico perto de 10% | Pelo menos 23 px de diâmetro na foto e 5 fatias |
| Volume de uma trinca | Pelo menos 3 px de abertura na foto |
| Contagem de trincas | Abertura maior que o passo entre fotos × cosseno do ângulo com a foto |
| Porosidade | Poros espalhados sem grandes grupos, e limiar no meio entre o tom do poro e o do metal |
| Inclinação de poros ou grãos | Uma referência que não seja a própria textura, porque o alinhamento pode apagá-la |
| Passos de polimento por Vickers | Passo de 3 μm ou mais, lendo as diagonais com erro de 1 px |

## O que funcionou

- **Volume exato.** Esfera, elipsoide, anel e cilindro inclinado, com 30 fotos em passos irregulares: erro máximo de 0,8% em **Média central** e de 2,0% nos outros dois modos de altura. Vale usar Média central. O cone, que termina em uma base plana, erra 6% nos três.
- **Tomografia do NIST, gabarito.** Porosidade de 0,9226%, contra 0,9227%. Os 380 poros de 5 px ou mais foram achados com volume exato. Os 40 de 1 e 3 px ficam abaixo do tamanho mínimo.
- **Tomografia do NIST, imagem simulada com ruído.** Sem as pontas da peça: 0,906%, contra 0,954%, e nenhum poro falso.
- **Alinhamento.** Em 7 fotos reais, giros até 15°, deslocamentos até 60% e ampliação de 1,6% foram recuperados com erro abaixo de 0,2 px. Nenhum encaixe errado foi aceito: movimentos maiores são recusados, e 26 de 26 pares de fotos sem nada em comum também. É o caso fácil: a mesma foto movida, com outra iluminação e ruído. Entre duas camadas de verdade, a textura muda, e o erro medido antes foi de cerca de 0,5 px.
- **Mudanças que não deveriam mudar nada.** Girar, espelhar, inverter tons, dividir uma camada em duas ou usar px menores dá o mesmo resultado.
- **Arquivos exportados.** STL e TIFF, lidos por fora do programa, têm o volume medido.
- **Indentações falsas.** Nenhuma em 200 amostras com poros arredondados. Com poros angulosos, veja abaixo.

![Formas com volume conhecido](imagens-confiabilidade/3-formas-exatas.png)

![Tomografia do NIST](imagens-confiabilidade/1-nist-poros.png)

## Seccionamento completo, simulado

Doze amostras de porosidade perto de 1,8%, com poros de gás, falta de fusão e trincas, passaram pelo processo inteiro: 15 fotos com passo médio de 2 μm e bem desigual, giros de até 3°, deslocamentos de até 50 px, luz e exposição diferentes em cada foto, desfoque, ruído e altura lida nas diagonais de duas indentações, com erro de 1 px. O programa corrigiu a luz, alinhou, excluiu as indentações e mediu, em Média central.

![Das fotos ao volume](imagens-confiabilidade/11-seccionamento.png)

Cada linha acrescenta uma dificuldade à anterior:

| Situação | Erro médio na porosidade | Faixa |
|---|---|---|
| Fotos perfeitas | 0,0% | -0,4% a +0,2% |
| + desfoque e ruído da câmera | -1,4% | -2,0% a -1,0% |
| + luz desigual, sem corrigir | -1,7% | -2,5% a -1,2% |
| + luz desigual, corrigida | -1,6% | -2,4% a -1,1% |
| + fotos tortas, alinhadas | -2,8% | -4,2% a -2,2% |
| + alturas lidas nas indentações | -2,9% | -4,4% a -2,1% |

O erro é relativo: -2,9% leva 1,82% a 1,76%. O valor real ficou dentro do intervalo de 95% nas 12 amostras, e as 12 foram alinhadas.

**O limiar é a escolha que mais pesa.** No processo completo, errá-lo em 20 tons para baixo leva o erro a -8,9%; 20 para cima, a +2,9%; 30 para baixo, a -12,2%.

![Erro em cada etapa](imagens-confiabilidade/12-seccionamento-erro.png)

O material é mais limpo que um real: não tem riscos, bordas arredondadas pelo polimento, manchas nem resina.

## Comparação com o Fiji

O Fiji é o programa livre mais usado para medir imagens em ciência. As mesmas fotos, com o mesmo limiar e o mesmo tamanho mínimo, foram medidas nos dois: ImageJ 1.54g, com o 3D Objects Counter 2.0.1.

| Fotos | Objetos no Rec3D | Objetos no Fiji | Voxels no Rec3D | Voxels no Fiji |
|---|---|---|---|---|
| Tomografia simulada do NIST, 240 fatias | 96 | 96 | 8 492 393 | 8 492 393 |
| Seccionamento simulado, 15 fotos | 154 | 154 | 1 275 951 | 1 275 951 |
| Maraging, 10 fotos reais | 54 | 54 | 120 176 | 120 176 |

- **Os 304 objetos têm o mesmo tamanho nos dois programas**, um a um, e a área escura de cada foto também é igual.
- **O centro é igual em 294.** Os outros 10 são objetos enormes, como o ar em volta da peça, e diferem em até 1 px. A causa é o Fiji somar as posições com 32 bits: a mesma soma, feita à parte, repete os números dele nos quatro maiores, e o scipy dá os do Rec3D.
- **Com passos desiguais, o Rec3D erra menos.** O Fiji aceita uma só espessura para a pilha inteira. Maior erro no volume em 6 sorteios de 30 fotos, com passos variando até 60%:

| Forma | Rec3D, em Média central | Fiji, com o passo médio |
|---|---|---|
| Esfera | 0,4% | 8,0% |
| Elipsoide inclinado | 0,6% | 10,1% |
| Anel (toro) | 0,4% | 7,1% |
| Cilindro inclinado | 0,6% | 10,9% |
| Cone | 5,5% | 15,9% |

![Rec3D e Fiji](imagens-confiabilidade/13-fiji.png)

Essa vantagem é contra o uso direto do Fiji: quem soma as áreas foto a foto em uma planilha, com a espessura de cada uma, chega à mesma conta do Rec3D. A comparação foi sem excluir as indentações. Concordar com o Fiji mostra que a contagem está certa, não que o limiar ou as fotos estejam.

## Trincas e falta de fusão, simuladas

**Trincas.** Discos ondulados de 120 px de diâmetro, 12 de cada tipo, com uma foto a cada 4 px de altura, desfoque e ruído. Volume medido, em relação ao real:

| Abertura na foto | Em pé (90°) | 60° | 30° | Deitada (0°) |
|---|---|---|---|---|
| 1 px | não achada | não achada | 59% | 99% |
| 2 px | 86% | 92% | 97% | 97% |
| 3 px | 96% | 97% | 97% | 98% |
| 4 px ou mais | 97% ou mais | 98% | 98% | 99% ou mais |

- **Trinca fina e em pé some.** Com 1 px de abertura, o desfoque a clareia, e ela não passa do limiar: nenhuma das 24 em pé ou a 60° foi achada.
- **Trinca inclinada se parte.** O volume total fica certo, mas uma trinca de 2 px a 30° foi contada como 11 objetos. Entre duas fotos ela anda mais do que a própria largura, e os cortes não se tocam. Para contar uma só, a abertura precisa ser maior que **passo × cosseno do ângulo** entre a trinca e a foto. Com passo de 4 px a 30°, isso dá 3,5 px: com 3 px ela se partiu em 3; com 4 px, ficou inteira.

![A mesma trinca com quatro aberturas](imagens-confiabilidade/8-trincas.png)

![Volume e número de objetos](imagens-confiabilidade/9-trincas-abertura.png)

**Falta de fusão.** Vazios achatados e ondulados, de contorno irregular e pontas finas, com até 16 px de espessura, 40 de cada tipo. Em 95% dos casos, o erro no volume foi de até:

| Fatias que cortam o vazio | Em pé (90°) | 45° | Deitada (0°) |
|---|---|---|---|
| 3 | 20% | 22% | 6% |
| 5 | 5% | 7% | 3% |
| 10 | 2% | 2% | 1% |
| 20 | 1% | 1% | menos de 1% |

A 45° e com só 3 fatias, 80% deles foram contados como mais de um objeto; com 5, 25%; com 10, nenhum. Os vazios simulados não têm pó solto dentro, que é comum nos reais.

![Falta de fusão com mais e mais fatias](imagens-confiabilidade/10-falta-de-fusao.png)

## O que não funcionou

### Limites da medição
1. **Poros pequenos são medidos menores do que são.** Na tomografia do NIST, com o limiar no meio dos tons:

   | Diâmetro na foto | 9 px | 11 px | 15 px | 23 px | 31 px | 41 px |
   |---|---|---|---|---|---|---|
   | Erro mediano no volume | -56% | -38% | -22% | -9% | -5% | -2% |

   O programa não avisa disso: os poros parecem inteiros e com muitas fatias.

   ![Erro por tamanho](imagens-confiabilidade/2-nist-erro-por-tamanho.png)

2. **A tabela de erro por fatias é otimista para poros irregulares.** Ela veio de esferas. Em 215 objetos irregulares, o erro foi cerca do dobro:

   | Fatias | 2 | 3 | 4 | 5 |
   |---|---|---|---|---|
   | O programa diz | 20% | 8% | 4% | 3% |
   | Objetos irregulares | 42% | 16% | 10% | 7% |

3. **O intervalo de 95% falha com poros em grandes grupos.** Em 400 amostras de cada material, ele conteve o valor real em 89% a 95% das vezes nos casos comuns, mas só em 78% com grupos grandes. Dessas amostras, 40% foram marcadas como confiáveis, e nelas o acerto foi de 69%.
4. **O alinhamento apaga a inclinação de um material todo inclinado.** Com tudo a 45° para o mesmo lado, como em grãos colunares, o resultado saiu reto (100% apagado, 5 de 5 amostras), mesmo com 4 indentações na foto. Um único poro inclinado entre outros sem direção foi preservado nas 3 amostras que o programa alinhou; nas outras 2, ele recusou fotos.

   ![Material inclinado antes e depois](imagens-confiabilidade/4-alinhamento-inclinacao.png)

5. **As pontas de uma tomografia viram poro.** No NIST, o borrão nas duas faces da peça elevou a porosidade de 0,92% para 1,37%. O programa marcou o resultado como não confiável. A solução é cortar as pontas antes de medir.
6. **Objetos encostados contam como um só.** Em células com 20 núcleos por volume, o programa contou 19 quando estavam separadas e 6 quando estavam encostadas. O volume total saiu 9% a 11% maior que o gabarito, com um limiar automático (Otsu) escolhido no teste.

   ![Núcleos separados e encostados](imagens-confiabilidade/6-celulas.png)

7. **Poros angulosos podem ser tomados por indentação.** Aconteceu em 8 de 100 amostras com poros de 4 a 7 lados. A porosidade caiu 0,6% em média e 10,6% no pior caso.
8. **Fundo desigual impede um limiar único.** Em uma foto real com 24 moedas, a contagem crua foi de 2 a 25 conforme o limiar. Com o fundo corrigido fora do programa, ficou em 24 ou 25 em quase toda a faixa útil. É um bom argumento para o filtro de iluminação.

   ![Moedas com e sem o fundo corrigido](imagens-confiabilidade/5-moedas.png)

### Tratamentos mudam a porosidade
Diferença para o valor real, em fotos com ruído e desfoque de 1 px. A primeira linha é a foto sem tratamento:

| Tratamento | Poros de 5 px | Poros de 10 px | Poros de 24 px |
|---|---|---|---|
| Nenhum | -23% | -6% | -1% |
| Mediana 3 | -38% | -9% | -2% |
| Mediana 5 | -72% | -19% | -3% |
| Mediana 9 | -99% | -50% | -9% |
| Equalizar | -21% | -7% | -2% |
| Reduzir a 50% | -30% | -8% | -1% |
| Reduzir a 25% | -55% | -14% | -3% |
| Alinhar, com ou sem ampliação de 1,6% | -23% | -6% | -1% |

![Efeito da mediana](imagens-confiabilidade/7-filtros.png)

- **Alinhar com ampliação não mudou a porosidade** neste teste. Desligar o zoom importa por outro motivo: decidir se uma diferença de tamanho entre fotos é real ou da câmera.
- **Reduzir apaga poros da contagem.** O tamanho mínimo fica em 20 px mesmo com a foto menor: a 25%, sumiram 85% dos poros de 10 px.

### Alturas por indentação Vickers
A conta (diagonal ÷ 7) está certa. O erro vem da leitura. Com 0,585 μm/px e 1 px de erro em cada diagonal, em 95% dos casos:

| Passo real | Erro em cada passo | Erro na altura total de 10 fotos |
|---|---|---|
| 0,4 μm | até 41% | até 5% |
| 1 μm | até 16% | até 2% |
| 3 μm | até 5% | até 1% |

O Maraging da bateria 4 tem passos médios perto de 0,4 μm, se as alturas estiverem mesmo em μm. A altura total dele merece confiança; cada passo, pouca.

### Erros do programa
**Os quatro foram corrigidos em 26/12/2026**, como descrito em `abrir-fotos.md`. Os testes que os reproduziam, em `tests/test_robustness.py`, continuam lá e agora passam.

| Problema | O que acontecia |
|---|---|
| Fotos `1.png`, `2.png`, `10.png` | Entravam como 1, 10, 2, sem aviso. Com passo uniforme, o volume saía errado |
| TIFF com várias páginas | Só a primeira era lida, sem aviso |
| Foto cortada pela metade | A abertura falhava sem mensagem na tela |
| CSV com `00.png,12,7` | A altura virava 12, sem aviso |

## Como repetir

```
python -m pytest tests/test_known_results.py tests/test_known_defects.py tests/test_robustness.py
python benchmarks/reliability_study.py
python benchmarks/defects_study.py
python benchmarks/sectioning_study.py
python benchmarks/fiji_comparison.py PASTA_DO_FIJI PASTA_NIST fiji.npz
python benchmarks/public_data_study.py PASTA nist
python benchmarks/public_data_study.py PASTA celulas
python benchmarks/reliability_figures.py PASTA_NIST PASTA_CELULAS docs/imagens-confiabilidade
```

- Os três arquivos de teste têm 78 casos, e todos passam.
- A comparação com outros programas usa `scikit-image` e `tifffile`. Sem eles, esses testes são pulados.
- O estudo do alinhamento usa as fotos da pasta indicada na variável `REC3D_FOTOS`. Foram 7 fotos: Maraging (baterias 3 e 4), H13, sílica e CuCrZr.
- O estudo do NIST precisa de 16 GB de memória.

## O que estes testes não provam

- O NIST e as células são **simulações** com gabarito, e a foto das moedas não é de seccionamento serial. Falta uma amostra real de porosidade conhecida, medida também por outro método, como Arquimedes.
- As trincas e a falta de fusão também são simuladas, com bordas nítidas e sem pó solto. As reais têm contraste pior.
- Nada foi testado no Windows.

## Fontes dos dados

- Fiji: J. Schindelin e outros, *Fiji: an open-source platform for biological-image analysis*, Nature Methods 9, 676-682, 2012, https://doi.org/10.1038/nmeth.2019.
- 3D Objects Counter: S. Bolte e F.P. Cordelières, *A guided tour into subcellular colocalization analysis in light microscopy*, Journal of Microscopy 224, 213-232, 2006, https://doi.org/10.1111/j.1365-2818.2006.01706.x.
- F.H. Kim, A.L. Pintar, J.-H.J. Scott e E.J. Garboczi, *Simulated X-ray computed tomography (XCT) and ground truth images of cylindrical sample with randomly distributed spherical pores*, NIST, 2023, https://doi.org/10.18434/mds2-2846. Licença: https://www.nist.gov/open/license.
- Conjunto BBBC024v1: D. Svoboda, M. Kozubek e S. Stejskal, *Generation of Digital Phantoms of Cell Nuclei and Simulation of Image Formation in 3D Image Cytometry*, Cytometry Part A 75A, 494-509, 2009. Broad Bioimage Benchmark Collection, https://bbbc.broadinstitute.org/BBBC024, licença CC BY 3.0.
- Foto das moedas: exemplo `coins` do scikit-image, https://scikit-image.org.
- As figuras do NIST e dos núcleos foram feitas a partir desses dados: recortadas, sobrepostas e coloridas por este projeto.
