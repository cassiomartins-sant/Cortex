# Cortex

Bot Telegram para foco, pactos, tarefas, finanças e memória — pensado para quem precisa de parceiro de execução sem culpa (TDAH-friendly).

## Início rápido

1. Clone a branch **`main`** (uso genérico) ou **`pessoal`** (fork com extensões do maintainer).
2. `cp .env.example .env` e preencha Telegram + LLM.
3. `pip install -r requirements.txt` e `python main.py`.

Deploy na VPS: [DEPLOY-VPS.md](DEPLOY-VPS.md).  
Atualizar **sem SSH manual**: [docs/CLOUDFLARE-DEPLOY.md](docs/CLOUDFLARE-DEPLOY.md).

## Branches

- **`main`** — produto completo (comportamento + tools universais); sem referências ao perfil do autor.
- **`pessoal`** — `main` + extensões específicas do autor (ex. marcenaria/croqui).

Fluxo de desenvolvimento e sync entre branches: **[docs/BRANCHES.md](docs/BRANCHES.md)**.