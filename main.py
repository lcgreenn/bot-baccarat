
import os
import json
import time
import logging
from pathlib import Path
from collections import Counter
from datetime import datetime, timezone

import requests


# ============================================================
# CONFIGURACAO
# ============================================================

TOKEN = os.getenv("TELEGRAM_TOKEN", "8781756079:AAELAz8CHNfZlRAWGnGW-aY0esDivBVxPXs")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "@lcgreenbaccarat")

URL = "https://api-cs.casino.org/svc-evolution-game-events/api/speedbaccarata/latest"

INTERVALO_POLL = 2
INTERVALO_RELATORIO = 3600
TEMPO_AVISO_SEM_RESULTADO = 180

ARQUIVO_ESTADO = Path(os.getenv("STATE_FILE", "estado_bot_baccarat.json"))

MAX_HISTORICO = 500
MINIMO_HISTORICO = 12

SCORE_MINIMO = 7
MAX_GALE = 1

# Detector hibrido de novo shoe:
# - Apos pelo menos 60 rodadas, pausa superior a 50 segundos.
# - Ou, independentemente da pausa, apos 85 rodadas anteriores.
LIMITE_PAUSA_SHOE = 50
MINIMO_RODADAS_PAUSA_SHOE = 60
MAXIMO_RODADAS_SHOE = 85


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

log = logging.getLogger("baccarat")
sessao = requests.Session()


# ============================================================
# ESTADO
# ============================================================

estado = {
    "historico": [],
    "ultimo_game": None,
    "entrada_ativa": None,
    "gale": 0,
    "score_entrada": 0,

    "rodadas_shoe": 0,
    "ultimo_inicio": None,

    "wins": 0,
    "losses": 0,
    "reds": 0,
    "total": 0,

    "wins_hora": 0,
    "losses_hora": 0,
    "reds_hora": 0,
    "total_hora": 0,

    "ultimo_relatorio": time.time(),
    "offset": None,
    "rodando": True,
    "ultimo_update": time.time(),
    "aviso_sincronizacao": False,
}


def salvar_estado():
    try:
        temporario = ARQUIVO_ESTADO.with_suffix(".tmp")
        temporario.write_text(
            json.dumps(estado, ensure_ascii=False),
            encoding="utf-8"
        )
        temporario.replace(ARQUIVO_ESTADO)
    except Exception as exc:
        log.exception("Nao foi possivel salvar estado: %s", exc)


def carregar_estado():
    if not ARQUIVO_ESTADO.exists():
        estado["ultimo_inicio"] = None
        return

    try:
        dados = json.loads(ARQUIVO_ESTADO.read_text(encoding="utf-8"))

        for chave in estado:
            if chave in dados:
                estado[chave] = dados[chave]

        estado["historico"] = [
            x for x in estado.get("historico", [])
            if x in ("B", "P")
        ]

        estado["historico"] = estado["historico"][-MAX_HISTORICO:]

        estado["rodadas_shoe"] = max(
            0, int(estado.get("rodadas_shoe", 0))
        )

        # Nunca comparar o horario da ultima rodada anterior
        # com o horario apos o bot ficar desligado.
        estado["ultimo_inicio"] = None

        log.info(
            "Estado carregado: %s resultados no historico | %s rodadas no shoe",
            len(estado["historico"]),
            estado["rodadas_shoe"]
        )

    except Exception as exc:
        log.exception(
            "Arquivo de estado invalido; iniciando estado novo: %s",
            exc
        )
        estado["ultimo_inicio"] = None


# ============================================================
# CONVERSAO DO startedAt
# ============================================================

def converter_inicio_timestamp(valor):
    """
    Converte startedAt para timestamp Unix.
    Aceita segundos, milissegundos, numero em texto
    ou data ISO 8601.
    """

    if valor is None:
        return None

    try:
        if isinstance(valor, (int, float)):
            timestamp = float(valor)

            if timestamp > 1_000_000_000_000:
                timestamp /= 1000

            return timestamp

        texto = str(valor).strip()

        if not texto:
            return None

        try:
            timestamp = float(texto)

            if timestamp > 1_000_000_000_000:
                timestamp /= 1000

            return timestamp

        except ValueError:
            pass

        if texto.endswith("Z"):
            texto = texto[:-1] + "+00:00"

        data = datetime.fromisoformat(texto)

        if data.tzinfo is None:
            data = data.replace(tzinfo=timezone.utc)

        return data.timestamp()

    except (ValueError, TypeError, OverflowError):
        log.warning("Nao foi possivel interpretar startedAt: %s", valor)
        return None


