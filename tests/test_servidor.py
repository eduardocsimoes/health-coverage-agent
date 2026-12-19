"""Testes das regras do servidor MCP. Rodam sem chave de API e sem chamar o modelo."""
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from servidor_mcp import buscar_beneficiario, buscar_rol, normalizar, validar_e_registrar  # noqa: E402


def test_normalizar_remove_acentos_e_espacos():
    assert normalizar("  Ressonância Magnética ") == "ressonancia magnetica"


def test_rol_encontra_com_e_sem_acento():
    assert buscar_rol("Ressonância Magnética")["carencia_dias"] == 180
    assert buscar_rol("ressonancia magnetica")["coberto"] is True


def test_rol_procedimento_inexistente_devolve_erro():
    assert "erro" in buscar_rol("transplante de medula")


def test_beneficiario_calcula_dias_desde_adesao():
    resultado = buscar_beneficiario("12345", hoje=date(2026, 12, 19))
    assert resultado["dias_desde_adesao"] == 293


def test_beneficiario_inexistente_devolve_erro():
    assert "erro" in buscar_beneficiario("99999")


def test_registro_aceita_decisao_valida():
    resultado = validar_e_registrar("12345", "ressonancia magnetica", "APTO", agora=datetime(2026, 12, 19, 19, 28, 49))
    assert resultado["protocolo"] == "PRT-20261219192849"


def test_registro_recusa_decisao_invalida():
    assert "erro" in validar_e_registrar("12345", "ressonancia magnetica", "TALVEZ")
