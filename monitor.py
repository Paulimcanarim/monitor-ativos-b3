import json
import math
import os
from datetime import datetime

import pytz
import requests
import yfinance as yf

# Credenciais do Telegram (puxadas do cofre seguro do GitHub)
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

# Arquivo para salvar o estado dos alertas e controle diário
STATE_FILE = "ultimo_preco.json"

TARGETS = {
    "KLBN4.SA": {"limite_inferior": 3.40, "limite_superior": 3.60, "variacao_min_pct": 1.0},
    "ITSA4.SA": {"limite_inferior": 12.90, "limite_superior": 15.00, "variacao_min_pct": 1.0},
    "BBAS3.SA": {"limite_inferior": 14.00, "limite_superior": 15.00, "variacao_min_pct": 1.0},
    "CXSE3.SA": {"limite_inferior": 20.00, "limite_superior": 22.00, "variacao_min_pct": 1.0},
    "BBDC4.SA": {"limite_inferior": 14.00, "limite_superior": 15.00, "variacao_min_pct": 1.0},
    "CMIG4.SA": {"limite_inferior": 10.00, "limite_superior": 11.00, "variacao_min_pct": 1.0},
    "SAPR4.SA": {"limite_inferior": 5.90, "limite_superior": 6.50, "variacao_min_pct": 1.0},
    "POMO4.SA": {"limite_inferior": 3.50, "limite_superior": 4.00, "variacao_min_pct": 1.0},
    "BBSE3.SA": {"limite_inferior": 36.90, "limite_superior": 38.90, "variacao_min_pct": 1.0},
    "TAEE4.SA": {"limite_inferior": 12.90, "limite_superior": 15.00, "variacao_min_pct": 1.0},
    "BTC-USD": {"limite_inferior": 65000.00, "limite_superior": 75000.00, "variacao_min_pct": 1.5},
    "USDBRL=X": {"limite_inferior": 5.80, "limite_superior": 6.05, "variacao_min_pct": 1.0},
}


def numero_valido(valor):
    if valor is None:
        return False
    try:
        num = float(valor)
    except (TypeError, ValueError):
        return False
    return not math.isnan(num) and not math.isinf(num) and num > 0


def obter_preco_valido(ticker, periodo="5d"):
    tk = yf.Ticker(ticker)
    try:
        dados = tk.history(period=periodo)
        if dados is not None and not dados.empty and "Close" in dados:
            serie_valida = dados["Close"].dropna()
            if not serie_valida.empty:
                ultimo = float(serie_valida.iloc[-1])
                if numero_valido(ultimo):
                    return ultimo
    except Exception as e:
        print(f"Aviso ao ler histórico de {ticker}: {e}")

    try:
        fast = getattr(tk, "fast_info", None)
        if fast is not None:
            for chave in ("last_price", "regularMarketPrice", "previousClose"):
                val = fast.get(chave) if hasattr(fast, "get") else getattr(fast, chave, None)
                if numero_valido(val):
                    return float(val)
    except Exception as e:
        print(f"Aviso ao ler fast_info de {ticker}: {e}")

    return None


def obter_variacao_dia(ticker):
    try:
        dados = yf.Ticker(ticker).history(period="5d")
        if dados is None or dados.empty or "Close" not in dados:
            return None, None
        serie = dados["Close"].dropna()
        if serie.empty:
            return None, None
        atual = float(serie.iloc[-1])
        if not numero_valido(atual):
            return None, None
        if len(serie) >= 2 and numero_valido(serie.iloc[-2]):
            anterior = float(serie.iloc[-2])
            var_pct = ((atual - anterior) / anterior) * 100
            return atual, var_pct
        return atual, None
    except Exception as e:
        print(f"Erro ao calcular variação de {ticker}: {e}")
        return None, None


