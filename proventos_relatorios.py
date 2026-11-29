import os
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from urllib.request import Request, urlopen

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
ARQUIVO_ESTADO = "ultimo_provento.json"
FUSO_BR = timezone(timedelta(hours=-3))
DIAS_ANTECEDENCIA_LOTE = [4, 3, 2, 1]

# Feriados nacionais fixos e móveis relevantes (MM-DD ou YYYY-MM-DD)
FERIADOS_FIXOS = {
    "01-01",  # Confraternização Universal
    "04-21",  # Tiradentes
    "05-01",  # Dia do Trabalho
    "09-07",  # Independência do Brasil
    "10-12",  # Nossa Senhora Aparecida
    "11-02",  # Finados
    "11-15",  # Proclamação da República
    "11-20",  # Consciência Negra
    "12-25",  # Natal
}

FERIADOS_MOVEIS_2026 = {
    "2026-02-16",  # Carnaval
    "2026-02-17",  # Carnaval
    "2026-04-03",  # Sexta-feira Santa
    "2026-06-04",  # Corpus Christi
}

FERIADOS_MOVEIS_2027 = {
    "2027-02-08",  # Carnaval
    "2027-02-09",  # Carnaval
    "2027-03-26",  # Sexta-feira Santa
    "2027-05-27",  # Corpus Christi
}

FERIADOS_MOVEIS = FERIADOS_MOVEIS_2026 | FERIADOS_MOVEIS_2027

# Padrão mensal de Data-Com (dia base; "ultimo" = último dia do mês)
# Último provento pago em R$ por cota
FIIS_AGENDA = {
    "GGRC11": {"dia_base": 2, "ultimo_provento": 0.1000},
    "BTCI11": {"dia_base": 8, "ultimo_provento": 0.0850},
    "SNAG11": {"dia_base": 14, "ultimo_provento": 0.1200},
    "SNFZ11": {"dia_base": 14, "ultimo_provento": 0.1000},
    "SNEL11": {"dia_base": 14, "ultimo_provento": 0.1000},
    "ALZR11": {"dia_base": 17, "ultimo_provento": 0.0850},
    "HGBS11": {"dia_base": "ultimo", "ultimo_provento": 0.1700},
    "KNSC11": {"dia_base": "ultimo", "ultimo_provento": 0.0800},
    "MXRF11": {"dia_base": "ultimo", "ultimo_provento": 0.0950},
    "GARE11": {"dia_base": "ultimo", "ultimo_provento": 0.0830},
    "PORD11": {"dia_base": "ultimo", "ultimo_provento": 0.0935},
}

ATIVOS_NOTICIAS = [
    "BBAS3", "BBSE3", "BBDC3", "BBDC4", "CXSE3", "ITSA4",
    "KLBN4", "CMIG4", "POMO4", "ISAE4", "TAEE4", "SAPR4",
    "JHSF3", "COIN11",
]


def eh_feriado(data):
    if data.strftime("%Y-%m-%d") in FERIADOS_MOVEIS:
        return True
    return data.strftime("%m-%d") in FERIADOS_FIXOS


def eh_dia_util(data):
    return data.weekday() < 5 and not eh_feriado(data)


def ajustar_dia_util_anterior(data):
    atual = data
    while not eh_dia_util(atual):
        atual -= timedelta(days=1)
    return atual


def subtrair_dias_uteis(data_final, dias):
    atual = data_final
    restantes = dias
    while restantes > 0:
        atual -= timedelta(days=1)
        if eh_dia_util(atual):
            restantes -= 1
    return atual


def ultimo_dia_do_mes(ano, mes):
    if mes == 12:
        return datetime(ano, 12, 31).date()
    return (datetime(ano, mes + 1, 1) - timedelta(days=1)).date()


def data_com_prevista_no_mes(ano, mes, dia_base):
    if dia_base == "ultimo":
        base = ultimo_dia_do_mes(ano, mes)
    else:
        ultimo = ultimo_dia_do_mes(ano, mes).day
        dia_seguro = min(int(dia_base), ultimo)
        base = datetime(ano, mes, dia_seguro).date()
    return ajustar_dia_util_anterior(base)


def carregar_estado():
    padrao = {"alertas_lote_enviados": [], "noticias_enviadas": []}
    if not os.path.exists(ARQUIVO_ESTADO):
        return padrao
    try:
        with open(ARQUIVO_ESTADO, "r", encoding="utf-8") as f:
            dados = json.load(f)
    except Exception:
        return padrao

    if not isinstance(dados, dict):
        return padrao

    if not isinstance(dados.get("alertas_lote_enviados"), list):
        dados["alertas_lote_enviados"] = []
    if not isinstance(dados.get("noticias_enviadas"), list):
        dados["noticias_enviadas"] = []
    return dados


def salvar_estado(estado):
    if not isinstance(estado, dict):
        estado = {"alertas_lote_enviados": [], "noticias_enviadas": []}
    estado["alertas_lote_enviados"] = list(estado.get("alertas_lote_enviados", []))[-160:]
    estado["noticias_enviadas"] = list(estado.get("noticias_enviadas", []))[-300:]
    with open(ARQUIVO_ESTADO, "w", encoding="utf-8") as f:
        json.dump(estado, f, ensure_ascii=False, indent=2)


