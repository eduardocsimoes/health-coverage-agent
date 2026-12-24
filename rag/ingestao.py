"""Ingestão: baixa normas públicas, limpa o texto e fatia por artigo com metadados de origem.

Uso:
    python -m rag.ingestao
Se um site bloquear o download (HTTP 403), salve a página manualmente em data/normas/<id>.html.
"""
import json
import re
from pathlib import Path

PASTA_DADOS = Path(__file__).parent.parent / "data"
PASTA_NORMAS = PASTA_DADOS / "normas"
ARQUIVO_CHUNKS = PASTA_DADOS / "chunks.json"

FONTES = {
    "lei9656_planos_saude": {
        "norma": "Lei 9.656/1998",
        "url": "https://www.planalto.gov.br/ccivil_03/leis/l9656.htm",
    },
}
CABECALHOS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept-Language": "pt-BR,pt;q=0.9",
}
LIMITE = 1500  # tamanho máximo de um chunk, em caracteres

MARCADOR = re.compile(r"^(Art\.\s*\d+|§\s*\d+|Parágrafo único|[IVXLC]+\s*[-–]|[a-z]\)|CAPÍTULO|Seção)")
ANOTACAO = re.compile(r"\((?:Incluíd|Redação dada|Vide|Vigência|Revogad|Renumerad)[^)]*\)", re.IGNORECASE)
ARTIGO = re.compile(r"^Art\.\s*(\d+[º°o]?(?:-[A-Z])?)")


def decodificar(bruto: bytes) -> str:
    """Páginas brasileiras: UTF-8 ou windows-1252. Regra fixa em vez de detector automático."""
    try:
        return bruto.decode("utf-8")
    except UnicodeDecodeError:
        return bruto.decode("windows-1252", errors="replace")


def html_para_texto(html: str) -> str:
    """Remove trechos revogados (riscados), scripts e espaços repetidos."""
    from bs4 import BeautifulSoup
    sopa = BeautifulSoup(html, "html.parser")
    for tag in sopa.find_all(["strike", "s", "del", "script", "style"]):
        tag.decompose()
    texto = re.sub(r"[ \t\xa0]+", " ", sopa.get_text("\n"))
    texto = re.sub(r"\n\s*\n+", "\n\n", texto).strip()
    if len(texto) > 2000 and "ção" not in texto:
        raise ValueError("Nenhum 'ção' no texto: a codificação provavelmente está errada.")
    return texto


def juntar_linhas(texto: str) -> str:
    """Uma linha = um elemento da norma (artigo, parágrafo, inciso ou alínea)."""
    texto = ANOTACAO.sub("", texto)
    linhas = [l.strip() for l in texto.splitlines() if l.strip()]
    juntas: list[str] = []
    for linha in linhas:
        anterior_sozinha = juntas and re.fullmatch(r"([IVXLC]+\s*[-–]|[a-z]\)|§\s*\d+[º°]?)", juntas[-1])
        if juntas and (anterior_sozinha or not MARCADOR.match(linha)):
            juntas[-1] += " " + linha
        else:
            juntas.append(linha)
    return "\n".join(re.sub(r"\s{2,}", " ", l) for l in juntas)


def fatiar(texto: str, norma: str, id_norma: str, limite: int = LIMITE) -> list[dict]:
    """Um chunk por artigo; artigo longo é quebrado entre elementos, e cada parte leva o cabeçalho de origem."""
    chunks = []
    for bloco in re.split(r"\n(?=Art\.\s*\d+)", texto):
        achado = ARTIGO.match(bloco)
        if not achado:
            continue
        artigo = f"Art. {achado.group(1)}"
        elementos = []
        for el in bloco.split("\n"):
            while len(el) > limite:
                corte = max(el.rfind("; ", 0, limite), el.rfind(". ", 0, limite))
                corte = corte + 1 if corte > 0 else limite
                elementos.append(el[:corte].strip())
                el = el[corte:].strip()
            elementos.append(el)
        partes, atual = [], ""
        for el in elementos:
            if atual and len(atual) + len(el) > limite:
                partes.append(atual)
                atual = ""
            atual = f"{atual}\n{el}" if atual else el
        partes.append(atual)
        for i, parte in enumerate(partes, 1):
            sufixo = f" · parte {i}/{len(partes)}" if len(partes) > 1 else ""
            chunks.append({
                "id": f"{id_norma}:{artigo}:{i}",
                "norma": norma,
                "artigo": artigo,
                "parte": i,
                "texto": f"[{norma} · {artigo}{sufixo}]\n{parte}",
            })
    return chunks


def obter_html(id_norma: str, url: str) -> str:
    salvo = PASTA_NORMAS / f"{id_norma}.html"
    if salvo.exists():
        return decodificar(salvo.read_bytes())
    import requests
    r = requests.get(url, timeout=60, headers=CABECALHOS)
    r.raise_for_status()
    return decodificar(r.content)


if __name__ == "__main__":
    PASTA_NORMAS.mkdir(parents=True, exist_ok=True)
    todos = []
    for id_norma, fonte in FONTES.items():
        try:
            texto = juntar_linhas(html_para_texto(obter_html(id_norma, fonte["url"])))
        except Exception as erro:  # noqa: BLE001 - registra e segue para a próxima norma
            print(f"{fonte['norma']}: falhou ({erro}). Salve a página em data/normas/{id_norma}.html")
            continue
        chunks = fatiar(texto, fonte["norma"], id_norma)
        print(f"{fonte['norma']}: {len(chunks)} chunks")
        todos.extend(chunks)
    ARQUIVO_CHUNKS.write_text(json.dumps(todos, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(todos)} chunks em {ARQUIVO_CHUNKS.relative_to(PASTA_DADOS.parent)}")
