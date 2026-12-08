
import os
import requests
import time

TOKEN = "8781756079:AAELAz8CHNfZlRAWGnGW-aY0esDivBVxPXs"
CHAT_ID = "@lcgreenbaccarat"

if not TOKEN or TOKEN == "COLOQUE_SEU_TOKEN_NOVO_AQUI":
    raise RuntimeError("Configure o token do Telegram!")

URL = "https://api-cs.casino.org/svc-evolution-game-events/api/speedbaccarata/latest"

entrada_ativa = None
gale = 0
MAX_GALE = 1
score_entrada = 0

ultimo_game = None
historico = []

wins = 0
losses = 0
total = 0

ultimo_relatorio = time.time()
INTERVALO_RELATORIO = 3600

offset = None
rodando = True

ultimo_update = time.time()
TEMPO_LIMITE = 120
aviso_sincronizacao = False


# ------------------------
# TELEGRAM
# ------------------------

def enviar(msg):
    try:
        requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            data={"chat_id": CHAT_ID, "text": msg},
            timeout=10
        )
    except requests.RequestException as e:
        print("Erro ao enviar Telegram:", e)


def verificar_comandos():
    global offset, rodando

    try:
        params = {}

        if offset is not None:
            params["offset"] = offset

        r = requests.get(
            f"https://api.telegram.org/bot{TOKEN}/getUpdates",
            params=params,
            timeout=10
        )

        r.raise_for_status()
        dados = r.json()

        for update in dados.get("result", []):
            offset = update["update_id"] + 1

            if "message" in update:
                texto = update["message"].get("text", "")

                if texto == "/stop":
                    rodando = False
                    enviar("⛔ BOT PAUSADO")

                elif texto == "/start":
                    rodando = True
                    enviar("▶️ BOT ATIVADO")

                elif texto == "/status":
                    enviar(f"""
📊 STATUS

🏆 Wins: {wins}
❌ Losses: {losses}
📈 Winrate: {placar():.2f}%
🎯 Gale ativo: {gale}
""")

    except requests.RequestException as e:
        print("Erro ao verificar comandos:", e)


# ------------------------
# API BACCARAT
# ------------------------

def pegar_dados():
    try:
        r = requests.get(URL, timeout=10)
        r.raise_for_status()

        data = r.json()

        game_id = data["data"]["id"]
        outcome = data["data"]["result"]["outcome"]

        if outcome == "Banker":
            return game_id, "B"

        elif outcome == "Player":
            return game_id, "P"

        elif outcome == "Tie":
            return game_id, "T"

    except (requests.RequestException, KeyError, TypeError, ValueError) as e:
        print("Erro ao buscar resultado:", e)

    return None, None


# ------------------------
# ANÁLISE ORIGINAL
# NÃO ALTERADA
# ------------------------

def analisar(h):
    if len(h) < 4:
        return None, 0

    ult = h[-8:]

    score = 0
    entrada = None

    b = ult.count("B")
    p = ult.count("P")

    if b >= 6:
        score += 3
        entrada = "B"
    elif p >= 6:
        score += 3
        entrada = "P"

    elif b >= 5:
        score += 2
        entrada = "B"
    elif p >= 5:
        score += 2
        entrada = "P"

    if ult[-4:] == ["B", "B", "B", "B"]:
        score += 2
        entrada = "P"

    elif ult[-4:] == ["P", "P", "P", "P"]:
        score += 2
        entrada = "B"

    if len(ult) >= 3 and ult[-1] == ult[-2]:
        score += 1

    alternancias = sum(
        1 for i in range(len(ult) - 1)
        if ult[i] != ult[i + 1]
    )

    if alternancias >= 6:
        return None, 0

    if alternancias >= 4:
        score -= 1

    if score < 3:
        return None, score

    return entrada, score


# ------------------------
# ENTRADAS
# ------------------------

def enviar_entrada(entrada, score):
    lado = "BANKER 🔴" if entrada == "B" else "PLAYER 🔵"

    enviar(f"""
🚨 ENTRADA

🎯 {lado}
📊 Score: {score}/10
""")


