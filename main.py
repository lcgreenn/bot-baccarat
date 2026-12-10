# ============================================================
# BOT BACCARAT - VERSAO CONSOLIDADA
# API: Evolution Speed Baccarat A
# Telegram: @lcgreenbaccarat
#
# IMPORTANTE:
# - Substitua TOKEN pelo NOVO token emitido no BotFather.
# - O token antigo foi exposto no GitHub e deve ser revogado.
# - Score e leitura de padroes sao heuristicas, nao probabilidades.
# - A API consultada retorna o resultado mais recente; ela nao
#   garante recuperacao de rodadas perdidas durante uma queda.
# ============================================================

import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

# ============================================================
# CONFIGURACOES
# ============================================================

TOKEN = "8781756079:AAELAz8CHNfZlRAWGnGW-aY0esDivBVxPXs"
CHAT_ID = "@lcgreenbaccarat"

URL = "https://api-cs.casino.org/svc-evolution-game-events/api/speedbaccarata/latest"

# Gale 1: somente continua se a releitura indicar o MESMO lado
# e score estritamente maior que o score da entrada original.
MAX_GALE = 1

# O score representa clareza/coerencia do cenario, nao chance real.
SCORE_MINIMO = 6.0

# Analise em tres escalas sem somar janelas sobrepostas como votos.
MINIMO_HISTORICO = 40
JANELA_CURTA = 10
JANELA_MEDIA = 20
JANELA_ANTERIOR = 20
MAX_HISTORICO = 250

# Limites do classificador de regime.
LIMITE_ALTERNANCIA_CURTA = 0.78
LIMITE_ALTERNANCIA_MEDIA = 0.70
LIMITE_ALTERNANCIA_ANTERIOR = 0.62

LIMITE_CONTINUIDADE_CURTA = 0.44
LIMITE_CONTINUIDADE_MEDIA = 0.48
LIMITE_CONTINUIDADE_ANTERIOR = 0.52

# Uma mudanca brusca entre os dois blocos medios sugere transicao.
LIMITE_MUDANCA_REGIME = 0.23

# Condicoes adicionais para liberar um cenario.
MINIMO_TROCAS_ALTERNANCIA_LOCAL = 0.67
MINIMO_COBERTURA_SEQUENCIAS = 0.50
SEQUENCIA_SURF_MINIMA = 2
SEQUENCIA_SURF_MAXIMA = 6

INTERVALO_RELATORIO = 3600
TEMPO_LIMITE_AVISO = 120
GAP_MAXIMO_CONTEXTO = 120
INTERVALO_POLL = 1.0
TIMEOUT_API = 10
TIMEOUT_TELEGRAM = 8

ARQUIVO_ESTADO = "estado_bot_baccarat.json"

# ============================================================
# VALIDACAO INICIAL
# ============================================================

if not TOKEN or TOKEN == "COLOQUE_SEU_TOKEN_NOVO_AQUI":
    raise RuntimeError(
        "Configure TOKEN com o token NOVO do Telegram antes de iniciar. "
        "Nao reutilize o token que foi exposto no GitHub."
    )

if not CHAT_ID:
    raise RuntimeError("Configure CHAT_ID com o canal do Telegram.")

HTTP = requests.Session()
HTTP.headers.update({"User-Agent": "BotBaccarat/2.0"})

# ============================================================
# ESTADO E PERSISTENCIA
# ============================================================

ESTADO_PADRAO = {
    "historico": [],
    "ultimo_game": None,
    "ultimo_resultado_em": None,
    "shoe_id": None,
    "wins": 0,
    "losses": 0,
    "total": 0,
    "reds": 0,
    "empates": 0,
    "entrada_ativa": None,
    "gale": 0,
    "score_entrada": 0.0,
    "rodando": True,
    "telegram_offset": None,
    "ultimo_relatorio": time.time(),
}


