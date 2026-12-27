# Funções do Rec3D

Uma função é uma conta feita com as medidas das fotos. Ela pode dar a altura de cada foto, comparar uma foto com a outra ou resumir o projeto inteiro em um número.

## Começar

1. Clique em **Medir** e arraste sobre a foto. A medida entra na lista da aba **Imagem**.
2. Escreva um nome para ela, como `d1`, e tecle Enter.
3. Em **Todas as imagens > Alturas**, abra **Funções…**, clique em **Nova** e escreva a conta.
4. Na aba **Valores**, clique em **Novo valor…** para ver o resultado da função na foto.
5. Para a função definir as alturas, marque **Usar como altura das fotos** ou escolha a função em **Origem**.

Para a indentação Vickers, basta escolher **Vickers (modelo)** em **Origem**. O programa cria as medidas `d1` e `d2` e a função `prof = (d1 + d2) / 14`, que você pode mudar.

## Medidas

Todas as medidas de uma foto ficam na mesma lista, na aba **Imagem**, com nome ou sem. Só as que têm nome podem ser usadas em funções.

- **Medir na foto:** arraste sobre ela. A medida entra na lista, e basta escrever o nome.
- **Digitar medida…:** para um valor que não vem da foto, como o de um micrômetro.
- **Nome em outra foto:** a medida só aparece na foto em que foi feita. Nas outras, clique no campo vazio ou comece a escrever, e o programa sugere os nomes já usados.
- **Medir de novo:** faça outra medida e dê o mesmo nome. O programa pergunta se deve trocar.
- **Apagar:** o botão vermelho com a lixeira apaga a medida só desta foto, depois de perguntar.
- **Medidas que faltam:** as que a função da altura usa aparecem no fim da lista, com o botão **Medir**, até serem preenchidas.

| Campo | O que é |
| --- | --- |
| Nome | Letras, números e `_`, começando com uma letra. `NM` e `nm` são nomes diferentes |
| Unidade | μm, se você não mudar. Também px, nm, mm, cm ou sem unidade |
| Descrição | Opcional. Aparece ao parar o mouse sobre o nome |

A unidade e a descrição são as mesmas em todas as fotos que têm a medida. Clique na unidade, ao lado do valor, para mudá-las, trocar o nome em todas as fotos ou apagar a medida do projeto. As funções e os valores acompanham o nome novo. Já o nome escrito na lista vale só para a medida daquela foto.

- **Medida feita sobre a foto:** é convertida para a unidade escolhida e acompanha a escala, o recorte, o alinhamento e a redução.
- **Valor digitado:** já está na unidade da medida. Se você mudar a unidade depois, o número fica igual.

## Valores

A aba **Valores** mostra o resultado de uma conta sem precisar usá-la como altura. Clique em **Novo valor…** e preencha:

| Campo | O que é |
| --- | --- |
| Função | A conta, escrita como em uma função: `VDepth(a1) * 3`, `prev.height - height` ou `d1 / 7` |
| Nome | O nome deste resultado, como `prof1` |
| Global | Marcado, o valor aparece em todas as fotos. Desmarcado, só na foto atual |

Em um valor global, cada foto faz a conta com as medidas dela que têm os mesmos nomes. Se faltar uma, o valor fica vazio, a tela diz qual é, e o botão **Medir** começa por ela.

- Ao escrever, o programa sugere as funções e as medidas, inclusive as funções da biblioteca. Clique no campo vazio para ver a lista.
- Pare o mouse sobre uma função escrita para ver os argumentos e a descrição dela.
- Uma medida que ainda não existe é criada junto com o valor, e a janela avisa antes.
- Ao desmarcar **Global**, o valor continua só na foto que está na tela.
- Os valores globais também entram na tabela e no CSV.
- O nome de um valor serve para identificar o resultado. Ele ainda não pode ser usado dentro de uma função.

## Escrever uma função

```
(d1 + d2) / 14
```

Também pode ser escrito `prof = (d1 + d2) / 14`. As regras são:

