# Tratamento das fotos

O tratamento é uma lista de etapas, na área Imagens. Cada etapa pode ser ligada, desligada, ajustada, mudada de lugar ou apagada a qualquer momento, sem refazer as outras.

## Como usar

- **Todas as imagens > Adicionar tratamento:** escolha o filtro e ajuste os valores com a prévia na foto. **Mostrar antes** compara com a foto sem essa etapa.
- A linha abaixo da prévia diz quanto da foto está abaixo do limiar antes e depois. É esse número que muda a porosidade. O limiar é o da área Volume, ou o da própria foto, se ela tiver um.
- **Aplicar em:** todas as fotos ou só a que está na tela.
- **A caixa ao lado do nome** liga e desliga a etapa. **O nome** abre os ajustes. **As setas** mudam a ordem.
- **Aba Imagem > Tratamento desta imagem:** a caixa desliga uma etapa só nesta foto. O nome abre os ajustes para mudar os valores só nela.
- Uma foto com tratamento diferente do das outras fica com um aviso na lista de camadas e no painel, porque os números dela podem não ser comparáveis.

## Filtros

| Filtro | O que faz | Cuidado |
|---|---|---|
| Corrigir iluminação | Ajusta uma superfície suave ao tom do material e divide a foto por ela. Poros, resina e etiqueta não entram na conta | A forma irregular pode clarear uma região escura de verdade |
| Brilho e contraste | O mesmo ajuste em todos os px | Muda o limiar que serve para a foto |
| Contraste local | Realça detalhes por região (CLAHE) | Escurece partes do material: na foto do Maraging, a área abaixo do limiar aumenta. Bom para ver, ruim para medir |
| Equalizar | Iguala a média e o contraste aos de uma foto de referência, contando só o recorte | Uma foto com mais poros também é mais escura, e a equalização pode esconder isso |
| Desfoque | Mediana de 3 a 11 px | Arredonda e apaga os poros pequenos. Nos testes de confiabilidade, a de 5 px tirou de 3% (poros de 24 px) a 19% (de 10 px) da porosidade, e a de 9 px, de 9% a 50% |
| Remover riscos | Apaga o que é fino e contém uma reta com o comprimento mínimo | Uma trinca fina e reta é igual a um risco |
| Limpar pontos soltos | Apaga o que tem área menor que a escolhida e contraste suficiente | Poros desse tamanho também somem, inclusive a ponta de um poro maior em outra foto |
| Inverter cores | Negativo | |

Remover riscos e Limpar pontos soltos não mexem na etiqueta da barra de escala.

## Regras

- As etapas são refeitas sempre a partir das fotos sem tratamento. O resultado é o mesmo, qualquer que tenha sido o caminho até a lista atual.
- **A escala de cinza não é uma etapa.** Só Voltar às originais traz as cores de volta, e apaga a lista.
- Alinhamento, redução e recorte são feitos nas fotos sem tratamento, e as etapas vêm depois. Ao reduzir, os tamanhos em px das etapas diminuem na mesma proporção. Desfazer redução traz também a lista de antes dela.
- Se uma foto alinhada tem uma borda vazia, ela continua preta depois de inverter ou clarear.
- Apagar a foto de referência de uma equalização não muda as outras: a média e o contraste dela ficam guardados.
- Quase todos os filtros são feitos em 8 bits. Com um deles ligado, fotos de 10 a 16 bits são convertidas, todas com a mesma escala.
- Desfazer (Ctrl+Z) vale para cada mudança na lista.
- O projeto `.rec3d` guarda a lista, as fotos sem tratamento e a versão do programa. Em um projeto salvo antes desta versão, os tratamentos já feitos são parte das fotos e não aparecem na lista.

## Conferência com imagens de resposta conhecida

Imagem sintética de 1200 x 900 px, com 24.630 px de poros e ruído, em uma única simulação. "Escuro" é a contagem de px abaixo do limiar 100.

| Teste | Sem o filtro | Com o filtro |
|---|---|---|
| Sombra suave: px escuros | 67.677 | 24.630 |
| Canto escuro, forma Suave: px escuros | 34.202 | 25.427 |
| Canto escuro, forma Irregular: px escuros | 34.202 | 24.630 |
| 25 riscos: parte dos riscos ainda visível (tom abaixo de 145) | 95% | 14% |
| 200 pontos de 3 x 3 px ainda escuros | 100% | 0% |

Nos dois últimos testes, a contagem de px dos poros mudou menos de 0,1%. Falta conferir com fotos reais em que a resposta seja conhecida.

## Benchmarks

`python benchmarks/benchmark_treatments.py PASTA 90`, com as 10 fotos do Maraging, bateria 4, de 2048 x 1536 px. Mediana de 3 execuções, em máquina virtual de 4 núcleos. A área escura inclui a resina e as indentações.

| Mudança | Tempo | Área abaixo de 90 |
|---|---|---|
| Sem tratamento | | 8,035% |
| Corrigir iluminação | 0,56 s | 7,459% |
| Brilho e contraste | 0,04 s | 8,906% |
| Contraste local | 0,09 s | 11,610% |
| Equalizar | 0,04 s | 5,155% |
| Desfoque de 3 px | 0,02 s | 8,007% |
| Remover riscos | 1,53 s | 8,030% |
| Limpar pontos soltos | 4,22 s | 8,022% |
| Três etapas em todas as fotos | 6,03 s | |
| Mais uma etapa no fim da lista | 0,02 s | |
| Desligar uma etapa em uma foto | 0,85 s | |

O tempo não inclui gravar os arquivos, que continua em segundo plano, nem atualizar a tela. Antes desta versão, mudar um ajuste exigia voltar às originais e refazer tudo.

## No código

- `treatments.py`: os filtros, o formato das etapas e `Recipe`, que decide o que cada foto precisa. Sem interface.
- `treatment_list.py`: as linhas do painel e as mudanças da lista. `treatment_dialog.py`: os ajustes com a prévia.
- `ImagesArea.untreated_dir` guarda as fotos sem as etapas, enquanto há alguma. Uma operação nova que mude a geometria trabalha em `base_dir()` e chama `apply_recipe()` em seguida.
- Filtro novo: uma função em `FILTERS`, um `Kind` em `KINDS` e o nome do passo em `undo.LABELS`. Se tiver tamanho em px, entra também em `scaled()`.
