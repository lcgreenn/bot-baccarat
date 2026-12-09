import requests
import time
from collections import Counter

# ============================================================
# CONFIGURACOES
# ============================================================

TOKEN = "COLOQUE_SEU_TOKEN_NOVO_AQUI"
CHAT_ID = "@lcgreenbaccarat"

if not TOKEN or TOKEN == "COLOQUE_SEU_TOKEN_NOVO_AQUI":
    raise RuntimeError("Configure o novo TOKEN do Telegram!")

URL = "https://api-cs.casino.org/svc-evolution-game-events/api/speedbaccarata/latest"

MAX_GALE = 1
SCORE_MINIMO = 6

# Historico minimo para iniciar a leitura
MINIMO_HISTORICO = 40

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

        for update in r.json().get("result", []):
            offset = update["update_id"] + 1

            if "message" not in update:
                continue

            texto = update["message"].get("text", "").strip()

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

        data = r.json()["data"]

        game_id = data["id"]
        outcome = data["result"]["outcome"]

        mapa = {
            "Banker": "B",
            "Player": "P",
            "Tie": "T"
        }

        return game_id, mapa.get(outcome)

    except (
        requests.RequestException,
        KeyError,
        TypeError,
        ValueError
    ) as e:
        print("Erro ao buscar resultado:", e)

    return None, None


# ============================================================
# FERRAMENTAS ESTATISTICAS
# ============================================================

def desequilibrio(h):
    if not h:
        return 0

    b = h.count("B")
    p = h.count("P")
    total_lados = b + p

    if total_lados == 0:
        return 0

    return (b - p) / total_lados


def lado_por_sinal(valor):
    if valor > 0:
        return "B"
    if valor < 0:
        return "P"
    return None


def sequencias(h):
    blocos = []

    for lado in h:
        if not blocos or blocos[-1][0] != lado:
            blocos.append([lado, 1])
        else:
            blocos[-1][1] += 1

    return blocos


def ultima_sequencia(h):
    if not h:
        return None, 0

    lado = h[-1]
    tamanho = 0

    for resultado in reversed(h):
        if resultado != lado:
            break
        tamanho += 1

    return lado, tamanho


def proporcao_alternancia(h):
    if len(h) < 2:
        return 0

    trocas = sum(
        h[i] != h[i - 1]
        for i in range(1, len(h))
    )

    return trocas / (len(h) - 1)


# ============================================================
# METODO 1 — TENDENCIA E CONTEXTO
# ============================================================

def analisar_tendencia(h):
    """
    Compara o contexto amplo, intermediario e recente.
    As janelas sao escalas da mesma leitura, nao votos
    independentes.
    """

    if len(h) < MINIMO_HISTORICO:
        return None

    global_ = desequilibrio(h)
    ampla = desequilibrio(h[-80:])
    media = desequilibrio(h[-40:])
    recente = desequilibrio(h[-16:])

    # A direcao principal precisa aparecer no contexto amplo
    # e no intermediario.
    lado = lado_por_sinal(ampla)

    if lado is None:
        return None

    sinal = 1 if lado == "B" else -1

    alinhamento_global = global_ * sinal
    alinhamento_amplo = ampla * sinal
    alinhamento_medio = media * sinal
    alinhamento_recente = recente * sinal

    # Divergencia forte no contexto recente indica transicao
    # ou conflito. Nao forca uma entrada.
    if alinhamento_medio <= 0:
        return None

    if alinhamento_recente < -0.10:
        return None

    consistencia = (
        max(0, alinhamento_global) * 0.20
        + max(0, alinhamento_amplo) * 0.30
        + max(0, alinhamento_medio) * 0.30
        + max(0, alinhamento_recente) * 0.20
    )

    return {
        "lado": lado,
        "global": global_,
        "ampla": ampla,
        "media": media,
        "recente": recente,
        "consistencia": consistencia
    }


# ============================================================
# METODO 2 — ALTERNANCIA
# ============================================================