def carregar_estado():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def salvar_estado(estado):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(estado, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Erro ao salvar estado: {e}")


def send_push_alert(msg):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        print("Erro: Chaves do Telegram não encontradas.")
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {"chat_id": TELEGRAM_CHAT_ID, "text": msg}
    try:
        resp = requests.post(url, json=payload, timeout=10)
        if resp.status_code != 200:
            print(f"Erro no Telegram ({resp.status_code}): {resp.text}")
            return False
        return True
    except Exception as e:
        print(f"Erro ao enviar telegram: {e}")
        return False


def enviar_resumo_abertura(agora_br):
    print(f"[{agora_br}] Gerando boletim de abertura do pregão...")
    relatorio = f"🌅 BOLETIM DE ABERTURA ({agora_br.strftime('%d/%m %H:%M')}) 🌅\n\n"

    for ticker in TARGETS.keys():
        preco_atual = obter_preco_valido(ticker, periodo="5d")
        nome = ticker.replace(".SA", "")
        if preco_atual is None:
            print(f"Sem preço válido na abertura para {ticker}")
            relatorio += f"• {nome}: Indisponível\n"
            continue
        moeda = "US$" if ticker == "BTC-USD" else "R$"
        relatorio += f"• {nome}: {moeda} {preco_atual:.2f}\n"

    return send_push_alert(relatorio)


def check_prices():
    fuso_br = pytz.timezone("America/Sao_Paulo")
    print(f"[{datetime.now(fuso_br)}] Iniciando verificação inteligente de preços...")
    estado_anterior = carregar_estado()
    estado_atualizado = estado_anterior.copy()

    for ticker, config in TARGETS.items():
        try:
            preco_atual = obter_preco_valido(ticker, periodo="5d")
            inf = config["limite_inferior"]
            sup = config["limite_superior"]
            variacao_min = config["variacao_min_pct"]
            moeda = "US$" if ticker == "BTC-USD" else "R$"

            if preco_atual is None:
                print(f"{ticker}: Indisponível (Inf: {inf} Sup: {sup})")
                continue

            print(f"{ticker}: {moeda} {preco_atual:.2f} (Inf: {inf} Sup: {sup})")

            if preco_atual <= inf or preco_atual >= sup:
                tipo_limite = "inferior" if preco_atual <= inf else "superior"
                limite_valor = inf if tipo_limite == "inferior" else sup

                chave_estado = f"{ticker}_{tipo_limite}"
                ultimo_preco_alerta = estado_anterior.get(chave_estado)

                deve_alertar = False
                if ultimo_preco_alerta is None or not numero_valido(ultimo_preco_alerta):
                    deve_alertar = True
                else:
                    diferenca_pct = abs(preco_atual - float(ultimo_preco_alerta)) / float(ultimo_preco_alerta) * 100
                    if diferenca_pct >= variacao_min:
                        deve_alertar = True

                if deve_alertar:
                    if tipo_limite == "inferior":
                        mensagem = (
                            f"🚨 ALERTA DE QUEDA / OPORTUNIDADE! O ativo {ticker} atingiu "
                            f"o limite inferior de {moeda} {limite_valor}! Preço atual: {moeda} {preco_atual:.2f}"
                        )
                    else:
                        mensagem = (
                            f"📈 ALERTA DE ALTA / ALVO ATINGIDO! O ativo {ticker} atingiu "
                            f"o limite superior de {moeda} {limite_valor}! Preço atual: {moeda} {preco_atual:.2f}"
                        )

                    if send_push_alert(mensagem):
                        estado_atualizado[chave_estado] = preco_atual

        except Exception as e:
            print(f"Erro ao consultar {ticker}: {e}")

    salvar_estado(estado_atualizado)


def enviar_resumo_fechamento():
    fuso_br = pytz.timezone("America/Sao_Paulo")
    print(f"[{datetime.now(fuso_br)}] Gerando relatório de fechamento do dia...")
    relatorio = "📊 RESUMO DE FECHAMENTO DO DIA (B3 & BTC) 📊\n\n"

    for ticker in TARGETS.keys():
        preco_fechamento, var_dia = obter_variacao_dia(ticker)
        nome = ticker.replace(".SA", "")
        if preco_fechamento is None:
            print(f"Sem preço válido no fechamento para {ticker}")
            relatorio += f"• {nome}: Indisponível\n"
            continue

        moeda = "US$" if ticker == "BTC-USD" else "R$"
        if var_dia is not None:
            sinal = "+" if var_dia > 0 else ""
            relatorio += f"• {nome}: {moeda} {preco_fechamento:.2f} ({sinal}{var_dia:.2f}%)\n"
        else:
            relatorio += f"• {nome}: {moeda} {preco_fechamento:.2f}\n"

    return send_push_alert(relatorio)


if __name__ == "__main__":
    fuso_br = pytz.timezone("America/Sao_Paulo")
    agora_br = datetime.now(fuso_br)
    hoje_str = agora_br.strftime("%Y-%m-%d")

    # Horário de Brasília: Das 10:00 às 18:59
    if 10 <= agora_br.hour < 19:
        estado = carregar_estado()
        if estado.get("data_abertura") != hoje_str:
            if enviar_resumo_abertura(agora_br):
                estado["data_abertura"] = hoje_str
                salvar_estado(estado)

        check_prices()

    # Horário de Brasília: Das 19:00 às 19:29 (com trava para não repetir no mesmo dia)
    elif agora_br.hour == 19 and 0 <= agora_br.minute < 30:
        estado = carregar_estado()
        if estado.get("data_fechamento") != hoje_str:
            if enviar_resumo_fechamento():
                estado["data_fechamento"] = hoje_str
                salvar_estado(estado)
