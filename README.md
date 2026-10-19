# Core Keeper Map Viewer

Visualizador dos mapas do **Core Keeper** no navegador. Lê direto os arquivos
de save do jogo, sem mod e sem precisar abrir o jogo, e mostra o mapa como um
mapa interativo: zoom, legenda, busca, linha do tempo da exploração e
exportação em PNG.

É uma ferramenta à parte: só **lê** os saves, nunca escreve neles.

## Como usar

Precisa de Python 3.10+ e `make`.

```bash
make setup   # cria o .venv com as dependências (só na primeira vez)
make run     # abre o visualizador no navegador
```

As pastas de saves são encontradas sozinhas (Linux nativo, Proton/Steam Play,
Windows e macOS), com todos os mundos e mapas de todos os personagens. Outras
opções:

```bash
make run PORT=9000                          # outra porta
make run SAVE_DIR="/caminho/Core Keeper"    # outra pasta de saves
make serve                                  # só o servidor, sem abrir o navegador
make help                                   # todos os comandos
```

Para abrir no celular, na mesma rede: `make run HOST=0.0.0.0` e acesse
`http://<ip-do-pc>:8765`. Qualquer um na rede consegue ver os mapas enquanto
o servidor estiver aberto.

## O que ele faz

- **Todos os mapas, automaticamente**: cada mundo da pasta de saves, com o mapa
  compartilhado do mundo e o mapa de cada personagem, além dos mapas de
  servidores online em que você jogou. Dá para ligar e desligar cada camada.
- **Revelar o mapa inteiro**: mostra todo o terreno que o jogo já gerou,
  lido do arquivo do mundo, com a opção de escurecer o que você ainda não
  explorou (veja os limites abaixo).
- **Legenda e marcadores**: Núcleo, chefes, locais com nome (masmorras,
  ruínas…), marcos e portais, mercadores, seus marcadores, camas, baús,
  bancadas, depósitos de minério e curiosidades. Cada categoria liga e
  desliga na legenda; marcadores próximos viram um grupo com contador, e
  clicar no grupo aproxima.
- **Busca**: digite o nome de um chefe, local, mercador, baú… (atalho `/`) e
  clique no resultado para ir até ele.
- **O que tem em cada bloco**: passando o mouse aparecem as coordenadas, o
  bioma e o tipo de bloco, e quando ele foi descoberto.
- **Recência**: pinta o mapa da exploração mais antiga (roxo) para a mais
  recente (amarelo).
- **Linha do tempo**: arraste (ou aperte Reproduzir) para ver como o mapa foi
  sendo revelado.
- **Atualiza sozinho** quando o jogo salva, com o jogo aberto.
- **Exportar PNG** do mapa inteiro, de 1 a 8 pixels por bloco, com ou sem os
  marcadores.
- **Grade com as coordenadas dos blocos** (o Núcleo fica em 0, 0). O link da
  página guarda a posição (`#x,y,zoom`), então dá para salvar um lugar
  específico nos favoritos.

Navegação: arrastar, roda do mouse, duplo clique, pinça no celular, setas
e `+`/`-` no teclado; `0` enquadra o mapa.

## Limites

**"Revelar o mapa inteiro" mostra só o que o jogo já gerou.** O Core Keeper
gera o mundo aos poucos, a partir da semente, quando algum jogador chega
perto; o resto do mundo ainda não existe no arquivo. Então o visualizador
revela todo o terreno gerado (que costuma ser bem maior do que o explorado),
mas não as áreas aonde ninguém chegou perto. Gerar essas áreas exigiria
rodar o gerador do jogo, que só existe dentro dele. Os Titãs e alguns locais
importantes aparecem mesmo assim, porque o jogo guarda a posição deles desde
a criação do mundo.

**Zoom sem perder qualidade.** O mapa do jogo tem um pixel por bloco, e o
visualizador desenha cada bloco como um quadrado nítido em qualquer zoom (até
64× na tela), com uma grade fina entre os blocos de perto. Para ter uma imagem
grande fora do navegador, use a exportação com 8 pixels por bloco. As texturas
de verdade dos blocos não são usadas: o mapa mostra as cores do mapa do jogo.

## Atualização do jogo

As cores do mapa e os nomes em português vêm de
`ckmapviewer/data/game_data.json`, extraído do jogo instalado. Depois de uma
atualização do Core Keeper que mude biomas, blocos ou itens:

```bash
make game-data                                   # acha o jogo da Steam sozinho
make game-data GAME_DIR="/caminho/Core Keeper"   # ou indica a pasta do jogo
```

Isso instala UnityPy e dnfile no `.venv` (só para esse comando) e reescreve o
arquivo.

## Testes

```bash
make test
CKMAP_TEST_WORLD="<pasta de saves>/worlds/0.world.gzip" make test   # inclui um save real
```

## Como funciona

Os saves ficam em `~/.config/unity3d/Pugstorm/Core Keeper/Steam/<id>/` (no
Windows, `%USERPROFILE%\AppData\LocalLow\Pugstorm\Core Keeper\Steam\<id>\`):

| Arquivo | O que é |
| --- | --- |
| `worldinfos/<n>.worldinfo` | nome, semente e modo de cada mundo |
| `saves/<n>.json` | personagens e os servidores em que jogaram |
| `servermaps/<n>.mapparts.gzip` | mapa compartilhado do mundo |
| `maps/<personagem>/<n>.mapparts.gzip` | mapa explorado de cada personagem |
| `worlds/<n>.world.gzip` | o mundo em si |

Os `mapparts` são JSON em gzip com pedaços de 256×256 blocos em PNG, mais um
PNG com a data em que cada bloco foi visto. O arquivo do mundo, apesar do
nome, é Brotli com o formato de serialização de entidades da Unity (DOTS);
o visualizador lê dele os sub-mapas de 64×64 blocos e as posições dos
objetos, e pinta cada bloco com a mesma regra de prioridade de camadas que o
jogo usa no mapa.

O código fica em `ckmapviewer/`: `saves.py` acha e lê os saves, `world.py` lê
o arquivo do mundo, `terrain.py` desenha o terreno e monta os marcadores,
`server.py` serve a página e a API, e `static/` é a página.