def analisar_alternancia(h):
    """
    Identifica alternancia persistente e verifica se ela
    continua coerente em mais de um trecho.
    """

    if len(h) < 12:
        return None

    janelas = [h[-8:], h[-16:]]

    resultados = []

    for janela in janelas:
        taxa = proporcao_alternancia(janela)
        resultados.append(taxa)

    taxa_curta, taxa_media = resultados

    if taxa_curta >= 0.85 and taxa_media >= 0.75:
        lado = "P" if h[-1] == "B" else "B"

        return {
            "lado": lado,
            "forca": min(taxa_curta, taxa_media),
            "taxa_curta": taxa_curta,
            "taxa_media": taxa_media
        }

    return None


# ============================================================
# METODO 3 — SURF / CONTINUIDADE
# ============================================================

def analisar_surf(h):
    """
    Analisa continuidade de sequencias, frequencia de blocos
    e estabilidade do comportamento de repeticao.
    """

    if len(h) < 20:
        return None

    blocos = sequencias(h)

    if len(blocos) < 5:
        return None

    lado_atual, tamanho_atual = ultima_sequencia(h)

    if tamanho_atual < 2:
        return None

    blocos_anteriores = blocos[:-1]

    if len(blocos_anteriores) < 4:
        return None

    tamanhos = [b[1] for b in blocos_anteriores]

    media = sum(tamanhos) / len(tamanhos)

    # Compara o tamanho atual com o comportamento anterior.
    # Uma sequencia isolada nao basta para caracterizar surf.
    sequencias_longas = sum(1 for x in tamanhos if x >= 3)
    frequencia_longas = sequencias_longas / len(tamanhos)

    if tamanho_atual >= 3 and frequencia_longas >= 0.20:
        forca = min(
            1.0,
            0.50 + (tamanho_atual - 3) * 0.10
            + frequencia_longas * 0.30
        )

        return {
            "lado": lado_atual,
            "forca": forca,
            "tamanho": tamanho_atual,
            "media_blocos": media,
            "frequencia_longas": frequencia_longas
        }

    # Uma sequencia curta pode ser continuidade,
    # mas nao recebe confirmacao forte.
    if tamanho_atual == 2 and media >= 2.2:
        return {
            "lado": lado_atual,
            "forca": 0.40,
            "tamanho": tamanho_atual,
            "media_blocos": media,
            "frequencia_longas": frequencia_longas
        }

    return None


# ============================================================
# BIG ROAD
# ============================================================

def construir_big_road(h):
    """
    Montagem simplificada das coordenadas do Big Road.
    Tie nao cria nova posicao e nao altera a cor principal.
    """

    colunas = []
    posicoes = {}
    ultimo_lado = None
    ultima_posicao = None

    for resultado in h:

        if resultado == "T":
            continue

        if not colunas:
            colunas.append([resultado])
            posicoes[(0, 0)] = resultado
            ultimo_lado = resultado
            ultima_posicao = (0, 0)
            continue

        coluna, linha = ultima_posicao

        if resultado == ultimo_lado:
            proxima = (coluna, linha + 1)

            if linha + 1 < 6 and proxima not in posicoes:
                posicoes[proxima] = resultado
                colunas[coluna].append(resultado)
                ultima_posicao = proxima

            else:
                nova_coluna = coluna + 1

                while (nova_coluna, linha) in posicoes:
                    nova_coluna += 1

                while len(colunas) <= nova_coluna:
                    colunas.append([])

                posicoes[(nova_coluna, linha)] = resultado
                colunas[nova_coluna].append(resultado)
                ultima_posicao = (nova_coluna, linha)

        else:
            nova_coluna = coluna + 1

            while (nova_coluna, 0) in posicoes:
                nova_coluna += 1

            while len(colunas) <= nova_coluna:
                colunas.append([])

            posicoes[(nova_coluna, 0)] = resultado
            colunas[nova_coluna].append(resultado)
            ultima_posicao = (nova_coluna, 0)

        ultimo_lado = resultado

    return colunas, posicoes