# ============================================================
# TELEGRAM
# ============================================================

def telegram_post(metodo, dados=None, timeout=12):
    if not TOKEN or TOKEN == "COLOQUE_SEU_TOKEN_NOVO_AQUI":
        log.error("Configure TELEGRAM_TOKEN nas variaveis de ambiente.")
        return None

    try:
        resp = sessao.post(
            f"https://api.telegram.org/bot{TOKEN}/{metodo}",
            data=dados or {},
            timeout=timeout
        )

        resp.raise_for_status()
        body = resp.json()

        if not body.get("ok"):
            log.error("Telegram retornou erro: %s", body)
            return None

        return body

    except requests.RequestException as exc:
        log.error("Erro Telegram (%s): %s", metodo, exc)
        return None


def enviar(texto):
    return telegram_post(
        "sendMessage",
        {"chat_id": CHAT_ID, "text": texto}
    ) is not None


def processar_comando(texto):
    texto = (texto or "").strip().split()[0].lower() if texto else ""

    if texto in ("/start", "/start@lcgreenbaccaratbot"):
        estado["rodando"] = True
        enviar("▶️ BOT BACCARAT ATIVADO")

    elif texto in ("/stop", "/stop@lcgreenbaccaratbot"):
        estado["rodando"] = False
        enviar("⛔ BOT BACCARAT PAUSADO. A coleta de resultados foi pausada.")

    elif texto.startswith("/status"):
        h = estado["historico"]
        lado, score, motivo, _ = analisar(h)
        entrada = estado["entrada_ativa"]

        nome = (
            "BANKER" if entrada == "B"
            else "PLAYER" if entrada == "P"
            else "Nenhuma"
        )

        enviar(
            "📊 STATUS DO BOT\n\n"
            f"Estado: {'ATIVO' if estado['rodando'] else 'PAUSADO'}\n"
            f"Historico do shoe em memoria: {len(h)} resultados\n"
            f"Entrada aberta: {nome}\nGale: {estado['gale']}\n\n"
            f"Wins: {estado['wins']} | Losses: {estado['losses']}\n"
            f"Reds contabilizados: {estado['reds']}\n"
            f"Operacoes: {estado['total']}\n"
            f"Winrate operacional: {winrate():.1f}%\n\n"
            f"Leitura atual: {('BANKER' if lado == 'B' else 'PLAYER' if lado == 'P' else 'SEM SINAL')}\n"
            f"Forca estrutural: {score}/10\n{motivo}\n\n"
            "O score e um indice experimental de estrutura, NAO uma probabilidade de acerto."
        )

    elif texto.startswith("/novo_sapato") or texto.startswith("/novosapato"):
        if estado["entrada_ativa"] is not None:
            enviar("⚠️ Existe uma operacao aberta. Finalize-a antes de reiniciar o shoe.")
        else:
            estado["historico"] = []
            estado["rodadas_shoe"] = 0
            estado["ultimo_inicio"] = None

            enviar(
                "🆕 Historico reiniciado. O bot comecara a montar "
                "as estradas deste novo shoe a partir dos proximos "
                "resultados capturados."
            )

            salvar_estado()

    elif texto.startswith("/relatorio"):
        enviar_relatorio(forcar=True)


def verificar_comandos():
    if not TOKEN or TOKEN == "COLOQUE_SEU_TOKEN_NOVO_AQUI":
        return

    params = {"timeout": 1}

    if estado["offset"] is not None:
        params["offset"] = estado["offset"]

    try:
        resp = sessao.get(
            f"https://api.telegram.org/bot{TOKEN}/getUpdates",
            params=params,
            timeout=5
        )

        resp.raise_for_status()

        for upd in resp.json().get("result", []):
            estado["offset"] = upd["update_id"] + 1

            msg = upd.get("message") or upd.get("channel_post") or {}
            texto = msg.get("text", "")

            if texto.startswith("/"):
                processar_comando(texto)

        salvar_estado()

    except requests.RequestException as exc:
        log.warning("Falha ao consultar comandos: %s", exc)


# ============================================================
# API SPEED BACCARAT A
# ============================================================

