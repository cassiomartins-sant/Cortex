# Deploy na VPS (Hostinger)

Como o SSH do seu provedor de internet pode ser bloqueado (ex. Starlink), use o **terminal web** do painel Hostinger (hPanel → VPS → Terminal / SSH no navegador).

**Acesso por chave para o Cursor/automação:** [docs/SSH-CHAVE-AGENTE.md](docs/SSH-CHAVE-AGENTE.md) (recomendado pela Hostinger; não use senha no chat).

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

**Sem comandos na VPS?** Configure uma vez o túnel Cloudflare + webhook: [docs/CLOUDFLARE-DEPLOY.md](docs/CLOUDFLARE-DEPLOY.md). Depois use `.\scripts\trigger-vps-deploy.ps1` no PC.

O script usa a branch **`main`** por padrão. Para o bot com extensões pessoais, no `.env` da VPS:

```bash
DEPLOY_BRANCH=pessoal
```

Detalhes das branches: [docs/BRANCHES.md](docs/BRANCHES.md).

### Croqui (branch `pessoal`)

Token em [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens) — fine-grained com **Make calls to Inference Providers** (só "Read" não basta):

```bash
HF_API_TOKEN=hf_...
```

Reinicie com `./deploy.sh` após salvar o `.env`.

## Um bot só

Não rode o Cortex no PC **e** na VPS ao mesmo tempo — o Telegram aceita um polling por token.

## Logs

```bash
sudo journalctl -u cortex-bot -f
```