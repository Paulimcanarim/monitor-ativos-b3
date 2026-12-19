import os
import re
import json
import calendar
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, date, timedelta, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

TZ = ZoneInfo("America/Sao_Paulo")
DIAS_MAX_NOTICIA = 7

ACOES = [
    "KLBN4", "ITSA4", "BBAS3", "CXSE3", "BBDC4",
    "CMIG4", "SAPR4", "POMO4", "BBSE3", "TAEE4", "JHSF3"
]

NOMES_ACOES = {
    "KLBN4": "Klabin",
    "ITSA4": "Itaúsa",
    "BBAS3": "Banco do Brasil",
    "CXSE3": "Caixa Seguridade",
    "BBDC4": "Bradesco",
    "CMIG4": "Cemig",
    "SAPR4": "Sanepar",
    "POMO4": "Marcopolo",
    "BBSE3": "BB Seguridade",
    "TAEE4": "Taesa",
    "JHSF3": "JHSF",
}

FIIS = [
    "COIN11", "GGRC11", "BTCI11", "SNAG11", "SNFZ11", "SNEL11",
    "ALZR11", "HGBS11", "KNSC11", "MXRF11", "GARE11", "PORD11"
]

ATIVOS = ACOES + FIIS

# -1 = último dia útil do mês | número positivo = N-ésimo dia útil do mês
REGRA_DATACOM_FIIS = {
    "MXRF11": -1,
    "KNSC11": -1,
    "BTCI11": -1,
    "GARE11": -1,
    "PORD11": -1,
    "HGBS11": -1,
    "SNAG11": 5,
    "SNFZ11": 5,
    "SNEL11": 5,
    "GGRC11": 3,
    "ALZR11": 12,
    "COIN11": -1,
}

DATACOM_ACOES_MANUAIS = {}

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
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "pt-BR,pt;q=0.9",
}


def normalizar_titulo(titulo: str) -> str:
    sem_veiculo = titulo.rsplit(" - ", 1)[0]
    nfkd = unicodedata.normalize("NFKD", sem_veiculo)
    sem_acento = "".join(c for c in nfkd if not unicodedata.combining(c))
    limpo = re.sub(r"[^a-z0-9]+", " ", sem_acento.lower()).strip()
    return limpo


def chave_evento_noticia(ticker: str, titulo: str) -> str:
    base = normalizar_titulo(titulo)
    tipo = "outro"
    if "jcp" in base or "juros sobre capital" in base:
        tipo = "jcp"
    elif "dividendo" in base or "provento" in base or "rendimento" in base:
        tipo = "dividendo"
    elif "fato relevante" in base or "comunicado" in base:
        tipo = "fato"

    numeros = re.findall(r"\b\d+(?: \d+)?\b", base)
    assinatura_num = "_".join(numeros[:3]) if numeros else "sem_num"
    palavras = [
        p for p in base.split()
        if p not in {
            "de", "da", "do", "em", "para", "por", "e", "a", "o", "os", "as",
            "com", "veja", "quem", "tem", "direito", "datas", "valor", "acao",
            "acoes", "novo", "nova", "aprova", "aprovou", "pagara", "paga",
            "anuncia", "anunciou", "fii", "fundo", "imobiliario"
        }
    ]
    resumo = "_".join(palavras[:5])
    return f"{ticker}:{tipo}:{assinatura_num}:{resumo}"


def carregar_historico() -> dict:
    if os.path.exists(HISTORICO_FILE):
        try:
            with open(HISTORICO_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    data.setdefault("noticias", [])
                    data.setdefault("titulos", [])
                    data.setdefault("datacoms", {})
                    return data
        except Exception:
            pass
    return {"noticias": [], "titulos": [], "datacoms": {}}


def salvar_historico(historico: dict) -> None:
    historico["noticias"] = historico["noticias"][-400:]
    historico["titulos"] = historico["titulos"][-400:]
    if len(historico["datacoms"]) > 500:
        chaves = list(historico["datacoms"].keys())[-500:]
        historico["datacoms"] = {k: historico["datacoms"][k] for k in chaves}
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


def dias_uteis_do_mes(ano: int, mes: int) -> list[date]:
    ultimo_dia = calendar.monthrange(ano, mes)[1]
    return [
        date(ano, mes, dia)
        for dia in range(1, ultimo_dia + 1)
        if eh_dia_util(date(ano, mes, dia))
    ]


def calcular_proxima_datacom_fii(regra: int, hoje: date) -> date:
    ano, mes = hoje.year, hoje.month
    for _ in range(3):
        lista_du = dias_uteis_do_mes(ano, mes)
        alvo = lista_du[-1] if regra == -1 else lista_du[min(regra - 1, len(lista_du) - 1)]
        if alvo >= hoje:
            return alvo
        mes += 1
        if mes > 12:
            mes = 1
            ano += 1
    return hoje


def verificar_contagem_4321(hoje: date, historico: dict) -> list[str]:
    alertas = []
    alvos = {}

    for fii, regra in REGRA_DATACOM_FIIS.items():
        alvos[fii] = calcular_proxima_datacom_fii(regra, hoje)

    for acao, data_str in DATACOM_ACOES_MANUAIS.items():
        try:
            dt = date.fromisoformat(data_str)
            if dt >= hoje:
                alvos[acao] = dt
        except ValueError:
            continue

    for ticker, data_com in sorted(alvos.items()):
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


def noticia_dentro_do_prazo(pub_date_str: str, limite: datetime) -> bool:
    if not pub_date_str:
        return False
    try:
        dt = parsedate_to_datetime(pub_date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(TZ) >= limite
    except Exception:
        return False


def buscar_noticias_rss(agora: datetime, historico: dict) -> list[str]:
    achados = []
    links_vistos = set(historico["noticias"])
    titulos_vistos = set(historico["titulos"])
    limite = agora - timedelta(days=DIAS_MAX_NOTICIA)

    for ticker in ATIVOS:
        if ticker in FIIS:
            query = f'"{ticker}" (rendimento OR dividendo OR "relatório gerencial" OR "fato relevante" OR "informe mensal")'
        else:
            nome = NOMES_ACOES.get(ticker, "")
            termo_empresa = f'("{ticker}" OR "{nome}")' if nome else f'"{ticker}"'
            query = f'{termo_empresa} (dividendo OR JCP OR provento OR "fato relevante" OR "comunicado ao mercado" OR "ata")'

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
                pub_date_str = (item.findtext("pubDate") or "").strip()
                if not noticia_dentro_do_prazo(pub_date_str, limite):
                    continue

                titulo = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if not titulo:
                    continue

                chave_titulo = chave_evento_noticia(ticker, titulo)
                if chave_titulo in titulos_vistos or (link and link in links_vistos):
                    continue

                titulos_vistos.add(chave_titulo)
                historico["titulos"].append(chave_titulo)
                if link:
                    links_vistos.add(link)
                    historico["noticias"].append(link)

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

    alertas_4321 = verificar_contagem_4321(hoje, historico)
    noticias = buscar_noticias_rss(agora, historico)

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
