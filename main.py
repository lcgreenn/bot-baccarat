import requests
import time
import json
import os

# ============================================================
# CONFIGURACOES
# ============================================================

TOKEN = "8781756079:AAELAz8CHNfZlRAWGnGW-aY0esDivBVxPXs"
CHAT_ID = "@lcgreenbaccarat"

URL = "https://api-cs.casino.org/svc-evolution-game-events/api/speedbaccarata/latest"

MAX_GALE = 1
TEMPO_LIMITE = 120
INTERVALO_RELATORIO = 3600
ARQUIVO_ESTADO = "estado_bot_baccarat.json"

TIMEOUT_API = 10
TIMEOUT_TELEGRAM = 10

# ============================================================
# VALIDACAO
# ============================================================

if TOKEN == "COLOQUE_SEU_TOKEN_NOVO_AQUI":
    raise RuntimeError("Configure o token novo do Telegram.")

HTTP = requests.Session()

# ============================================================
# ESTADO
# ============================================================

entrada_ativa = None
score_entrada = 0
gale = 0

ultimo_game = None
historico = []

wins = 0
losses = 0
total = 0
reds = 0
empates = 0

wins_hora = 0
losses_hora = 0
total_hora = 0
reds_hora = 0
empates_hora = 0

ultimo_relatorio = time.time()

offset = None
rodando = True

ultimo_update = time.time()
ja_resetou = False

# ============================================================
# PERSISTENCIA
# ============================================================

def salvar_estado():
    dados = {
        "entrada_ativa": entrada_ativa,
        "score_entrada": score_entrada,
        "gale": gale,
        "ultimo_game": ultimo_game,
        "historico": historico[-250:],
        "wins": wins,
        "losses": losses,
        "total": total,
        "reds": reds,
        "empates": empates,
        "wins_hora": wins_hora,
        "losses_hora": losses_hora,
        "total_hora": total_hora,
        "reds_hora": reds_hora,
        "empates_hora": empates_hora,
        "ultimo_relatorio": ultimo_relatorio,
        "offset": offset,
        "rodando": rodando,
        "ultimo_update": ultimo_update
    }

    try:
        temporario = ARQUIVO_ESTADO + ".tmp"

        with open(temporario, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)

        os.replace(temporario, ARQUIVO_ESTADO)

    except Exception as erro:
        print("Erro ao salvar estado:", erro)


def carregar_estado():
    global entrada_ativa, score_entrada, gale
    global ultimo_game, historico
    global wins, losses, total, reds, empates
    global wins_hora, losses_hora, total_hora
    global reds_hora, empates_hora
    global ultimo_relatorio, offset, rodando, ultimo_update

    if not os.path.exists(ARQUIVO_ESTADO):
        return

    try:
        with open(ARQUIVO_ESTADO, "r", encoding="utf-8") as f:
            d = json.load(f)

        entrada_ativa = d.get("entrada_ativa")
        score_entrada = d.get("score_entrada", 0)
        gale = d.get("gale", 0)

        ultimo_game = d.get("ultimo_game")
        historico = d.get("historico", [])

        wins = d.get("wins", 0)
        losses = d.get("losses", 0)
        total = d.get("total", 0)
        reds = d.get("reds", 0)
        empates = d.get("empates", 0)

        wins_hora = d.get("wins_hora", 0)
        losses_hora = d.get("losses_hora", 0)
        total_hora = d.get("total_hora", 0)
        reds_hora = d.get("reds_hora", 0)
        empates_hora = d.get("empates_hora", 0)

        ultimo_relatorio = d.get("ultimo_relatorio", time.time())
        offset = d.get("offset")
        rodando = d.get("rodando", True)
        ultimo_update = d.get("ultimo_update", time.time())

        historico = [
            x for x in historico
            if x in ("B", "P")
        ][-250:]

        print("Estado anterior recuperado.")

    except Exception as erro:
        print("Erro ao carregar estado:", erro)


# ============================================================
# TELEGRAM
# ============================================================

def enviar(msg):
    try:
        r = HTTP.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            data={
                "chat_id": CHAT_ID,
                "text": msg
            },
            timeout=TIMEOUT_TELEGRAM
        )

        r.raise_for_status()
        return r.json().get("ok", False)

    except Exception as erro:
        print("Erro Telegram:", erro)
        return False


def placar():
    if total == 0:
        return 0

    return wins / total * 100


