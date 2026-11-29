import os
import re
import json
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

ATIVOS = [
    # Ações (13)
    "BBAS3", "BBSE3", "BBDC3", "BBDC4", "CXSE3", "ITSA4",
    "KLBN4", "CMIG4", "POMO4", "ISAE4", "TAEE4", "SAPR4", "JHSF3",
    # FIIs e Fiagros (11)
    "KNSC11", "MXRF11", "BTCI11", "GARE11", "SNEL11",
    "PORD11", "SNAG11", "SNFZ11", "HGBS11", "ALZR11", "GGRC11",
    # ETF (1)
    "COIN11",
]

PALAVRAS_CHAVE = [
    "dividendo", "dividendos", "jcp", "juros sobre capital",
    "provento", "proventos", "data-com", "data com", "rendimento",
    "fato relevante", "comunicado ao mercado", "aviso aos acionistas",
    "relatorio gerencial", "relatório gerencial"
]

ESTADO_ARQUIVO = "ultimo_provento.json"


def carregar_estado():
    if os.path.exists(ESTADO_ARQUIVO):
        try:
            with open(ESTADO_ARQUIVO, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()


def salvar_estado(vistos):
    # Mantém no máximo os últimos 500 IDs para o arquivo ficar leve
    lista = list(vistos)[-500:]
    with open(ESTADO_ARQUIVO, "w", encoding="utf-8") as f:
        json.dump(lista, f, ensure_ascii=False, indent=2)


def buscar_noticias_ativo(ticker):
    query = urllib.parse.quote(
        f'"{ticker}" (dividendo OR JCP OR provento OR "fato relevante" OR "relatório gerencial" OR rendimento)'
    )
    url = f"https://news.google.com/rss/search?q={query}&hl=pt-BR&gl=BR&ceid=BR:pt-419"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        xml_data = resp.read()

    root = ET.fromstring(xml_data)
    encontrados = []
    limite_horas = datetime.now(timezone.utc) - timedelta(hours=36)

    for item in root.findall("./channel/item"):
        titulo = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_date_str = (item.findtext("pubDate") or "").strip()

        try:
            pub_dt = datetime.strptime(pub_date_str, "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=timezone.utc)
            if pub_dt < limite_horas:
                continue
        except Exception:
            pass

        texto_check = titulo.lower()
        if any(p in texto_check for p in PALAVRAS_CHAVE):
            encontrados.append({
                "ticker": ticker,
                "titulo": titulo,
                "link": link,
            })
    return encontrados


def enviar_telegram(mensagem, token, chat_id):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({
        "chat_id": chat_id,
        "text": mensagem,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.status == 200


def main():
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise ValueError("Variáveis TELEGRAM_TOKEN e TELEGRAM_CHAT_ID não configuradas nos Secrets.")

    vistos = carregar_estado()
    novos_alertas = []

    for ticker in ATIVOS:
        try:
            itens = buscar_noticias_ativo(ticker)
            for item in itens:
                chave = re.sub(r"\s+", " ", f"{item['ticker']}|{item['titulo'].lower()}")
                if chave not in vistos:
                    vistos.add(chave)
                    novos_alertas.append(item)
        except Exception as e:
            print(f"Erro ao consultar {ticker}: {e}")

    salvar_estado(vistos)

    if not novos_alertas:
        print("Nenhum provento, fato relevante ou relatório novo encontrado.")
        return

    for alerta in novos_alertas[:15]:
        msg = (
            f"📢 <b>{alerta['ticker']}</b> — Proventos / Comunicados\n"
            f"{alerta['titulo']}\n"
            f"<a href=\"{alerta['link']}\">Abrir comunicado</a>"
        )
        enviar_telegram(msg, token, chat_id)


if __name__ == "__main__":
    main()
