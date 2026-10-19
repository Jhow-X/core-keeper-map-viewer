# Core Keeper Map Viewer — comandos do projeto.
#
# Primeira vez:            make setup
# Abrir o visualizador:    make run
# Ver todos os comandos:   make  (ou make help)
#
# Os saves são encontrados sozinhos (Linux, Proton, Windows, macOS). Para outra
# pasta:  make run SAVE_DIR="/caminho/Core Keeper"

SHELL := /bin/bash
.DEFAULT_GOAL := help

# ---------------------------------------------------------------- configuração
PYTHON   ?= python3
HOST     ?= 127.0.0.1
PORT     ?= 8765
SAVE_DIR ?=
GAME_DIR ?=

VENV      := .venv
VENV_PY   := $(VENV)/bin/python
STAMP     := $(VENV)/.installed
DEV_STAMP := $(VENV)/.installed-dev

RUN_ARGS := --host $(HOST) --port $(PORT) $(if $(SAVE_DIR),--save-dir "$(SAVE_DIR)")

.PHONY: help setup run serve test game-data clean

# ---------------------------------------------------------------- comandos
help: ## Mostra os comandos
	@echo "Core Keeper Map Viewer"
	@echo
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z_-]+:.*## / {printf "  make %-10s %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo
	@echo "Variáveis: PORT=$(PORT)  HOST=$(HOST)  SAVE_DIR=<pasta de saves>  GAME_DIR=<pasta do jogo>"

setup: $(STAMP) ## Cria o ambiente Python (.venv) com as dependências

run: $(STAMP) ## Abre o visualizador no navegador
	$(VENV_PY) -m ckmapviewer $(RUN_ARGS)

serve: $(STAMP) ## Sobe o servidor sem abrir o navegador
	$(VENV_PY) -m ckmapviewer $(RUN_ARGS) --no-browser

test: $(STAMP) ## Roda os testes (CKMAP_TEST_WORLD=<arquivo .world.gzip> inclui um save real)
	$(VENV_PY) -m unittest discover -s tests -t . -v

game-data: $(DEV_STAMP) ## Re-extrai cores e nomes do jogo instalado (depois de uma atualização do jogo)
	$(VENV_PY) tools/extract_game_data.py $(if $(GAME_DIR),--game "$(GAME_DIR)")

clean: ## Apaga o ambiente Python e os caches
	rm -rf $(VENV)
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

# ---------------------------------------------------------------- ambiente
$(STAMP): requirements.txt
	$(PYTHON) -m venv $(VENV)
	$(VENV_PY) -m pip install --quiet --upgrade pip
	$(VENV_PY) -m pip install --quiet -r requirements.txt
	@touch $@

$(DEV_STAMP): $(STAMP) requirements-dev.txt
	$(VENV_PY) -m pip install --quiet -r requirements-dev.txt
	@touch $@