def placar_hora():
    if total_hora == 0:
        return 0

    return wins_hora / total_hora * 100


def verificar_comandos():
    global offset, rodando

    try:
        params = {"timeout": 0}

        if offset is not None:
            params["offset"] = offset

        r = HTTP.get(
            f"https://api.telegram.org/bot{TOKEN}/getUpdates",
            params=params,
            timeout=TIMEOUT_TELEGRAM
        )

        dados = r.json()

        if not dados.get("ok"):
            return

        for update in dados.get("result", []):

            offset = update["update_id"] + 1

            mensagem = update.get("message") or update.get("channel_post")

            if not mensagem:
                continue

            texto = mensagem.get("text", "").strip()
            comando = texto.split()[0].split("@")[0].lower() if texto else ""

            if comando == "/stop":
                rodando = False
                enviar("⛔ BOT PAUSADO")
                salvar_estado()

            elif comando == "/start":
                rodando = True
                enviar("▶️ BOT ATIVADO")
                salvar_estado()

            elif comando == "/status":

                lado = (
                    "BANKER" if entrada_ativa == "B"
                    else "PLAYER" if entrada_ativa == "P"
                    else "Nenhuma"
                )

                enviar(
                    "📊 STATUS DO BOT\n\n"
                    f"🏆 Wins: {wins}\n"
                    f"❌ Losses: {losses}\n"
                    f"🔴 Reds: {reds}\n"
                    f"⚖️ Empates: {empates}\n"
                    f"📈 Winrate: {placar():.2f}%\n\n"
                    f"🎯 Entrada ativa: {lado}\n"
                    f"♻️ Gale: {gale}/{MAX_GALE}\n"
                    f"📊 Score original: {score_entrada}\n"
                    f"📚 Histórico: {len(historico)}\n"
                    f"⚙️ Bot: {'ATIVO' if rodando else 'PAUSADO'}\n\n"
                    "🕐 PLACAR DA HORA\n"
                    f"🏆 Wins: {wins_hora}\n"
                    f"❌ Losses: {losses_hora}\n"
                    f"🔴 Reds: {reds_hora}\n"
                    f"📈 Winrate: {placar_hora():.2f}%"
                )

                salvar_estado()

    except Exception as erro:
        print("Erro nos comandos:", erro)


# ============================================================
# API
# ============================================================

def pegar_dados():
    try:
        r = HTTP.get(URL, timeout=TIMEOUT_API)
        r.raise_for_status()

        data = r.json()

        game_id = data["data"]["id"]
        outcome = data["data"]["result"]["outcome"]

        if outcome == "Banker":
            return str(game_id), "B"

        elif outcome == "Player":
            return str(game_id), "P"

        elif outcome == "Tie":
            return str(game_id), "T"

    except Exception as erro:
        print("Erro API:", erro)

    return None, None


# ============================================================
# ESTRATEGIA ANTIGA - PRESERVADA
# ============================================================

def analisar(h):

    if len(h) < 6:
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


# ============================================================
# NOTIFICACOES
# ============================================================

def enviar_entrada(entrada, score):
    nome = "BANKER" if entrada == "B" else "PLAYER"

    enviar(
        "🚨 ENTRADA\n\n"
        f"🎯 {nome}\n"
        f"📊 Score: {score}/10"
    )


# ============================================================
# ESTATISTICAS
# ============================================================

def atualizar_stats(win, reds_perdidos=0):
    global wins, losses, total, reds
    global wins_hora, losses_hora, total_hora, reds_hora

    total += 1
    total_hora += 1

    if win:
        wins += 1
        wins_hora += 1

    else:
        losses += 1
        losses_hora += 1

        reds += reds_perdidos
        reds_hora += reds_perdidos


# ============================================================
# RESULTADOS DAS OPERACOES
# ============================================================

def finalizar_win():
    global entrada_ativa, gale, score_entrada

    atualizar_stats(True)

    if gale == 0:
        enviar("✅ WIN")
    else:
        enviar("✅ WIN NO GALE 1")

    entrada_ativa = None
    gale = 0
    score_entrada = 0

    salvar_estado()


def finalizar_loss(quantidade_reds):
    global entrada_ativa, gale, score_entrada

    atualizar_stats(False, quantidade_reds)

    enviar("❌ LOSS")

    entrada_ativa = None
    gale = 0
    score_entrada = 0

    salvar_estado()


