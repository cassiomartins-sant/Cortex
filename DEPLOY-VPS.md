# Deploy na VPS (Hostinger)

Como o SSH do seu provedor de internet é bloqueado, use o **terminal web** do painel Hostinger (hPanel → VPS → Terminal / SSH no navegador).

## Primeira instalação

```bash
cd ~
curl -fsSL -o deploy.sh https://raw.githubusercontent.com/cassiomartins-sant/Cortex/main/deploy.sh
chmod +x deploy.sh
./deploy.sh --bootstrap
nano ~/Cortex/.env   # token Telegram, seu user id, Gemini, TIMEZONE
cd ~/Cortex
./deploy.sh --install-service   # precisa sudo; instala systemd
```

Ou clone manualmente:

```bash
git clone https://github.com/cassiomartins-sant/Cortex.git ~/Cortex
cd ~/Cortex
chmod +x deploy.sh
./deploy.sh --bootstrap
nano .env
sudo ./deploy.sh --install-service
```

## Atualizar depois de um push

No terminal da VPS:

```bash
cd ~/Cortex && ./deploy.sh
```

O script usa a branch **`main`** por padrão. Para o bot com extensões pessoais, no `.env` da VPS:

```bash
DEPLOY_BRANCH=pessoal
```

Detalhes das branches: [docs/BRANCHES.md](docs/BRANCHES.md).

### Croqui (branch `pessoal`)

Gere uma chave gratuita em [enter.pollinations.ai](https://enter.pollinations.ai/) e no `.env`:

```bash
POLLINATIONS_API_KEY=sua_chave
```

Depois `./deploy.sh` (com `DEPLOY_BRANCH=pessoal`).

## Um bot só

Não rode o Cortex no PC **e** na VPS ao mesmo tempo — o Telegram aceita um polling por token.

## Logs

```bash
sudo journalctl -u cortex-bot -f
```