# ============================================================
# ESTRADAS DERIVADAS
# ============================================================

def construir_estrada_derivada(big_road, distancia):
    """
    Calcula cores estruturais derivadas do Big Road.
    As estradas sao diagnosticos correlacionados, nao
    previsoes independentes.
    """

    cores = []

    if len(big_road) <= distancia + 1:
        return cores

    for coluna in range(distancia + 1, len(big_road)):
        atual = big_road[coluna]
        anterior = big_road[coluna - 1]
        comparacao = big_road[coluna - distancia - 1]

        for linha in range(len(atual)):
            if linha == 0:
                igual = len(anterior) == len(comparacao)
            else:
                presenca_anterior = linha < len(anterior)
                presenca_comparacao = linha < len(comparacao)
                igual = presenca_anterior == presenca_comparacao

            cores.append("R" if igual else "B")

    return cores


def regularidade_estrada(cores):
    if len(cores) < 8:
        return None

    trecho = cores[-16:]
    contagem = Counter(trecho)

    maior = max(contagem.values())
    return maior / len(trecho)


def analisar_estradas(h):
    big_road, posicoes = construir_big_road(h)

    big_eye = construir_estrada_derivada(big_road, 1)
    small_road = construir_estrada_derivada(big_road, 2)
    cockroach = construir_estrada_derivada(big_road, 3)

    regularidades = [
        regularidade_estrada(big_eye),
        regularidade_estrada(small_road),
        regularidade_estrada(cockroach)
    ]

    disponiveis = [x for x in regularidades if x is not None]

    if len(disponiveis) < 2:
        return {
            "regularidade": None,
            "big_eye": regularidades[0],
            "small": regularidades[1],
            "cockroach": regularidades[2],
            "colunas": len(big_road)
        }

    return {
        "regularidade": sum(disponiveis) / len(disponiveis),
        "big_eye": regularidades[0],
        "small": regularidades[1],
        "cockroach": regularidades[2],
        "colunas": len(big_road)
    }


# ============================================================
# MOTOR CENTRAL — INTEGRACAO DOS METODOS
# ============================================================

def analisar(h):

    if len(h) < MINIMO_HISTORICO:
        return None, 0

    tendencia = analisar_tendencia(h)
    alternancia = analisar_alternancia(h)
    surf = analisar_surf(h)
    estradas = analisar_estradas(h)

    # --------------------------------------------------------
    # 1. IDENTIFICAR O CENARIO DOMINANTE
    # --------------------------------------------------------

    if tendencia is None and alternancia is None and surf is None:
        return None, 0

    # A tendencia e a leitura estrutural principal.
    # Alternancia e surf identificam comportamentos diferentes.
    candidatos = []

    if tendencia:
        candidatos.append(("tendencia", tendencia["lado"]))

    if alternancia:
        candidatos.append(("alternancia", alternancia["lado"]))

    if surf:
        candidatos.append(("surf", surf["lado"]))

    contagem = Counter(lado for _, lado in candidatos)

    lado_principal = contagem.most_common(1)[0][0]

    # --------------------------------------------------------
    # 2. CONFLITOS ENTRE METODOS
    # --------------------------------------------------------

    metodos_ativos = len(candidatos)

    conflitos = sum(
        1 for _, lado in candidatos
        if lado != lado_principal
    )

    # Dois metodos ativos apontando em direcoes opostas
    # representam conflito real, nao oportunidade.
    if metodos_ativos >= 2 and conflitos >= 1:
        print("ANALISE BLOQUEADA: conflito entre metodos.")
        return None, 0

    # --------------------------------------------------------
    # 3. QUALIDADE DA CONVERGENCIA
    # --------------------------------------------------------

    score = 1.0

    if tendencia and tendencia["lado"] == lado_principal:
        score += 2.0
        score += tendencia["consistencia"] * 1.5

    if alternancia and alternancia["lado"] == lado_principal:
        score += 1.5
        score += alternancia["forca"]

    if surf and surf["lado"] == lado_principal:
        score += 1.5
        score += surf["forca"]

    # --------------------------------------------------------
    # 4. CONFIRMACAO DAS ESTRADAS
    # --------------------------------------------------------

    regularidade = estradas["regularidade"]

    if regularidade is not None:
        if regularidade >= 0.75:
            score += 0.8
        elif regularidade >= 0.65:
            score += 0.4

    # As estradas nao escolhem Banker ou Player.
    # Servem apenas como leitura estrutural complementar.

    # --------------------------------------------------------
    # 5. PENALIZACOES DE CONTEXTO
    # --------------------------------------------------------

    if tendencia:
        sinal = 1 if lado_principal == "B" else -1

        # Se o trecho recente estiver contra a direcao,
        # reduz a confianca da leitura.
        if tendencia["recente"] * sinal < 0.05:
            score -= 1.0

    # Muitas alternancias recentes sem metodo dominante
    # indicam comportamento instavel.
    taxa_alternancia = proporcao_alternancia(h[-16:])

    if taxa_alternancia > 0.90 and not alternancia:
        score -= 1.0

    # --------------------------------------------------------
    # 6. SCORE FINAL
    # --------------------------------------------------------

    score = max(1, min(10, round(score)))

    print("\n========== LEITURA BACCARAT ==========")
    print("Historico:", len(h))
    print("Tendencia:", tendencia)
    print("Alternancia:", alternancia)
    print("Surf:", surf)
    print("Estradas:", estradas)
    print("Metodos ativos:", metodos_ativos)
    print("Conflitos:", conflitos)
    print("Direcao:", lado_principal)
    print("Score:", score)
    print("======================================\n")

    if score < SCORE_MINIMO:
        return None, score

    return lado_principal, score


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

