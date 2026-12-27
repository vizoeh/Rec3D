# Idiomas (dezembro de 2026)

O programa está em português e inglês. O botão com o nome do idioma, no alto da janela, faz a troca. Na primeira abertura vale o idioma do computador, ou o inglês se não houver tradução para ele. Depois disso, o programa lembra a escolha.

## Adicionar um idioma

1. Rode `python i18n.py novo es "Español"`. O primeiro valor é o código do idioma (`es`, `fr`, `de`, `it`...); o segundo, o nome que aparece no botão.
2. Abra `assets/idiomas/es.json` e preencha a tradução ao lado de cada texto em português. Os campos entre chaves, como `{n}`, devem continuar iguais, em qualquer posição da frase.
3. Rode `python i18n.py`. Ele mostra o que falta e os campos escritos errado.

O idioma já aparece no botão desde o passo 1. Texto vazio aparece em inglês, então dá para traduzir aos poucos.

**Sem o código, só com o `.exe`:** ponha o arquivo `.json` em `Documentos/Rec3D/idiomas` e abra o programa de novo. Um arquivo ali com o código de um idioma que já existe corrige só os textos que tiver.

## Escrever textos novos no código

| Situação | Como escrever |
|---|---|
| Texto comum | `tr("Salvar projeto")` |
| Com valores | `tr("{n} de {total} alturas", n=3, total=10)`, nunca `tr(f"...")` |
| Constante, ou valor gravado no projeto e comparado no código | `mark("Conferir")`, e `tr(variavel)` só ao mostrar |
| Número dentro do texto | `number(valor)` ou `significant(valor)`, que usam o separador do idioma |

Depois, `python i18n.py atualizar` põe os textos novos em todos os arquivos de idioma e tira os que saíram do código. O teste falha se faltar algum em inglês.

## Comportamento

- **O trabalho continua ao trocar.** O programa abre outra janela com o mesmo estado, na mesma posição, e esconde a anterior. Fotos, alturas, medidas, cortes, câmera e o aviso de "alterações não salvas" são mantidos. A janela dos poros é fechada, e as opções dela são mantidas; os resultados precisam ser medidos de novo.
- **O separador decimal acompanha o idioma**, na tela, nos campos e nas tabelas de poros: vírgula em português, ponto em inglês. As alturas aceitam os dois em qualquer idioma. Por isso, não use separador de milhar: `1,250` vale 1,25.
- **Projetos `.rec3d` não têm idioma.** Um projeto salvo em inglês abre em português, e o contrário.
- As janelas de abrir e salvar arquivos seguem o idioma do Windows. As mensagens do console continuam em português.

## Testes

`tests/test_language_window.py` abre o programa em um idioma fictício, que põe cada tradução entre colchetes, e procura na tela textos sem os colchetes. Assim, um texto novo que ficou fora do `tr()` aparece no teste. Outro teste confere se os textos de cada idioma cabem nos painéis laterais.

## Benchmarks

Máquina virtual de 4 núcleos sem placa de vídeo.

| Operação | Tempo |
|---|---|
| `tr()` sem valores, em português / em inglês | 0,08 / 0,13 µs |
| `tr()` com dois valores | 0,5 µs |
| Ler os arquivos de idioma | 0,3 ms |
| Trocar o idioma com 10 fotos do Maraging abertas (2048 x 1536 px) | 1,7 a 2,4 s |

A troca é lenta porque recarrega o volume. Ela é rara, e recriar a janela evita que cada tela precise saber se retraduzir.

## Arquivos

| Arquivo | Conteúdo |
|---|---|
| `i18n.py` | `tr()`, leitura dos arquivos e comandos de manutenção |
| `language_menu.py` | Botão de idioma e textos do próprio Qt (Salvar, Cancelar, Copiar...) |
| `assets/idiomas/en.json` | Inglês |

## Limitações

- Testado no Linux, com a janela real. Falta testar no Windows.
- Não há regra de plural: com uma só imagem aparece "1 imagens".
- Idiomas escritos da direita para a esquerda não foram testados.
- Ao gerar o `.exe`, a pasta `assets` precisa ir com as subpastas, inclusive `idiomas`.
