<img src="assets/marca/logo-claro.png" alt="Rec3D" width="280">

# Rec3D
3D reconstruction from Z stack (for regular and irregular spacing)\
It uses three main libraries: CSV, PIL and PyVista.\
The reconstruction is based on a cube composed of 6 different images made from the stack.
## Images and *Z-Stacks*
The first important thing to note when using this code is that **every** image should have its name composed of two numbers and be formatted to png ("[x][x].png", ex.: *00.png; 01.png; 02.png [...]*).\
You can put the images on */image_stack/* directly, or put them in */image_stack_pre/* then run *image_equalizer.py*, which will average brightness levels for each image based on one image of the stack and save the outputs to */image_stack/* so you can run *gen_volume.py*
## Depth Data
In "**depth.csv**", you can find a csv file containing two columns: name and depth. The column "*name*" is functionally useless, it's purpose is to help organize and check if all different depths are correct. The column "*depth*" must be filled with float or integers numbers, in the unit you choose in the program.\
The depth function **relative** to the top-most number, associated with image 00, which means that each subsequent number must be **lesser than the previous**.

## Documentation
[Correções e benchmarks de dezembro de 2026](docs/correcoes-2026-12.md)

[Alinhamento, escala e projeto](docs/alinhamento-escala-projeto.md)

[Nova interface](docs/interface.md)

[Tratamento das fotos: etapas, filtros e benchmarks](docs/tratamentos.md)

[Relatório em PDF e Word](docs/relatorio.md)

[Abrir fotos, TIFF de várias páginas e CSV](docs/abrir-fotos.md)

[Testes de confiabilidade: o que o programa acerta e onde erra](docs/testes-de-confiabilidade.md)

[Identidade visual](docs/identidade-visual.md)

[Correções e desempenho](docs/melhorias-2026-12.md)

[Funções: medidas com nome, prefixos, operadores e exemplos](docs/funcoes.md)

[Medidas por foto e alturas calculadas](docs/medidas-por-foto.md)

[Idiomas](docs/idiomas.md)
