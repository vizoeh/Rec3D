# Medição de poros, exportação e confiabilidade (dezembro de 2026)

## Como usar

**Arquivo > Medir poros…** (Ctrl+M) ou o botão **Medir poros…** da área Volume, em **Voxels**. É preciso ter as fotos em escala de cinza, o tamanho do pixel, as alturas e a unidade delas. O que faltar aparece no alto do painel, para completar ali mesmo.

1. Escolha o que medir: o que é escuro (poros e trincas) ou o que é claro (partículas, inclusões claras). O botão **Inverter** troca entre os dois sem mexer nas fotos.
2. Ajuste o **limiar**. A foto mostra em vermelho o que ele pega. É o mesmo limiar da área Volume.
3. Clique em **Medir**. Só o que está dentro dos cortes da área Volume entra na conta.
4. Clique em um poro na foto para achá-lo na tabela, ou em uma linha da tabela para ir até ele.

### O que fica de fora
| Opção | O que faz |
|---|---|
| Indentações e barra de escala | Reconhece marcas quadradas que aparecem no mesmo lugar em duas fotos ou mais, e a etiqueta branca da barra |
| Fundo fora da amostra | Tira a mancha escura que cobre 80% de um lado da foto (resina) e o preto puro que o alinhamento deixa nas bordas |
| Marcar região na foto | Qualquer outra marca: arraste um retângulo |
| Ignorar os selecionados | Um objeto que não é poro, escolhido na tabela ou na foto |

A região de uma indentação sai da análise em **todas** as camadas, porque ela destruiu o que havia ali. Tudo o que sai é descontado também do volume analisado, para não baixar a porosidade. O azul na foto mostra o que saiu.

As regiões e os poros ignorados são salvos no projeto e continuam no lugar depois de recortar, alinhar ou reduzir as fotos.

## O que é medido

Cada foto vale por uma fatia com a espessura real da camada, sem arredondar e sem o exagero de Z. O volume de um poro é a soma de área × espessura. Px que se tocam por face, aresta ou quina, na mesma foto ou na seguinte, são do mesmo poro.

| Coluna | Definição |
|---|---|
| Diâmetro equivalente | Diâmetro da esfera de mesmo volume |
| Eixos maior, médio e menor | Do elipsoide com o mesmo volume e a mesma inércia |
| Inclinação | Ângulo do eixo maior com o plano das fotos: 0° deitado, 90° em pé |
| Situação | Inteiro, cortado pela borda do volume (o volume é um mínimo) ou em uma fatia só |

Não há área de superfície nem esfericidade: a superfície feita de degraus erra para mais, e com poucas camadas a correção não é confiável.

## Confiabilidade

**Porosidade.** A área é dividida em 16 blocos, cada um somando todas as camadas, e a diferença entre eles dá o intervalo de 95%. Camadas vizinhas cortam os mesmos poros. Contá-las como amostras independentes daria uma certeza que não existe. O programa mostra também quanto o resultado mudaria com o limiar 10 tons acima ou abaixo.

- Confiável: o intervalo e o teste do limiar variam até 20%, e as camadas somam mais altura que a largura típica de um poro.
- Não confiável: um dos dois passa de 50%.

**Volume de cada poro.** O erro depende de quantas fatias atravessam o poro. A tabela veio de uma simulação de 4 milhões de esferas cortadas ao acaso, e vale para qualquer elipsoide:

| Fatias | Erro em 95% dos casos |
|---|---|
| 1 | passa de 100%: sem estimativa |
| 2 | até 20% |
| 3 | até 8% |
| 4 | até 4% |
| 5 ou mais | até 3% |

Com espessuras irregulares, o número de fatias é a altura do poro dividida pela camada mais grossa que ele ocupa. Poros muito irregulares erram mais que isso.

O volume é confiável quando 80% dos poros estão inteiros e ocupam 3 fatias ou mais; a forma, quando ocupam 5 ou mais. Abaixo de 50%, não é confiável. Os limites de 20%, 50% e 80% são uma escolha do programa, não de uma norma.