- **Decimais:** vírgula ou ponto. `2,5` e `2.5` são o mesmo número.
- **Separador:** ponto e vírgula entre os valores de uma função, como em `max(d1; 2,5)`.
- **Várias linhas:** cada linha antes da última dá nome a um passo. A última é o resultado.
- **Comentários:** tudo depois de `#` é ignorado.

```
# Profundidade, só se a indentação não estiver torta
media = (d1 + d2) / 2
if(abs(d1 - d2) > 0,05 * media; error("Diagonais diferentes"); media / 7)
```

### Tipos

| Tipo | Resultado | Exemplo |
| --- | --- | --- |
| Por foto | Um valor em cada foto | `prev.height - height` |
| Do projeto | Um valor só. Cada medida precisa dizer de qual foto vem | `average(all.prof)` |
| Constante | Um valor fixo, feito de números e outras constantes | `0,5` |

### Argumentos

Os argumentos são opcionais. Com eles, a função serve para medidas de qualquer nome, mas só pode ser usada em um valor ou dentro de outra função. Para criar `vickers` com os argumentos `a; b`, escreva:

```
(a + b) / 14
```

Em outra função, use `vickers(d1; d2)` ou `vickers(largura; altura_2)`. Para só ver o resultado, crie um valor.

### Unidade do resultado

Com **a das medidas**, o resultado fica na unidade das medidas usadas. Se você escolher outra, o programa converte entre nm, μm, mm e cm.

- Somar ou comparar μm com mm, ou com px, dá erro. Um número sem unidade combina com qualquer uma.
- Multiplicar duas medidas, ou dividir uma pela outra, dá um número sem unidade.
- Uma altura sem unidade é lida na unidade das alturas do projeto.

## Prefixos

O prefixo diz de qual foto vem a medida ou a função. Sem prefixo, vale a própria foto.

| Prefixo | Foto | Exemplo |
| --- | --- | --- |
| `prev.` | Anterior na lista | `prev.d1` |
| `prev(n).` | n posições antes | `prev(2).d1` |
| `next.` | Seguinte na lista | `next.d1` |
| `next(n).` | n posições depois | `next(3).d1` |
| `top.` | Primeira da lista | `top.height` |
| `bot.` | Última da lista | `bot.height` |
| `all.` | Todas, dentro de uma função de vários valores | `average(all.d1)` |
| `00.` | A que se chama 00, em qualquer posição | `00.NM` |
| `[nome].` | A que tem esse nome, com espaços, parênteses ou hífen | `[1_1 (2)].NM` |

- `prev`, `next`, `top` e `bot` acompanham a ordem da lista. `00` continua sendo a mesma foto.
- Se não houver foto naquela posição, o resultado fica vazio e aparece "Não há foto anterior".
- Com duas fotos de mesmo nome e finais diferentes, escreva o final: `[00.png].NM`.
- Uma foto chamada `top`, por exemplo, é lida com colchetes: `[top].NM`.

## Operadores

| Símbolo | O que faz | Exemplo | Resultado |
| --- | --- | --- | --- |
| `+` | Soma | `2 + 3` | 5 |
| `-` | Subtrai ou troca o sinal | `2 - 3` | -1 |
| `*` | Multiplica | `2 * 3` | 6 |
| `/` | Divide | `3 / 2` | 1,5 |
| `^` | Potência | `2 ^ 3` | 8 |
| `( )` | Faz antes o que está dentro | `(2 + 3) * 2` | 10 |

A ordem é: parênteses, potência, multiplicação e divisão, soma e subtração. `-2 ^ 2` é -4, porque a potência vem antes do sinal, e `2 ^ 3 ^ 2` é 2 ^ 9.

As comparações só podem ser usadas como condição de `if`:

| Símbolo | Verdadeiro quando | Exemplo |
| --- | --- | --- |
| `=` | Os dois são iguais | `index = 0` |
| `<>` | São diferentes | `d1 <> d2` |
| `<` e `<=` | O primeiro é menor, ou menor ou igual | `d1 < 5` |
| `>` e `>=` | O primeiro é maior, ou maior ou igual | `d1 >= 5` |
| `and` | As duas condições valem | `d1 > 5 and d2 > 5` |
| `or` | Pelo menos uma vale | `d1 > 5 or d2 > 5` |
| `not` | A condição não vale | `not d1 > 5` |

