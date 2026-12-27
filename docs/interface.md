# Nova interface (dezembro de 2026)

A parte 1 trouxe a estrutura e o modo escuro. A [parte 2](#parte-2-sobreposição-exagero-de-z-e-volume) trouxe a sobreposição das camadas, o exagero de Z e o novo painel do Volume.

# Parte 1: estrutura

Versão de comparação: a de `docs/alinhamento-escala-projeto.md`, com as três telas.

## O que mudou

### Duas áreas e uma lista de camadas
- **Imagens** e **Volume**, no alto da janela. A tela "Dados de Profundidade" acabou: as alturas ficam em Imagens.
- A lista de camadas fica à esquerda nas duas áreas, com miniatura, altura e um triângulo de aviso quando há algo a conferir. Pare o mouse sobre a camada para ler o aviso.
- A barra ao lado da lista mostra a espessura de cada camada em proporção. Clicar nela seleciona a camada.
- O Volume se atualiza ao ser aberto e só recarrega o que mudou. Não há mais botão **Salvar** nas alturas.

### Foto grande
A roda do mouse troca de foto, Ctrl + roda dá zoom e o arraste move a foto. Com outra ferramenta ativa, mova com o botão direito ou o do meio. O zoom continua ao trocar de foto, para comparar a mesma região.

- **Medir:** arraste sobre a foto. Cada foto tem a sua lista de medidas, que é salva no projeto. A medida continua presa ao mesmo ponto da amostra depois de recortar, alinhar ou reduzir.
- **Escala:** localiza a barra e marca as pontas. Clique nas duas pontas para marcar de novo.
- **Recorte:** arraste para desenhar, puxe as bordas para ajustar e troque de foto para conferir nas outras antes de aplicar.
- O rodapé mostra a posição do mouse e o tom de cinza daquele ponto.

### Painel da direita
- **Todas as imagens:** tratamento, alinhamento, escala, passo igual entre alturas, o que cada foto representa e a unidade das alturas (era o Fator Z).
- **Imagem NN:** altura (Enter grava e passa para a próxima), medidas e o alinhamento daquela foto.

### Tela inicial e menu Arquivo
Novo projeto, abrir, exemplo e até 6 projetos recentes. CSV e GIF foram para o menu **Arquivo**. Novo projeto (Ctrl+N) pergunta antes de descartar algo que não foi salvo.

### Modo escuro
O botão no alto troca as cores, e o programa lembra a escolha. Mudam só os painéis e o fundo do 3D: as fotos e os tons de cinza são os mesmos. A escolha e os recentes ficam em `Documentos/Rec3D/preferences.json`.

## Comportamentos diferentes de antes

- **Crescente/Decrescente** saiu. A opção não era usada no cálculo: a espessura é a diferença entre as alturas, sem sinal. No lugar, há um aviso quando uma altura inverte o sentido das outras.
- **Foto sem altura:** antes contava como 0, o que criava uma camada enorme no meio do volume. Agora o volume usa um valor proporcional entre as vizinhas, e a foto fica com o aviso.
- **Cada foto vai:** o padrão é **Média central**, em que cada foto vale até a metade do caminho para as vizinhas. Projeto salvo mantém o modo que tinha. Veja [Média central como padrão](#média-central-como-padrão).
- **Outra pasta** começa sem as alturas e medidas da anterior, e em Média central. Abrir a mesma pasta de novo mantém as duas.
- **Foto danificada** na pasta é deixada de fora, com um aviso que diz o nome dela.
- **Restaurar** agora se chama **Desfazer redução**, e **Original**, **Voltar às originais**. Fazem o mesmo que antes.

Projetos `.rec3d` da versão anterior abrem normalmente, com as mesmas espessuras. Conferido com um projeto do Maraging gravado por ela.

## Benchmarks

Fotos do Maraging, bateria 4, de 2048 x 1536 px. Mediana de 5 execuções (3 com 100 fotos), em máquina virtual de 4 núcleos sem placa de vídeo. As 100 fotos são as 10 repetidas.

| Operação | Antes, 10 fotos | Agora, 10 fotos | Agora, 100 fotos |
|---|---|---|---|
| Abrir a pasta | 492 ms | 233 ms | 1,4 s |
| Atualizar a tela depois de um tratamento | 479 ms | 202 ms | 1,3 s |
| Abrir a tela das alturas | 478 ms | não existe mais | não existe mais |
| Mostrar outra foto | abria outra janela | 47 ms | 51 ms |
| Ir ao Volume depois de mudar as fotos | 679 ms | 625 ms | 5,2 s |
| Ir ao Volume sem mudanças | manual | 36 ms | 36 ms |
| Trocar claro e escuro | não existia | 105 ms | 143 ms |

Altura mínima da janela: era 869 px, agora 324 px. Ela cabe em telas de 1366 x 768. As miniaturas são lidas em paralelo; é daí que vem o ganho ao abrir a pasta.

Para repetir: `python benchmarks/benchmark_interface.py PASTA_DO_STACK`.

## Arquivos

| Arquivo | Conteúdo |
|---|---|
| `main.py` | Janela principal e área Volume |
| `images_area.py` | Área Imagens: painel, tratamento, alturas e medidas |
| `photo_view.py` | Foto com zoom, medição, barra e recorte |
| `layer_panel.py` | Lista de camadas e perfil de espessuras |
| `start_page.py` | Tela inicial |
| `theme.py` | Cores dos dois modos |
| `preferences.py` | Modo escuro e projetos recentes |
| `dialogs.py` | Janelas de GIF, alinhamento e escala em outra foto (vieram do `main.py`) |

## Limitações

- Testado no Linux, com a janela real. Falta testar no Windows.
- O tratamento ainda altera as cópias das fotos em sequência. As etapas que podem ser ligadas e desligadas são a parte 3.

# Parte 2: sobreposição, exagero de Z e Volume

Versão de comparação: a da parte 1 com a identidade visual e a etapa 1 das melhorias no código.

## Sobrepor a camada anterior
Em **Imagens**, o botão **Sobrepor anterior** desenha a camada anterior por cima da atual.

- **Transparência:** o controle vai da camada anterior até a atual. Se o alinhamento ficou bom, a estrutura não pula de lugar.
- **Diferença:** mostra só o que muda. Quanto mais escuro, mais iguais são as duas fotos naquele ponto.

A sobreposição só muda a tela. As fotos, as medidas e o tom de cinza do rodapé são os da camada atual.

## Exagero de Z separado da escala
Antes, o Fator Z e a escala de Z eram dois números soltos, e era preciso acertar um pelo outro para medir. Agora:

- **Unidade das alturas** (em Imagens): diz se as alturas digitadas estão em µm, nm, mm... Com ela e o tamanho do pixel, o programa sabe a proporção real.
- **Exagero de Z** (no Volume): quantas vezes a altura é desenhada maior que a real. **Real** desenha 1×. **Automático** escolhe um valor redondo (1, 2, 5, 10, 20...) que deixa o volume visível.
- O exagero em uso aparece no canto da vista 3D, inclusive em capturas de tela.
- O exagero só estica o desenho. As medidas usam o tamanho do pixel e as alturas reais, e não mudam com ele.
- Sem o tamanho do pixel ou a unidade das alturas, o canto mostra "Z sem proporção definida". A medida em Z sai na unidade das alturas, e a distância total só aparece quando é possível somar as duas direções.

## Volume mais enxuto
- **Fotos** e **Voxels** mostram só os controles de cada um. A interpolação aparece com as fotos; o limiar, o tamanho do voxel e o limite de faces, com os voxels.
- **Histograma:** mostra quantos pixels há em cada tom. Arraste a linha âmbar para mudar o limiar; as porcentagens acompanham na hora, e os voxels se refazem ao soltar.
- As porcentagens contam só o que está dentro dos cortes. Cada foto pesa pela sua espessura, então camadas grossas contam mais.
- **Cortes:** mostram a faixa em %. **Mostrar inteiro** volta tudo a 100%.
- **Medir no volume:** distância total e as partes em X, Y e Z. A reta aparece por cima do volume, mesmo quando passa por dentro.
- **Fotos coloridas:** os voxels precisam de tons de cinza. O painel avisa e oferece a conversão, sem sair do Volume.

## Projetos antigos
Um `.rec3d` da parte 1 abre com o mesmo desenho: o Fator Z e a escala de Z salvos viram a unidade das alturas e o exagero equivalente. O arquivo novo ainda guarda os dois campos antigos.

## Benchmarks da parte 2
Mesmas fotos do Maraging (10 de 2048 x 1536 px), mediana de 5 execuções, na mesma máquina virtual de 4 núcleos sem placa de vídeo.

| Operação | Antes | Agora |
|---|---|---|
| Mudar a altura do desenho (Fator Z ou exagero) | 67 ms | 46 ms |
| Ir ao Volume depois de mudar as fotos | 636 ms | 669 ms |
| Ir ao Volume sem mudanças | 36 ms | 55 ms |
| Mostrar outra foto | 53 ms | 53 ms |
| Mostrar outra foto, com a anterior por cima | não existia | 38 ms |
| Calcular o histograma | não existia | 12 ms |
| Arrastar o limiar (porcentagens) | não existia | 0,3 ms |

Diferenças de poucos ms entre linhas estão dentro da variação da medição. Ir ao Volume ficou cerca de 20 ms mais lento. A largura mínima da janela passou de 1063 para 1211 px, por causa do botão de sobreposição. Ela ainda cabe em telas de 1366 x 768.

## Arquivos da parte 2

| Arquivo | Conteúdo |
|---|---|
| `scale.py` | Escala real, exagero de Z e cálculo das medidas |
| `histogram.py` | Histograma com o limiar arrastável |
| `panel.py` | Peças comuns dos painéis de Imagens e Volume |

`depth_processing.sampling()` escolhe quantos px internos o volume tem por unidade de altura (cerca de 600 px no total), no lugar do Fator Z.

## Limitações da parte 2
- Testado no Linux, com a janela real. Falta testar no Windows.
- Se o exagero passa muito do real, os ângulos vistos no 3D não são os da amostra. Por isso o valor fica sempre escrito na vista.
- Os textos novos ainda não estão no arquivo de inglês.
- O tratamento em etapas que podem ser ligadas e desligadas é a parte 3.

# Recorte ajustável e botões Medir (26 de dezembro de 2026)

Versão de comparação: a da parte 2, com PySide6 e o inglês.

## Recorte
- **Ajustar:** abra **Recorte** de novo. A foto inteira volta à tela, com o recorte atual marcado. Puxe as bordas para dentro ou para fora e clique em **Recortar todas**.
- **Desfazer recorte**, em Tratamento, volta à foto inteira. O cinza, a equalização, o alinhamento e os outros tratamentos ficam. **Foto inteira**, na barra do Recorte, faz o mesmo ao aplicar.
- O recorte da área comum, no alinhamento, também pode ser ajustado ou desfeito.
- As medidas, as regiões dos poros e as alturas continuam no lugar.
- **Desfazer redução** volta ao recorte que existia antes dela.

Enquanto há um recorte, os tratamentos são feitos nas fotos inteiras, que ficam em `uncropped/`, e a parte recortada sai delas. A equalização mede só a parte recortada: a barra ou a resina que você cortou não entram na conta. No alinhamento, as bordas são preenchidas com o que estava fora do recorte, quando há.

## Medir
| Onde | O que acontecia | Agora |
|---|---|---|
| Medir objetos | Sem o cinza, a escala da foto, as alturas ou a unidade delas, o clique não mudava nada na tela | Um aviso diz o que falta, e o alto do painel tem os campos para completar ali mesmo |
| Volume | Só o botão direito do mouse marcava os pontos | Qualquer um dos dois marca. Arrastar continua girando e aproximando. O botão fica marcado enquanto espera os cliques |
| Foto | Só arrastando | Arrastando ou com dois cliques. Esc desiste |

Se as fotos mudam de tamanho, o volume é enquadrado de novo e a medida feita nele é apagada, porque os pontos valiam para o tamanho anterior.

## Benchmarks
Maraging, 10 fotos de 2048 x 1536 px em cinza, recorte de 1500 x 1200 px. Mediana de 5 execuções, em máquina virtual de 4 núcleos.

| Operação | Antes | Agora |
|---|---|---|
| Recortar | 105 ms | 213 ms |
| Aumentar o recorte | não existia | 135 ms |
| Desfazer o recorte | não existia | 165 ms |
| Inverter cores, com recorte | 94 ms | 146 ms |
| Desfoque, com recorte | 100 ms | 94 ms |
| Equalizar, com recorte | 95 ms | 155 ms |
| Tamanho do projeto salvo, com recorte | 7,8 MB | 21,1 MB |

Guardar as fotos inteiras custa tempo e espaço, mas só enquanto há um recorte.

## Limitações
- Projetos e recortes feitos antes desta versão não têm a parte cortada. Nesses, só **Voltar às originais** traz a foto inteira, e descarta o tratamento.
- Testado no Linux, em português e inglês. Falta testar no Windows.

# Barra de escala arrastável (26 de dezembro de 2026)

Em **Escala**, e na janela **Outra foto…**, a barra marcada tem uma alça em cada ponta.

- Arraste uma **ponta** para mover só ela, ou a **linha** para mover a barra inteira sem mudar o comprimento.
- Perto da horizontal, a ponta encaixa na altura da outra.
- Aproxime com Ctrl + roda do mouse para acertar o px. Clicar longe da barra ainda marca as duas pontas de novo.

**Erro corrigido:** com a etiqueta quase encostada na borda escura da foto, a barra localizada sozinha ia até a borda. Nas fotos 04, 05 e 06 do Maraging, bateria 4, ela dava 177 a 178 px; agora dá 172 a 173, como nas outras. Uma escala lida dessas fotos antes da correção deixou o pixel cerca de 3% menor que o real: vale ler de novo.

| Operação | Antes | Agora |
|---|---|---|
| Localizar a barra, por foto de 2048 x 1536 px | 11 ms | 10 ms |

Limitação: testado no Linux. Falta testar no Windows.

# Seis ajustes de uso (26 de dezembro de 2026)

## Medir no volume, com os dois pontos no mesmo plano

Sem o tamanho do pixel ou a unidade das alturas, X, Y e Z não podem ser somados, e a reta mostrava só a distância em Z: 0 para dois pontos na mesma foto. Agora:

- No mesmo plano, a reta e **Distância** mostram o valor em X e Y, em px ou na unidade da escala.
- Em planos diferentes e sem as unidades, a reta diz "no plano XY" e o painel separa **No plano XY** de **Em Z**.
- Com as unidades definidas, nada muda: a distância é a soma dos três eixos.

## Cursor de mão

Botões, listas, caixas, controles deslizantes e menus mostram a mão. Um botão desativado mostra a seta. O histograma, a foto e as ferramentas continuam com os cursores deles. Está em `pointer.py`; `PanelMixin._button` já aplica, e uma janela nova é tratada quando recebe o foco.

## Menu Preferências

Reúne **Modo escuro** e **Idioma / Language**. Os dois botões da direita saíram. Hoje fica na barra de menus.

## Roda do mouse na área Imagens

A roda sobre a foto troca de foto. O zoom passou para **Ctrl + roda**. Com uma ponta da medida já marcada, a roda não troca, para a medida não se perder (Esc desiste dela). Nas janelas com uma foto só, como Outra foto…, a roda continua no zoom, e no volume 3D também.

## Inverter os voxels

**Inverter: ver a parte escura**, no modo Voxels, mostra o que é mais escuro que o limiar. As fotos não mudam: o cálculo usa uma cópia do volume com os tons invertidos (255 - tom) e o limiar equivalente (256 - limiar), então o resultado é exatamente `tom < limiar`. A ferramenta Medir e a exportação da malha seguem o que está na tela, e a escolha é salva no projeto. "Acima" e "Abaixo do limiar" não trocam de lugar.

Na janela Medir objetos, o botão **Inverter** troca entre medir o escuro e o claro. Ela tem a sua própria escolha, porque o normal é ver o material e medir os poros.

## Menu do botão direito

Na lista de camadas ou sobre a foto grande, um clique direito abre:

- **Trocar com a anterior** e **Trocar com a seguinte** (Alt + ↑ e Alt + ↓, com a lista em foco), **Mover para o início**, **Mover para o fim** e **Voltar à ordem dos nomes**.
- **Apagar do projeto…** (Del, com a lista em foco), que pede confirmação.

A altura, as medidas e o alinhamento são guardados por nome e acompanham a foto. Se a altura dela não combina com o lugar novo, aparece o aviso de sempre. A ordem vale para o volume, o alinhamento, o GIF e as exportações, e é salva no projeto; os arquivos não são renomeados.

Apagar tira a foto só do projeto. O arquivo na pasta de origem continua lá, e **Desfazer** (Ctrl+Z) a traz de volta com a altura e as medidas. **Voltar às originais** também, mas descarta o tratamento das outras.

Para o código: a ordem é `ImagesArea.order` (vazia: a dos nomes), usada por `photos.list_photos`. Mudanças passam por `move_photo` e `delete_photo`. Os dicionários por nome podem ter fotos apagadas: percorra `names()`.

## Benchmarks

10 fotos de 2048 × 1536 px (Maraging, bateria 4), container Linux sem GPU, mediana de 3 a 5 execuções.

| Operação | Tempo |
|---|---|
| Inverter os tons do volume, uma vez por carga das fotos | 2 a 6 ms |
| Malha dos voxels, normal | 27 a 34 ms |
| Malha dos voxels, invertida | 31 a 35 ms |
| Trocar de foto com a roda | 28 a 34 ms |
| Mover uma foto de lugar | 230 a 250 ms |
| Apagar uma foto | 246 a 284 ms |
| Pôr o cursor de mão na janela toda | 0,7 ms |

As operações de `benchmark_interface.py` ficaram iguais às de antes, dentro da variação entre execuções: 56,1 e 55,6 ms para abrir a pasta; 18,5 e 19,2 ms para trocar de foto; 113,4 e 113,8 ms para ir ao Volume com fotos mudadas; 187,5 e 212,4 ms para trocar claro e escuro.

## Limitações

- Invertido, tudo o que é escuro aparece: também a borda fora da amostra, as indentações e a barra de escala. Um recorte tira as bordas. A janela Medir objetos já sabe excluir essas partes.
- Enquanto a inversão é usada, o volume ocupa o dobro da memória.
- Testado no Linux, não no Windows.

# Barra de menus (26 de dezembro de 2026)

Fica no topo da janela, separada da linha com **Imagens** e **Volume**. Os botões continuam onde estavam: o menu é um segundo caminho, com o atalho escrito ao lado.

| Menu | O que tem |
|---|---|
| Arquivo | Novo, abrir, salvar, importar, exportar, tela inicial e sair |
| Editar | Desfazer e Refazer |
| Exibir | Trocar de área, ajustar à tela, 100%, sobrepor a imagem anterior, voxels, inverter os voxels, vistas do volume, mostrar inteiro |
| Ferramentas | Medir distância, ler a escala, recorte, mover, alinhar, medir objetos, nova medida, funções, tabela |
| Preferências | Modo escuro e idioma |
| Ajuda | Guia das funções (F1), como medir objetos, atalhos e Sobre |

- **Medir distância** (Ctrl+D) mede na foto ou no volume, conforme a área aberta. As outras ferramentas de foto levam antes à área Imagens.
- **Vista do volume:** a de topo mostra a primeira foto na mesma posição da área Imagens. Frente é o lado de baixo da foto. O exagero de Z e os cortes não mudam.
- **Medir objetos** saiu de Arquivo e foi para Ferramentas, com o mesmo Ctrl+M.
- **Atalhos do teclado e do mouse** (Ctrl+/) lista todos. A parte dos menus é montada a partir deles.
- A documentação aberta pelo programa são os arquivos `funcoes.md` e `medicao-de-poros.md` desta pasta, com índice e busca.
- **Sobre** tem versão, autor, licença e a citação, em texto e em BibTeX.

## Para o código

- `menus.py`: cada item é um `Item(texto, ação, atalho, available, checked)`. `available` diz se ele pode ser usado agora e é conferido também quando vem pelo atalho.
- `help_window.py`: janelas da Ajuda. `VERSION`, `AUTHOR` e `REPOSITORY` estão no início.
- O .exe precisa incluir a pasta `docs`. Sem ela, a Ajuda avisa que a documentação não veio junto.

## Benchmark

`benchmark_interface.py`, 10 fotos do Maraging, antes e depois, na mesma máquina: abrir a pasta, 92,6 e 91,5 ms; trocar de foto, 27,2 e 28,1 ms; ir ao Volume com fotos mudadas, 139,2 e 133,9 ms; trocar claro e escuro, 340,3 e 355,1 ms. A diferença está dentro da variação entre execuções. A menor altura possível da janela passou de 342 para 368 px.

## Limitações

- O texto da documentação só existe em português. Os menus e as janelas estão nos dois idiomas.
- Testado no Linux, não no Windows.

# Desfazer e Refazer (26 de dezembro de 2026)

**Editar > Desfazer** (Ctrl+Z) e **Refazer** (Ctrl+Y). O menu diz qual mudança vai ser desfeita, e a foto em que ela foi feita aparece na tela.

| Entra | Não entra |
|---|---|
| Inverter, equalizar, desfoque, redução, recorte, alinhamento, Voltar às originais | Escala de cinza |
| Apagar foto e mudar a ordem | Câmera, zoom, cortes, limiar, exagero de Z e modo de ver |
| Alturas, medidas, funções, unidade e modo das alturas | Configurações da janela Medir objetos |
| Escala da foto | Arquivos exportados e a biblioteca de funções |

- **Escala de cinza:** nada a desfaz, só **Voltar às originais**. Um passo anterior à conversão volta com as fotos em cinza.
- **Campos de texto:** Ctrl+Z desfaz primeiro o que está sendo digitado no campo. Sem nada ali, desfaz a última mudança do programa.
- São guardados até 50 passos e 2 GB de fotos em disco. Os mais antigos saem primeiro.
- A história não vai no arquivo do projeto: abrir outro trabalho ou fechar o programa a apaga. Trocar o idioma a mantém.
- Sem espaço em disco, o tratamento é feito assim mesmo e o rodapé avisa que ele não pode ser desfeito.

## Para o código

`undo.py`. O estado (`MainWindow.editable_state`) é comparado a cada 300 ms e em volta de cada `ImagesArea.work()`: uma mudança nova entra sozinha, desde que esteja em `ImagesArea.get_editable_state()`. As fotos só são copiadas para `Documentos/Rec3D/history` antes de um tratamento, e fotos iguais em dois passos ocupam o espaço de uma. Tratamento novo: use `work()` ou `treat()` e dê um nome a ele em `LABELS`. Campo de texto criado depois da janela pronta: `share_undo(campo)`.

## Benchmark

Fotos de 2048 × 1536 px em cinza, container Linux de 4 núcleos, mediana de 3 a 5 execuções.

| Operação | 10 fotos | 40 fotos |
|---|---|---|
| Inverter cores, antes e depois desta mudança | 165 e 140 ms | 342 e 324 ms |
| Desfoque, antes e depois | 156 e 131 ms | 296 e 321 ms |
| Procurar mudanças | 0,1 ms | 0,2 ms |
| Desfazer uma altura | 61 ms | 131 ms |
| Desfazer inverter cores | 170 ms | 541 ms |
| Refazer inverter cores | 200 ms | 555 ms |

Guardar as fotos não deixou os tratamentos mais lentos além da variação entre execuções. O tempo pode ser maior em um HD ou com a pasta Documentos sincronizada com a nuvem, o que não foi medido.

# Escala primeiro e interpolação cúbica corrigida (26 de dezembro de 2026)

- **Escala** é a primeira seção de **Todas as imagens**, antes de Tratamento (onde fica Desfazer recorte) e de Alinhamento. Na barra acima da foto e no menu Ferramentas, vem antes de Medir e de Recorte.
- No Volume, o título "Entre as camadas" agora é **Interpolação**.

## Interpolação cúbica

A cúbica antiga era uma spline comum e tinha dois defeitos:

- **Nas pontas:** acima do centro da primeira foto e abaixo do centro da última, ela continuava a curva sem nenhuma foto para segurá-la. O topo e a base ficavam com faixas brancas e pretas.
- **Entre as fotos:** passava do tom das duas vizinhas, o que criava partes claras ou escuras que não existem em nenhuma foto.

A nova é a cúbica monótona (PCHIP). O tom fica sempre entre os das duas fotos vizinhas, e nas pontas vale a própria foto. Ela também não tem a mudança brusca da linear na altura de cada foto, por isso passou a ser a recomendada. Projetos salvos com a cúbica abrem com a nova.

A interpolação só muda o desenho das laterais. Voxels, porosidade e medidas não a usam. Nenhuma delas cria informação: entre duas fotos muito distantes, a lateral continua sendo uma estimativa.

## Benchmark

Corte lateral de 600 linhas por 1536 px, 10 fotos coloridas do Maraging, container Linux. "Fora da faixa" é a parte dos pixels com tom fora do intervalo das duas fotos vizinhas; entre parênteses, o maior erro, em tons de 0 a 255.

| Espessuras | Medida | Cúbica antiga | Cúbica nova | Linear |
|---|---|---|---|---|
| Iguais | Fora da faixa entre as fotos | 23,0% (38) | 0% | 0% |
| Iguais | Fora da faixa nas pontas | 82,6% (159) | 0% | 0% |
| Irregulares (4 a 60) | Fora da faixa entre as fotos | 30,5% (75) | 0% | 0% |
| Irregulares (4 a 60) | Fora da faixa nas pontas | 85,7% (172) | 0% | 0% |
| Irregulares (4 a 60) | Tempo | 48 ms | 39 ms | 30 ms |

As espessuras irregulares foram escolhidas para o teste, não são as do Maraging. Testado no Linux, não no Windows.

# Média central como padrão (26 de dezembro de 2026)

**Cada foto vai** diz que parte da altura cada foto representa. Projetos novos começam em **Média central**: cada foto vale até a metade do caminho para as vizinhas. Antes era **Até a seguinte**.

- **Projetos salvos não mudam.** Eles abrem com o modo em que foram gravados.
- **Outra pasta** é um projeto novo e volta para Média central. A mesma pasta de novo mantém o modo escolhido.
- **A altura total muda.** Em Média central, ela vai da primeira à última foto. Nos outros dois modos, uma das pontas ganha uma camada inteira a mais. Com as alturas do Maraging (12,7 a 9,5), o total é 3,2 em Média central e 3,7 em Até a seguinte.
- Não compare o volume de dois projetos feitos em modos diferentes. O relatório diz o modo usado.

Maior erro no volume de formas com volume conhecido, em passos irregulares, 24 sorteios por forma (`benchmarks/reliability_study.py`, função `shapes`):

| Forma | 12 fotos, Até a seguinte | 12 fotos, Média central | 30 fotos, Até a seguinte | 30 fotos, Média central |
|---|---|---|---|---|
| Esfera | 6,5% | 3,5% | 1,1% | 0,4% |
| Elipsoide inclinado | 8,3% | 6,2% | 1,6% | 0,6% |
| Anel | 5,9% | 3,3% | 2,0% | 0,5% |
| Cilindro inclinado | 11,7% | 6,5% | 1,3% | 0,8% |
| Cone | 26,9% | 22,2% | 6,6% | 6,2% |

Com passos iguais, os três modos dão o mesmo erro.