## Exportação

| Onde | O quê | Formato |
|---|---|---|
| Medir poros > Exportar | Tabelas dos poros, das camadas e do resumo, com as configurações usadas | CSV. Em português, com vírgula decimal e `;`, para abrir direto no Excel |
| Medir poros > Exportar | Mapa: cada px tem o número do poro na tabela | TIFF de 16 bits (32 acima de 65.535 poros) |
| Medir poros > Exportar | Malha 3D dos poros | STL, PLY |
| Arquivo > Exportar volume, malha ou imagem | Volume em fatias de passo igual, ou uma página por foto com as espessuras em um CSV | TIFF, com o tamanho do voxel no formato do ImageJ e do Fiji |
| Arquivo > Exportar volume, malha ou imagem | Superfície do material acima do limiar | STL, PLY |
| Arquivo > Exportar volume, malha ou imagem | Vista 3D, até 8 vezes o tamanho da tela, com fundo transparente | PNG |

O TIFF só guarda um passo em Z. Por isso o volume é gravado em fatias iguais; com o passo da camada mais fina, que é a sugestão, nenhuma foto se perde. As malhas são fechadas, estão em unidades reais e têm a orientação da área Volume.

## Exemplo: Maraging, bateria 4

10 fotos alinhadas de 2048 x 1536 px, 0,585 µm/px, limiar 90, com as alturas de `maraging.csv` lidas como µm (**a confirmar**).

- As 3 indentações foram reconhecidas, e a resina, o preto do alinhamento e a barra saíram da conta.
- Porosidade de 0,75%, com intervalo de 0,29% a 1,2%. Poros: 661, dos quais 543 em uma fatia só.
- As camadas somam 3,7 µm, menos que a largura típica de um poro (4,5 µm). O programa marca os três resultados como não confiáveis: a amostra equivale a quase uma foto só.
- A sétima camada (06.png) tem 3,8% de área escura, contra 0,07% a 1,2% nas outras. Vale conferir o ataque ou a iluminação dela.

No H13, V0, grande (6 fotos), as 4 indentações foram reconhecidas.

## Benchmarks

Mediana de 3 execuções, com as fotos acima, em máquina virtual de 4 núcleos sem placa de vídeo. As 100 fotos são as 10 repetidas. Não havia versão anterior para comparar.

| Operação | 10 fotos | 100 fotos |
|---|---|---|
| Medir | 0,46 s | 4,3 s |
| Refazer o resumo ao ignorar um poro | 0,01 s | 0,05 s |
| Exportar o volume em TIFF | 0,03 s | 0,28 s |
| Exportar o mapa dos poros | 0,13 s | 1,4 s |
| Exportar a malha dos poros | 0,63 s | 1,8 s |
| Exportar a malha do material | 1,0 s | 1,3 s |

Medir 100 fotos usa cerca de 0,8 GB além das fotos. Para repetir: `python benchmarks/benchmark_pores.py PASTA 90 10`.

## Arquivos

| Arquivo | Conteúdo |
|---|---|
| `pores.py` | Medição e confiabilidade, sem interface |
| `exporting.py` | TIFF, STL, PLY e CSV, sem interface |
| `pores_window.py` | Janela Medir poros |
| `export_dialog.py` | Janela de exportação do volume, da malha e da imagem |

## Limitações

- Testado no Linux, com a janela real. Falta testar no Windows e abrir os arquivos no Fiji e no Excel.
- Só indentações de base quadrada (Vickers) são reconhecidas. Knoop, Brinell e outras: marque a região à mão.
- Uma indentação feita só na última foto não é reconhecida, porque precisa aparecer em duas.
- Um limiar único vale para todas as fotos. Se o brilho varia, use Equalizar antes.
- Poros grandes com o miolo claro (fundo iluminado) são medidos só na parte escura.
