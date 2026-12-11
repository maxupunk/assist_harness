"""Instruções e interpretação da IA de decisão (opcional).

A IA de decisão é um modelo barato (via AI Task) usado para:
- rotear: transformar a pergunta em até 3 chamadas de ferramenta, de modo que
  o modelo principal só vê UMA ferramenta (``ask``) em vez de cinco schemas;
- resumir: condensar resultados grandes antes de voltarem ao modelo principal;
- desambiguar: escolher a entidade certa quando o nome é ambíguo.

Aqui só ficam textos e validação (puros); a chamada ao AI Task fica na camada HA.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .busca import Candidato
from .catalogo import POR_NOME, ArgumentoInvalido, Especificacao, texto_catalogo, validar

MAX_CHAMADAS = 3
NENHUMA = "none"


@dataclass(frozen=True, slots=True)
class Chamada:
    """Chamada de ferramenta proposta pela IA de decisão."""

    ferramenta: str
    argumentos: dict[str, Any]


def instrucoes_roteamento(pergunta: str, especificacoes: tuple[Especificacao, ...], hoje: str) -> str:
    """Prompt curto para planejar as chamadas."""
    return (
        f"Today is {hoje}. Plan tool calls (max {MAX_CHAMADAS}) to answer the question "
        "with home data. Use entity names as written by the user; dates per formats. "
        'Reply JSON {"calls":[{"tool":..,"args":"<json object>"}]}; '
        "no calls if none apply.\n"
        f"Tools:\n{texto_catalogo(especificacoes)}\n"
        f"Question: {pergunta}"
    )


def interpretar_roteamento(dados: Any, permitidas: Sequence[str]) -> list[Chamada]:
    """Valida a resposta estruturada da IA de decisão."""
    if isinstance(dados, str):
        try:
            dados = json.loads(dados)
        except ValueError as erro:
            raise ArgumentoInvalido("decision AI returned invalid JSON") from erro
    chamadas: list[Chamada] = []
    for item in (dados or {}).get("calls", [])[:MAX_CHAMADAS]:
        nome = str(item.get("tool", ""))
        if nome not in permitidas:
            raise ArgumentoInvalido(f"decision AI chose unknown tool '{nome}'")
        brutos = item.get("args") or {}
        if isinstance(brutos, str):
            try:
                brutos = json.loads(brutos) if brutos.strip() else {}
            except ValueError as erro:
                raise ArgumentoInvalido(f"invalid args for {nome}") from erro
        chamadas.append(Chamada(nome, validar(POR_NOME[nome], dict(brutos))))
    return chamadas


def instrucoes_resumo(pergunta: str, dados: Mapping[str, Any], max_palavras: int) -> str:
    """Prompt para condensar um resultado grande mantendo os números."""
    compacto = json.dumps(dados, ensure_ascii=False, separators=(",", ":"))
    return (
        f"Summarize the data to answer the question in at most {max_palavras} words. "
        "Keep exact numbers, units and dates needed for the answer; no advice.\n"
        f"Question: {pergunta}\nData: {compacto}"
    )


def instrucoes_escolha(texto: str, alternativas: Sequence[Candidato]) -> str:
    """Prompt para escolher a entidade certa entre alternativas."""
    linhas = "\n".join(f"{c.entity_id}: {c.nome}" + (f" ({c.area})" if c.area else "") for c in alternativas)
    return f'Which entity best matches "{texto}"? Answer the entity_id or "{NENHUMA}".\n{linhas}'