def carregar_estado() -> Dict[str, Any]:
    estado = dict(ESTADO_PADRAO)

    try:
        if os.path.exists(ARQUIVO_ESTADO):
            with open(ARQUIVO_ESTADO, "r", encoding="utf-8") as arquivo:
                salvo = json.load(arquivo)

            if isinstance(salvo, dict):
                estado.update(salvo)

    except (OSError, json.JSONDecodeError) as erro:
        print("Nao foi possivel carregar o estado salvo:", erro)

    # Validacao defensiva para evitar estado corrompido.
    hist = estado.get("historico", [])
    if not isinstance(hist, list):
        hist = []
    estado["historico"] = [x for x in hist if x in ("B", "P")][-MAX_HISTORICO:]

    for chave in ("wins", "losses", "total", "reds", "empates", "gale"):
        try:
            estado[chave] = int(estado.get(chave, 0))
        except (TypeError, ValueError):
            estado[chave] = 0

    try:
        estado["score_entrada"] = float(estado.get("score_entrada", 0.0))
    except (TypeError, ValueError):
        estado["score_entrada"] = 0.0

    if estado.get("entrada_ativa") not in (None, "B", "P"):
        estado["entrada_ativa"] = None
        estado["gale"] = 0
        estado["score_entrada"] = 0.0

    return estado


def salvar_estado() -> None:
    dados = {
        "historico": historico[-MAX_HISTORICO:],
        "ultimo_game": ultimo_game,
        "ultimo_resultado_em": ultimo_update,
        "shoe_id": shoe_id,
        "wins": wins,
        "losses": losses,
        "total": total,
        "reds": reds,
        "empates": empates,
        "entrada_ativa": entrada_ativa,
        "gale": gale,
        "score_entrada": score_entrada,
        "rodando": rodando,
        "telegram_offset": offset,
        "ultimo_relatorio": ultimo_relatorio,
    }

    arquivo_temporario = ARQUIVO_ESTADO + ".tmp"
    try:
        with open(arquivo_temporario, "w", encoding="utf-8") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False, indent=2)
        os.replace(arquivo_temporario, ARQUIVO_ESTADO)
    except OSError as erro:
        print("Erro ao salvar estado:", erro)


_estado = carregar_estado()

historico: List[str] = _estado["historico"]
ultimo_game = _estado.get("ultimo_game")
shoe_id = _estado.get("shoe_id")

wins = _estado["wins"]
losses = _estado["losses"]
total = _estado["total"]
reds = _estado["reds"]
empates = _estado["empates"]

entrada_ativa = _estado.get("entrada_ativa")
gale = _estado["gale"]
score_entrada = _estado["score_entrada"]

rodando = bool(_estado.get("rodando", True))
offset = _estado.get("telegram_offset")
ultimo_relatorio = float(_estado.get("ultimo_relatorio", time.time()))

try:
    ultimo_update = float(_estado.get("ultimo_resultado_em") or time.time())
except (TypeError, ValueError):
    ultimo_update = time.time()

aviso_sincronizacao = False
aviso_sem_shoe_id = False

# ============================================================
# TELEGRAM
# ============================================================


def enviar(mensagem: str) -> bool:
    """Envia mensagem ao Telegram sem derrubar o processo em falhas de rede."""
    try:
        resposta = HTTP.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            data={"chat_id": CHAT_ID, "text": mensagem[:4096]},
            timeout=TIMEOUT_TELEGRAM,
        )
        resposta.raise_for_status()
        dados = resposta.json()
        if not dados.get("ok", False):
            print("Telegram recusou a mensagem:", dados)
            return False
        return True

    except (requests.RequestException, ValueError) as erro:
        print("Erro ao enviar Telegram:", erro)
        return False


def winrate_operacoes() -> float:
    return (wins / total * 100.0) if total else 0.0


def placar_ponderado() -> float:
    denominador = wins + reds
    return (wins / denominador * 100.0) if denominador else 0.0


def texto_status() -> str:
    if entrada_ativa == "B":
        estado_entrada = "BANKER"
    elif entrada_ativa == "P":
        estado_entrada = "PLAYER"
    else:
        estado_entrada = "Nenhuma"

    return (
        "📊 STATUS DO BOT\n\n"
        f"🏆 Wins: {wins}\n"
        f"❌ Losses: {losses}\n"
        f"🔴 Reds acumulados: {reds}\n"
        f"⚖️ Empates observados: {empates}\n"
        f"📈 Aproveitamento ponderado: {placar_ponderado():.2f}%\n"
        f"🎯 Winrate das operações: {winrate_operacoes():.2f}%\n\n"
        f"📌 Estado: {'ATIVO' if rodando else 'PAUSADO'}\n"
        f"🎯 Entrada em aberto: {estado_entrada}\n"
        f"♻️ Gale atual: {gale}/{MAX_GALE}\n"
        f"📊 Score da entrada: {score_entrada:.1f}/10\n"
        f"📚 Histórico disponível: {len(historico)} resultados\n"
        f"🆔 Shoe ID detectado: {'Sim' if shoe_id is not None else 'Não'}"
    )


