import json
import os
import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

FUSO_BR = ZoneInfo("America/Sao_Paulo")
ARQUIVO_ESTADO = "ultimo_provento.json"

FIIS_AGENDA = {
    "GGRC11": {"dia_base": 2},
    "BTCI11": {"dia_base": 15},
    "SNAG11": {"dia_base": 15},
    "SNFZ11": {"dia_base": 15},
    "SNEL11": {"dia_base": 15},
    "ALZR11": {"dia_base": 20},
    "HGBS11": {"dia_base": 30},
    "KNSC11": {"dia_base": 30},
    "MXRF11": {"dia_base": 30},
    "GARE11": {"dia_base": 30},
    "PORD11": {"dia_base": 30},
}

ATIVOS_NOTICIAS = [
    "CXSE3",
    "ITSA4",
    "KLBN4",
    "JHSF3",
    "COIN11",
    "BBAS3",
    "CMIG4",
    "POMO4",
]

TERMOS_TITULO = {
    "CXSE3": ["CXSE3", "Caixa Seguridade"],
    "ITSA4": ["ITSA4", "Itaúsa", "Itausa"],
    "KLBN4": ["KLBN4", "Klabin"],
    "JHSF3": ["JHSF3", "JHSF"],
    "COIN11": ["COIN11", "Coin"],
    "BBAS3": ["BBAS3", "Banco do Brasil"],
    "CMIG4": ["CMIG4", "Cemig"],
    "POMO4": ["POMO4", "Marcopolo"],
    "GGRC11": ["GGRC11", "GGR Covepi"],
    "BTCI11": ["BTCI11", "BTG Pactual Crédito Imobiliário"],
    "SNAG11": ["SNAG11", "Suno Agro"],
    "SNFZ11": ["SNFZ11", "Suno Fazendas"],
    "SNEL11": ["SNEL11", "Suno Energia"],
    "ALZR11": ["ALZR11", "Alianza Trust"],
    "HGBS11": ["HGBS11", "Hedge Brasil Shopping", "Hedge Shopping"],
    "KNSC11": ["KNSC11", "Kinea Securities"],
    "MXRF11": ["MXRF11", "Maxi Renda"],
    "GARE11": ["GARE11", "Guardian Real Estate", "FII Guardian"],
    "PORD11": ["PORD11", "Pátria Renda Urbana", "Patria Renda Urbana"],
}


def normalizar_texto(texto):
    texto = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in texto if unicodedata.category(c) != "Mn")


def titulo_corresponde_ao_ativo(ativo, titulo):
    titulo_norm = normalizar_texto(titulo)
    termos = TERMOS_TITULO.get(ativo, [ativo])
    for termo in termos:
        termo_norm = normalizar_texto(termo)
        if re.search(rf"\b{re.escape(termo_norm)}\b", titulo_norm):
            return True
    return False


def montar_query_intitle(ativo):
    termos = TERMOS_TITULO.get(ativo, [ativo])
    partes = [f'intitle:"{t}"' for t in termos]
    return "(" + " OR ".join(partes) + ")"


def carregar_estado():
    if os.path.exists(ARQUIVO_ESTADO):
        try:
            with open(ARQUIVO_ESTADO, "r", encoding="utf-8") as f:
                dados = json.load(f)
        except Exception:
            dados = {}
    else:
        dados = {}

    dados.setdefault("alertas_lote_enviados", [])
    dados.setdefault("noticias_enviadas", [])
    return dados


def salvar_estado(dados):
    dados["alertas_lote_enviados"] = dados["alertas_lote_enviados"][-200:]
    dados["noticias_enviadas"] = dados["noticias_enviadas"][-1000:]
    with open(ARQUIVO_ESTADO, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)


def eh_dia_util(data_ref):
    return data_ref.weekday() < 5


def ajustar_dia_util_anterior(data_ref):
    atual = data_ref
    while not eh_dia_util(atual):
        atual -= timedelta(days=1)
    return atual


def dias_uteis_entre(data_inicio, data_fim):
    if data_fim <= data_inicio:
        return 0
    dias = 0
    atual = data_inicio
    while atual < data_fim:
        atual += timedelta(days=1)
        if eh_dia_util(atual):
            dias += 1
    return dias


def data_com_ajustada(ano, mes, dia_base):
    ultimo_dia = (
        datetime(ano, mes + 1, 1).date() - timedelta(days=1)
        if mes < 12
        else datetime(ano, 12, 31).date()
    )
    dia = min(dia_base, ultimo_dia.day)
    return ajustar_dia_util_anterior(datetime(ano, mes, dia).date())


