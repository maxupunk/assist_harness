"""Serviços com fontes falsas: regras de negócio sem banco nem HA rodando."""

from datetime import datetime, timedelta, timezone

import pytest

from custom_components.assist_harness.nucleo.agregacao import Ponto
from custom_components.assist_harness.nucleo.busca import Candidato
from custom_components.assist_harness.nucleo.linha_tempo import Mudanca
from custom_components.assist_harness.servicos import (
    Ajustes,
    ErroFerramenta,
    Evento,
    Metadado,
    Resolvedor,
    ServicoBusca,
    ServicoDiario,
    ServicoEnergia,
    ServicoEstatisticas,
    ServicoHistorico,
)

FUSO = timezone(timedelta(hours=-3))
AGORA = datetime(2026, 12, 11, 18, 30, tzinfo=FUSO)


def d(dia, hora=0):
    return datetime(2026, 12, dia, hora, tzinfo=FUSO)


class Entidades:
    def __init__(self, lista):
        self.lista = lista

    def candidatos(self):
        return self.lista


ENTIDADES = Entidades(
    [
        Candidato("sensor.pv1", "Deye", None, (), "0", "kWh"),
        Candidato("sensor.lab_temp", "Temperatura Laboratório", "Laboratório", (), "24", "°C"),
        Candidato("sensor.cozinha_temp", "Temperatura Cozinha", "Cozinha", (), "26", "°C"),
        Candidato("sensor.casa_kwh", "Casa consumo", None, (), "5", "kWh"),
        Candidato("light.lab", "Luz Laboratório", "Laboratório", (), "off"),
    ]
)


class Estatisticas:
    def __init__(self, pontos, metas):
        self.pontos, self.metas, self.pedidos = pontos, metas, []

    async def metadados(self, ids):
        return {i: m for i, m in self.metas.items() if i in ids}

    async def series(self, ids, intervalo, periodo, unidades):
        self.pedidos.append((set(ids), periodo, unidades))
        return {i: p for i, p in self.pontos.items() if i in ids}


class Energia:
    def __init__(self, prefs):
        self.prefs = prefs

    async def preferencias(self):
        return self.prefs


PREFS = {
    "energy_sources": [
        {"type": "grid", "stat_energy_from": "sensor.imp", "stat_energy_to": "sensor.exp"},
        {"type": "solar", "stat_energy_from": "sensor.pv1"},
        {"type": "solar", "stat_energy_from": "sensor.pv2"},
    ],
    "device_consumption": [{"stat_consumption": "sensor.casa_kwh"}],
}


def ajustes():
    return Ajustes(agora=lambda: AGORA, casas=1, max_linhas=31)


def pontos_dia(*valores, inicio=1):
    return [Ponto(d(inicio + i), variacao=v) for i, v in enumerate(valores)]


async def test_energia_por_dia_com_casa_derivada_e_totais():
    estat = Estatisticas(
        {
            "sensor.pv1": pontos_dia(10, 12),
            "sensor.pv2": pontos_dia(5, 4),
            "sensor.imp": pontos_dia(1, 2),
            "sensor.exp": pontos_dia(6, 8),
            "sensor.casa_kwh": pontos_dia(7, 7.5),
        },
        {},
    )
    servico = ServicoEnergia(Energia(PREFS), estat, ENTIDADES, ajustes())
    r = await servico.executar({"start": "2026-12-01", "end": "2026-12-02", "group": "day"})
    assert r["c"] == ["d", "solar", "grid_in", "grid_out", "home", "Casa consumo"]
    assert r["r"] == [["12-01", 15.0, 1.0, 6.0, 10.0, 7.0], ["12-02", 16.0, 2.0, 8.0, 10.0, 7.5]]
    assert r["t"]["solar"] == 31.0 and r["u"] == "kWh" and r["y"] == 2026 and r["g"] == "day"
    ids, periodo, unidades = estat.pedidos[0]
    assert periodo == "day" and unidades == {"energy": "kWh"} and "sensor.pv2" in ids


async def test_energia_total_e_sem_painel():
    estat = Estatisticas({"sensor.pv1": pontos_dia(10, 12)}, {})
    r = await ServicoEnergia(Energia(PREFS), estat, ENTIDADES, ajustes()).executar({"start": "month", "group": "total"})
    assert r["r"] == [["total", 22.0, 22.0]] and "t" not in r
    with pytest.raises(ErroFerramenta, match="not configured"):
        await ServicoEnergia(Energia(None), estat, ENTIDADES, ajustes()).executar({})


