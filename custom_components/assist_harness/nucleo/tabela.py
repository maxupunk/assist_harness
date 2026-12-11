"""Formato compacto das respostas (a principal economia de tokens).

Em vez de uma lista de objetos (cada linha repetindo todas as chaves), as
respostas usam colunas + linhas, números arredondados, datas curtas e sem
colunas vazias. Exemplo::

    {"u": "kWh", "g": "day", "y": 2026,
     "c": ["d", "solar", "grid_in"],
     "r": [["12-01", 19.1, 0.0], ["12-02", 16.8, 2.3]],
     "t": {"solar": 35.9, "grid_in": 2.3}}
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

Valor = float | int | str | None


def arredondar(valor: Any, casas: int) -> Any:
    """Arredonda números conforme a magnitude; mantém o resto como está."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return valor
    if isinstance(valor, int):
        return valor
    if abs(valor) >= 1000:
        return round(valor)
    arred = round(valor, casas)
    return int(arred) if casas == 0 else arred


def _vazia(valores: Iterable[Valor]) -> bool:
    return all(v is None or v == 0 for v in valores)


@dataclass(slots=True)
class Tabela:
    """Tabela colunar com rótulo na primeira coluna."""

    colunas: list[str]
    linhas: list[list[Valor]] = field(default_factory=list)
    extras: dict[str, Any] = field(default_factory=dict)

    def remover_colunas_vazias(self, manter: Sequence[str] = ()) -> None:
        """Remove colunas só com None/0 (exceto a de rótulo e ``manter``)."""
        indices = [
            i
            for i, nome in enumerate(self.colunas)
            if i == 0 or nome in manter or not _vazia(linha[i] for linha in self.linhas)
        ]
        if len(indices) == len(self.colunas):
            return
        self.colunas = [self.colunas[i] for i in indices]
        self.linhas = [[linha[i] for i in indices] for linha in self.linhas]

    def como_dict(self, casas: int) -> dict[str, Any]:
        """Serializa no formato compacto."""
        saida: dict[str, Any] = dict(self.extras)
        saida["c"] = self.colunas
        saida["r"] = [[arredondar(v, casas) for v in linha] for linha in self.linhas]
        return saida


def encurtar_rotulos(rotulos: Sequence[str]) -> tuple[list[str], int | None]:
    """Tira o ano de rótulos ISO quando todos são do mesmo ano.

    Devolve os rótulos curtos e o ano removido (ou None).
    """
    anos = {r[:4] for r in rotulos if len(r) >= 7 and r[4] == "-" and r[:4].isdigit()}
    if len(anos) != 1 or any(len(r) < 7 or r[4] != "-" for r in rotulos):
        return list(rotulos), None
    return [r[5:] for r in rotulos], int(anos.pop())


def totais(colunas: Sequence[str], linhas: Sequence[Sequence[Valor]], casas: int) -> dict[str, Any]:
    """Soma por coluna numérica (ignora a coluna de rótulo)."""
    resultado: dict[str, Any] = {}
    for i, nome in enumerate(colunas[1:], start=1):
        numeros = [linha[i] for linha in linhas if isinstance(linha[i], (int, float))]
        if numeros:
            resultado[nome] = arredondar(float(sum(numeros)), casas)
    return resultado


def limitar(itens: Sequence[Any], maximo: int) -> tuple[list[Any], int]:
    """Corta a lista e devolve quantos ficaram de fora."""
    return list(itens[:maximo]), max(0, len(itens) - maximo)


def tamanho_tokens(dados: Mapping[str, Any] | str) -> int:
    """Estimativa barata de tokens (≈ 4 caracteres por token)."""
    texto = dados if isinstance(dados, str) else json.dumps(dados, ensure_ascii=False, separators=(",", ":"))
    return max(1, len(texto) // 4)
