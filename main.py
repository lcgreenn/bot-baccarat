
import os
import time
import sqlite3
import requests
from collections import Counter

# ============================================================
# CONFIGURACOES
# ============================================================

TOKEN = "8781756079:AAELAz8CHNfZlRAWGnGW-aY0esDivBVxPXs"
CHAT_ID = "@lcgreenbaccarat"

URL = (
    "https://api-cs.casino.org/svc-evolution-game-events/"
    "api/speedbaccarata/latest"
)

MAX_GALE = 1
SCORE_MINIMO = 6
MINIMO_HISTORICO = 40

INTERVALO_RELATORIO = 3600
TEMPO_LIMITE = 120
INTERVALO_CONSULTA = 1

DB_PATH = "baccarat_history.db"

if not TOKEN or TOKEN == "COLOQUE_SEU_TOKEN_NOVO_AQUI":
    raise RuntimeError("Configure seu novo TOKEN do Telegram!")

# ============================================================
# BANCO DE DADOS
# ============================================================

db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.execute("""
CREATE TABLE IF NOT EXISTS resultados (
    game_id TEXT PRIMARY KEY,
    resultado TEXT NOT NULL,
    horario REAL NOT NULL
)
""")
db.commit()


def carregar_historico():
    rows = db.execute(
        "SELECT resultado FROM resultados ORDER BY rowid"
    ).fetchall()

    return [r[0] for r in rows if r[0] in ("B", "P")]


def carregar_ultimo_game():
    row = db.execute(
        "SELECT game_id FROM resultados ORDER BY rowid DESC LIMIT 1"
    ).fetchone()

    return row[0] if row else None


def salvar_resultado(game_id, resultado):
    try:
        db.execute(
            """
            INSERT INTO resultados (game_id, resultado, horario)
            VALUES (?, ?, ?)
            """,
            (str(game_id), resultado, time.time())
        )
        db.commit()
        return True

    except sqlite3.IntegrityError:
        return False


historico = carregar_historico()
ultimo_game = carregar_ultimo_game()

# ============================================================
# ESTADO DO BOT
# ============================================================

entrada_ativa = None
gale = 0
score_entrada = 0

wins = 0
losses = 0
total = 0
reds = 0

ultimo_relatorio = time.time()
ultimo_update = time.time()
aviso_sincronizacao = False

offset = None
rodando = True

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
        print("Erro Telegram:", e)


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
📊 STATUS DO BOT

🏆 Wins: {wins}
❌ Losses: {losses}
🔴 Reds acumulados: {reds}

📈 Aproveitamento ponderado: {placar():.2f}%
🎯 Winrate: {winrate_operacoes():.2f}%