def verificar_comandos() -> None:
    global offset, rodando

    parametros: Dict[str, Any] = {"timeout": 0}
    if offset is not None:
        parametros["offset"] = offset

    try:
        resposta = HTTP.get(
            f"https://api.telegram.org/bot{TOKEN}/getUpdates",
            params=parametros,
            timeout=TIMEOUT_TELEGRAM,
        )
        resposta.raise_for_status()
        dados = resposta.json()

        if not dados.get("ok", False):
            return

        for update in dados.get("result", []):
            update_id = update.get("update_id")
            if isinstance(update_id, int):
                offset = update_id + 1

            mensagem = update.get("message") or update.get("channel_post")
            if not isinstance(mensagem, dict):
                continue

            texto = str(mensagem.get("text", "")).strip()
            if not texto.startswith("/"):
                continue

            comando = texto.split()[0].split("@")[0].lower()

            if comando == "/start":
                rodando = True
                enviar("▶️ BOT ATIVADO. Novas entradas liberadas.")
                salvar_estado()

            elif comando == "/stop":
                # Pausa somente novas entradas; resultados continuam sendo
                # acompanhados para fechar uma operacao que ja esteja aberta.
                rodando = False
                enviar(
                    "⏸️ BOT PAUSADO. Nenhuma nova entrada sera aberta; "
                    "uma operacao em andamento continua sendo acompanhada."
                )
                salvar_estado()

            elif comando == "/status":
                enviar(texto_status())

    except (requests.RequestException, ValueError) as erro:
        print("Erro ao verificar comandos:", erro)


# ============================================================
# API BACCARAT
# ============================================================


def normalizar_resultado(valor: Any) -> Optional[str]:
    if not isinstance(valor, str):
        return None

    valor = valor.strip().lower()
    mapa = {
        "banker": "B",
        "player": "P",
        "tie": "T",
        "b": "B",
        "p": "P",
        "t": "T",
    }
    return mapa.get(valor)


def extrair_shoe_id(objeto: Any) -> Optional[str]:
    """Procura identificadores explicitamente relacionados ao shoe, se existirem."""
    chaves_validas = {
        "shoeid", "shoe_id", "shoenumber", "shoe_number", "shoeidentifier"
    }

    if isinstance(objeto, dict):
        for chave, valor in objeto.items():
            chave_normalizada = re.sub(r"[^a-z0-9]", "", str(chave).lower())
            if chave_normalizada in chaves_validas and isinstance(valor, (str, int)):
                if str(valor).strip():
                    return str(valor).strip()

        for valor in objeto.values():
            encontrado = extrair_shoe_id(valor)
            if encontrado is not None:
                return encontrado

    elif isinstance(objeto, list):
        for item in objeto:
            encontrado = extrair_shoe_id(item)
            if encontrado is not None:
                return encontrado

    return None


def pegar_dados() -> Tuple[Optional[str], Optional[str], Optional[str]]:
    try:
        resposta = HTTP.get(URL, timeout=TIMEOUT_API)
        resposta.raise_for_status()
        dados = resposta.json()

        bloco = dados.get("data", dados) if isinstance(dados, dict) else {}
        if not isinstance(bloco, dict):
            return None, None, None

        game_id = bloco.get("id")
        resultado_bruto = bloco.get("result", {})
        if not isinstance(resultado_bruto, dict):
            resultado_bruto = {}

        resultado = normalizar_resultado(resultado_bruto.get("outcome"))
        if game_id is None or resultado is None:
            print("Resposta da API sem ID/outcome reconhecivel.")
            return None, None, None

        shoe_atual = extrair_shoe_id(dados)
        return str(game_id), resultado, shoe_atual

    except (requests.RequestException, KeyError, TypeError, ValueError) as erro:
        print("Erro ao buscar resultado:", erro)
        return None, None, None


# ============================================================
# LEITURA ESTRUTURAL: BIG ROAD E ESTRADAS DERIVADAS
# ============================================================


