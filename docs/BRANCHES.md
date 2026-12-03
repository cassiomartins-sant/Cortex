# Branches do Cortex

## Modelo

| Branch   | Conteúdo |
|----------|----------|
| **`main`** | Núcleo **genérico**: qualquer pessoa pode clonar, configurar `.env` e usar. Sem profissão, projetos ou fluxos pessoais no código. |
| **`pessoal`** | **`main` + extensões do seu perfil** (ex.: marcenaria, `gerar_croqui`). Sempre deve **conter** tudo que está na `main`. |

Regra de ouro: **nunca commitar na `main` algo que só faça sentido para você.** Personalização fica só na `pessoal`.

## O que vai em cada branch

### Só na `main` (ou em PRs para `main`)

- Pactos, rotinas, tarefas, tempo livre, finanças, ideias com **projeto livre**, memória, regras, áudio, visão de imagens **genérica**.
- Correções de bug, refactors, docs e deploy que servem a todos.
- Novas tools **reutilizáveis** (sem prompt fixo “Marcenaria”, “MaderArte”, etc.).

### Só na `pessoal` (commits exclusivos)

- Tools e prompts ligados ao **seu** uso (croqui, projeto fixo `Marcenaria`, legendas padrão de foto, textos do `/start` personalizados).
- Dependências extras (`httpx` para Pollinations, etc.) quando forem só para essas tools.

### Fluxo de feature nova

**Feature genérica**

1. Trabalhe em `main` (ou branch `feat/...` aberta a partir de `main`).
2. Commit + push em `main`.
3. Atualize a `pessoal` com o script de sync (abaixo).

**Feature só sua**

1. Certifique-se de que `pessoal` já está em dia com `main` (sync).
2. Commit + push **apenas** em `pessoal`.

**Feature genérica + ajuste pessoal**

1. Land na `main` primeiro.
2. Sync `pessoal` ← `main`.
3. Commit do ajuste pessoal em `pessoal`.

## Manter `pessoal` em cima da `main`

Depois de cada push na `main`, na máquina ou na VPS:

**Linux / macOS / VPS**

```bash
./scripts/sync-pessoal-from-main.sh
git push origin pessoal
```

**Windows (PowerShell)**

```powershell
.\scripts\sync-pessoal-from-main.ps1
git push origin pessoal
```

O script faz `fetch`, checkout `pessoal` e `merge origin/main` (fast-forward ou merge commit). Se houver conflito, resolva, commit e push.

## Deploy

- Repositório público / colaboradores: deploy da **`main`** (`DEPLOY_BRANCH=main` ou omitir no `.env`).
- Seu bot na VPS: **`DEPLOY_BRANCH=pessoal`** no `.env` da VPS; `./deploy.sh` lê essa variável.

Não rode o mesmo token no PC e na VPS ao mesmo tempo.

## Checklist rápido antes de push

- [ ] Mudança na `main`? Nenhuma string de projeto/profissão pessoal em `agent.py`, `tools.py`, `main.py`, `database.py`.
- [ ] Mudança só pessoal? Commit só na `pessoal`.
- [ ] Atualizou a `main`? Rode sync e push da `pessoal`.