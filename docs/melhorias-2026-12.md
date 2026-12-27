# Correções e desempenho (dezembro de 2026)

Aplica todas as sugestões do estudo de código, incluindo a troca do PyQt5 pelo PySide6.

## Antes de usar

- Instale as versões novas: `pip install -r requirements.txt`. Elas agora estão fixadas, para o programa se comportar igual em qualquer computador.
- O PyQt5 não é mais usado. Se quiser, remova com `pip uninstall PyQt5`; se ele ficar, não atrapalha.
- `voxel.py` não é mais usado e pode ser apagado.
- Ao gerar o `.exe`, inclua `voxel_mesh.dll` e a pasta `assets`.

## Erros corrigidos

| Problema | Agora |
|---|---|
| Abrir o programa duas vezes apagava as fotos de trabalho da primeira janela | Cada janela tem a própria pasta. A segunda usa `Documentos/Rec3D/janela 2`, que some quando deixa de ser usada |
| A espessura de cada camada era arredondada para px inteiro. Com o antigo Fator Z em 1, todas as camadas do Maraging ficavam com 1 px | A espessura é exata, na tela, nos voxels e nas medidas |
| Fotos de 12 bits ficavam quase pretas depois de um tratamento | A profundidade real é reconhecida, e a mesma conversão vale para todas as fotos |
| Clicar duas vezes em **Medir Distância** dava erro | Não dá mais (corrigido junto com a parte 2 da interface) |
| Acentos no caminho podiam impedir a leitura das fotos no Windows | O arquivo é aberto pelo Python, que aceita acentos |
| `.tiff` era ignorado, e CSV com `;` não era lido | `.tiff` é aceito, e o CSV pode usar `;`, tabulação ou vírgula, com vírgula ou ponto decimal |
| Cada tratamento salvava o JPG de novo, com perda | As fotos de trabalho são gravadas sem perda |

Como a espessura agora é exata, uma porcentagem ou distância em Z pode mudar um pouco em relação à versão anterior. No Maraging, com o antigo Fator Z em 10, a fração acima do limiar passou de 86,15% para 85,78%.

## O que mudou no uso

- A janela não congela em operações longas. Mostra o andamento, e o cálculo do alinhamento pode ser cancelado.
- Ao mexer no limiar ou nos cortes com os voxels ligados, aparece primeiro uma prévia grossa, e a malha final entra quando fica pronta.
- Os cortes em X e Y andam de 1 em 1 px. Em Z, de 0,1 em 0,1% da altura.

Projetos `.rec3d` antigos continuam abrindo.

## PySide6 no lugar do PyQt5

O PyQt5 parou no Qt 5, que não recebe mais novidades, e sua licença é GPL. O PySide6 é a versão oficial do Qt 6 para Python, com licença LGPL, que deixa mais opções de licença para o Rec3D.

- **Zoom do Windows (125%, 150%):** agora é aplicado pelo próprio Qt. O logo e as miniaturas são desenhados na resolução real da tela, e o botão **100%** mostra um px da foto em cada px real.
- **Velocidade:** igual à da versão com PyQt5, nos mesmos benchmarks.
- **No código:** `pyqtSignal` virou `Signal`, `exec_` virou `exec`, e a posição do mouse vem de `event.position()`. A primeira linha do `main.py` faz o pyvistaqt e o superqt usarem o PySide6 mesmo com o PyQt5 instalado.

## Benchmarks

Medianas de 5 execuções (`benchmarks/benchmark.py`) em máquina virtual de 4 núcleos, sem placa de vídeo. Maraging, bateria 4: 10 fotos de 2048 x 1536, 10 px por unidade de altura. "Antes" é a versão de 25/12/2026, com a parte 1 da interface; "Depois" já inclui a parte 2, os poros e os idiomas. A troca para o PySide6 foi medida em seguida e não mudou os tempos.