def pegar_ultima_rodada():
    try:
        resp = sessao.get(URL, timeout=12)
        resp.raise_for_status()

        payload = resp.json()
        dados = payload.get("data", {})

        rodada_id = dados.get("id")
        resultado = dados.get("result", {}).get("outcome")
        inicio = dados.get("startedAt")
        mesa = dados.get("table", {}).get("name", "Speed Baccarat A")

        mapa = {
            "Banker": "B",
            "Player": "P",
            "Tie": "T"
        }

        if not rodada_id or resultado not in mapa:
            return None

        return {
            "id": str(rodada_id),
            "resultado": mapa[resultado],
            "inicio": inicio,
            "mesa": mesa
        }

    except (requests.RequestException, ValueError, TypeError) as exc:
        log.warning("Erro ao consultar API: %s", exc)
        return None


# ============================================================
# BIG ROAD: POSICOES ESTRUTURAIS
# ============================================================

def construir_big_road(historico):
    """Retorna colunas, celulas e beads em ordem. Empates nao criam bead."""

    ocupadas = {}
    beads = []
    colunas = {}

    ultimo_lado = None
    ultima_posicao = None

    for lado in historico:
        if lado not in ("B", "P"):
            continue

        if ultima_posicao is None:
            x, y = 0, 0

        elif lado == ultimo_lado:
            _, ultima_linha = ultima_posicao
            candidato_y = ultima_linha + 1

            if candidato_y < 6 and (ultima_posicao[0], candidato_y) not in ocupadas:
                x, y = ultima_posicao[0], candidato_y

            else:
                x, y = ultima_posicao[0] + 1, ultima_linha

                while (x, y) in ocupadas:
                    x += 1

        else:
            x, y = ultima_posicao[0] + 1, 0

            while (x, y) in ocupadas:
                x += 1

        ocupadas[(x, y)] = lado
        colunas.setdefault(x, {})[y] = lado

        beads.append({
            "x": x,
            "y": y,
            "lado": lado
        })

        ultima_posicao = (x, y)
        ultimo_lado = lado

    return {
        "colunas": colunas,
        "ocupadas": ocupadas,
        "beads": beads
    }


def construir_estrada_derivada(big_road, distancia):
    """Big Eye=1, Small=2, Cockroach=3; cores R/B sao comparacoes, nao lados."""

    colunas = big_road["colunas"]
    ocupadas = big_road["ocupadas"]

    if not colunas:
        return []

    max_x = max(colunas)
    saida = []

    for bead in big_road["beads"]:
        x, y = bead["x"], bead["y"]

        # A primeira comparacao valida ocorre em x = distancia + 1.
        if x < distancia + 1:
            continue

        x1 = x - 1
        x2 = x - distancia - 1

        if y == 0:
            h1 = max(colunas.get(x1, {}).keys(), default=-1) + 1
            h2 = max(colunas.get(x2, {}).keys(), default=-1) + 1
            igual = h1 == h2

        else:
            presente1 = (x1, y) in ocupadas
            presente2 = (x2, y) in ocupadas
            igual = presente1 == presente2

        saida.append("R" if igual else "B")

    return saida


def resumo_estrada(cores):
    if not cores:
        return {
            "quantidade": 0,
            "ultima": "-",
            "sequencia": 0,
            "proporcao_maior": 0.0
        }

    cont = Counter(cores)
    ultima = cores[-1]

    seq = 0

    for c in reversed(cores):
        if c != ultima:
            break
        seq += 1

    return {
        "quantidade": len(cores),
        "ultima": ultima,
        "sequencia": seq,
        "proporcao_maior": max(cont.values()) / len(cores),
    }


def contar_blocos(h):
    blocos = []

    for lado in h:
        if not blocos or blocos[-1]["lado"] != lado:
            blocos.append({
                "lado": lado,
                "tamanho": 1
            })
        else:
            blocos[-1]["tamanho"] += 1

    return blocos


# ============================================================
# ANALISADOR SEQUENCIAL
# ============================================================

