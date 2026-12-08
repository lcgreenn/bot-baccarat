
import requests
import time

TOKEN = "8781756079:AAELAz8CHNfZlRAWGnGW-aY0esDivBVxPXs"
CHAT_ID = "@lcgreenbaccarat"

if not TOKEN or TOKEN == "COLOQUE_SEU_TOKEN_NOVO_AQUI":
    raise RuntimeError("Configure seu novo TOKEN do Telegram!")

URL = "https://api-cs.casino.org/svc-evolution-game-events/api/speedbaccarata/latest"

entrada_ativa = None
gale = 0
MAX_GALE = 1

# Guarda o score da entrada inicial para comparar após o LOSS
score_entrada = 0

ultimo_game = None
historico = []

# Estatísticas
wins = 0
losses = 0
total = 0
reds = 0

# Relatório a cada 1 hora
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
        r = requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            data={"chat_id": CHAT_ID, "text": msg},
            timeout=10
        )
        r.raise_for_status()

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
🔴 Reds acumulados: {reds}

📈 Aproveitamento ponderado: {placar():.2f}%
🎯 Winrate das operações: {winrate_operacoes():.2f}%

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
    lado = "BANKER" if entrada == "B" else "PLAYER"

    enviar(f"""
🚨 ENTRADA

🎯 {lado}
📊 Score: {score}/10
""")


# ------------------------
# ESTATÍSTICAS
# ------------------------

def atualizar_stats(win, reds_perdidos=0):
    global wins, losses, total, reds

    total += 1

    if win:
        wins += 1
    else:
        losses += 1
        reds += reds_perdidos


# Aproveitamento ponderado:
# Uma operação ganha vale 1 acerto.
# Uma operação perdida sem Gale vale 1 red.
# Uma operação perdida após Gale vale 3 reds.

def placar():
    denominador = wins + reds

    if denominador == 0:
        return 0

    return (wins / denominador) * 100


# Winrate tradicional: operações ganhas / operações concluídas.

def winrate_operacoes():
    if total == 0:
        return 0

    return (wins / total) * 100


def enviar_relatorio():
    enviar(f"""
📊 RELATÓRIO

🏆 Wins: {wins}
❌ Losses: {losses}
🔴 Reds acumulados: {reds}

📈 Aproveitamento ponderado: {placar():.2f}%
🎯 Winrate das operações: {winrate_operacoes():.2f}%

📋 Operações concluídas: {total}
""")


# ------------------------
# FINALIZAR OPERAÇÃO
# ------------------------

def finalizar_loss(quantidade_reds):
    global entrada_ativa, gale, score_entrada

    atualizar_stats(False, quantidade_reds)

    if quantidade_reds == 3:
        enviar("❌ LOSS NO GALE 1\n🔴 Contabilizado: 3 REDS")
    else:
        enviar("❌ LOSS\n🔴 Contabilizado: 1 RED")

    entrada_ativa = None
    gale = 0
    score_entrada = 0


def finalizar_win():
    global entrada_ativa, gale, score_entrada

    atualizar_stats(True)

    if gale == 0:
        enviar("✅ WIN NA ENTRADA INICIAL")
    else:
        enviar("✅ WIN NO GALE 1")

    entrada_ativa = None
    gale = 0
    score_entrada = 0


# ------------------------
# INICIALIZAÇÃO
# ------------------------

enviar("🚀 BOT BACCARAT INICIADO - GALE CONDICIONADO")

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

    # Evita emitir uma nova entrada no mesmo resultado
    # em que uma operação acabou de ser encerrada por LOSS.

    pode_nova_entrada = True

    # ------------------------
    # RESULTADO DA ENTRADA
    # ------------------------

    if entrada_ativa is not None:

        # WIN na entrada inicial ou no Gale

        if resultado == entrada_ativa:

            finalizar_win()

        else:

            # PRIMEIRO LOSS: avaliar se o Gale faz sentido

            if gale == 0:

                nova_entrada, novo_score = analisar(historico)

                print(
                    "REANÁLISE PARA GALE:",
                    nova_entrada,
                    novo_score
                )

                # Gale só se o lado continuar igual
                # e o score aumentar em relação ao inicial.

                if (
                    nova_entrada == entrada_ativa
                    and novo_score > score_entrada
                ):

                    gale = 1

                    enviar(f"""
⚠️ GALE 1 LIBERADO

🎯 Lado: {"BANKER" if entrada_ativa == "B" else "PLAYER"}

📊 Score inicial: {score_entrada}
📈 Novo score: {novo_score}

✅ Mesmo lado
✅ Score aumentou
""")

                else:

                    enviar(f"""
🚫 GALE RECUSADO

📊 Score inicial: {score_entrada}
📉 Novo score: {novo_score}

O Gale não atende aos critérios.
""")

                    finalizar_loss(1)
                    pode_nova_entrada = False

            # LOSS NO GALE 1

            else:

                finalizar_loss(3)
                pode_nova_entrada = False

    # ------------------------
    # NOVA ENTRADA
    # ------------------------

    if entrada_ativa is None and pode_nova_entrada:

        entrada, score = analisar(historico)

        if entrada:

            entrada_ativa = entrada
            gale = 0
            score_entrada = score

            enviar_entrada(entrada, score)

    # ------------------------
    # RELATÓRIO A CADA 1 HORA
    # ------------------------

    agora = time.time()

    if agora - ultimo_relatorio >= INTERVALO_RELATORIO:

        enviar_relatorio()
        ultimo_relatorio = agora

    time.sleep(1)
