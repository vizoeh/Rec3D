# Alinhamento, escala e projeto (dezembro de 2026)

Versão de comparação: commit `7df6809`.

## Como usar

### Alinhar Imagens
Na área **Imagens**, clique em **Alinhar automaticamente**. O programa calcula tudo sem mexer nas fotos e mostra uma prévia com cada foto sobre a anterior: cinza quando coincidem, vermelho ou ciano quando não. Nada é gravado antes de clicar em **Aplicar**.

- **Recortar a área comum** vem marcado. Sem o recorte, as bordas vazias ficam pretas e contam como área escura na porcentagem do modo voxel.
- **Conferir:** menos de 30 regiões coincidiram com as fotos vizinhas. Olhe a prévia antes de aplicar.
- **Não encaixou:** a foto fica na posição original (só é recortada junto com as outras).
- Para desfazer, use **Voltar às originais**, que recarrega a pasta e também descarta os filtros.

### Escala
O programa procura a barra gravada na foto e marca as pontas. Confira, digite o valor escrito nela e aplique. Se a barra não for localizada, clique nas duas pontas. Se ela foi cortada das imagens, use **Outra foto…** com uma foto da mesma ampliação e no tamanho original.

A escala vale para X e Y e é corrigida sozinha ao reduzir as imagens, em **Desfazer redução** e em **Voltar às originais**. A de Z depende das profundidades: se elas estão na mesma unidade, é 1 dividido pelo Fator Z.

### Projeto
No menu **Arquivo**, **Salvar projeto** (Ctrl+S), **Salvar como…** (Ctrl+Shift+S) e **Abrir projeto** (Ctrl+O) usam um arquivo `.rec3d`, com as fotos atuais, o backup do downsampling, as profundidades e suas opções, a escala, os cortes, a interpolação, o modo voxel e a câmera. É um ZIP comum: trocando a extensão para `.zip`, dá para abrir sem o Rec3D.

O programa pergunta se deve salvar ao fechar ou abrir outro projeto com mudanças pendentes. As fotos originais não vão no arquivo: o botão **Voltar às originais** só funciona se a pasta de origem ainda existir. As medidas feitas nas fotos são salvas; as feitas no volume 3D, não.

## Como o alinhamento funciona (`alignment.py`)

1. **Preparação.** Brilho e sombras são removidos. A etiqueta da escala e a resina na borda são ignoradas.
2. **Busca.** Cada foto é comparada com as 3 anteriores em todos os deslocamentos com pelo menos 35% de sobreposição e em rotações de até 15°.
3. **Ajuste fino.** A foto é dividida em blocos, e cada um é encaixado com precisão menor que 1 px. Blocos que discordam da maioria são descartados.
4. **Ajuste conjunto.** As posições de todas as fotos são calculadas juntas, para o erro não se acumular.

O modelo tem deslocamento, rotação e ampliação. Ele não corrige distorções locais.

## Precisão

As indentações Vickers serviram só para **conferir**: depois de alinhar, o centro de cada uma deveria ficar no mesmo lugar em todas as fotos. O valor é a distância até a posição mediana.

| Stack | Fotos alinhadas | Mediana | Máximo |
|---|---|---|---|
| Maraging, bateria 4 | 10 de 10 | 0,56 px | 1,25 px |
| Maraging, bateria 4, com as indentações escondidas do cálculo | 10 de 10 | 0,47 px | 1,20 px |
| Maraging, bateria 4, alinhamento antigo (pasta `Aligned`) | 10 de 10 | 0,79 px | 17,11 px |
| Maraging, bateria 3 | 4 de 4 | 1,61 px | 15,52 px |
| Sílica, bateria 2 | 5 de 6 | 2,30 px | 5,56 px |

- **H13 (`grande` e `pequeno`):** 7 de 7 em cada, conferidas só pela sobreposição. As indentações borradas não permitiram a medida.
- **Foto 01 do Maraging, bateria 4:** a distância entre indentações é 1,6% menor nela que nas outras (661 px contra 672 px). O alinhamento corrige essa diferença; no antigo, ela sobrou e gerou os 17 px.
- **Maraging, bateria 3:** o erro de 15 px está na foto 00. A textura muda toda entre 00 e 01, e as indentações diminuem muito. O programa a marca como **Conferir**.
- **Sílica:** a foto 2_0 tem outra ampliação e aparece como **Não encaixou**. A superfície é quase lisa, então aqui o alinhamento depende das indentações: sem elas, só 2 das 6 fotos se encaixam.

## Benchmarks

Mediana de 3 execuções, em máquina virtual de 4 núcleos sem placa de vídeo. Não há tempo anterior para comparar, porque as funções são novas.

| Operação | Maraging, 10 fotos de 2048 x 1536 | H13, 7 fotos de 2048 x 1536 | Maraging recortado, 10 de 390 x 836 |
|---|---|---|---|
| Calcular o alinhamento | 6,34 s | 4,36 s | 3,97 s |
| Gravar o alinhamento | 0,49 s | 0,36 s | 0,08 s |
| Salvar o projeto | 0,03 s | 0,03 s | 0,01 s |
| Abrir o projeto (só as fotos) | 0,01 s | 0,02 s | 0,003 s |

Filtros em imagens já convertidas para cinza (Maraging, 10 fotos de 2048 x 1536, mediana de 5 execuções): trabalhar com 1 canal em vez de 3 também os deixou mais rápidos.

| Operação | Antes | Depois |
|---|---|---|
| Downsampling 50% | 0,19 s | 0,12 s |
| Desfoque 3 px | 0,42 s | 0,21 s |
| Equalização | 0,53 s | 0,23 s |

O tempo do alinhamento cresce em proporção ao número de fotos. Para repetir: `python benchmarks/benchmark.py --stack PASTA_DO_STACK`.

## Outras mudanças

- A primeira visualização do volume começava com a câmera dentro dele, e a tela parecia vazia. Agora ela enquadra o volume.
- **Original** apagava as fotos atuais se a pasta de origem não existisse mais. Agora avisa e não altera nada.
- Downsampling, desfoque, equalização e **Restaurar** não desfazem mais a escala de cinza (devolviam 3 canais e bloqueavam o modo voxel). A equalização de imagens cinza ajusta a média e o contraste do próprio cinza. Só **Original** traz as cores de volta, porque recarrega a pasta.
- Os campos de escala aceitam 5 casas decimais, em vez de 3.

## Limitações

- Rotações acima de 15° e fotos com ampliações muito diferentes não são alinhadas.
- Não há ajuste manual para as fotos que não encaixam.
