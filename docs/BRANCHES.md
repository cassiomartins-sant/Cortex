# Branches do Cortex

## Modelo

| Branch   | Conteúdo |
|----------|----------|
| **`main`** | Cortex **completo** para qualquer usuário: comportamento, constituição, modos, tools universais e visão de imagens. **Não** é uma versão “capada”. |
| **`pessoal`** | **`main` + delta do seu perfil** (marcenaria, croquis, textos/default que citam sua rotina). Sempre contém **100%** do que está na `main`. |

Regra de ouro: **fora da `main` só o que é muito específico de você** (nomes de projetos/negócio, profissão, fluxos e tools que não servem um usuário genérico). **Não** remover da `main` instruções de treinamento/comportamento que aplicam a todos.

## O que fica na `main` (manter — é “dados de treinamento” universal)

Tudo que ensina **como o Cortex age**, para qualquer pessoa:

- `CONSTITUICAO`, `INTEGRIDADE_DADOS`, `GOVERNANCA_REGRAS`, `REGRA_DATA_HOJE`, `BASE_SYSTEM`, `MODE_EXTRA` (captura silenciosa, tempo livre, destravar, debugar, fechamento, pactos, rotinas, etc.).
- Tools de produtividade: pactos, rotinas, tarefas, finanças, ideias (projeto **livre**), memória, regras aprendidas, tempo livre, áudio, **visão** (ler foto e extrair dados com integridade).
- Esquema SQLite, histórico de chat, blocos de memória/regras injetados no system prompt em runtime (`database.py`).

Memórias e regras **do usuário** ficam no banco (`data/cortex.db`), não no Git — isso vale em ambas as branches.

## O que vai em cada branch

### Commits na `main`

- Melhorias de comportamento, novos modos, constituição, tools **reutilizáveis**, bugs, docs, deploy.
- Exemplos em schemas: neutros ou genéricos (“nome do projeto”), **sem** MaderArte, Marcenaria como padrão, nem sua profissão.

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

- [ ] Mudança na `main`? Mantém constituição/modos/prompts universais; **só** evita o que é do seu perfil (marcenaria, nomes de projetos seus, tool `gerar_croqui`, legenda `/start` pessoal).
- [ ] Mudança só pessoal? Commit só na `pessoal`.
- [ ] Atualizou a `main`? Rode sync e push da `pessoal`.