def construir_big_road(seq: List[str]) -> Dict[str, Any]:
    """Constrói as posições do Big Road em uma janela de resultados.

    Empates não criam uma nova casa; são associados à última posição.
    A construção é descritiva da sequência recebida. Sem shoe_id confiável,
    não deve ser interpretada como o placar oficial completo de um shoe.
    """
    celulas: Dict[Tuple[int, int], str] = {}
    empates_por_posicao: Dict[Tuple[int, int], int] = {}
    colocacoes: List[Tuple[int, int, str]] = []
    ultima_posicao: Optional[Tuple[int, int]] = None
    ultimo_lado: Optional[str] = None

    for resultado in seq:
        if resultado == "T":
            if ultima_posicao is not None:
                empates_por_posicao[ultima_posicao] = (
                    empates_por_posicao.get(ultima_posicao, 0) + 1
                )
            continue

        if resultado not in ("B", "P"):
            continue

        if ultima_posicao is None:
            posicao = (0, 0)

        else:
            coluna_atual, linha_atual = ultima_posicao

            if resultado == ultimo_lado:
                # Mesma sequencia: desce, se a casa existir e estiver livre.
                abaixo = (coluna_atual, linha_atual + 1)
                if linha_atual < 5 and abaixo not in celulas:
                    posicao = abaixo
                else:
                    # Dragon tail/bloqueio: segue para a direita na mesma linha.
                    nova_coluna = coluna_atual + 1
                    while (nova_coluna, linha_atual) in celulas:
                        nova_coluna += 1
                    posicao = (nova_coluna, linha_atual)

            else:
                # Mudou Banker/Player: abre coluna no topo, pulando ocupacoes.
                nova_coluna = coluna_atual + 1
                while (nova_coluna, 0) in celulas:
                    nova_coluna += 1
                posicao = (nova_coluna, 0)

        celulas[posicao] = resultado
        colocacoes.append((posicao[0], posicao[1], resultado))
        ultima_posicao = posicao
        ultimo_lado = resultado

    alturas: Dict[int, int] = {}
    for coluna, linha in celulas:
        alturas[coluna] = max(alturas.get(coluna, 0), linha + 1)

    ultima_coluna = max(alturas.keys()) if alturas else -1
    colunas = [alturas.get(c, 0) for c in range(ultima_coluna + 1)]

    return {
        "celulas": celulas,
        "colunas": colunas,
        "alturas": alturas,
        "colocacoes": colocacoes,
        "empates": empates_por_posicao,
    }


def construir_estrada_derivada(big_road: Dict[str, Any], distancia: int) -> List[str]:
    """Gera marcas R/B pelas regras de comparacao de colunas derivadas.

    distancia 1 = Big Eye Boy; 2 = Small Road; 3 = Cockroach Pig.
    R significa estrutura repetida; B significa quebra/irregularidade.
    Essas cores nao significam Banker/Player e nao sao votos independentes.
    """
    marcas: List[str] = []
    alturas = big_road["alturas"]
    celulas = big_road["celulas"]

    for coluna, linha, _resultado in big_road["colocacoes"]:
        if linha == 0:
            coluna_a = coluna - 1
            coluna_b = coluna - distancia - 1

            if coluna_b < 0 or coluna_a not in alturas or coluna_b not in alturas:
                continue

            marcas.append(
                "R" if alturas[coluna_a] == alturas[coluna_b] else "B"
            )

        else:
            coluna_referencia = coluna - distancia
            if coluna_referencia < 0:
                continue

            presente_linha = (coluna_referencia, linha) in celulas
            presente_acima = (coluna_referencia, linha - 1) in celulas

            marcas.append(
                "R" if presente_linha == presente_acima else "B"
            )

    return marcas


def resumo_estrada(marcas: List[str]) -> str:
    if len(marcas) < 4:
        return "dados insuficientes"

    recentes = marcas[-8:]
    proporcao = max(recentes.count("R"), recentes.count("B")) / len(recentes)
    dominante = (
        "regular"
        if recentes.count("R") > recentes.count("B")
        else "quebrada"
    )

    if proporcao < 0.60:
        return "mista"
    return dominante


def analisar_estrutura_estradas(seq: List[str]) -> Dict[str, str]:
    # Limita o custo e deixa explicito que a leitura e uma janela movel.
    road = construir_big_road(seq[-120:])
    big_eye = construir_estrada_derivada(road, 1)
    small = construir_estrada_derivada(road, 2)
    cockroach = construir_estrada_derivada(road, 3)

    return {
        "Big Eye Boy": resumo_estrada(big_eye),
        "Small Road": resumo_estrada(small),
        "Cockroach Pig": resumo_estrada(cockroach),
        "colunas_big_road": str(len(road["colunas"])),
    }


