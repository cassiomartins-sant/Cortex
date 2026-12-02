"""Schemas e execução das ferramentas do agente (function calling)."""

from __future__ import annotations

import json
from typing import Any

import database as db

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "salvar_tarefa",
            "description": "Registra uma nova tarefa pendente (sem prazo, sem alertas).",
            "parameters": {
                "type": "object",
                "properties": {
                    "descricao": {"type": "string", "description": "O que fazer, em poucas palavras."}
                },
                "required": ["descricao"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "concluir_tarefa",
            "description": "Marca uma tarefa como concluída pelo id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tarefa_id": {"type": "integer", "description": "ID da tarefa."}
                },
                "required": ["tarefa_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_tarefas_pendentes",
            "description": (
                "Lista tarefas pendentes (uso interno). Nunca repasse a lista inteira ao usuário "
                "sem ele pedir explicitamente — e mesmo assim prefira resumir."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Máximo de itens (padrão 20)."}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "salvar_financa",
            "description": "Registra entrada ou saída financeira.",
            "parameters": {
                "type": "object",
                "properties": {
                    "descricao": {"type": "string"},
                    "valor": {"type": "number"},
                    "tipo": {"type": "string", "enum": ["entrada", "saida"]},
                    "categoria": {"type": "string", "description": "Opcional, ex: alimentação."},
                },
                "required": ["descricao", "valor", "tipo"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "salvar_ideia",
            "description": "Guarda uma ideia ou pensamento no estacionamento (tira da cabeça).",
            "parameters": {
                "type": "object",
                "properties": {
                    "conteudo": {"type": "string", "description": "Texto da ideia."}
                },
                "required": ["conteudo"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_financas_recentes",
            "description": "Últimos lançamentos financeiros.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Máximo (padrão 5)."}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_ideias_recentes",
            "description": "Últimas ideias guardadas.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Máximo (padrão 5)."}
                },
                "required": [],
            },
        },
    },
]


def executar_ferramenta(nome: str, argumentos: dict[str, Any]) -> str:
    try:
        if nome == "salvar_tarefa":
            tid = db.add_tarefa(argumentos["descricao"])
            return json.dumps({"ok": True, "tarefa_id": tid}, ensure_ascii=False)
        if nome == "concluir_tarefa":
            ok = db.concluir_tarefa(int(argumentos["tarefa_id"]))
            return json.dumps({"ok": ok}, ensure_ascii=False)
        if nome == "listar_tarefas_pendentes":
            limit = int(argumentos.get("limit", 20))
            return json.dumps(db.listar_tarefas_pendentes(limit), ensure_ascii=False)
        if nome == "salvar_financa":
            fid = db.add_financa(
                argumentos["descricao"],
                argumentos["valor"],
                argumentos["tipo"],
                argumentos.get("categoria"),
            )
            return json.dumps({"ok": True, "financa_id": fid}, ensure_ascii=False)
        if nome == "salvar_ideia":
            iid = db.add_ideia(argumentos["conteudo"])
            return json.dumps({"ok": True, "ideia_id": iid}, ensure_ascii=False)
        if nome == "listar_financas_recentes":
            limit = int(argumentos.get("limit", 5))
            return json.dumps(db.listar_financas_recentes(limit), ensure_ascii=False)
        if nome == "listar_ideias_recentes":
            limit = int(argumentos.get("limit", 5))
            return json.dumps(db.listar_ideias_recentes(limit), ensure_ascii=False)
        return json.dumps({"ok": False, "erro": f"ferramenta desconhecida: {nome}"})
    except Exception as e:
        return json.dumps({"ok": False, "erro": str(e)}, ensure_ascii=False)