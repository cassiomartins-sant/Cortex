"""SQLite simples — tarefas, finanças, ideias."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_DB_PATH: Path | None = None


def configure(db_path: str | Path) -> None:
    global _DB_PATH
    _DB_PATH = Path(db_path)
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def _path() -> Path:
    if _DB_PATH is None:
        configure("./data/cortex.db")
    assert _DB_PATH is not None
    return _DB_PATH


@contextmanager
def _conn():
    conn = sqlite3.connect(_path())
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def init_db() -> None:
    with _conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tarefas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                descricao TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pendente',
                criada_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS financas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                descricao TEXT NOT NULL,
                valor REAL NOT NULL,
                categoria TEXT,
                tipo TEXT NOT NULL,
                data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS ideias (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conteudo TEXT NOT NULL,
                data TEXT NOT NULL
            );
            """
        )


# --- Tarefas ---


def add_tarefa(descricao: str) -> int:
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO tarefas (descricao, status, criada_em) VALUES (?, 'pendente', ?)",
            (descricao.strip(), _now()),
        )
        return int(cur.lastrowid)


def listar_tarefas_pendentes(limit: int = 50) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT id, descricao, status, criada_em FROM tarefas
            WHERE status = 'pendente'
            ORDER BY id ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def concluir_tarefa(tarefa_id: int) -> bool:
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE tarefas SET status = 'concluida' WHERE id = ? AND status = 'pendente'",
            (tarefa_id,),
        )
        return cur.rowcount > 0


def escolher_tarefa_foco() -> dict[str, Any] | None:
    """Uma tarefa pendente — preferência por descrição mais curta (mais simples)."""
    with _conn() as conn:
        row = conn.execute(
            """
            SELECT id, descricao, status, criada_em FROM tarefas
            WHERE status = 'pendente'
            ORDER BY LENGTH(descricao) ASC, id ASC
            LIMIT 1
            """
        ).fetchone()
    return dict(row) if row else None


# --- Finanças ---


def add_financa(
    descricao: str,
    valor: float,
    tipo: str,
    categoria: str | None = None,
) -> int:
    tipo = tipo.lower().strip()
    if tipo not in ("entrada", "saida"):
        raise ValueError("tipo deve ser 'entrada' ou 'saida'")
    with _conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO financas (descricao, valor, categoria, tipo, data)
            VALUES (?, ?, ?, ?, ?)
            """,
            (descricao.strip(), float(valor), categoria, tipo, _now()),
        )
        return int(cur.lastrowid)


def listar_financas_recentes(limit: int = 10) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT id, descricao, valor, categoria, tipo, data FROM financas
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


# --- Ideias ---


def add_ideia(conteudo: str) -> int:
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO ideias (conteudo, data) VALUES (?, ?)",
            (conteudo.strip(), _now()),
        )
        return int(cur.lastrowid)


def listar_ideias_recentes(limit: int = 10) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT id, conteudo, data FROM ideias ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]