# ============================================================
# MOTOR DE CENARIOS
# ============================================================


def taxa_alternancia(seq: List[str]) -> float:
    if len(seq) < 2:
        return 0.0

    trocas = sum(
        1 for i in range(1, len(seq))
        if seq[i] != seq[i - 1]
    )
    return trocas / (len(seq) - 1)


def construir_sequencias(seq: List[str]) -> List[Tuple[str, int]]:
    if not seq:
        return []

    resultado: List[Tuple[str, int]] = []
    lado = seq[0]
    tamanho = 1

    for item in seq[1:]:
        if item == lado:
            tamanho += 1
        else:
            resultado.append((lado, tamanho))
            lado = item
            tamanho = 1

    resultado.append((lado, tamanho))
    return resultado


def contar_sequencia_atual(seq: List[str]) -> Tuple[Optional[str], int]:
    if not seq:
        return None, 0

    lado = seq[-1]
    tamanho = 0

    for item in reversed(seq):
        if item != lado:
            break
        tamanho += 1

    return lado, tamanho


def analisar(h: List[str]) -> Tuple[Optional[str], float, Dict[str, Any]]:
    """Classifica um unico regime e avalia o sinal proprio desse regime.

    1) CONTINUIDADE/SURF: regime de baixa alternancia; segue a sequencia atual.
    2) ALTERNANCIA: regime de alta alternancia; busca o lado oposto ao ultimo.
    3) TRANSICAO/MISTO: sem entrada.

    As estradas derivadas sao apenas contexto descritivo, nunca somadas como
    tres confirmacoes independentes, pois derivam todas do Big Road.
    """
    detalhes: Dict[str, Any] = {}

    if len(h) < MINIMO_HISTORICO:
        detalhes["motivo"] = (
            f"historico insuficiente ({len(h)}/{MINIMO_HISTORICO})"
        )
        return None, 0.0, detalhes

    janela_curta = h[-JANELA_CURTA:]
    janela_media = h[-JANELA_MEDIA:]
    janela_anterior = h[
        -(JANELA_MEDIA + JANELA_ANTERIOR):-JANELA_MEDIA
    ]

    alt_curta = taxa_alternancia(janela_curta)
    alt_media = taxa_alternancia(janela_media)
    alt_anterior = taxa_alternancia(janela_anterior)
    mudanca = abs(alt_media - alt_anterior)

    lado_atual, tamanho_atual = contar_sequencia_atual(h)
    sequencias = construir_sequencias(
        h[-(JANELA_MEDIA + JANELA_ANTERIOR):]
    )

    cobertura_sequencias = (
        sum(
            tamanho
            for _lado, tamanho in sequencias
            if tamanho >= 2
        )
        / min(len(h), JANELA_MEDIA + JANELA_ANTERIOR)
    )

    alternancia_local = taxa_alternancia(h[-7:]) if len(h) >= 7 else 0.0

    detalhes.update({
        "alternancia_curta": round(alt_curta, 3),
        "alternancia_media": round(alt_media, 3),
        "alternancia_anterior": round(alt_anterior, 3),
        "mudanca_regime": round(mudanca, 3),
        "sequencia_atual": tamanho_atual,
        "lado_atual": lado_atual,
        "cobertura_sequencias": round(cobertura_sequencias, 3),
        "alternancia_local": round(alternancia_local, 3),
    })

    # A leitura de transicao tem prioridade: nao misturamos regimes distintos.
    if mudanca >= LIMITE_MUDANCA_REGIME:
        detalhes["regime"] = "TRANSICAO"
        detalhes["motivo"] = (
            "comportamento recente mudou em relacao ao bloco anterior"
        )
        return None, 0.0, detalhes

    # Cenario 1 - alternancia sustentada nos tres recortes temporais.
    regime_alternancia = (
        alt_curta >= LIMITE_ALTERNANCIA_CURTA
        and alt_media >= LIMITE_ALTERNANCIA_MEDIA
        and alt_anterior >= LIMITE_ALTERNANCIA_ANTERIOR
    )

    if regime_alternancia:
        detalhes["regime"] = "ALTERNANCIA"

        if tamanho_atual > 2:
            detalhes["motivo"] = (
                "alternancia perdeu a sequencia curta atual"
            )
            return None, 0.0, detalhes

        if alternancia_local < MINIMO_TROCAS_ALTERNANCIA_LOCAL:
            detalhes["motivo"] = (
                "alternancia local ainda nao confirmou o ritmo"
            )
            return None, 0.0, detalhes

        entrada = "P" if h[-1] == "B" else "B"

        # Score de clareza: intensidade do regime, estabilidade entre blocos
        # e confirmacao local. Nao e probabilidade de acerto.
        forca_curta = min(
            1.0,
            max(
                0.0,
                (alt_curta - LIMITE_ALTERNANCIA_CURTA) / 0.22
            )
        )

        forca_media = min(
            1.0,
            max(
                0.0,
                (alt_media - LIMITE_ALTERNANCIA_MEDIA) / 0.25
            )
        )

        estabilidade = max(
            0.0,
            1.0 - mudanca / LIMITE_MUDANCA_REGIME
        )

        score = (
            6.0
            + 1.0 * forca_curta
            + 0.9 * forca_media
            + 0.7 * estabilidade
        )

        if alternancia_local >= 0.83:
            score += 0.3

        detalhes["motivo"] = (
            "ritmo alternado sustentado em curto e medio prazo"
        )
        detalhes["cenario"] = "ALTERNANCIA"
        detalhes["score"] = round(min(9.0, score), 1)

        return entrada, round(min(9.0, score), 1), detalhes

    # Cenario 2 - continuidade/SURF: baixa alternancia e sequencias recorrentes.
    regime_continuidade = (
        alt_curta <= LIMITE_CONTINUIDADE_CURTA
        and alt_media <= LIMITE_CONTINUIDADE_MEDIA
        and alt_anterior <= LIMITE_CONTINUIDADE_ANTERIOR
        and cobertura_sequencias >= MINIMO_COBERTURA_SEQUENCIAS
    )

    if regime_continuidade:
        detalhes["regime"] = "CONTINUIDADE/SURF"

        if tamanho_atual < SEQUENCIA_SURF_MINIMA:
            detalhes["motivo"] = (
                "regime favorece sequencias, mas ainda nao existe sequencia atual"
            )
            return None, 0.0, detalhes

        if tamanho_atual > SEQUENCIA_SURF_MAXIMA:
            detalhes["motivo"] = (
                "sequencia atual muito estendida; evitar entrada tardia"
            )
            return None, 0.0, detalhes

        entrada = lado_atual

        forca_curta = min(
            1.0,
            max(
                0.0,
                (LIMITE_CONTINUIDADE_CURTA - alt_curta) / 0.30
            )
        )

        forca_media = min(
            1.0,
            max(
                0.0,
                (LIMITE_CONTINUIDADE_MEDIA - alt_media) / 0.30
            )
        )

        estabilidade = max(
            0.0,
            1.0 - mudanca / LIMITE_MUDANCA_REGIME
        )

        apoio_sequencias = min(
            1.0,
            max(
                0.0,
                (cobertura_sequencias - 0.45) / 0.35
            )
        )

        score = (
            6.0
            + 0.9 * forca_curta
            + 0.8 * forca_media
            + 0.6 * estabilidade
            + 0.5 * apoio_sequencias
        )

        if tamanho_atual == 3:
            score += 0.2

        detalhes["motivo"] = (
            "sequencias recorrentes e estabilidade de continuidade"
        )
        detalhes["cenario"] = "CONTINUIDADE/SURF"
        detalhes["score"] = round(min(9.0, score), 1)

        return entrada, round(min(9.0, score), 1), detalhes

    detalhes["regime"] = "MISTO"
    detalhes["motivo"] = (
        "nao ha um regime suficientemente estavel"
    )
    return None, 0.0, detalhes