async def test_energia_periodo_invalido_vira_erro_curto():
    servico = ServicoEnergia(Energia(PREFS), Estatisticas({}, {}), ENTIDADES, ajustes())
    with pytest.raises(ErroFerramenta, match="invalid"):
        await servico.executar({"start": "anteontem à noite"})


async def test_estatisticas_media_e_soma_por_nome():
    metas = {
        "sensor.lab_temp": Metadado("°C", tem_soma=False, tem_media=True),
        "sensor.casa_kwh": Metadado("kWh", tem_soma=True, tem_media=False),
    }
    pontos = {
        "sensor.lab_temp": [Ponto(d(1), media=24, minimo=20, maximo=28), Ponto(d(2), media=26, minimo=22, maximo=30)],
        "sensor.casa_kwh": pontos_dia(7, 8),
    }
    servico = ServicoEstatisticas(Estatisticas(pontos, metas), Resolvedor(ENTIDADES), ajustes())
    r = await servico.executar(
        {
            "entities": ["temperatura laboratório", "sensor.casa_kwh"],
            "start": "2026-12-01",
            "end": "2026-12-02",
            "group": "total",
        }
    )
    assert r["c"] == ["d", "lab_temp.avg", "lab_temp.min", "lab_temp.max", "casa_kwh"]
    assert r["r"] == [["total", 25.0, 20, 30, 15.0]]
    assert r["u"] == {"lab_temp": "°C", "casa_kwh": "kWh"}


async def test_estatisticas_sem_dados_e_ambiguo():
    servico = ServicoEstatisticas(Estatisticas({}, {}), Resolvedor(ENTIDADES), ajustes())
    with pytest.raises(ErroFerramenta, match="no long-term statistics"):
        await servico.executar({"entities": ["sensor.lab_temp"]})
    with pytest.raises(ErroFerramenta, match="ambiguous"):
        await servico.executar({"entities": ["temperatura"]})
    with pytest.raises(ErroFerramenta, match="not found"):
        await servico.executar({"entities": ["piscina"]})


async def test_desambiguacao_por_ia():
    async def escolher(texto, alternativas):
        return next(c for c in alternativas if c.entity_id == "sensor.cozinha_temp")

    resolvedor = Resolvedor(ENTIDADES, escolher)
    assert (await resolvedor.uma("temperatura")).entity_id == "sensor.cozinha_temp"


async def test_historico_discreto_e_numerico():
    class Historico:
        async def mudancas(self, entity_id, intervalo):
            if entity_id == "light.lab":
                return [
                    Mudanca(d(10, 22), "off"),
                    Mudanca(d(11, 8), "on"),
                    Mudanca(
                        d(
                            11,
                            9,
                        ),
                        "off",
                    ),
                ]
            return [Mudanca(d(11), "20"), Mudanca(d(11, 6), "30")]

    servico = ServicoHistorico(Historico(), Resolvedor(ENTIDADES), ajustes())
    luz = await servico.executar({"entity": "luz laboratório", "start": "today"})
    assert luz["hours"] == {"off": 17.5, "on": 1.0} and luz["changes"] == 2 and luz["last"][-1] == ["09:00", "off"]
    temp = await servico.executar({"entity": "sensor.lab_temp", "start": "today"})
    assert temp["min"] == 20 and temp["max"] == 30 and temp["u"] == "°C" and "hours" not in temp


async def test_diario_limita_e_filtra_area():
    pedidos = []

    class Diario:
        async def eventos(self, intervalo, ids):
            pedidos.append(ids)
            return [Evento(d(11, h), "light.lab", "Luz Laboratório", "turned on") for h in range(10)]

    servico = ServicoDiario(Diario(), ENTIDADES, Resolvedor(ENTIDADES), ajustes())
    r = await servico.executar({"start": "today", "area": "laboratório", "limit": 3})
    assert sorted(pedidos[0]) == ["light.lab", "sensor.lab_temp"]
    assert r["more"] == 7 and [linha[0] for linha in r["r"]] == ["07:00", "08:00", "09:00"]


async def test_busca():
    r = await ServicoBusca(ENTIDADES, ajustes()).executar({"query": "temperatura", "area": "cozinha"})
    assert r["c"] == ["id", "name", "state", "unit", "area"]
    assert r["r"] == [["sensor.cozinha_temp", "Temperatura Cozinha", "26", "°C", "Cozinha"]]