def analisar(historico):
    h = [x for x in historico if x in ("B", "P")]

    if len(h) < MINIMO_HISTORICO:
        return None, 0, f"Aguardando historico: {len(h)}/{MINIMO_HISTORICO} resultados.", {}

    big = construir_big_road(h)
    big_eye = construir_estrada_derivada(big, 1)
    small = construir_estrada_derivada(big, 2)
    cockroach = construir_estrada_derivada(big, 3)

    # A ordem e analisada por blocos, nao somente por contagem B/P.
    janela = h[-8:]
    blocos = contar_blocos(janela)
    lado_atual = h[-1]

    streak = 0

    for x in reversed(h):
        if x != lado_atual:
            break
        streak += 1

    transicoes6 = sum(
        1 for a, b in zip(h[-7:-1], h[-6:])
        if a != b
    )

    alternancia_forte = transicoes6 >= 5 and streak <= 2
    continuidade_forte = streak >= 3 and transicoes6 <= 4

    # Tendencia mais longa e usada apenas como verificacao de contexto.
    janela16 = h[-16:]
    blocos16 = contar_blocos(janela16)
    lado_mais_recente = lado_atual

    run_longa = 0

    for x in reversed(h[-16:]):
        if x != lado_mais_recente:
            break
        run_longa += 1

    entrada = None
    score = 0
    motivo = []

    if continuidade_forte and not alternancia_forte:
        entrada = lado_atual

        # Score deterministico de clareza do padrao, nao de chance de ganhar.
        score = min(
            10,
            5 + max(0, streak - 3) + (1 if transicoes6 <= 2 else 0)
        )

        motivo.append(
            f"continuidade: {streak} {('Banker' if lado_atual == 'B' else 'Player')} seguidos"
        )
        motivo.append(f"{transicoes6}/6 transicoes na janela recente")

    elif alternancia_forte and not continuidade_forte:
        entrada = "P" if lado_atual == "B" else "B"

        score = min(
            10,
            6 + max(0, transicoes6 - 5) + (1 if len(blocos) >= 6 else 0)
        )

        motivo.append(
            f"alternancia forte: {transicoes6}/6 mudancas nos ultimos 7 resultados"
        )
        motivo.append(
            f"hipotese de quebra da alternancia para {('Banker' if entrada == 'B' else 'Player')}"
        )

    else:
        motivo.append("estrutura sem direcao suficientemente clara")

    # Evita entrada quando a janela de 16 contradiz fortemente o sinal recente.
    if entrada:
        b16 = janela16.count("B")
        p16 = janela16.count("P")

        lado_dominante16 = (
            "B" if b16 > p16
            else "P" if p16 > b16
            else None
        )

        if lado_dominante16 and lado_dominante16 != entrada and abs(b16 - p16) >= 6:
            score = max(0, score - 2)
            motivo.append(
                "janela de 16 resultados diverge fortemente: penalidade estrutural"
            )

    # Estradas derivadas descrevem regularidade; nao votam em Banker/Player.
    re = resumo_estrada(big_eye)
    rs = resumo_estrada(small)
    rc = resumo_estrada(cockroach)

    estrutura = {
        "colunas_big_road": len(big["colunas"]),
        "big_eye": re,
        "small_road": rs,
        "cockroach": rc,
        "blocos_recentes": blocos,
        "blocos_16": blocos16,
        "streak": streak,
        "transicoes6": transicoes6,
        "run_longa": run_longa,
    }

    score = max(0, min(10, int(score)))
    motivo_txt = "; ".join(motivo)

    log.info(
        "ANALISE | h=%s | blocos=%s | streak=%s | transicoes=%s | BE=%s | SR=%s | CP=%s | lado=%s | indice=%s | %s",
        len(h), blocos, streak, transicoes6,
        re, rs, rc, entrada, score, motivo_txt
    )

    if entrada is None or score < SCORE_MINIMO:
        return None, score, motivo_txt, estrutura

    return entrada, score, motivo_txt, estrutura


# ============================================================
# ESTATISTICAS E MENSAGENS
# ============================================================

def winrate():
    total = estado["total"]
    return (estado["wins"] / total * 100) if total else 0.0


def atualizar_stats(win, reds_perdidos=0):
    estado["total"] += 1
    estado["total_hora"] += 1

    if win:
        estado["wins"] += 1
        estado["wins_hora"] += 1

    else:
        estado["losses"] += 1
        estado["losses_hora"] += 1
        estado["reds"] += reds_perdidos
        estado["reds_hora"] += reds_perdidos

    salvar_estado()


def nome_lado(lado):
    return "BANKER 🔴" if lado == "B" else "PLAYER 🔵"


def formatar_estradas(estrutura):
    if not estrutura:
        return "Estradas ainda sem dados suficientes."

    def fmt(chave):
        r = estrutura[chave]
        return (
            f"{r['quantidade']} marcas | "
            f"ultima {r['ultima']} | "
            f"sequencia {r['sequencia']}"
        )

    return (
        f"Big Road: {estrutura['colunas_big_road']} colunas\n"
        f"Big Eye Boy: {fmt('big_eye')}\n"
        f"Small Road: {fmt('small_road')}\n"
        f"Cockroach Pig: {fmt('cockroach')}"
    )


