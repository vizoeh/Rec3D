# Correções de medição e desempenho (dezembro de 2026)

Versão de comparação: commit `48c3d67`.

## Correções que mudam resultados

| O que estava errado | Como ficou | Teste |
|---|---|---|
| **Voxels:** a última camada nunca era desenhada. | Todas as camadas do recorte entram na malha. | `test_ultima_camada_aparece` |
| **Voxels:** acima do limite, o programa sorteava quais mostrar. | Nada é sorteado. Se a malha passar do limite, a resolução é reduzida e a tela avisa. | `test_limite_reduz_a_resolucao_sem_sortear` |
| **Porcentagem:** mostrava sempre 100%. | Mostra a fração acima e abaixo do threshold, em resolução total e ponderada pela espessura das camadas. | `test_volume_da_malha_igual_a_contagem_de_pixels`, `test_porcentagem_nao_depende_da_resolucao` |
| **Interpolação "Zoom (Recomendado)":** ignorava as espessuras irregulares. | Removida. A antiga "Adaptativo", que as respeita, virou "Linear (Recomendado)". | `test_linear_respeita_espessuras_irregulares` |
| **Interpolação:** o centro dos pixels em Z estava deslocado em 0,5 px. | Camadas e pixels usam a mesma régua (vale para linear e cúbica). | o mesmo acima e `test_cubica_igual_a_uma_spline_por_coluna` |
| **Orientação:** voxels e planos apareciam girados 180° entre si. | Os voxels seguem os planos: imagem 00 no topo. | `test_voxels_na_mesma_orientacao_dos_planos` |
| **Cortes em X e Z:** o conteúdo restante se deslocava no espaço 3D ao cortar. | Cada ponto do material fica parado; só a face do corte se move. | `test_planos_mostram_o_dado_na_posicao_certa` |
| **Corte inferior em Z:** na fronteira entre camadas, a face mostrava a camada vizinha, já cortada. | Mostra a primeira camada dentro do recorte. | o mesmo acima |
| **16 bits:** os valores davam a volta (256 virava 0). | Conversão para 8 bits com uma escala única para o stack inteiro. | `test_16_bits_mantem_a_ordem_de_brilho` |

## Outras correções

- Mover um corte no modo voxel desenhava os planos por cima dos voxels.
- A primeira ativação do modo voxel usava 1 px, embora o campo mostrasse 2 px.
- Mudar o limite de voxels ou a interpolação só tinha efeito na atualização seguinte.
- `requirements.txt` não instalava: `csv` já vem com o Python e `cv2` se chama `opencv-python-headless`. Faltava `pillow`.
- O programa fechava ao abrir fora do Windows.

## O que mudou no desempenho

- **Voxels** (`voxel_processing.py`): só as faces entre sólido e vazio viram malha, criadas de uma vez com NumPy. Antes, cada cubo era criado e fundido separadamente. O campo **Limite** agora conta faces, não voxels (padrão: 2 milhões).
- **Cortes:** um desenho por passo, em vez de 13. O código usava `pause_render`, que não existe no PyVista; o correto é `suppress_rendering`.
- **Interpolação cúbica:** uma spline para a fatia inteira, em vez de uma por coluna e canal.
- **Filtros:** as imagens são processadas em até 4 threads. A equalização usa uma tabela por canal, com o mesmo resultado do cálculo pixel a pixel.

## Benchmarks

Stacks de Maraging (bateria 4), 10 imagens, profundidades de `maraging.csv`, fator 10, estratégia Média Central. Mediana de 5 execuções, exceto os voxels da versão antiga (1 execução). Máquina virtual com 4 núcleos (Xeon 2,3 GHz), **sem placa de vídeo**: em um PC comum os tempos serão diferentes, principalmente os de desenho.

| Operação | 2048 x 1536: antes | depois | ganho | 390 x 836: antes | depois | ganho |
|---|---|---|---|---|---|---|
| Passo do corte, sem interpolação | 0,264 s | 0,093 s | 2,8x | 0,223 s | 0,042 s | 5,3x |
| Passo do corte, linear | 0,285 s | 0,085 s | 3,4x | 0,221 s | 0,041 s | 5,4x |
| Passo do corte, cúbica | 2,093 s | 0,081 s | 26x | 0,878 s | 0,042 s | 21x |
| Carregar o stack | 0,700 s | 0,508 s | 1,4x | 0,264 s | 0,104 s | 2,5x |
| Equalização | 2,496 s | 0,481 s | 5,2x | 0,304 s | 0,061 s | 5,0x |
| Escala de cinza | 0,669 s | 0,192 s | 3,5x | 0,064 s | 0,021 s | 3,0x |
| Inversão | 0,930 s | 0,347 s | 2,7x | 0,106 s | 0,045 s | 2,4x |
| Desfoque 3 px | 1,058 s | 0,370 s | 2,9x | 0,137 s | 0,046 s | 3,0x |
| Downsampling 50% | 0,584 s | 0,174 s | 3,4x | 0,056 s | 0,023 s | 2,4x |
| Recorte | 0,217 s | 0,180 s | 1,2x | 0,043 s | 0,022 s | 2,0x |

### Voxels

As duas versões não desenham a mesma coisa: a antiga mostrava uma amostra sorteada, e a nova mostra a superfície completa.

| Stack | Antes | Depois |
|---|---|---|
| 390 x 836, 1 px | 14,2 s para 4 mil dos 9,1 milhões de voxels | 0,46 s, completo (878 mil faces) |
| 390 x 836, 2 px | 13,9 s para 4 mil dos 1,1 milhão de voxels | 0,12 s, completo (239 mil faces) |
| 2048 x 1536, 2 px | 2,5 s para mil dos 9,8 milhões de voxels | 0,54 s, completo, reduzido para 3 px pelo limite de 2 milhões de faces |

O tempo antigo crescia quase com o quadrado do número de voxels. O limite padrão, de 500 mil, não foi medido: a extrapolação passa de um dia.

### Como repetir

```
python benchmarks/benchmark.py --stack PASTA_DO_STACK --csv maraging.csv
git worktree add ../rec3d-antigo 48c3d67
python benchmarks/benchmark.py --code ../rec3d-antigo --stack PASTA_DO_STACK --csv maraging.csv --voxels 1000 4000
```

Testes: `pip install pytest` e `python -m pytest`. No Linux sem tela, use `xvfb-run -a` antes do comando.

## Cuidados ao usar

- **Escala:** os campos pedem **unidade por pixel**. Na foto do Maraging, a barra de 100 µm mede cerca de 171 px, então o valor é 100 / 171 ≈ 0,58 µm/px. O número 1,72 é px/µm.
- **Porosidade:** a fração abaixo do threshold inclui tudo o que é escuro, como indentações, resina, contornos atacados e bordas do alinhamento. Recorte uma região limpa e ajuste o threshold antes de tratá-la como porosidade.
- **Espessura mínima:** toda camada tem pelo menos 1 px em Z. Com diferenças de 0,1 µm, use fator Z de 10 ou mais; com fator 1, as 10 camadas do Maraging ficam todas iguais.

## Limitações que continuam

- A opção de direção (Z+ / Z-) não altera o cálculo, e profundidades fora de ordem são aceitas sem aviso.
- Cada filtro regrava os arquivos. Em stacks JPG, isso perde um pouco de qualidade a cada aplicação.
- `voxel.py` contém só anotações antigas e não é usado pelo programa.
