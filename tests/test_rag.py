"""Testes das funções puras do RAG: rodam sem banco, sem modelos e sem chave de API."""
import numpy as np

from rag.busca import BM25, normalizar_artigo, posicoes, rrf
from rag.ingestao import decodificar, fatiar, juntar_linhas


def test_decodificar_windows_1252_preserva_acentos():
    # A página do Planalto vem em windows-1252: um detector automático já transformou "carência" em "caręncia"
    assert decodificar("carência".encode("windows-1252")) == "carência"
    assert decodificar("carência".encode("utf-8")) == "carência"


def test_juntar_linhas_une_alinea_quebrada_e_remove_anotacao():
    texto = "Art. 12. Texto do artigo\na)\n\ncobertura de consultas;\n(Incluído pela Lei nº 12.880, de 2013)"
    assert juntar_linhas(texto) == "Art. 12. Texto do artigo\na) cobertura de consultas;"


def test_fatiar_mantem_cabecalho_em_todas_as_partes():
    incisos = "\n".join(f"{romano} - inciso de cobertura número {i} " + "x" * 300
                        for i, romano in enumerate(["I", "II", "III", "IV", "V", "VI"], 1))
    chunks = fatiar(f"Art. 12. Caput do artigo.\n{incisos}\nArt. 13. Outro artigo.", "Lei 9.656/1998", "lei")
    do_12 = [c for c in chunks if c["artigo"] == "Art. 12"]
    assert len(do_12) > 1  # o artigo longo foi quebrado
    assert all(c["texto"].startswith("[Lei 9.656/1998 · Art. 12 · parte") for c in do_12)
    assert all(len(c["texto"]) < 1600 for c in do_12)
    assert chunks[-1]["artigo"] == "Art. 13"


def test_normalizar_artigo():
    assert normalizar_artigo("Art. 8º") == normalizar_artigo("Art. 8o") == "Art. 8"
    assert normalizar_artigo("Art. 35-C") == "Art. 35-C"


def test_bm25_com_radical_casa_flexoes():
    docs = ["Ao aposentado que contribuir para o plano", "carência de trezentos dias para parto"]
    notas = BM25(docs, radical=True).notas("me aposentei")
    assert notas[0] > 0 and notas[1] == 0


def test_rrf_premia_quem_vai_bem_nas_duas_listas():
    # Os números reais da P7: o Art. 31 ficou em 1º no e5 e em 49º no BM25; um rival, em 10º nas duas
    lista_e5 = np.array([1, 10])
    lista_bm25 = np.array([49, 10])
    fundida = rrf(lista_e5, lista_bm25)
    assert fundida[1] > fundida[0]  # 0,0286 > 0,0256: o rival passa na frente


def test_posicoes():
    assert list(posicoes(np.array([0.2, 0.9, 0.5]))) == [3, 1, 2]