def enviar_entrada(lado, score, motivo, estrutura):
    enviar(
        "🚨 SINAL DETECTADO - BACCARAT\n\n"
        f"🎯 Entrada: {nome_lado(lado)}\n"
        f"📊 Forca estrutural: {score}/10\n"
        f"🧠 Leitura: {motivo}\n\n"
        f"{formatar_estradas(estrutura)}\n\n"
        "⚠️ Score estatistico; nao representa certeza de acerto."
    )


def finalizar_win():
    if estado["gale"] == 0:
        enviar("✅ WIN NA ENTRADA")
    else:
        enviar("✅ WIN NO GALE 1")

    atualizar_stats(True)

    estado["entrada_ativa"] = None
    estado["gale"] = 0
    estado["score_entrada"] = 0

    salvar_estado()


def finalizar_loss(reds_perdidos):
    enviar("❌ RED - OPERACAO FINALIZADA")

    atualizar_stats(False, reds_perdidos)

    estado["entrada_ativa"] = None
    estado["gale"] = 0
    estado["score_entrada"] = 0

    salvar_estado()


def enviar_relatorio(forcar=False):
    if not forcar and time.time() - estado["ultimo_relatorio"] < INTERVALO_RELATORIO:
        return

    enviar(
        "📊 RELATORIO DO BOT\n\n"
        f"🏆 Wins: {estado['wins_hora']}\n"
        f"❌ Losses: {estado['losses_hora']}\n"
        f"🔴 Reds: {estado['reds_hora']}\n"
        f"📋 Operacoes: {estado['total_hora']}\n\n"
        f"📈 Winrate geral: {winrate():.1f}%\n"
        f"📚 Historico carregado: {len(estado['historico'])} resultados\n\n"
        "Relatorio do periodo desde o ultimo fechamento."
    )

    estado["wins_hora"] = 0
    estado["losses_hora"] = 0
    estado["reds_hora"] = 0
    estado["total_hora"] = 0
    estado["ultimo_relatorio"] = time.time()

    salvar_estado()


# ============================================================
# DETECTOR HIBRIDO DE NOVO SHOE
# ============================================================

def detectar_novo_shoe(inicio_timestamp):
    """
    Verifica a troca de shoe antes de processar a rodada atual.

    Criterios:
    1. Pelo menos 60 rodadas anteriores e pausa superior a 50 segundos.
    2. Pelo menos 85 rodadas anteriores, independentemente da pausa.

    O horario e zerado ao iniciar o bot para nao comparar
    o intervalo de funcionamento com o periodo desligado.
    """

    ultimo_inicio = estado.get("ultimo_inicio")

    pausa_segundos = None

    if inicio_timestamp is not None and ultimo_inicio is not None:
        pausa_segundos = inicio_timestamp - ultimo_inicio

        if pausa_segundos < 0:
            pausa_segundos = None

    quantidade = estado["rodadas_shoe"]

    criterio_pausa = (
        quantidade >= MINIMO_RODADAS_PAUSA_SHOE
        and pausa_segundos is not None
        and pausa_segundos > LIMITE_PAUSA_SHOE
    )

    criterio_contagem = quantidade >= MAXIMO_RODADAS_SHOE

    if criterio_pausa or criterio_contagem:
        log.info(
            "NOVO SHOE DETECTADO | rodadas anteriores=%s | pausa=%s | criterio_pausa=%s | criterio_contagem=%s",
            quantidade,
            pausa_segundos,
            criterio_pausa,
            criterio_contagem
        )

        if estado["entrada_ativa"] is not None:
            enviar(
                "⚠️ Operacao aberta anulada pela troca de shoe. "
                "Nao foi contabilizada como Win, Loss ou Red."
            )

        estado["entrada_ativa"] = None
        estado["gale"] = 0
        estado["score_entrada"] = 0

        estado["historico"] = []
        estado["rodadas_shoe"] = 0

        enviar(
            "🆕 Novo shoe detectado automaticamente! "
            "Aguardando 12 rodadas limpas..."
        )

        return True

    return False


# ============================================================
# PROCESSAMENTO DE RESULTADOS
# ============================================================

