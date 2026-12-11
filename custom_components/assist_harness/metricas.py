"""Métricas de uso: quantas chamadas e quantos tokens o harness entregou.

Servem para acompanhar o custo (sensores e diagnóstico) e para comparar o
modo direto com o roteado.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .nucleo.tabela import tamanho_tokens


@dataclass(slots=True)
class Metricas:
    """Contadores acumulados desde o início."""

    chamadas: dict[str, int] = field(default_factory=dict)
    tokens_entregues: int = 0
    chamadas_ia: int = 0
    tokens_ia: int = 0
    acertos_cache: int = 0
    erros: int = 0
    ouvintes: list[Callable[[], None]] = field(default_factory=list)

    def ouvir(self, ouvinte: Callable[[], None]) -> Callable[[], None]:
        """Registra um ouvinte; devolve a função que o remove."""
        self.ouvintes.append(ouvinte)
        return lambda: self.ouvintes.remove(ouvinte)

    def _avisar(self) -> None:
        for ouvinte in list(self.ouvintes):
            ouvinte()

    def registrar(
        self, ferramenta: str, resultado: Mapping[str, Any], *, erro: bool = False, cache: bool = False
    ) -> None:
        """Conta uma chamada de ferramenta e o tamanho entregue."""
        self.chamadas[ferramenta] = self.chamadas.get(ferramenta, 0) + 1
        self.tokens_entregues += tamanho_tokens(resultado)
        self.erros += int(erro)
        self.acertos_cache += int(cache)
        self._avisar()

    def registrar_ia(self, instrucoes: str) -> None:
        """Conta uma chamada à IA de decisão (tokens de entrada estimados)."""
        self.chamadas_ia += 1
        self.tokens_ia += tamanho_tokens(instrucoes)
        self._avisar()

    @property
    def total_chamadas(self) -> int:
        """Soma de todas as ferramentas."""
        return sum(self.chamadas.values())

    def como_dict(self) -> dict[str, Any]:
        """Para o diagnóstico."""
        return {
            "calls": dict(self.chamadas),
            "tokens_delivered": self.tokens_entregues,
            "decision_calls": self.chamadas_ia,
            "decision_tokens_in": self.tokens_ia,
            "cache_hits": self.acertos_cache,
            "errors": self.erros,
        }
