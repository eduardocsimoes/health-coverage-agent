"""Servidor MCP com as ferramentas do agente de cobertura.

Todas as regras de negócio ficam em funções puras (testáveis sem MCP).
As ferramentas @mcp.tool() só chamam essas funções e registram a auditoria.
Dados 100% sintéticos.
"""
import json
import unicodedata
from datetime import date, datetime
from pathlib import Path

from fastmcp import FastMCP

mcp = FastMCP("health-coverage-tools")
ARQUIVO_AUDITORIA = Path(__file__).parent / "auditoria_mcp.jsonl"

# ---------- Dados sintéticos ----------
BENEFICIARIOS = {
    "12345": {"nome": "Ana Costa", "plano": "Enfermaria", "adesao": "2026-03-01", "ativo": True},
    "67890": {"nome": "Bruno Lima", "plano": "Apartamento", "adesao": "2026-11-01", "ativo": True},
}
ROL = {
    "ressonancia magnetica": {"coberto": True, "carencia_dias": 180, "autorizacao_previa": True},
    "consulta eletiva": {"coberto": True, "carencia_dias": 30, "autorizacao_previa": False},
}
DECISOES_VALIDAS = {"APTO", "NÃO APTO", "ENCAMINHAR A HUMANO"}


# ---------- Regras (funções puras) ----------
def normalizar(texto: str) -> str:
    """'Ressonância Magnética ' -> 'ressonancia magnetica'."""
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return sem_acento.lower().strip()


def buscar_beneficiario(carteirinha: str, hoje: date | None = None) -> dict:
    b = BENEFICIARIOS.get(carteirinha.strip())
    if not b:
        return {"erro": f"Carteirinha {carteirinha} não encontrada"}
    hoje = hoje or date.today()
    dias = (hoje - date.fromisoformat(b["adesao"])).days
    return {**b, "dias_desde_adesao": dias}


def buscar_rol(procedimento: str) -> dict:
    item = ROL.get(normalizar(procedimento))
    return item if item else {"erro": f"Procedimento '{procedimento}' não está na base"}


def validar_e_registrar(carteirinha: str, procedimento: str, decisao: str, agora: datetime | None = None) -> dict:
    if decisao not in DECISOES_VALIDAS:
        return {"erro": f"Decisão '{decisao}' inválida. Use: {', '.join(sorted(DECISOES_VALIDAS))}"}
    agora = agora or datetime.now()
    return {"status": "registrado", "protocolo": f"PRT-{agora:%Y%m%d%H%M%S}", "decisao": decisao}


def auditar(ferramenta: str, entrada: dict, saida: dict) -> None:
    """Uma linha por chamada. Nunca use print(): no stdio, a saída padrão é o canal do protocolo."""
    with open(ARQUIVO_AUDITORIA, "a", encoding="utf-8") as f:
        f.write(json.dumps({
            "quando": datetime.now().isoformat(timespec="seconds"),
            "ferramenta": ferramenta,
            "entrada": entrada,
            "saida": saida,
        }, ensure_ascii=False) + "\n")


# ---------- Ferramentas MCP ----------
@mcp.tool()
def consultar_beneficiario(carteirinha: str) -> dict:
    """Busca dados cadastrais do beneficiário pela carteirinha: plano, data de adesão, situação e dias desde a adesão."""
    saida = buscar_beneficiario(carteirinha)
    auditar("consultar_beneficiario", {"carteirinha": carteirinha}, saida)
    return saida


@mcp.tool()
def consultar_rol(procedimento: str) -> dict:
    """Consulta se um procedimento tem cobertura, qual a carência em dias e se exige autorização prévia."""
    saida = buscar_rol(procedimento)
    auditar("consultar_rol", {"procedimento": procedimento}, saida)
    return saida


@mcp.tool()
def registrar_decisao(carteirinha: str, procedimento: str, decisao: str) -> dict:
    """Aciona o robô que registra a decisão de cobertura no sistema da operadora.
    Use somente depois de concluir a análise. decisao deve ser exatamente APTO, NÃO APTO ou ENCAMINHAR A HUMANO."""
    saida = validar_e_registrar(carteirinha, procedimento, decisao)
    auditar("registrar_decisao", {"carteirinha": carteirinha, "procedimento": procedimento, "decisao": decisao}, saida)
    return saida


_busca_normas = None  # carregada na primeira chamada: modelos e banco só sobem se a ferramenta for usada


@mcp.tool()
def consultar_normas(pergunta: str) -> dict:
    """Busca na Lei 9.656/1998 (planos de saúde) os 3 trechos mais relevantes para uma pergunta sobre direitos,
    carências, prazos, cancelamento, reajuste, doenças preexistentes ou coberturas obrigatórias.
    Devolve o texto de cada trecho com a fonte, para a resposta citar o artigo."""
    global _busca_normas
    try:
        if _busca_normas is None:
            from rag.busca import BuscaNormas
            _busca_normas = BuscaNormas()
        trechos = _busca_normas.buscar(pergunta, k=3)
        saida = {
            "trechos": [{"fonte": t["fonte"], "texto": t["texto"]} for t in trechos],
            "instrucao": "Responda só com base nestes trechos e cite a fonte. Se não responderem, diga que não encontrou.",
        }
        auditar("consultar_normas", {"pergunta": pergunta}, {"fontes": [t["fonte"] for t in trechos]})
    except Exception as erro:  # noqa: BLE001 - erro de infraestrutura vira resposta clara para o agente
        saida = {"erro": f"Base de normas indisponível: {erro.__class__.__name__}: {erro}"}
        auditar("consultar_normas", {"pergunta": pergunta}, saida)
    return saida


if __name__ == "__main__":
    mcp.run()