def processar_rodada(rodada):
    rid = rodada["id"]
    resultado = rodada["resultado"]

    if rid == estado["ultimo_game"]:
        return

    # Converte o startedAt da rodada atual.
    inicio_timestamp = converter_inicio_timestamp(
        rodada.get("inicio")
    )

    # Detecta a troca antes de usar o resultado atual
    # para finalizar uma operacao do shoe anterior.
    detectar_novo_shoe(inicio_timestamp)

    # Cada rodada nova conta, inclusive Tie.
    estado["rodadas_shoe"] += 1

    # Atualiza a referencia temporal para a proxima rodada.
    # Se o horario nao puder ser interpretado, a comparacao
    # de pausa fica desativada ate chegar um horario valido.
    estado["ultimo_inicio"] = inicio_timestamp

    estado["ultimo_game"] = rid
    estado["ultimo_update"] = time.time()
    estado["aviso_sincronizacao"] = False

    log.info(
        "NOVA RODADA %s | %s | %s | shoe=%s",
        rid,
        resultado,
        rodada.get("inicio"),
        estado["rodadas_shoe"]
    )

    if resultado == "T":
        if estado["entrada_ativa"] is not None:
            enviar("⚖️ TIE - operacao mantida; Gale nao consumido.")

        salvar_estado()
        return

    estado["historico"].append(resultado)
    estado["historico"] = estado["historico"][-MAX_HISTORICO:]

    pode_nova_entrada = True

    if estado["entrada_ativa"] is not None:
        if resultado == estado["entrada_ativa"]:
            finalizar_win()

        else:
            if estado["gale"] == 0:
                novo_lado, novo_score, novo_motivo, _ = analisar(
                    estado["historico"]
                )

                log.info(
                    "REANALISE GALE | lado=%s score=%s motivo=%s",
                    novo_lado,
                    novo_score,
                    novo_motivo
                )

                if (
                    novo_lado == estado["entrada_ativa"]
                    and novo_score > estado["score_entrada"]
                    and novo_score >= SCORE_MINIMO
                ):
                    estado["gale"] = 1

                    enviar(
                        "⚠️ GALE 1 LIBERADO PELO FILTRO\n"
                        f"Mesmo lado: {nome_lado(novo_lado)}\n"
                        f"Indice anterior: {estado['score_entrada']}/10\n"
                        f"Indice atual: {novo_score}/10\n"
                        "Lembrete: aumento do indice nao prova aumento da probabilidade."
                    )

                else:
                    finalizar_loss(1)
                    pode_nova_entrada = False

            else:
                finalizar_loss(3)
                pode_nova_entrada = False

    if estado["entrada_ativa"] is None and pode_nova_entrada:
        lado, score, motivo, estrutura = analisar(
            estado["historico"]
        )

        if lado:
            estado["entrada_ativa"] = lado
            estado["gale"] = 0
            estado["score_entrada"] = score

            enviar_entrada(
                lado,
                score,
                motivo,
                estrutura
            )

    salvar_estado()


# ============================================================
# INICIALIZACAO E LOOP
# ============================================================

def main():
    if not TOKEN or TOKEN == "COLOQUE_SEU_TOKEN_NOVO_AQUI":
        raise RuntimeError(
            "Defina TELEGRAM_TOKEN com o token NOVO do BotFather."
        )

    carregar_estado()

    enviar(
        "🚀 BOT BACCARAT INICIADO\n\n"
        "Analise sequencial experimental com Big Road e estradas derivadas.\n"
        "O historico e montado a partir das rodadas que o bot conseguir capturar.\n"
        "Use /novo_sapato ao iniciar um shoe novo."
    )

    log.info(
        "Bot iniciado. Historico carregado: %s",
        len(estado["historico"])
    )

    while True:
        verificar_comandos()
        agora = time.time()

        if (
            agora - estado["ultimo_update"] > TEMPO_AVISO_SEM_RESULTADO
            and not estado["aviso_sincronizacao"]
        ):
            enviar(
                "⚠️ Sem nova rodada recebida ha mais de 3 minutos. "
                "A API fornece somente a ultima rodada; verifique a conexao."
            )

            estado["aviso_sincronizacao"] = True
            salvar_estado()

        if estado["rodando"]:
            rodada = pegar_ultima_rodada()

            if rodada:
                processar_rodada(rodada)

        enviar_relatorio()
        time.sleep(INTERVALO_POLL)


if __name__ == "__main__":
    main()