# ============================================================
# ENTRADAS E ESTATISTICAS
# ============================================================


def nome_lado(lado: str) -> str:
    return "BANKER" if lado == "B" else "PLAYER"


def enviar_entrada(
    entrada: str,
    score: float,
    detalhes: Dict[str, Any]
) -> None:
    cenario = detalhes.get("cenario", "LEITURA ESTRUTURAL")

    enviar(
        "🚨 ENTRADA\n\n"
        f"🎯 {nome_lado(entrada)}\n"
        f"🧭 Cenario: {cenario}\n"
        f"📊 Score de leitura: {score:.1f}/10\n"
        "⚠️ Score nao representa probabilidade de acerto."
    )


def atualizar_stats(win: bool, reds_perdidos: int = 0) -> None:
    global wins, losses, total, reds

    total += 1

    if win:
        wins += 1
    else:
        losses += 1
        reds += reds_perdidos


def finalizar_loss(quantidade_reds: int) -> None:
    global entrada_ativa, gale, score_entrada

    atualizar_stats(False, quantidade_reds)
    enviar("❌ LOSS")

    entrada_ativa = None
    gale = 0
    score_entrada = 0.0
    salvar_estado()


def finalizar_win() -> None:
    global entrada_ativa, gale, score_entrada

    atualizar_stats(True)

    if gale == 0:
        enviar("✅ WIN")
    else:
        enviar("✅ WIN NO GALE 1")

    entrada_ativa = None
    gale = 0
    score_entrada = 0.0
    salvar_estado()


