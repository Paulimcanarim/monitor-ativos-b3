import os
import re
import json
import html
import urllib.parse
import urllib.request
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

TZ = ZoneInfo("America/Sao_Paulo")

ATIVOS = [
    "KLBN4", "ITSA4", "BBAS3", "CXSE3", "BBDC4", "CMIG4", "SAPR4", "POMO4",
    "BBSE3", "TAEE4", "JHSF3", "COIN11", "GGRC11", "BTCI11", "SNAG11",
    "SNFZ11", "SNEL11", "ALZR11", "HGBS11", "KNSC11", "MXRF11", "GARE11", "PORD11"
]

HISTORICO_FILE = "avisos_enviados.json"

FERIADOS_NACIONAIS = {
    date(2026, 1, 1), date(2026, 2, 16), date(2026, 2, 17), date(2026, 4, 3),
    date(2026, 4, 21), date(2026, 5, 1), date(2026, 6, 4), date(2026, 9, 7),
    date(2026, 10, 12), date(2026, 11, 2), date(2026, 11, 15), date(2026, 11, 20),
    date(2026, 12, 25),
    date(2027, 1, 1), date(2027, 2, 8), date(2027, 2, 9), date(2027, 3, 26),
    date(2027, 4, 21), date(2027, 5, 1), date(2027, 5, 27), date(2027, 9, 7),
    date(2027, 10, 12), date(2027, 11, 2), date(2027, 11, 15), date(2027, 11, 20),
    date(2027, 12, 25),
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
}


def carregar_historico() -> dict:
    if os.path.exists(HISTORICO_FILE):
        try:
            with open(HISTORICO_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    data.setdefault("noticias", [])
                    data.setdefault("datacoms", {})
                    return data
        except Exception:
            pass
    return {"noticias": [], "datacoms": {}}


def salvar_historico(historico: dict) -> None:
    historico["noticias"] = historico["noticias"][-300:]
    with open(HISTORICO_FILE, "w", encoding="utf-8") as f:
        json.dump(historico, f, ensure_ascii=False, indent=2)


def eh_dia_util(d: date) -> bool:
    return d.weekday() < 5 and d not in FERIADOS_NACIONAIS


def contar_dias_uteis(inicio: date, fim: date) -> int:
    if fim <= inicio:
        return 0
    dias = 0
    atual = inicio + timedelta(days=1)
    while atual <= fim:
        if eh_dia_util(atual):
            dias += 1
        atual += timedelta(days=1)
    return dias


def baixar_html(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def extrair_datas_futuras(texto: str, hoje: date) -> list[date]:
    encontradas = []
    for match in re.finditer(r"data\s*com[^0-9]{0,50}(\d{2}/\d{2}/\d{4})", texto, re.IGNORECASE):
        try:
            dt = datetime.strptime(match.group(1), "%d/%m/%Y").date()
            if dt >= hoje:
                encontradas.append(dt)
        except ValueError:
            continue
    return encontradas


def buscar_data_com(ticker: str, hoje: date) -> date | None:
    tipo_si = "fundos-imobiliarios" if ticker.endswith("11") else "acoes"
    tipo_i10 = "fiis" if ticker.endswith("11") else "acoes"
    urls = [
        f"https://statusinvest.com.br/{tipo_si}/{ticker.lower()}",
        f"https://investidor10.com.br/{tipo_i10}/{ticker.lower()}/",
    ]
    for url in urls:
        try:
            raw = baixar_html(url)
            texto = re.sub(r"<[^>]+>", " ", html.unescape(raw))
            texto = re.sub(r"\s+", " ", texto)
            datas = extrair_datas_futuras(texto, hoje)
            if datas:
                return min(datas)
        except Exception as e:
            print(f"  [Aviso Data-Com {ticker} em {url}]: {e}")
    return None


def verificar_contagem_4321(ativos: list[str], hoje: date, historico: dict) -> list[str]:
    alertas = []
    for ticker in ativos:
        data_com = buscar_data_com(ticker, hoje)
        if not data_com:
            print(f"{ticker} [4-3-2-1]: sem Data-Com futura encontrada")
            continue

        dias_uteis = contar_dias_uteis(hoje, data_com)
        print(f"{ticker} [4-3-2-1]: Data-Com {data_com.strftime('%d/%m/%Y')} ({dias_uteis} dia(s) útil(eis))")

        if dias_uteis in (4, 3, 2, 1):
            chave_alerta = f"{ticker}:{data_com.isoformat()}:{hoje.isoformat()}"
            if chave_alerta not in historico["datacoms"]:
                alertas.append(
                    f"• *{ticker}* — faltam *{dias_uteis} dia(s) útil(eis)* p/ Data-Com (*{data_com.strftime('%d/%m/%Y')}*)"
                )
                historico["datacoms"][chave_alerta] = True
    return alertas


def buscar_noticias_rss(ativos: list[str], historico: dict) -> list[str]:
    achados = []
    vistos = set(historico["noticias"])

    for ticker in ativos:
        query = f'"{ticker}" (dividendo OR provento OR "fato relevante" OR "comunicado ao mercado" OR relatório)'
        url = (
            "https://news.google.com/rss/search?q="
            + urllib.parse.quote(query)
            + "&hl=pt-BR&gl=BR&ceid=BR:pt-419"
        )
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=15) as resp:
                xml_data = resp.read()

            root = ET.fromstring(xml_data)
            itens = root.findall("./channel/item")
            novos_ticker = 0

            for item in itens[:5]:
                titulo = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                identificador = link or titulo
                if not identificador or identificador in vistos:
                    continue

                vistos.add(identificador)
                historico["noticias"].append(identificador)
                novos_ticker += 1
                achados.append(f"• *{ticker}*: {titulo}\n  {link}")

            print(f"{ticker}: {novos_ticker} item(ns) novo(s) encontrado(s)")
        except Exception as e:
            print(f"{ticker}: erro no RSS ({e})")

    return achados


def enviar_telegram(texto: str) -> bool:
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("TELEGRAM_TOKEN ou TELEGRAM_CHAT_ID não configurados.")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({
        "chat_id": chat_id,
        "text": texto,
        "parse_mode": "Markdown",
        "disable_web_page_preview": False,
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status == 200


def main() -> None:
    agora = datetime.now(TZ)
    hoje = agora.date()
    historico = carregar_historico()

    alertas_4321 = verificar_contagem_4321(ATIVOS, hoje, historico)
    noticias = buscar_noticias_rss(ATIVOS, historico)

    blocos = []
    if alertas_4321:
        blocos.append("⏳ *CONTAGEM REGRESSIVA DATA-COM (4-3-2-1)*\n" + "\n".join(alertas_4321))
    if noticias:
        blocos.append("📰 *PROVENTOS, FATOS E RELATÓRIOS*\n" + "\n".join(noticias))

    if blocos:
        mensagem = f"📊 *RADAR B3 — {agora.strftime('%d/%m/%Y %H:%M')}*\n\n" + "\n\n".join(blocos)
        if len(mensagem) > 4000:
            mensagem = mensagem[:3980] + "\n..."
        enviou = enviar_telegram(mensagem)
        print(f"Mensagem enviada ao Telegram: {enviou}")
    else:
        print("Nenhum alerta 4-3-2-1 ou notícia nova para enviar.")

    salvar_historico(historico)


if __name__ == "__main__":
    main()
                                 