# ------------------------
# ESTATÍSTICAS
# ------------------------

def atualizar_stats(win):
    global wins, losses, total

    total += 1

    if win:
        wins += 1
    else:
        losses += 1


def placar():
    if total == 0:
        return 0

    return (wins / total) * 100


def enviar_relatorio():
    enviar(f"""
📊 RELATÓRIO

🏆 Wins: {wins}
❌ Losses: {losses}
📈 Winrate: {placar():.2f}%
""")


# ------------------------
# INICIALIZAÇÃO
# ------------------------

enviar(
    "🚀 BOT BACCARAT INICIADO\n"
    "🛡 GALE 1 CONDICIONADO\n"
    "📊 RELATÓRIOS DE HORA EM HORA"
)

print("Bot Baccarat iniciado!")


# ------------------------
# LOOP PRINCIPAL
# ------------------------

while True:

    verificar_comandos()

    if not rodando:
        time.sleep(1)
        continue

    agora = time.time()

    # RELATÓRIO A CADA 1 HORA

    if agora - ultimo_relatorio >= INTERVALO_RELATORIO:
        enviar_relatorio()
        ultimo_relatorio = agora

    # AVISO DE SINCRONIZAÇÃO

    if agora - ultimo_update > TEMPO_LIMITE:

        if not aviso_sincronizacao:
            enviar(
                "⚠️ Sem novo resultado há mais de 120 segundos. "
                "Tentando sincronizar..."
            )
            aviso_sincronizacao = True

    game_id, resultado = pegar_dados()

    if not game_id or not resultado:
        time.sleep(1)
        continue

    if game_id == ultimo_game:
        time.sleep(1)
        continue

    ultimo_game = game_id
    ultimo_update = time.time()
    aviso_sincronizacao = False

    print("RESULTADO:", resultado)

    # TIE NÃO CONSOME GALE

    if resultado == "T":

        if entrada_ativa is not None:
            enviar("⚖️ TIE - GALE NÃO CONSUMIDO")

        time.sleep(1)
        continue

    historico.append(resultado)

    # ------------------------
    # RESULTADO DA ENTRADA
    # ------------------------

    if entrada_ativa is not None:

        if resultado == entrada_ativa:

            atualizar_stats(True)

            if gale == 0:
                enviar("✅ WIN")
            else:
                enviar("✅ WIN NO GALE 1")

            entrada_ativa = None
            gale = 0
            score_entrada = 0

        else:

            if gale < MAX_GALE:

                novo_sinal, novo_score = analisar(historico)

                # GALE SOMENTE SE O SCORE AUMENTAR
                # E O LADO CONTINUAR O MESMO

                if (
                    novo_sinal == entrada_ativa
                    and novo_score > score_entrada
                ):

                    gale = 1

                    enviar(
                        "⚠️ GALE 1 AUTORIZADO\n\n"
                        f"🎯 {novo_sinal}\n"
                        f"📊 Score anterior: {score_entrada}\n"
                        f"📈 Novo score: {novo_score}"
                    )

                else:

                    atualizar_stats(False)

                    enviar(
                        "🚫 GALE 1 RECUSADO\n\n"
                        f"📊 Score anterior: {score_entrada}\n"
                        f"📊 Novo score: {novo_score}\n"
                        "❌ OPERAÇÃO ENCERRADA COMO LOSS"
                    )

                    entrada_ativa = None
                    gale = 0
                    score_entrada = 0

            else:

                atualizar_stats(False)

                enviar("❌ LOSS - GALE 1 NÃO ACERTOU")

                entrada_ativa = None
                gale = 0
                score_entrada = 0

    # ------------------------
    # NOVA ENTRADA
    # ------------------------

    if entrada_ativa is None:

        entrada, score = analisar(historico)

        if entrada:

            entrada_ativa = entrada
            gale = 0
            score_entrada = score

            enviar_entrada(entrada, score)

    time.sleep(1)
