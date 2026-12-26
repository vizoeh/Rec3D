# Medidas por foto e fórmulas de altura (dezembro de 2026)

A altura de cada foto pode ser calculada dentro do programa, a partir de medidas dela. Quem prefere digitar as alturas não precisa mudar nada.

## Como usar

1. Em **Imagens > Todas as imagens > Alturas**, troque **Origem** de Digitadas para **Vickers**, ou crie a sua conta em **Fórmulas…**.
2. Defina a escala da foto, se for medir sobre ela, e a unidade das alturas. Se nada foi digitado ainda, a unidade da escala é adotada na primeira medida.
3. Na aba **Imagem**, preencha **Medidas para a altura**:
   - **Digitando:** Enter passa para o campo seguinte e, no último, para a próxima foto.
   - **Medindo:** clique em **Medir** ao lado de d1 e arraste sobre a foto. O programa pede d2 em seguida. Ao trocar de foto, ele continua com as medidas que faltam nela. Escolher outra ferramenta encerra a série.

A altura aparece na hora na lista, no perfil e no volume. O campo da altura fica só para leitura.

## O que a fórmula pode calcular

| Tipo | O que é | Altura da foto |
|---|---|---|
| Profundidade que resta | O que sobra da marca, como na indentação Vickers | O próprio resultado. O removido é a diferença entre duas fotos seguidas |
| Altura da foto | Posição medida sempre a partir do mesmo ponto | O próprio resultado |
| Espessura removida | O que saiu desde a foto anterior, com micrômetro, por exemplo | A soma até ela. A primeira foto fica em 0 |

**Vickers** é `(d1 + d2) / 2 / 7`. O 7 vem da geometria do penetrador de 136°: a profundidade é a diagonal dividida por 2√2·tan 68° = 7,0006.

## Troca de indentação

Quando a indentação está sumindo, faça outra **na mesma superfície** e fotografe com as duas. Nessa foto, marque **Troca de indentação nesta foto** e meça também a nova. A antiga dá a altura da foto, e a nova é a referência das seguintes.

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

## Fórmulas próprias

- As medidas têm os nomes que você quiser (`d1`, `largura`), e cada nome vira um campo em todas as fotos.
- Contas: `+ - * / ^` e parênteses. Funções: `sqrt`, `abs`, `min`, `max`, `mean`, `sin`, `cos` e `tan`, com ângulos em graus. `raiz`, `média` e `sen` também funcionam. `pi` é uma constante.
- O decimal pode ter vírgula ou ponto. Dentro de uma função, use ponto no decimal e ponto e vírgula entre os valores: `max(d1; 2.5)`. O programa recusa `max(3,4)`, que poderia ser um número ou dois.
- As medidas feitas na foto são convertidas para a unidade das alturas. As digitadas entram como estão.
- As fórmulas são salvas no projeto e continuam disponíveis ao abrir outra pasta na mesma sessão.

Um projeto pode vir de outra pessoa, então a fórmula nunca é executada como código: só passam números, medidas, as operações e as funções acima.

## Avisos

O triângulo na lista de camadas aparece quando:
- falta uma medida, a escala ou a unidade;
- as duas diagonais do modelo Vickers diferem mais de 5%;
- a distância até a foto anterior é mais de 5 vezes a distância mediana, o que costuma ser erro de digitação (só com 4 distâncias ou mais);
- a altura inverte o sentido das outras, ou o resultado não é positivo;
- a foto de uma troca de indentação foi apagada do projeto.

Os limites de 5% e de 5 vezes foram escolhidos para este programa, não vêm de uma norma. Estão no início de `height_formulas.py`.

## O que acompanha as medidas

- A medida feita na foto é guardada em px da foto original: continua certa depois de recortar, alinhar ou reduzir, e se refaz quando a escala muda.
- Mudar uma foto de lugar leva as medidas junto.
- **Exportar alturas** (CSV) ganha uma coluna por medida, depois da altura. O arquivo continua podendo ser importado.
- Importar um CSV ou usar **Passo igual** volta a origem para Digitadas. As medidas ficam guardadas.
- Ao voltar para Digitadas sem nenhuma altura digitada, os campos começam com as calculadas.
- Projetos antigos abrem como antes, com alturas digitadas. Uma versão anterior do Rec3D abre os projetos novos, mas mostra só as alturas digitadas.

## Limitações

- As diagonais são marcadas à mão. O programa ainda não localiza a indentação sozinho.
- Não há estimativa de incerteza da altura.
- Se você mudar a ordem das fotos e depois apagar a da troca de indentação, o aviso pode aparecer na foto errada ou não aparecer.
- Testado no Linux, em português e inglês. Falta o teste no Windows.

## Código e desempenho

`height_formulas.py` tem as contas, sem interface. `formula_heights.py` é a parte da área Imagens, e `formula_dialog.py`, a janela. `formatting.py` reúne a escrita de números, que estava em `images_area.py`.

Calcular as alturas de 200 fotos, metade das medidas feita sobre a foto, leva cerca de 2 ms (container Linux de 4 núcleos).