🎯 Gale: {gale}
📚 Histórico salvo: {len(historico)}
📡 Última rodada: {ultimo_game}
""")

    except requests.RequestException as e:
        print("Erro nos comandos:", e)

# ============================================================
# API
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
        print("Erro na API:", e)

    return None, None

# ============================================================
# ANALISE 1 — CONTEXTO
# ============================================================

def analisar_contexto(h):
    """
    Examina uma janela ampla, não apenas as ultimas 8 rodadas.
    Mede desequilibrio e identifica se existe direcao dominante.
    """

    janela = h[-40:]

    if len(janela) < 40:
        return None, 0

    b = janela.count("B")
    p = janela.count("P")

    diferenca = (b - p) / len(janela)

    if abs(diferenca) < 0.12:
        return None, abs(diferenca)

    lado = "B" if diferenca > 0 else "P"

    return lado, abs(diferenca)


# ============================================================
# ANALISE 2 — ESTRUTURA
# ============================================================

def analisar_estrutura(h):
    """
    Examina distribuicao dos blocos, alternancias e sequencias.
    Nao escolhe Banker ou Player sozinha.
    """

    if len(h) < 20:
        return None

    blocos = []
    atual = h[0]
    tamanho = 1

    for resultado in h[1:]:
        if resultado == atual:
            tamanho += 1
        else:
            blocos.append((atual, tamanho))
            atual = resultado
            tamanho = 1

    blocos.append((atual, tamanho))

    if len(blocos) < 5:
        return None

    tamanhos = [t for _, t in blocos]

    alternancias = sum(
        1 for i in range(1, len(h))
        if h[i] != h[i - 1]
    )

    proporcao_alternancia = alternancias / (len(h) - 1)

    media_bloco = sum(tamanhos) / len(tamanhos)

    maior_bloco = max(tamanhos)

    return {
        "alternancia": proporcao_alternancia,
        "media_bloco": media_bloco,
        "maior_bloco": maior_bloco,
        "quantidade_blocos": len(blocos)
    }


# ============================================================
# ANALISE 3 — TRANSICAO
# ============================================================

def analisar_transicao(h):
    """
    Compara dois periodos consecutivos.
    Verifica se a direcao recente mudou em relacao ao periodo anterior.
    """

    if len(h) < 24:
        return None, 0

    anterior = h[-24:-12]
    recente = h[-12:]

    def desequilibrio(janela):
        return (
            janela.count("B") - janela.count("P")
        ) / len(janela)

    d_anterior = desequilibrio(anterior)
    d_recente = desequilibrio(recente)

    if abs(d_recente) < 0.17:
        return None, abs(d_recente)

    lado = "B" if d_recente > 0 else "P"

    intensidade = abs(d_recente - d_anterior)

    return lado, intensidade


# ============================================================
# DECISOR CENTRAL
# ============================================================

def analisar(h):

    if len(h) < MINIMO_HISTORICO:
        return None, 0

    contexto, forca_contexto = analisar_contexto(h)

    estrutura = analisar_estrutura(h)

    transicao, intensidade_transicao = analisar_transicao(h)

    print("\n========== ANALISE ==========")
    print("Historico:", len(h))
    print("Contexto:", contexto, forca_contexto)
    print("Estrutura:", estrutura)
    print("Transicao:", transicao, intensidade_transicao)

    # Sem contexto direcional, nao existe entrada.
    if contexto is None:
        print("DECISAO: SEM DIRECAO")
        return None, 0

    # A transicao precisa confirmar o contexto.
    # Se estiver neutra ou contraria, nao forcar entrada.
    if transicao is None:
        print("DECISAO: TRANSICAO INDEFINIDA")
        return None, 0

    if contexto != transicao:
        print("DECISAO: CONFLITO ENTRE CONTEXTO E TRANSICAO")
        return None, 0

    if estrutura is None:
        print("DECISAO: ESTRUTURA INSUFICIENTE")
        return None, 0

    # Evita interpretar estruturas extremamente irregulares
    # como se fossem uma confirmacao.
    alternancia = estrutura["alternancia"]
    media_bloco = estrutura["media_bloco"]

    if alternancia > 0.85:
        print("DECISAO: ESTRUTURA MUITO ALTERNADA")
        return None, 0

    if media_bloco < 1.05:
        print("DECISAO: ESTRUTURA INSTAVEL")
        return None, 0

    # Score experimental: classificacao de consistencia,
    # ainda sem calibracao estatistica.
    score = 6

    if forca_contexto >= 0.20:
        score += 1

    if forca_contexto >= 0.30:
        score += 1

    if intensidade_transicao >= 0.25:
        score += 1

    if intensidade_transicao >= 0.50:
        score += 1

    score = min(score, 10)

    print("DIRECAO:", contexto)
    print("SCORE:", score)
    print("==============================\n")

    if score < SCORE_MINIMO:
        return None, score

    return contexto, score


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

    return wins / denominador * 100


def winrate_operacoes():
    if total == 0:
        return 0

    return wins / total * 100


def enviar_relatorio():

    enviar(f"""
📊 RELATÓRIO

🏆 Wins: {wins}
❌ Losses: {losses}
🔴 Reds acumulados: {reds}

📈 Aproveitamento ponderado: {placar():.2f}%
🎯 Winrate: {winrate_operacoes():.2f}%

📋 Operações concluídas: {total}
""")


# ============================================================
# FINALIZACAO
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
print("Historico persistente:", len(historico))

enviar(
    "🚀 BOT BACCARAT INICIADO\n"
    "Motor de analise experimental carregado."
)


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
                "⚠️ Sem novo resultado ha mais de 120 segundos. "
                "Tentando sincronizar..."
            )
            aviso_sincronizacao = True

    game_id, resultado = pegar_dados()

    if not game_id or not resultado:
        time.sleep(INTERVALO_CONSULTA)
        continue

    if str(game_id) == str(ultimo_game):
        time.sleep(INTERVALO_CONSULTA)
        continue

    # Registra a rodada antes de processa-la.
    if not salvar_resultado(game_id, resultado):
        time.sleep(INTERVALO_CONSULTA)
        continue

    ultimo_game = str(game_id)
    ultimo_update = time.time()
    aviso_sincronizacao = False

    print("NOVA RODADA:", game_id, resultado)

    # TIE nao consome tentativa nem Gale.
    if resultado == "T":

        if entrada_ativa is not None:
            enviar("⚖️ TIE - GALE NAO CONSUMIDO")

        time.sleep(INTERVALO_CONSULTA)
        continue

    historico.append(resultado)

    pode_nova_entrada = True

    # --------------------------------------------------------
    # RESOLUCAO DA ENTRADA ATIVA
    # --------------------------------------------------------

    if entrada_ativa is not None:

        if resultado == entrada_ativa:
            finalizar_win()

        else:

            if gale == 0:

                nova_entrada, novo_score = analisar(historico)

                print(
                    "REANALISE GALE:",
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

        if entrada:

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

    time.sleep(INTERVALO_CONSULTA)