`not` é feito antes de `and`, e `and`, antes de `or`.

## Funções de vários valores

Aceitam dois ou mais valores, como `average(d1; d2)`, ou todas as fotos, como `average(all.d1)`.

| Função | O que calcula | Exemplo | Resultado |
| --- | --- | --- | --- |
| `average` | Média | `average(1; 2; 6)` | 3 |
| `median` | Valor do meio. Sofre menos com um valor errado | `median(1; 2; 6)` | 2 |
| `std` | Desvio padrão da amostra, que divide por n - 1 | `std(1; 2; 3)` | 1 |
| `sum` | Soma | `sum(1; 2; 6)` | 9 |
| `min` | Menor valor | `min(1; 2; 6)` | 1 |
| `max` | Maior valor | `max(1; 2; 6)` | 6 |
| `count` | Quantos valores existem | `count(all.d1)` | Número de fotos com `d1` |

Com `all`, as fotos sem valor ficam de fora, e a tela mostra quantas entraram: "(all.d1: 9 de 10 fotos)". Já uma conta impossível em uma foto, como dividir por zero, aparece como erro.

## Decisões, avisos e pixels

| Função | O que faz | Exemplo |
| --- | --- | --- |
| `if(condição; sim; não)` | Calcula só um dos dois resultados | `if(index = 0; 0; prev.height - height)` |
| `error("texto")` | Deixa o resultado vazio e mostra a mensagem | `if(d1 > 100; error("Confira d1"); d1)` |
| `px(medida)` | Comprimento em pixels da foto atual | `100 / px(00.NM)` |

`px` funciona mesmo sem a escala, se a medida foi feita sobre a foto. Para um valor digitado em μm, a escala é necessária. Depois de reduzir as fotos à metade, o resultado também cai à metade.

## Matemática

| Função | O que calcula | Exemplo | Resultado |
| --- | --- | --- | --- |
| `abs(x)` | Valor sem o sinal | `abs(-3)` | 3 |
| `sqrt(x)` | Raiz quadrada | `sqrt(9)` | 3 |
| `round(x)` | Arredonda para inteiro. A metade se afasta do zero | `round(2,5)` | 3 |
| `round(x; casas)` | Arredonda com casas decimais | `round(2,345; 2)` | 2,35 |
| `exp(x)` | Exponencial | `exp(1)` | 2,718… |
| `ln(x)` | Logaritmo natural | `ln(exp(2))` | 2 |
| `log10(x)` | Logaritmo na base 10 | `log10(1000)` | 3 |
| `sin(x)` | Seno de um ângulo em graus | `sin(30)` | 0,5 |
| `cos(x)` | Cosseno de um ângulo em graus | `cos(60)` | 0,5 |
| `tan(x)` | Tangente de um ângulo em graus | `tan(45)` | 1 |
| `asin(x)` | Ângulo, em graus, que tem esse seno | `asin(1)` | 90 |
| `acos(x)` | Ângulo, em graus, que tem esse cosseno | `acos(0)` | 90 |
| `atan(x)` | Ângulo, em graus, que tem essa tangente | `atan(1)` | 45 |

`abs` e `round` mantêm a unidade. As outras dão um número sem unidade.

## Constantes e valores do programa

| Nome | Valor | Muda com a foto |
| --- | --- | --- |
| `pi` | 3,14159… | Não |
| `pixel` | Tamanho do pixel atual, na unidade da escala. Exige a escala definida e igual em X e Y | Não |
| `index` | Posição na lista. A primeira foto é 0 | Sim |
| `height` | Altura da foto, já com a troca de indentação | Sim |
| `thickness` | Espessura da foto no volume | Sim |

Os que mudam com a foto aceitam prefixos, como `top.height`. Para criar a sua constante, faça uma função do tipo **Constante**.