def enviar_telegram(texto):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        print("Aviso: TELEGRAM_TOKEN ou TELEGRAM_CHAT_ID não configurados.")
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = json.dumps({
        "chat_id": TELEGRAM_CHAT_ID,
        "text": texto,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }).encode("utf-8")
    req = Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urlopen(req, timeout=20) as resp:
        if resp.status < 200 or resp.status >= 300:
            raise RuntimeError(f"Falha no Telegram: HTTP {resp.status}")
    return True


def obter_itens_em_janela(hoje):
    itens = []
    for ticker, info in FIIS_AGENDA.items():
        candidatos = [
            data_com_prevista_no_mes(hoje.year, hoje.month, info["dia_base"]),
        ]
        if hoje.month == 12:
            candidatos.append(
                data_com_prevista_no_mes(hoje.year + 1, 1, info["dia_base"])
            )
        else:
            candidatos.append(
                data_com_prevista_no_mes(hoje.year, hoje.month + 1, info["dia_base"])
            )

        for data_com in candidatos:
            for dias_antes in DIAS_ANTECEDENCIA_LOTE:
                data_aviso = subtrair_dias_uteis(data_com, dias_antes)
                if hoje == data_aviso:
                    itens.append({
                        "ticker": ticker,
                        "data_com": data_com,
                        "dias_restantes": dias_antes,
                        "ultimo_provento": info["ultimo_provento"],
                    })
                    break
            else:
                continue
            break

    itens.sort(key=lambda x: (x["dias_restantes"], x["data_com"], x["ticker"]))
    return itens


def montar_mensagem_lote(hoje, itens):
    linhas = [
        f"<b>Radar Data-Com (4, 3, 2 e 1 d.u.) — {hoje.strftime('%d/%m/%Y')}</b>",
        "",
    ]
    for item in itens:
        valor_fmt = f"R$ {item['ultimo_provento']:.4f}".replace(".", ",")
        data_fmt = item["data_com"].strftime("%d/%m")
        d_rest = item["dias_restantes"]
        aviso_extra = " (amanhã é Data-Com)" if d_rest == 1 else ""
        linhas.append(
            f"• <b>{item['ticker']}</b> — Data-Com: <b>{data_fmt}</b> | "
            f"Faltam: <b>{d_rest} d.u.</b>{aviso_extra} | Últ. prov.: {valor_fmt}"
        )
    linhas.append("")
    linhas.append("Conferir P/VP e cotação antes da compra.")
    return "\n".join(linhas)


def buscar_noticias_recentes(ativo, horas=36):
    query = quote(f'"{ativo}" (dividendo OR JCP OR provento OR "data com" OR "data-com" OR comunicado)')
    url = f"https://news.google.com/rss/search?q={query}&hl=pt-BR&gl=BR&ceid=BR:pt-419"
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=15) as resp:
        xml_data = resp.read()

    root = ET.fromstring(xml_data)
    limite = datetime.now(timezone.utc) - timedelta(hours=horas)
    achados = []

    for item in root.findall(".//item"):
        titulo = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_date_raw = (item.findtext("pubDate") or "").strip()
        if not titulo or not link:
            continue

        try:
            pub_dt = datetime.strptime(pub_date_raw, "%a, %d %b %Y %H:%M:%S %Z").replace(
                tzinfo=timezone.utc
            )
            if pub_dt < limite:
                continue
        except ValueError:
            pass

        achados.append((titulo, link))
    return achados


def main():
    hoje = datetime.now(FUSO_BR).date()
    estado = carregar_estado()

    # 1. Alerta consolidado em lote para FIIs/Fiagros (4, 3, 2 e 1 dia útil antes)
    itens_lote = obter_itens_em_janela(hoje)
    if itens_lote:
        chave_lote = f"{hoje.isoformat()}|" + ",".join(
            f"{i['ticker']}:{i['data_com'].isoformat()}:{i['dias_restantes']}"
            for i in itens_lote
        )
        if chave_lote not in estado["alertas_lote_enviados"]:
            msg_lote = montar_mensagem_lote(hoje, itens_lote)
            if enviar_telegram(msg_lote):
                estado["alertas_lote_enviados"].append(chave_lote)

    # 2. Monitoramento de avisos/notícias para ações e COIN11
    for ativo in ATIVOS_NOTICIAS:
        try:
            noticias = buscar_noticias_recentes(ativo)
        except Exception as erro:
            print(f"Erro ao buscar notícias de {ativo}: {erro}")
            continue

        for titulo, link in noticias[:2]:
            chave_noticia = f"{ativo}|{titulo}"
            if chave_noticia in estado["noticias_enviadas"]:
                continue
            msg = f"<b>{ativo}</b>\n{titulo}\n{link}"
            if enviar_telegram(msg):
                estado["noticias_enviadas"].append(chave_noticia)

    salvar_estado(estado)


if __name__ == "__main__":
    main()