def enviar_relatorio() -> None:
    enviar(
        "📊 RELATORIO\n\n"
        f"🏆 Wins: {wins}\n"
        f"❌ Losses: {losses}\n"
        f"🔴 Reds acumulados: {reds}\n"
        f"⚖️ Empates observados: {empates}\n\n"
        f"📈 Aproveitamento ponderado: {placar_ponderado():.2f}%\n"
        f"🎯 Winrate das operacoes: {winrate_operacoes():.2f}%\n"
        f"📋 Operacoes concluidas: {total}\n"
    )


# ============================================================
# PROCESSAMENTO DE CADA NOVO RESULTADO
# ============================================================


def processar_resultado(resultado: str) -> None:
    global entrada_ativa, gale, score_entrada, empates

    if resultado == "T":
        empates += 1

        if entrada_ativa is not None:
            enviar("⚖️ TIE - operacao mantida; Gale nao consumido.")

        salvar_estado()
        return

    historico.append(resultado)

    if len(historico) > MAX_HISTORICO:
        del historico[:-MAX_HISTORICO]

    pode_nova_entrada = True

    # Primeiro, resolve uma operacao que ja estava aberta.
    if entrada_ativa is not None:

        if resultado == entrada_ativa:
            finalizar_win()

        elif gale == 0:
            nova_entrada, novo_score, detalhes = analisar(historico)

            print(
                "REANALISE GALE 1:",
                nova_entrada,
                novo_score,
                detalhes.get("regime"),
                detalhes.get("motivo"),
            )

            # Gale condicionado: mesmo lado, score maior e acima do minimo.
            if (
                MAX_GALE >= 1
                and nova_entrada == entrada_ativa
                and novo_score >= SCORE_MINIMO
                and novo_score > score_entrada
            ):
                gale = 1

                enviar(
                    "⚠️ GALE 1 LIBERADO\n"
                    f"🎯 {nome_lado(entrada_ativa)}\n"
                    f"📊 Releitura: {novo_score:.1f}/10 "
                    f"(anterior: {score_entrada:.1f})"
                )

            else:
                finalizar_loss(1)
                pode_nova_entrada = False

        else:
            finalizar_loss(3)
            pode_nova_entrada = False

    # Depois de resolver a operacao anterior, avalia uma nova entrada.
    # Um loss encerrado bloqueia nova entrada no mesmo resultado.
    if entrada_ativa is None and pode_nova_entrada and rodando:

        entrada, score, detalhes = analisar(historico)

        estrutura = analisar_estrutura_estradas(historico)

        print("--------------------------------------------")
        print("BOT BACCARAT - ANALISE")
        print("Historico:", len(historico))
        print("Regime:", detalhes.get("regime", "-"))
        print("Motivo:", detalhes.get("motivo", "-"))
        print(
            "Alternancia curta/media/anterior:",
            detalhes.get("alternancia_curta"),
            detalhes.get("alternancia_media"),
            detalhes.get("alternancia_anterior"),
        )
        print("Sequencia atual:", detalhes.get("sequencia_atual"))
        print("Estradas (janela movel):", estrutura)
        print("Entrada:", entrada, "Score:", score)
        print("--------------------------------------------")

        if entrada is not None and score >= SCORE_MINIMO:
            entrada_ativa = entrada
            gale = 0
            score_entrada = score
            enviar_entrada(entrada, score, detalhes)

    salvar_estado()


# ============================================================
# INICIALIZACAO E LOOP PRINCIPAL
# ============================================================