print("BOT BACCARAT INICIADO")
print("Motor de leitura carregado.")
print("Historico em memoria:", len(historico))

enviar("🚀 BOT BACCARAT INICIADO")


# ============================================================
# LOOP PRINCIPAL
# ============================================================

while True:

    verificar_comandos()

    if not rodando:
        time.sleep(1)
        continue

    agora = time.time()

    if agora - ultimo_update > TEMPO_LIMITE:
        if not aviso_sincronizacao:
            enviar(
                "⚠️ Sem novo resultado há mais de 120 segundos. "
                "Verifique a sincronizacao."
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

    print("NOVA RODADA:", resultado)

    # Tie nao entra no historico de Banker/Player
    # e nao consome Gale.
    if resultado == "T":
        if entrada_ativa is not None:
            enviar("⚖️ TIE - GALE NÃO CONSUMIDO")

        time.sleep(1)
        continue

    historico.append(resultado)

    pode_nova_entrada = True

    # --------------------------------------------------------
    # RESULTADO DA ENTRADA ATIVA
    # --------------------------------------------------------

    if entrada_ativa is not None:

        if resultado == entrada_ativa:
            finalizar_win()

        else:

            if gale == 0 and MAX_GALE >= 1:

                nova_entrada, novo_score = analisar(historico)

                print(
                    "REANALISE PARA GALE:",
                    nova_entrada,
                    novo_score
                )

                if (
                    nova_entrada == entrada_ativa
                    and novo_score > score_entrada
                ):
                    gale = 1
                    enviar("⚠️ GALE 1")

                else:
                    finalizar_loss(1)
                    pode_nova_entrada = False

            else:
                finalizar_loss(3)
                pode_nova_entrada = False

    # --------------------------------------------------------
    # NOVA ENTRADA
    # --------------------------------------------------------

    if entrada_ativa is None and pode_nova_entrada:

        entrada, score = analisar(historico)

        if entrada is not None:

            entrada_ativa = entrada
            gale = 0
            score_entrada = score

            enviar_entrada(entrada, score)

    # --------------------------------------------------------
    # RELATORIO
    # --------------------------------------------------------

    agora = time.time()

    if agora - ultimo_relatorio >= INTERVALO_RELATORIO:
        enviar_relatorio()
        ultimo_relatorio = agora

    time.sleep(1)
