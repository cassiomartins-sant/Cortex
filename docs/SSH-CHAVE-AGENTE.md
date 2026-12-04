# Acesso SSH por chave (Hostinger + agente de IA)

A Hostinger recomenda **chave pública** em vez de senha para automação — é o caminho certo.

## Ideia

| Peça | Onde fica | Pode compartilhar? |
|------|-----------|-------------------|
| **Chave privada** | Só no seu PC (`id_ed25519_cortex`) | **Nunca** (nem no chat com IA) |
| **Chave pública** | Painel Hostinger / `authorized_keys` na VPS | Sim |

O agente (Cursor) usa SSH **do seu computador**, com a chave privada que você guarda aí.

---

## 1. Criar par de chaves no Windows (PowerShell)

```powershell
ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\id_ed25519_cortex" -C "cortex-vps"
```

- Senha da chave (passphrase): opcional; se colocar, o agente só conecta quando você liberar o ssh-agent.
- Arquivos gerados:
  - `C:\Users\SeuUsuario\.ssh\id_ed25519_cortex` → **privada**
  - `C:\Users\SeuUsuario\.ssh\id_ed25519_cortex.pub` → **pública**

Mostrar a pública (para colar no painel):

```powershell
Get-Content "$env:USERPROFILE\.ssh\id_ed25519_cortex.pub"
```

---

## 2. Cadastrar na Hostinger

No **hPanel → VPS → SSH / Chaves SSH** (ou “Acesso SSH”):

1. Adicionar chave pública → cole o conteúdo de `.pub` (uma linha `ssh-ed25519 AAAA...`).
2. Associe ao usuário **root** (ou o usuário que você usa na VPS).

Se o painel não tiver isso, no **terminal web** da VPS:

```bash
mkdir -p ~/.ssh
chmod 700 ~/.ssh
nano ~/.ssh/authorized_keys
# cole a linha da chave pública, salve
chmod 600 ~/.ssh/authorized_keys
```

---

## 3. Testar do seu PC

```powershell
ssh -i "$env:USERPROFILE\.ssh\id_ed25519_cortex" root@SEU_IP_OU_HOST
```

Sem pedir senha da VPS = ok.

---

## 4. Usar com o Cursor (agente)

No chat, diga algo como:

- *“SSH na VPS: `root@IP`, chave em `C:\Users\Admin\.ssh\id_ed25519_cortex`”*

**Não envie** a chave privada nem senha da VPS no chat.

O agente pode rodar comandos remotos, por exemplo:

```bash
ssh -i ~/.ssh/id_ed25519_cortex -o StrictHostKeyChecking=accept-new root@IP 'cd ~/Cortex && ./deploy.sh'
```

(No PowerShell use o caminho completo da chave.)

---

## 5. Depois que tudo funcionar

- Desative login por senha na VPS (opcional, avançado).
- Troque a senha root se ela já foi colada em algum lugar.
- Para só atualizar o bot sem SSH: [CLOUDFLARE-DEPLOY.md](CLOUDFLARE-DEPLOY.md).

---

## O que o agente configura na VPS (checklist)

1. `git pull origin pessoal`
2. `HF_API_TOKEN` e `DEPLOY_BRANCH=pessoal` no `.env`
3. `./deploy.sh`
4. Log: `gerar_croqui: HF_API_TOKEN carregado`