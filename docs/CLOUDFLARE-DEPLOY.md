# Atualizar a VPS sem SSH manual (Cloudflare Tunnel + webhook)

Objetivo: depois de configurar **uma vez**, você (ou o Cursor) atualiza o Cortex na Hostinger com **um comando no PC** — sem `nano`, sem `git pull` na VPS.

## Como funciona

```
[Seu PC / Cursor]  --HTTPS-->  [Cloudflare Tunnel]  -->  [VPS localhost:18787]
                                                              POST /deploy → ./deploy.sh
```

- O webhook **só escuta em `127.0.0.1`** (não fica aberto na internet sem o túnel).
- Proteção: segredo longo `DEPLOY_WEBHOOK_SECRET` (Bearer token).

---

## Parte A — VPS (uma vez, ~15 min)

Terminal web da Hostinger.

### 1. Código e segredo

```bash
cd ~/Cortex
git checkout pessoal
git pull --ff-only origin pessoal
```

Gere um segredo forte (copie a saída):

```bash
openssl rand -hex 32
```

Edite o `.env` da VPS:

```bash
nano ~/Cortex/.env
```

Adicione (cole o hex do passo anterior):

```env
DEPLOY_WEBHOOK_SECRET=cole_o_hex_aqui_muito_longo
DEPLOY_BRANCH=pessoal
```

`Ctrl+O`, Enter, `Ctrl+X`.

### 2. Serviço do webhook

Ajuste o usuário/caminho no unit se não for `/root/Cortex`:

```bash
sudo cp ~/Cortex/infra/systemd/cortex-deploy-webhook.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable cortex-deploy-webhook
sudo systemctl start cortex-deploy-webhook
curl -s http://127.0.0.1:18787/health
```

Deve retornar JSON com `"ok": true`.

### 3. Cloudflare Tunnel (`cloudflared`)

Instalação (Debian/Ubuntu na Hostinger):

```bash
curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb -o /tmp/cloudflared.deb
sudo dpkg -i /tmp/cloudflared.deb
cloudflared --version
```

**Opção 1 — domínio no Cloudflare (recomendado)**

1. Conta em [dash.cloudflare.com](https://dash.cloudflare.com), domínio na Cloudflare.
2. Zero Trust → Networks → Tunnels → Create tunnel.
3. Nome: `cortex-deploy`. Instale o conector na VPS com o comando que o painel mostrar.
4. Public Hostname: `deploy.seudominio.com` → URL `http://127.0.0.1:18787`.
5. Salve.

URL final do webhook: `https://deploy.seudominio.com/deploy`

**Opção 2 — teste rápido (URL temporária)**

```bash
cloudflared tunnel --url http://127.0.0.1:18787
```

O terminal mostra uma URL `https://….trycloudflare.com` — use `https://….trycloudflare.com/deploy` só para teste (muda ao reiniciar).

---

## Parte B — Seu PC (uma vez)

No `.env` do projeto **no Windows** (não commite):

```env
CORTEX_DEPLOY_WEBHOOK_URL=https://deploy.seudominio.com/deploy
CORTEX_DEPLOY_WEBHOOK_SECRET=mesmo_hex_da_VPS
```

### Disparar deploy

**PowerShell:**

```powershell
cd "c:\Projetos Cursor\Cortex"
.\scripts\trigger-vps-deploy.ps1
```

**Ou peça no chat do Cursor:** *“Atualiza a VPS do Cortex”* — o agente roda o script acima.

---

## Testes

| Onde | Comando |
|------|---------|
| VPS | `curl -s http://127.0.0.1:18787/health` |
| PC | `.\scripts\trigger-vps-deploy.ps1` |
| Bot | mensagem `/start` após deploy OK |

Se `401`: segredo diferente entre PC e VPS.  
Se `503`: falta `DEPLOY_WEBHOOK_SECRET` no `.env` da VPS.  
Se `500` no JSON: leia `log_tail` — erro do `git pull` ou `systemctl`.

---

## Segurança

- Use segredo **≥ 32 bytes** aleatórios.
- Não commite `DEPLOY_WEBHOOK_SECRET` nem `CORTEX_DEPLOY_WEBHOOK_*`.
- Opcional: Cloudflare Access no hostname do túnel (camada extra de login).

---

## O que o webhook **não** faz

- Não edita `.env` (tokens Telegram/Gemini/HF continuam só na VPS).
- Não expõe o banco SQLite.

Para mudar segredos, ainda use `nano ~/Cortex/.env` **uma vez**; depois só `./deploy.sh` via webhook para código novo.