| Operação | Antes | Depois |
|---|---|---|
| Equalização | 0,620 s | 0,189 s |
| Escala de cinza | 0,260 s | 0,020 s |
| Inversão | 0,434 s | 0,021 s |
| Desfoque | 0,433 s | 0,019 s |
| Redução | 0,218 s | 0,022 s |
| Recorte | 0,210 s | 0,015 s |
| Quatro tratamentos seguidos | 0,827 s | 0,074 s (0,113 s até gravar tudo) |
| Calcular o alinhamento | 5,41 s | 4,22 s |
| Gravar o alinhamento | 0,51 s | 0,72 s |
| Salvar o projeto | 0,036 s | 0,037 s |
| Carregar o volume | 0,640 s | 0,073 s |
| Um passo do corte | 0,088 s | 0,018 s |
| Voxels, resolução 1 px | 1,04 s, reduzida para 3 px (1.256.598 faces) | 1,03 s, em 1 px de verdade (705.812 faces), com prévia em 0,16 s |
| Voxels, resolução 2 px | 0,93 s, reduzida para 3 px | 0,62 s, em 2 px (338.779 faces) |

- **Os tratamentos** respondem antes de a gravação terminar. Ela continua em segundo plano, e o programa espera por ela ao salvar, copiar ou fechar.
- **Os voxels** levam quase o mesmo tempo em 1 px, mas agora com o detalhe pedido em vez de um terço dele, e a janela continua respondendo.
- **Gravar o alinhamento** não ficou mais rápido: variou de 0,27 a 0,74 s entre execuções.
- **O alinhamento** dá as mesmas matrizes de antes (diferença 0).

Com **100 fotos** (as 10 repetidas), uma execução, com os arquivos já no cache do sistema:

| Operação | Antes | Depois | Depois, até gravar tudo |
|---|---|---|---|
| Escala de cinza (primeira leitura) | 2,24 s | 2,14 s | 2,24 s |
| Desfoque | 1,85 s | 0,07 s | 1,09 s |
| Recorte | 1,66 s | 0,05 s | 0,91 s |
| Carregar o volume | 2,89 s | 0,04 s | |
| Pico de memória | 688 MB | 774 MB | |

O primeiro tratamento depois de abrir as fotos não ganha nada, porque ainda precisa ler tudo do disco.

## Como funciona

| Arquivo | Papel |
|---|---|
| `workspace.py` | Pasta de trabalho de cada janela, com uma trava |
| `photos.py` | Lê e grava as fotos de trabalho, guardando até 1 GB na memória |
| `background.py` | Roda uma tarefa longa sem congelar a janela |
| `textured_face.py` | Atualiza a textura de uma face do volume em vez de recriá-la |
| `voxel_view.py` | Prévia e malha final dos voxels em segundo plano |
| `voxel_native.py`, `nativo/voxel_mesh.cpp` | Malha em C++, que une faces vizinhas da mesma cor |

Regras para quem mexer no código:

- Leia e grave fotos de trabalho por `photos.read` e `photos.write`. Antes de copiar ou abrir os arquivos de outro jeito, chame `photos.flush()`.
- A tarefa passada a `background.run` não pode tocar na interface.

### A parte em C++
`voxel_mesh.dll` já vem pronta e serve para qualquer versão do Python de 64 bits. Se ela faltar, o programa usa a versão em NumPy, que dá o mesmo volume, só que mais devagar. Para recompilar depois de mudar o `.cpp`: `python nativo/compilar.py`.

## Testes e limitações

- `python -m pytest tests`: os 197 passam, no Python 3.11 e no 3.13.
- **Tudo foi testado no Linux, não no Windows.** A DLL foi conferida pelo Wine e deu resultado idêntico, mas os acentos no caminho ainda precisam de um teste no Windows.
- O `Rec3D.exe` antigo não conhece a trava. Não o abra junto com esta versão.
- Uma foto de trabalho chamada `.jpg` passa a ter conteúdo PNG depois de um tratamento. As originais não mudam.