# ============================================================
# RELATORIO HORARIO
# ============================================================

def enviar_relatorio():
    global wins_hora, losses_hora, total_hora
    global reds_hora, empates_hora

    mensagem = (
        "🕐 RELATÓRIO DA ÚLTIMA HORA\n\n"
        f"🏆 Wins: {wins_hora}\n"
        f"❌ Losses: {losses_hora}\n"
        f"🔴 Reds: {reds_hora}\n"
        f"⚖️ Empates: {empates_hora}\n"
        f"📋 Operações: {total_hora}\n"
        f"📈 Winrate: {placar_hora():.2f}%\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "📊 PLACAR GERAL\n\n"
        f"🏆 Wins: {wins}\n"
        f"❌ Losses: {losses}\n"
        f"🔴 Reds: {reds}\n"
        f"📈 Winrate: {placar():.2f}%"
    )

    if enviar(mensagem):
        wins_hora = 0
        losses_hora = 0
        total_hora = 0
        reds_hora = 0
        empates_hora = 0

        salvar_estado()


# ============================================================
# PROCESSAMENTO
# ============================================================

def processar_resultado(resultado):
    global entrada_ativa, gale, score_entrada
    global empates, empates_hora

    if resultado == "T":
        empates += 1
        empates_hora += 1

        if entrada_ativa is not None:
            enviar("⚖️ TIE - entrada mantida. Gale nao consumido.")

        salvar_estado()
        return

    historico.append(resultado)

    if len(historico) > 250:
        del historico[:-250]

    tinha_entrada = entrada_ativa is not None

    pode_nova_entrada = True

    if tinha_entrada:

        if resultado == entrada_ativa:
            finalizar_win()

        elif gale == 0:

            nova_entrada, novo_score = analisar(historico)

            if (
                MAX_GALE >= 1
                and nova_entrada == entrada_ativa
                and novo_score > score_entrada
                and novo_score >= 3
            ):

                gale = 1

                nome = "BANKER" if entrada_ativa == "B" else "PLAYER"

                enviar(
                    "⚠️ GALE 1 LIBERADO\n\n"
                    f"🎯 {nome}\n"
                    f"📊 Novo score: {novo_score}\n"
                    f"📈 Score anterior: {score_entrada}"
                )

            else:
                finalizar_loss(1)
                pode_nova_entrada = False

        else:
            finalizar_loss(3)
            pode_nova_entrada = False

    if entrada_ativa is None and pode_nova_entrada and rodando:

        entrada, score = analisar(historico)

        if entrada is not None and score >= 3:
            entrada_ativa = entrada
            score_entrada = score
            gale = 0

            enviar_entrada(entrada, score)

    salvar_estado()


# ============================================================
# INICIALIZACAO
# ============================================================

carregar_estado()

enviar(
    "🚀 BOT BACCARAT INICIADO\n\n"
    "✅ Estratégia antiga restaurada\n"
    "✅ Gale 1 condicionado\n"
    "✅ TIE sem consumir Gale\n"
    "✅ Relatórios horários separados\n"
    "✅ Histórico e estatísticas salvos"
)

# ============================================================
# LOOP PRINCIPAL
# ============================================================

while True:

    verificar_comandos()

    agora = time.time()

    if agora - ultimo_update > TEMPO_LIMITE:

        if not ja_resetou:
            enviar(
                "⚠️ SEM SINCRONIZACAO\n"
                "A API nao apresentou novo resultado dentro do limite."
            )

            # Nao apaga a operacao nem inventa resultado.
            entrada_ativa = None
            gale = 0
            score_entrada = 0

            ja_resetou = True
            salvar_estado()

        if agora - ultimo_relatorio >= INTERVALO_RELATORIO:
            enviar_relatorio()
            ultimo_relatorio = agora
            salvar_estado()

        time.sleep(1)
        continue

    game_id, resultado = pegar_dados()

    if game_id is None or resultado is None:
        time.sleep(1)
        continue

    if game_id == ultimo_game:
        time.sleep(1)
        continue

    ultimo_game = game_id
    ultimo_update = time.time()
    ja_resetou = False

    print("RESULTADO:", resultado)

    processar_resultado(resultado)

    if time.time() - ultimo_relatorio >= INTERVALO_RELATORIO:
        enviar_relatorio()
        ultimo_relatorio = time.time()
        salvar_estado()

    time.sleep(1)