def iniciar() -> None:
    global ultimo_game, ultimo_update, aviso_sincronizacao
    global shoe_id, historico, entrada_ativa, gale, score_entrada
    global ultimo_relatorio, aviso_sem_shoe_id

    enviar(
        "🚀 BOT BACCARAT INICIADO\n\n"
        "✅ Leitura por regimes: CONTINUIDADE/SURF e ALTERNANCIA\n"
        "✅ Cenarios conflitantes ou mistos ficam sem entrada\n"
        "✅ Estradas derivadas usadas apenas como contexto\n"
        "✅ Gale 1 condicionado a mesma direcao e score maior\n\n"
        "ℹ️ Score e indicador heuristico, nao probabilidade."
    )

    print("Bot Baccarat iniciado.")
    print("Historico carregado:", len(historico))
    print("Ultimo game salvo:", ultimo_game)
    print("Shoe ID salvo:", shoe_id)

    while True:
        ciclo_inicio = time.time()

        verificar_comandos()

        agora = time.time()

        if (
            agora - ultimo_update > TEMPO_LIMITE_AVISO
            and not aviso_sincronizacao
        ):
            enviar(
                "⚠️ Sem novo resultado ha mais de "
                f"{TEMPO_LIMITE_AVISO} segundos. "
                "Verificando sincronizacao."
            )
            aviso_sincronizacao = True

        game_id, resultado, shoe_atual = pegar_dados()

        if (
            game_id is not None
            and resultado is not None
            and game_id != ultimo_game
        ):
            momento_resultado = time.time()
            intervalo_sem_resultado = momento_resultado - ultimo_update

            # O endpoint /latest nao oferece backfill garantido. Se houve uma
            # lacuna longa, nao fingimos que a sequencia permaneceu completa.
            if (
                ultimo_game is not None
                and historico
                and intervalo_sem_resultado > GAP_MAXIMO_CONTEXTO
            ):
                historico = []

                if entrada_ativa is not None:
                    enviar(
                        "⚠️ Sincronizacao perdida por muito tempo. "
                        "Operacao anterior cancelada sem contabilizar win/loss."
                    )
                    entrada_ativa = None
                    gale = 0
                    score_entrada = 0.0

                enviar(
                    "🔄 Historico reiniciado: a API fornece apenas o "
                    "resultado mais recente e pode ter havido rodadas perdidas."
                )

            # Se a API fornecer um identificador de shoe, reinicia a leitura
            # ao detectar a troca. Se nao fornecer, mantem janela movel.
            shoe_mudou = (
                shoe_atual is not None
                and shoe_id is not None
                and shoe_atual != shoe_id
            )

            if shoe_atual is not None and shoe_id is None:
                # A partir deste momento, a API passou a fornecer um ID.
                shoe_id = shoe_atual
                historico = []

                if entrada_ativa is not None:
                    enviar(
                        "⚠️ Shoe identificado durante operacao aberta. "
                        "Operacao anterior cancelada sem contabilizar resultado."
                    )
                    entrada_ativa = None
                    gale = 0
                    score_entrada = 0.0

                enviar(
                    "🆔 Identificador de shoe detectado. "
                    "Historico reiniciado para acompanhar o shoe atual."
                )

            elif shoe_mudou:
                shoe_id = shoe_atual
                historico = []

                if entrada_ativa is not None:
                    enviar(
                        "⚠️ Novo shoe detectado. "
                        "Operacao anterior cancelada sem contabilizar resultado."
                    )
                    entrada_ativa = None
                    gale = 0
                    score_entrada = 0.0

                enviar("🆕 NOVO SHOE DETECTADO - leitura reiniciada.")

            elif shoe_atual is None and not aviso_sem_shoe_id:
                aviso_sem_shoe_id = True
                print(
                    "AVISO: a resposta da API nao apresentou shoe_id reconhecivel. "
                    "O motor usara janela movel de resultados, "
                    "nao o shoe oficial completo."
                )

            ultimo_game = game_id
            ultimo_update = momento_resultado
            aviso_sincronizacao = False

            print(
                "NOVO RESULTADO:",
                resultado,
                "GAME:",
                game_id,
                "SHOE:",
                shoe_atual,
            )

            processar_resultado(resultado)

        # Relatorio horario.
        agora = time.time()

        if agora - ultimo_relatorio >= INTERVALO_RELATORIO:
            enviar_relatorio()
            ultimo_relatorio = agora
            salvar_estado()

        salvar_estado()

        duracao = time.time() - ciclo_inicio
        time.sleep(max(0.1, INTERVALO_POLL - duracao))


if __name__ == "__main__":
    iniciar()
