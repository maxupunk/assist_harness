"""Busca e resolução de entidades por nome, apelido, área ou id.

Deixa a IA usar nomes naturais ("temperatura do laboratório") sem precisar
receber a lista de entidades no contexto — outra economia de tokens.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

_SEPARADOR = re.compile(r"[^a-z0-9]+")
_PALAVRAS_VAZIAS = frozenset(
    {"a", "o", "as", "os", "de", "da", "do", "das", "dos", "the", "of", "e", "em", "no", "na", "sensor"}
)


def normalizar(texto: str) -> str:
    """Minúsculas, sem acento, separadores viram espaço."""
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return _SEPARADOR.sub(" ", sem_acento.lower()).strip()


def _tokens(texto: str) -> set[str]:
    return {t for t in normalizar(texto).split() if t not in _PALAVRAS_VAZIAS}


@dataclass(frozen=True, slots=True)
class Candidato:
    """Entidade exposta que pode ser encontrada."""

    entity_id: str
    nome: str
    area: str | None = None
    apelidos: tuple[str, ...] = ()
    estado: str | None = None
    unidade: str | None = None

    @property
    def dominio(self) -> str:
        """Domínio (sensor, light...)."""
        return self.entity_id.split(".", 1)[0]


@dataclass(frozen=True, slots=True)
class Resolucao:
    """Resultado da resolução de um texto para uma entidade."""

    entidade: Candidato | None
    alternativas: tuple[Candidato, ...] = field(default_factory=tuple)

    @property
    def ambigua(self) -> bool:
        """True quando não houve vencedor claro."""
        return self.entidade is None and bool(self.alternativas)


def pontuar(consulta: str, candidato: Candidato) -> float:
    """Pontuação 0..1 de quão bem a consulta descreve o candidato."""
    alvo = normalizar(consulta)
    if not alvo:
        return 0.0
    if alvo == normalizar(candidato.entity_id) or consulta == candidato.entity_id:
        return 1.0
    nomes = [candidato.nome, *candidato.apelidos]
    if any(alvo == normalizar(n) for n in nomes):
        return 0.95
    pedidos = _tokens(consulta)
    if not pedidos:
        return 0.0
    texto = " ".join([*nomes, candidato.area or "", candidato.entity_id.split(".", 1)[-1]])
    disponiveis = _tokens(texto)
    acertos = sum(
        1
        for p in pedidos
        if p in disponiveis or any(d.startswith(p) or p.startswith(d) for d in disponiveis if len(d) > 3)
    )
    cobertura = acertos / len(pedidos)
    precisao = acertos / max(len(disponiveis), 1)
    return round(0.8 * cobertura + 0.2 * precisao, 4)


def buscar(
    consulta: str,
    candidatos: Iterable[Candidato],
    *,
    dominio: str | None = None,
    area: str | None = None,
    limite: int = 10,
    minimo: float = 0.5,
) -> list[Candidato]:
    """Candidatos ordenados por pontuação (filtrando domínio/área)."""
    area_n = normalizar(area) if area else None
    pontuados: list[tuple[float, Candidato]] = []
    for c in candidatos:
        if dominio and c.dominio != dominio:
            continue
        if area_n and normalizar(c.area or "") != area_n:
            continue
        nota = pontuar(consulta, c) if consulta else 1.0
        if nota >= minimo:
            pontuados.append((nota, c))
    pontuados.sort(key=lambda par: (-par[0], par[1].entity_id))
    return [c for _, c in pontuados[:limite]]


def resolver(consulta: str, candidatos: Sequence[Candidato], *, margem: float = 0.1) -> Resolucao:
    """Resolve um texto para uma entidade; devolve alternativas se ambíguo."""
    pontuados = sorted(((pontuar(consulta, c), c) for c in candidatos), key=lambda p: -p[0])
    pontuados = [p for p in pontuados if p[0] >= 0.5]
    if not pontuados:
        return Resolucao(None)
    melhor_nota, melhor = pontuados[0]
    segunda = pontuados[1][0] if len(pontuados) > 1 else 0.0
    if melhor_nota >= 0.95 or melhor_nota - segunda >= margem:
        return Resolucao(melhor)
    return Resolucao(None, tuple(c for _, c in pontuados[:5]))
