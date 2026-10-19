# Core Keeper Map Viewer

Visualizador dos mapas do **Core Keeper** no navegador. Lê direto os arquivos
de save do jogo, sem mod e sem precisar abrir o jogo, e mostra o mapa como um
mapa interativo: zoom, legenda, busca, linha do tempo da exploração e
exportação em PNG.

Tem também um **editor de inventário** dos personagens. É a única parte que
escreve nos saves, e só quando você clica em "Salvar no jogo" (veja abaixo).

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

## Editor de inventário

Na aba **Inventário**, escolha um personagem e o inventário aparece como no
jogo: os três conjuntos de equipamento, bolsa, pet, lanterna, roupas visuais,
lixeira, barra rápida, inventário e as quatro algibeiras, com os ícones e as
quantidades.

- **Clique num espaço** para editar a quantidade (até 9.999 por pilha) ou a
  durabilidade (com o botão Reparar), ou para esvaziá-lo (tecla Delete).
- **Adicionar item**: busque pelo nome, em português ou inglês, e clique. O
  item vai para o espaço selecionado ou para o primeiro livre. Com um espaço
  de equipamento selecionado, a lista mostra só o que cabe nele (só
  capacetes no capacete, e assim por diante).
- **Arraste** para mover ou trocar itens de lugar; pilhas iguais se somam.
  Segure Ctrl ao soltar para copiar.
- As mudanças ficam só na página até você clicar em **Salvar no jogo**; os
  espaços alterados ficam marcados, e "Desfazer tudo" volta ao arquivo.

Para não estragar um save:

- **Feche o Core Keeper antes de salvar.** O jogo guarda o personagem na
  memória e gravaria por cima da edição, então o botão fica desativado
  enquanto ele está aberto.
- **Antes de cada gravação, o arquivo anterior é copiado** para
  `~/.local/share/core-keeper-map-viewer/backups/` (no Windows,
  `%LOCALAPPDATA%\core-keeper-map-viewer\backups`). Para voltar atrás, é só
  copiar o backup de volta para `saves/<n>.json`.
- **Só o inventário é reescrito.** O resto do arquivo continua byte a byte
  como o jogo deixou. Tudo é conferido de novo no servidor antes de gravar:
  item conhecido, quantidade válida, item certo no espaço de equipamento e
  arquivo sem mudanças desde que a página o leu.
- **Dados extras vão junto com o item.** O nome e os talentos de um pet, por
  exemplo, acompanham o item quando você o move. Trocar o item descarta esses
  dados, e um pet adicionado pelo editor entra sem nome nem talentos.
- **Entrar de novo no mesmo mundo:** o jogo normalmente usa a cópia do
  inventário guardada no próprio mundo. Ao salvar, o editor marca a última
  partida do personagem como encerrada (o mesmo que o jogo faz ao sair
  normalmente), e assim o jogo carrega o inventário editado.
- **Só o próprio computador pode salvar.** Com `HOST=0.0.0.0` dá para ver o
  inventário de outro aparelho, mas não gravar. Outros sites abertos no
  navegador também não conseguem gravar.

O editor mexe no inventário do personagem. Os baús ficam dentro do arquivo do
mundo, num formato binário, e não são editáveis.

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

As cores do mapa, os nomes em português e a lista de itens vêm de
`ckmapviewer/data/game_data.json`, extraído do jogo instalado. Os ícones dos
itens vão para `ckmapviewer/data/items.png`. Esse arquivo fica fora do git,
porque é arte do jogo, então **rode `make game-data` uma vez depois de clonar**
para o editor de inventário mostrar os ícones. Rode de novo depois de uma
atualização do Core Keeper que mude biomas, blocos ou itens:

```bash
make game-data                                   # acha o jogo da Steam sozinho
make game-data GAME_DIR="/caminho/Core Keeper"   # ou indica a pasta do jogo
```

Isso instala UnityPy e dnfile no `.venv` (só para esse comando) e reescreve os
dois arquivos; o servidor aberto já passa a usar os dados novos.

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
| `saves/<n>.json` | personagem: inventário, habilidades e os servidores em que jogou |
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
`inventory.py` lê e grava o inventário dos personagens, `server.py` serve a
página e a API, e `static/` é a página.

O inventário do jogador tem 130 espaços, na ordem em que o jogo os cria
(`InventoryConverter`):

| Espaços | Conteúdo |
| --- | --- |
| 0–49 | barra rápida e inventário |
| 50 | saída de criação |
| 51–57 | conjunto de equipamento 1 |
| 58 | bolsa |
| 59–64 | venda |
| 65 | lixeira |
| 66–68 | roupas visuais |
| 69–82 | conjuntos 2 e 3 |
| 83 | pet |
| 84 | lanterna |
| 85 | melhoria |
| 86–129 | quatro algibeiras: cada uma é o espaço da algibeira mais os 10 espaços de dentro dela |
