
import requests
import time

# ============================================================
# CONFIGURACOES
# ============================================================

TOKEN = "8781756079:AAELAz8CHNfZlRAWGnGW-aY0esDivBVxPXs"
CHAT_ID = "@lcgreenbaccarat"

if not TOKEN or TOKEN == "COLOQUE_SEU_TOKEN_NOVO_AQUI":
    raise RuntimeError("Configure seu novo TOKEN do Telegram!")

URL = "https://api-cs.casino.org/svc-evolution-game-events/api/speedbaccarata/latest"

MAX_GALE = 1

# Score minimo experimental para liberar entrada.
# Sera calibrado posteriormente com backtests.
SCORE_MINIMO = 5

# Quantidade minima de resultados para iniciar a analise.
MINIMO_HISTORICO = 8

INTERVALO_RELATORIO = 3600
TEMPO_LIMITE = 120

# ============================================================
# ESTADO DO BOT
# ============================================================

entrada_ativa = None
gale = 0
score_entrada = 0

ultimo_game = None
historico = []

wins = 0
losses = 0
total = 0
reds = 0

ultimo_relatorio = time.time()

offset = None
rodando = True

ultimo_update = time.time()
aviso_sincronizacao = False


# ============================================================
# TELEGRAM
# ============================================================

def enviar(msg):
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            data={
                "chat_id": CHAT_ID,
                "text": msg
            },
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

            if "message" not in update:
                continue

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
📚 Histórico analisado: {len(historico)}
""")

    except requests.RequestException as e:
        print("Erro ao verificar comandos:", e)


# ============================================================
# API BACCARAT
# ============================================================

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

    except (
        requests.RequestException,
        KeyError,
        TypeError,
        ValueError
    ) as e:

        print("Erro ao buscar resultado:", e)

    return None, None


# ============================================================
# BIG ROAD
# ============================================================

def construir_big_road(h):

    colunas = []
    ultimo_resultado = None

    for resultado in h:

        if resultado == "T":
            continue

        if not colunas:
            colunas.append([resultado])
            ultimo_resultado = resultado
            continue

        ultima_coluna = len(colunas) - 1
        ultima_linha = len(colunas[ultima_coluna]) - 1

        # Continuidade da mesma cor
        if resultado == ultimo_resultado:

            proxima_linha = ultima_linha + 1

            if (
                proxima_linha < 6
                and len(colunas[ultima_coluna]) == proxima_linha
            ):

                colunas[ultima_coluna].append(resultado)

            else:

                # Quando encontra bloqueio, continua para a direita
                nova_coluna = ultima_coluna + 1

                while True:

                    while len(colunas) <= nova_coluna:
                        colunas.append([])

                    if len(colunas[nova_coluna]) == ultima_linha:
                        colunas[nova_coluna].append(resultado)
                        break

                    nova_coluna += 1

        else:

            # Nova sequencia
            nova_coluna = ultima_coluna + 1

            while True:

                while len(colunas) <= nova_coluna:
                    colunas.append([])

                if len(colunas[nova_coluna]) == 0:
                    colunas[nova_coluna].append(resultado)
                    break

                nova_coluna += 1

        ultimo_resultado = resultado

    return colunas


# ============================================================
# ESTRADAS DERIVADAS
# ============================================================

def construir_estrada_derivada(big_road, distancia):

    cores = []

    for coluna in range(distancia + 1, len(big_road)):

        altura_atual = len(big_road[coluna])
        altura_anterior = len(big_road[coluna - 1])
        altura_comparacao = len(big_road[coluna - distancia - 1])

        for linha in range(altura_atual):

            if linha == 0:

                igual = altura_anterior == altura_comparacao

            else:

                presenca_anterior = linha < altura_anterior
                presenca_comparacao = linha < altura_comparacao

                igual = presenca_anterior == presenca_comparacao

            if igual:
                cores.append("R")
            else:
                cores.append("B")

    return cores


def analisar_regularidade(cores):

    if len(cores) < 5:
        return 0

    ultimas = cores[-8:]

    vermelhos = ultimas.count("R")
    azuis = ultimas.count("B")

    maior = max(vermelhos, azuis)

    consistencia = maior / len(ultimas)

    if consistencia >= 0.80:
        return 1.0

    elif consistencia >= 0.70:
        return 0.75

    elif consistencia >= 0.60:
        return 0.45

    elif consistencia >= 0.50:
        return 0.20

    return 0


# ============================================================
# ANALISE DE TENDENCIA
# ============================================================

def analisar_janela(h, tamanho):

    ultimos = h[-tamanho:]

    b = ultimos.count("B")
    p = ultimos.count("P")

    total_resultados = b + p

    if total_resultados == 0:
        return None, 0

    diferenca = (b - p) / total_resultados

    if diferenca > 0:
        lado = "B"

    elif diferenca < 0:
        lado = "P"

    else:
        lado = None

    return lado, abs(diferenca)


def analisar_alternancia(h):

    ultimos = h[-4:]

    if len(ultimos) < 4:
        return None

    alternancias = sum(
        1
        for i in range(len(ultimos) - 1)
        if ultimos[i] != ultimos[i + 1]
    )

    if alternancias == 3:
        return "P" if ultimos[-1] == "B" else "B"

    return None


def contar_sequencia(h):

    if not h:
        return None, 0

    lado = h[-1]
    tamanho = 0

    for resultado in reversed(h):

        if resultado != lado:
            break

        tamanho += 1

    return lado, tamanho


# ============================================================
# NOVA ESTRATEGIA EXPERIMENTAL
# ============================================================

def analisar(h):

    if len(h) < MINIMO_HISTORICO:
        return None, 0

    # --------------------------------------------------------
    # 1. TENDENCIAS EM DIFERENTES JANELAS
    # --------------------------------------------------------

    lado8, forca8 = analisar_janela(h, 8)
    lado16, forca16 = analisar_janela(h, 16)
    lado32, forca32 = analisar_janela(h, 32)

    janelas = [
        (lado8, forca8, 0.50),
        (lado16, forca16, 0.30),
        (lado32, forca32, 0.20)
    ]

    votos = {
        "B": 0,
        "P": 0
    }

    for lado, forca, peso in janelas:

        if lado:
            votos[lado] += forca * peso

    if votos["B"] > votos["P"]:
        entrada = "B"

    elif votos["P"] > votos["B"]:
        entrada = "P"

    else:
        entrada = None

    # --------------------------------------------------------
    # 2. ANALISE DE ALTERNANCIA
    # --------------------------------------------------------

    alternancia = analisar_alternancia(h)

    # Alternancia muito clara pode indicar outro comportamento
    if alternancia:

        entrada = alternancia

    if entrada is None:
        return None, 0

    # --------------------------------------------------------
    # 3. FORCA E CONSENSO DAS JANELAS
    # --------------------------------------------------------

    forca_total = (
        forca8 * 0.50
        + forca16 * 0.30
        + forca32 * 0.20
    )

    consenso = sum(
        1 for lado, _, _ in janelas
        if lado == entrada
    )

    divergencias = sum(
        1 for lado, _, _ in janelas
        if lado is not None and lado != entrada
    )

    # --------------------------------------------------------
    # 4. ANALISE DE SEQUENCIA
    # --------------------------------------------------------

    lado_sequencia, tamanho_sequencia = contar_sequencia(h)

    apoio_sequencia = 0

    if lado_sequencia == entrada:

        apoio_sequencia = min(
            tamanho_sequencia * 0.30,
            1.20
        )

    elif tamanho_sequencia >= 3:

        apoio_sequencia = -0.30

    # --------------------------------------------------------
    # 5. CONSTRUCAO DAS ESTRADAS
    # --------------------------------------------------------

    big_road = construir_big_road(h)

    big_eye = construir_estrada_derivada(
        big_road,
        1
    )

    small_road = construir_estrada_derivada(
        big_road,
        2
    )

    cockroach = construir_estrada_derivada(
        big_road,
        3
    )

    # As estradas derivadas avaliam regularidade,
    # nao indicam diretamente Banker ou Player.

    regularidade_big_eye = analisar_regularidade(big_eye)
    regularidade_small = analisar_regularidade(small_road)
    regularidade_cockroach = analisar_regularidade(cockroach)

    regularidade_estradas = (
        regularidade_big_eye
        + regularidade_small
        + regularidade_cockroach
    ) / 3

    apoio_estradas = regularidade_estradas * 1.50

    # --------------------------------------------------------
    # 6. CONSENSO E CONFLITOS
    # --------------------------------------------------------

    apoio_consenso = consenso * 0.70

    penalidade_conflito = divergencias * 0.50

    # --------------------------------------------------------
    # 7. SCORE FINAL
    # --------------------------------------------------------

    score_calculado = (
        2.0
        + (forca_total * 3.0)
        + apoio_consenso
        + apoio_sequencia
        + apoio_estradas
        - penalidade_conflito
    )

    # Alternancia precisa ter evidencia suficiente
    if alternancia and consenso == 0:
        score_calculado -= 1

    score = round(score_calculado)

    score = max(0, min(10, score))

    print("--------------------------------")
    print("ANALISE AVANCADA")
    print("Historico:", len(h))
    print("Big Road:", len(big_road), "colunas")
    print("Big Eye:", regularidade_big_eye)
    print("Small Road:", regularidade_small)
    print("Cockroach:", regularidade_cockroach)
    print("Tendencia 8:", lado8, forca8)
    print("Tendencia 16:", lado16, forca16)
    print("Tendencia 32:", lado32, forca32)
    print("Consenso:", consenso)
    print("Conflitos:", divergencias)
    print("Entrada:", entrada)
    print("Score:", score)
    print("--------------------------------")

    if score < SCORE_MINIMO:
        return None, score

    return entrada, score


# ============================================================
# ENTRADAS
# ============================================================

def enviar_entrada(entrada, score):

    nome = "BANKER" if entrada == "B" else "PLAYER"

    enviar(f"""
