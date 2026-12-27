# Medição de objetos, exportação e confiabilidade (dezembro de 2026)

Um objeto é tudo o que se separa do resto pelo tom de cinza: poros, trincas, partículas, inclusões, fibras, grãos, células. A medição é a mesma para todos. Os exemplos deste texto são de poros, que foram os primeiros.

## Como usar

**Ferramentas > Medir objetos…** (Ctrl+M) ou o botão **Medir objetos…** da área Volume, em **Voxels**. É preciso ter as fotos em escala de cinza, o tamanho do pixel, as alturas e a unidade delas. O que faltar aparece no alto do painel, para completar ali mesmo.

1. Escolha o que medir: o que é mais escuro que o limiar, o que é mais claro, ou o que está entre dois tons. O botão **Inverter** troca entre escuro e claro sem mexer nas fotos. O **Nome** aparece no resultado e nas tabelas.
2. Ajuste o **limiar**. A foto mostra em vermelho o que ele pega. É o mesmo limiar da área Volume. Se uma foto precisar de outro valor, veja [Limiar próprio de uma foto](#limiar-próprio-de-uma-foto).
3. Clique em **Medir**. Só o que está dentro dos cortes da área Volume entra na conta.
4. Clique em um objeto na foto para achá-lo na tabela, ou em uma linha da tabela para ir até ele.

### Várias fases
Uma **fase** é uma parte do material com a sua faixa de tons. **Nova fase** já começa na maior faixa que nenhuma outra usa.

- Cada fase tem nome, tons, menor tamanho, separação e objetos ignorados próprios. O que deixar de fora vale para todas.
- **Medir** mede a fase escolhida, e **Medir todas as fases** mede todas. A aba **Fases** as mostra lado a lado e diz quanto dos tons ficou sem fase ou em mais de uma.
- Uma faixa inclui os dois tons escritos: de 100 a 150 pega o 100 e o 150. Ela vale para todas as fotos. O limiar próprio de uma foto só muda as fases definidas pelo limiar.
- As indentações e o fundo são procurados pelo limiar se há uma fase escura. Sem ela, valem os tons abaixo de 45% da mediana da foto. Antes, uma medição do que é claro não tirava nada da conta.
- Projetos de antes das fases abrem com uma só, igual à que tinham.

Isto só funciona se cada fase tem o seu tom. Grãos do mesmo tom, separados por contornos finos, precisam que o contorno apareça inteiro na foto.

### Separar objetos encostados
Objetos que se tocam contam como um só. **Separar objetos encostados** os corta onde eles ficam estreitos:

- O corte acontece se o pescoço é mais estreito que a porcentagem escolhida da largura do menor dos dois objetos. O padrão é 70%.
- Na foto, os vizinhos ficam com cores diferentes. Confira se nenhum objeto foi partido e ajuste a porcentagem.
- A fração em volume não muda. Mudam a contagem e o tamanho de cada um.
- Uma parte menor que o menor tamanho, ou com menos de 5 px de largura, fica com a vizinha.

### Ligações e redes
A aba **Ligações** tem uma linha para cada par de objetos separados que se tocam:

| Medida | Definição |
|---|---|
| Largura do pescoço | A menor largura no caminho mais largo entre os dois, medida nas fotos |
| Área da ligação | Área da seção que separa os dois, somada como vetor para os degraus dos px não contarem a mais |
| Rede | Grupo de objetos que se tocam, com ou sem a separação |

O programa diz também se alguma rede atravessa a região medida de um lado ao outro em X, Y ou Z. Em poros, é o primeiro sinal de que um fluido poderia passar. Em Z, com poucas camadas, isso é fácil de acontecer e quer dizer pouco.

### Limiar próprio de uma foto
O limiar **geral** vale para todas as fotos. Para uma foto mais clara ou mais escura que as outras:

1. Vá até ela e marque **Só nesta foto**. O controle passa a mudar o limiar só dela, a partir do valor que estava em uso.
2. As outras fotos continuam no geral. O texto acima do controle diz sempre o que ele muda.
3. O painel lista as fotos com limiar próprio e o valor de cada uma. Clique em uma para ir até ela.
4. Desmarque **Só nesta foto** para ela voltar ao geral, ou use **Todas seguem o geral**. Se marcar de novo enquanto a janela está aberta, o valor próprio volta: serve para comparar os dois.

A medição, os voxels, as porcentagens da área Volume e a malha exportada usam o mesmo limiar para cada foto. O controle da área Volume é sempre o geral, e um aviso ali diz quantas fotos não o seguem. O histograma mostra os tons de todas as fotos, e a linha é o limiar geral.

O limiar próprio é guardado pelo nome da foto: acompanha a mudança de ordem, é salvo no projeto e sai ao abrir outra pasta. O teste de 10 tons varia cada foto em torno do limiar dela. A tabela de camadas traz o limiar de cada foto.

Limiar escolhido foto a foto é um ajuste a mais, feito a olho. Use só quando a foto pede (ataque ou iluminação diferentes) e registre o motivo.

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
| Direção na foto | Ângulo do eixo maior na foto, no sentido anti-horário: 0° na horizontal, 90° na vertical |
| Alongamento | Eixo maior dividido pelo médio. Perto de 1, não há uma direção principal, e os ângulos não querem dizer nada |
| Vizinhos e Rede | Quantos objetos ele toca, e em que grupo está |
| Situação | Inteiro, cortado pela borda do volume (o volume é um mínimo) ou em uma fatia só |

Não há área de superfície nem esfericidade: a superfície feita de degraus erra para mais, e com poucas camadas a correção não é confiável.

## Confiabilidade

**Porosidade.** A área é dividida em 16 blocos, cada um somando todas as camadas, e a diferença entre eles dá o intervalo de 95%. Camadas vizinhas cortam os mesmos poros. Contá-las como amostras independentes daria uma certeza que não existe.

O **intervalo de 95%** é a faixa onde o valor real deve estar, se o resto do material for como a região medida: medindo muitas regiões parecidas, cerca de 95 em cada 100 faixas feitas assim conteriam o valor real. Quanto mais estreita, mais certo é o número. Ele não inclui o erro de um limiar mal escolhido. Por isso, o programa mostra também quanto o resultado mudaria com o limiar 10 tons acima ou abaixo.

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
| Medir objetos > Exportar | Tabelas dos objetos, das camadas e do resumo, com as configurações usadas. Também das ligações e das fases, se houver | CSV. Em português, com vírgula decimal e `;`, para abrir direto no Excel |
| Medir objetos > Exportar | Mapa: cada px tem o número do objeto na tabela | TIFF de 16 bits (32 acima de 65.535 poros) |
| Medir objetos > Exportar | Malha 3D dos objetos | STL, PLY |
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
- Com limiar próprio de 60 só nessa foto, a área escura dela cai para 1,6% e a porosidade passa de 0,75% para 0,57% (0,20% a 0,94%), com 350 poros. O 60 foi escolhido a olho, só para o exemplo.

No H13, V0, grande (6 fotos), as 4 indentações foram reconhecidas.

## Conferência da separação

Duas esferas iguais, com os centros a 1,67 raio um do outro, em cinco direções. O pescoço verdadeiro é o círculo onde elas se cruzam.

| Raio | Pescoço verdadeiro | Largura medida | Diâmetro do círculo com a área medida |
|---|---|---|---|
| 15 px | 16,6 px | 16,0 a 17,4 px | 18,1 a 18,7 px |
| 30 px | 33,2 px | 32,3 a 34,4 px | 34,5 a 35,1 px |
| 45 px | 49,7 px | 49,0 a 51,0 px | 51,1 a 51,2 px |

A área da ligação erra 1 ou 2 px no diâmetro, sempre para mais: a seção medida fica entre dois px, e não no ponto mais estreito. Em pescoços de poucos px, isso é muito. Os volumes das duas esferas somam o volume de antes, sem diferença.

Um cilindro deitado e um inclinado, com ruído de 25 tons, continuam inteiros com 70%.

Falta conferir com fotos reais em que a separação seja conhecida. No Maraging, uma fase de tons claros junta grãos vizinhos em grandes manchas, e a separação as corta em lugares que não são contornos de grão: ali o tom não basta.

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

Separar os encostados, em outra máquina virtual, com as mesmas 10 fotos: medir leva 0,7 s e, com a separação, 1,8 s. No pior caso, em que quase toda a foto é uma fase só (24 milhões de px), leva 22 s. Com 100 fotos assim, pode faltar memória: recorte ou reduza as fotos.

Limiar por foto, medido em outra máquina virtual, no pior caso (todas as fotos com limiar próprio). Medir levava 5,75 s nela antes da mudança, com 100 fotos:

| Operação | 10 fotos, geral | 10 fotos, por foto | 100 fotos, geral | 100 fotos, por foto |
|---|---|---|---|---|
| Medir | 0,65 s | 0,64 s | 5,75 s | 5,72 s |
| Malha de voxels, 2 px | 0,02 s | 0,03 s | 0,14 s | 0,23 s |

Medir 100 fotos usa cerca de 0,8 GB além das fotos. Para repetir: `python benchmarks/benchmark_pores.py PASTA 90 10`.

## Arquivos

| Arquivo | Conteúdo |
|---|---|
| `pores.py` | Medição e confiabilidade, sem interface |
| `exporting.py` | TIFF, STL, PLY e CSV, sem interface |
| `splitting.py` | Separação dos objetos encostados e ligações, sem interface |
| `phases.py` | Fases guardadas no projeto e a medição de cada uma, sem interface |
| `pores_window.py` | Janela Medir objetos |
| `export_dialog.py` | Janela de exportação do volume, da malha e da imagem |

## Limitações

- Testado no Linux, com a janela real. Falta testar no Windows e abrir os arquivos no Fiji e no Excel.
- Só indentações de base quadrada (Vickers) são reconhecidas. Knoop, Brinell e outras: marque a região à mão.
- Uma indentação feita só na última foto não é reconhecida, porque precisa aparecer em duas.
- O menor tamanho é em px e não acompanha a redução das fotos: a 50%, um objeto tem um quarto dos px em cada foto. Nos testes de confiabilidade, com o valor de 20 px, reduzir a 50% apagou 21% dos poros de 10 px de diâmetro. Diminua o valor junto.
- O limiar próprio de cada foto é escolhido a olho: o programa não sugere um valor.
- Poros grandes com o miolo claro (fundo iluminado) são medidos só na parte escura.
