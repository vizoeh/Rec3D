# Identidade visual: Camadas (dezembro de 2026)

O símbolo é uma pilha de camadas com espessuras diferentes, como as do seccionamento serial. A camada de cima, em âmbar, é a que está sendo vista.

## O que mudou no programa

- Ícone novo na janela e na barra de tarefas, com desenho simplificado até 32 px.
- Símbolo no alto da janela e na tela inicial. Ele acompanha os modos claro e escuro.
- Letra Schibsted Grotesk, incluída na pasta do programa. Se os arquivos faltarem, é usada a Segoe UI.
- Na lista e na barra de espessuras, as camadas ficam em petróleo e a atual em âmbar.

O leiaute, as fotos e os tons de cinza são os mesmos.

## Cores

| Uso | Claro | Escuro |
|---|---|---|
| Botões ativos | `#0b5563` | `#17697a` |
| Camada atual e medidas sobre a foto | `#ffb71b` | `#ffb71b` |
| Barra de espessuras, alternadas | `#0b5563` e `#3f8794` | `#256c7a` e `#3a93a4` |
| Texto | `#1b2321` | `#e6eae8` |
| Painel | `#eceeed` | `#262c2a` |

O âmbar não tem contraste para texto sobre fundo claro. Use só em áreas, ou com contorno escuro.

## Arquivos

| Arquivo | Uso |
|---|---|
| `icon.ico`, `icon.png` | Ícone do programa. O `.ico` tem 16, 20, 24, 32, 40, 48, 64, 128 e 256 px |
| `assets/marca/logo-claro`, `logo-escuro` (`.svg`, `.png`) | Símbolo com o nome, para fundo claro e escuro |
| `assets/marca/simbolo-claro`, `simbolo-escuro` (`.svg`, `.png`) | Só o símbolo |
| `assets/marca/simbolo-pequeno-*` | Símbolo simplificado, para até 32 px |
| `assets/marca/simbolo-preto.svg`, `simbolo-branco.svg` | Uma cor só, para impressão |
| `assets/marca/icone.svg`, `icone-pequeno.svg` | Desenhos que deram origem ao `icon.ico` |
| `assets/fontes/` | Letra do programa, com a licença livre SIL OFL 1.1 em `OFL.txt` |

Ao gerar o `.exe`, inclua a pasta `assets` com as subpastas.

## Benchmarks

Máquina virtual de 4 núcleos, sem placa de vídeo e sem fotos abertas. Mediana de 5 aberturas da janela e de 10 trocas de modo.

| Operação | Antes | Agora |
|---|---|---|
| Criar e mostrar a janela | 358 ms | 386 ms |
| Trocar claro e escuro, com as 5 janelas abertas | 647 ms | 652 ms |

Mediana de 3 rodadas. Abrir a janela custa cerca de 30 ms a mais, para carregar a letra e o símbolo; a troca de modo ficou igual. Os arquivos novos somam cerca de 0,5 MB.

## Limitações

- Testado no Linux. Falta conferir no Windows, onde a letra é desenhada de outro jeito.
- O Windows guarda ícones em cache: a barra de tarefas pode mostrar o antigo até o programa ser desafixado e fixado de novo.