def obter_itens_em_janela(hoje):
    itens = []
    candidatos = []

    for mes_offset in (0, 1):
        ano = hoje.year + ((hoje.month - 1 + mes_offset) // 12)
        mes = ((hoje.month - 1 + mes_offset) % 12) + 1
        for ticker, cfg in FIIS_AGENDA.items():
            d_com = data_com_ajustada(ano, mes, cfg["dia_base"])
            candidatos.append((ticker, d_com))

    vistos = set()
    for ticker, d_com in candidatos:
        chave = (ticker, d_com)
        if chave in vistos:
            continue
        vistos.add(chave)
        du = dias_uteis_entre(hoje, d_com)
        if 1 <= du <= 4:
            itens.append(
                {
                    "ticker": ticker,
                    "data_com": d_com,
                    "dias_restantes": du,
                }
            )

    itens.sort(key=lambda x: (x["dias_restantes"], x["ticker"]))
    return itens


def montar_mensagem_lote(hoje, itens):
    linhas = [f"<b>Janela Data-Com ({hoje.strftime('%d/%m/%Y')})</b>"]
    for item in itens:
        du = item["dias_restantes"]
        rotulo = "1 dia útil" if du == 1 else f"{du} dias úteis"
        linhas.append(
            f"• <b>{item['ticker']}</b> — Data-Com: {item['data_com'].strftime('%d/%m/%Y')} ({rotulo})"
        )
    return "\n".join(linhas)


def buscar_noticias_recentes(ativo, horas=24):
    alvo = montar_query_intitle(ativo)
    query = quote(
        f'{alvo} ("fato relevante" OR "fatos relevantes" OR "aviso aos acionistas" '
        f'OR "aviso ao mercado" OR "relatório gerencial" OR "relatório mensal" '
        f'OR "informe mensal" OR relatório OR resultado OR dividendo OR dividendos '
        f'OR JCP OR provento OR proventos OR rendimento OR rendimentos '
        f'OR "data com" OR "data-com" OR comunicado OR distribuição)'
    )
    url = f"https://news.google.com/rss/search?q={query}&hl=pt-BR&gl=BR&ceid=BR:pt-419"
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=15) as resp:
        xml_data = resp.read()

    root = ET.fromstring(xml_data)
    limite = datetime.now(timezone.utc) - timedelta(hours=horas)
    achados = []
    titulos_vistos = set()

    for item in root.findall(".//item"):
        titulo = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_date_raw = (item.findtext("pubDate") or "").strip()
        if not titulo or not link:
            continue

        if not titulo_corresponde_ao_ativo(ativo, titulo):
            continue

        titulo_norm = titulo.lower()
        if titulo_norm in titulos_vistos:
            continue

        if pub_date_raw:
            try:
                pub_dt = datetime.strptime(
                    pub_date_raw, "%a, %d %b %Y %H:%M:%S %Z"
                ).replace(tzinfo=timezone.utc)
                if pub_dt < limite:
                    continue
            except ValueError:
                pass

        titulos_vistos.add(titulo_norm)
        achados.append((titulo, link))
    return achados


def enviar_telegram(texto):
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("TELEGRAM_TOKEN ou TELEGRAM_CHAT_ID ausente.")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps(
        {
            "chat_id": chat_id,
            "text": texto,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
    ).encode("utf-8")

    req = Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=15) as resp:
        return resp.status == 200


def main():
    hoje = datetime.now(FUSO_BR).date()
    estado = carregar_estado()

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

    todos_ativos = list(dict.fromkeys(ATIVOS_NOTICIAS + list(FIIS_AGENDA.keys())))
    for ativo in todos_ativos:
        try:
            noticias = buscar_noticias_recentes(ativo)
            print(f"{ativo}: {len(noticias)} item(ns) encontrado(s)")
        except Exception as erro:
            print(f"Erro ao buscar notícias de {ativo}: {erro}")
            continue

        for titulo, link in noticias[:10]:
            chave_noticia = f"{ativo}|{titulo}"
            if chave_noticia in estado["noticias_enviadas"]:
                continue
            msg = f"<b>{ativo}</b>\n{titulo}\n{link}"
            if enviar_telegram(msg):
                estado["noticias_enviadas"].append(chave_noticia)

    salvar_estado(estado)


if __name__ == "__main__":
    main()
    