Os nomes desta seção, os prefixos e as funções prontas não podem ser usados em medidas ou funções suas.

## Função como altura

Em **O resultado é**, diga o que a função calcula:

| Opção | Quando usar | Altura da foto |
| --- | --- | --- |
| Profundidade que resta | A marca vai sumindo, como na indentação | O resultado |
| Altura da foto | A posição é medida sempre do mesmo ponto | O resultado |
| Espessura removida | O valor é o que saiu desde a foto anterior | A soma até ela. A primeira fica em 0 |

### Troca de indentação

Quando a indentação estiver sumindo, faça outra na mesma superfície. Na foto com as duas, marque **Troca de indentação nesta foto** e meça também a nova. A antiga dá a altura dessa foto, e a nova é a referência das seguintes.

Para saber quanto foi removido, use `height`, e não a profundidade: `prev.height - height`. A profundidade salta quando a indentação é trocada, e `height` já desconta isso.

## Biblioteca

**Salvar na biblioteca** guarda a função em `Documentos/Rec3D/CustomFunctions`, para usar em outros projetos. As funções que ela usa vão junto.

Cada função é um arquivo de texto. Para passar uma função a outra pessoa, copie o arquivo para a mesma pasta no computador dela.

```
name: prof
type: photo
unit: μm
arguments:
description: Profundidade da indentação
---
(d1 + d2) / 14
```

Em `type`, use `photo`, `project` ou `constant`. O projeto guarda uma cópia das funções que usa, e por isso abre em qualquer computador. Se a cópia e a biblioteca ficarem diferentes, vale a do projeto, e a janela avisa.

## Tabela e CSV

**Tabela de medidas e funções…** mostra tudo de uma vez, uma linha por foto. Clique duas vezes em uma medida para digitar outro valor. **Exportar CSV…** grava a mesma tabela, com a altura na segunda coluna, e o arquivo pode ser importado de volta como alturas.

## Exemplos

| Objetivo | Tipo | Conta |
| --- | --- | --- |
| Profundidade Vickers | Por foto | `(d1 + d2) / 14` |
| Removido desde a foto anterior | Por foto | `prev.height - height` |
| Removido nos dois últimos polimentos | Por foto | `prev(2).height - height` |
| Removido desde o início | Por foto | `top.height - height` |
| Diferença entre as diagonais, em % | Por foto | `100 * abs(d1 - d2) / average(d1; d2)` |
| Altura com passo igual, com a constante `passo` | Por foto | `index * passo` |
| Remoção média por polimento | Do projeto | `(top.height - bot.height) / (count(all.height) - 1)` |
| Variação da remoção, com a função `removido` | Do projeto | `std(all.removido)` |
| Tamanho do pixel, por um objeto de 100 μm | Do projeto | `100 / px(00.NM)` |

## Mensagens

| Mensagem | O que fazer |
| --- | --- |
| Falta medir d1 | Digite ou meça `d1` nessa foto |
| Não existe medida nem função chamada d3 | Confira o nome ou clique em **Criar medida** na janela |
| Não há foto anterior | É normal na primeira foto. Para ter um valor nela, use `if(index = 0; 0; …)` |
| A conta mistura μm com px | Use a mesma unidade nas medidas, ou `px(…)` |
| Referência circular: a > b > a | Uma função depende dela mesma. Mude uma das contas do caminho mostrado |
| Diga de qual foto vem d1 | Em uma função do projeto, use `top.d1`, `00.d1` ou `average(all.d1)` |
| Separe os valores com ponto e vírgula | Troque a vírgula entre os valores por `;` |
| Defina a escala da foto | Use **Ler a barra da foto**, em Escala |

Na janela, uma função com erro pode ser salva. O erro aparece onde ela for usada, até você corrigir.

## Limites

- O resultado ainda não pode ser usado em outros campos, como escala, passo e exagero de Z.
- As medidas são comprimentos. Ângulos e áreas podem ser digitados em uma medida sem unidade.
- Não há repetição nem comandos. Abrir o projeto de outra pessoa não executa código.
- Uma função tem até 4.000 caracteres.
