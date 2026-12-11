"""Cache curto de respostas: a mesma pergunta na mesma conversa não reconsulta."""

from __future__ import annotations

import json
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from typing import Any


def chave(ferramenta: str, argumentos: Mapping[str, Any]) -> str:
    """Chave estável independente da ordem dos argumentos."""
    return ferramenta + json.dumps(argumentos, sort_keys=True, ensure_ascii=False, default=str)


class CacheTTL:
    """LRU com validade; relógio injetável para testes."""

    def __init__(self, ttl: float, maximo: int = 64, relogio: Callable[[], float] = time.monotonic) -> None:
        """Inicializa o cache."""
        self._ttl = ttl
        self._maximo = maximo
        self._relogio = relogio
        self._itens: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self.acertos = 0
        self.falhas = 0

    def obter(self, k: str) -> Any | None:
        """Valor válido ou None."""
        if self._ttl <= 0:
            return None
        item = self._itens.get(k)
        if item is None or self._relogio() - item[0] > self._ttl:
            self._itens.pop(k, None)
            self.falhas += 1
            return None
        self._itens.move_to_end(k)
        self.acertos += 1
        return item[1]

    def guardar(self, k: str, valor: Any) -> None:
        """Guarda o valor, descartando o mais antigo se cheio."""
        if self._ttl <= 0:
            return
        self._itens[k] = (self._relogio(), valor)
        self._itens.move_to_end(k)
        while len(self._itens) > self._maximo:
            self._itens.popitem(last=False)

    def limpar(self) -> None:
        """Esvazia o cache."""
        self._itens.clear()