🚨 ENTRADA

🎯 {nome}
📊 Score: {score}/10
""")


# ============================================================
# ESTATISTICAS
# ============================================================

def atualizar_stats(win, reds_perdidos=0):

    global wins, losses, total, reds

    total += 1

    if win:
        wins += 1

    else:
        losses += 1
        reds += reds_perdidos


def placar():

    denominador = wins + reds

    if denominador == 0:
        return 0

    return (wins / denominador) * 100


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


# ============================================================
# FINALIZAR OPERACAO
# ============================================================

def finalizar_loss(quantidade_reds):

    global entrada_ativa, gale, score_entrada

    atualizar_stats(False, quantidade_reds)

    enviar("❌ LOSS")

    entrada_ativa = None
    gale = 0
    score_entrada = 0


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


# ============================================================
# INICIALIZACAO
# ============================================================

enviar("🚀 BOT BACCARAT INICIADO - ESTRATEGIA AVANCADA")

print("Bot Baccarat iniciado!")
print("Estrategia experimental carregada!")


# ============================================================
# LOOP PRINCIPAL
# ============================================================

while True:

    verificar_comandos()

    if not rodando:
        time.sleep(1)
        continue

    agora = time.time()

    # AVISO DE SINCRONIZACAO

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

    # TIE NAO CONSOME GALE

    if resultado == "T":

        if entrada_ativa is not None:
            enviar("⚖️ TIE - GALE NÃO CONSUMIDO")

        time.sleep(1)
        continue

    historico.append(resultado)

    pode_nova_entrada = True

    # --------------------------------------------------------
    # RESULTADO DA ENTRADA
    # --------------------------------------------------------

    if entrada_ativa is not None:

        # WIN NA ENTRADA OU NO GALE

        if resultado == entrada_ativa:

            finalizar_win()

        else:

            # PRIMEIRO LOSS: REANALISAR PARA DECIDIR GALE

            if gale == 0:

                nova_entrada, novo_score = analisar(historico)

                print(
                    "REANALISE PARA GALE:",
                    nova_entrada,
                    novo_score
                )

                # GALE SO E LIBERADO SE O LADO FOR IGUAL
                # E O SCORE FOR MAIOR QUE O SCORE INICIAL

                if (
                    nova_entrada == entrada_ativa
                    and novo_score > score_entrada
                ):

                    gale = 1

                    enviar("⚠️ GALE 1")

                else:

                    finalizar_loss(1)

                    pode_nova_entrada = False

            # LOSS NO GALE 1

            else:

                finalizar_loss(3)

                pode_nova_entrada = False

    # --------------------------------------------------------
    # NOVA ENTRADA
    # --------------------------------------------------------

    if entrada_ativa is None and pode_nova_entrada:

        entrada, score = analisar(historico)

        if entrada:

            entrada_ativa = entrada
            gale = 0
            score_entrada = score

            enviar_entrada(entrada, score)

    # --------------------------------------------------------
    # RELATORIO A CADA 1 HORA
    # --------------------------------------------------------

    agora = time.time()

    if agora - ultimo_relatorio >= INTERVALO_RELATORIO:

        enviar_relatorio()

        ultimo_relatorio = agora

    time.sleep(1)
