"""Salida por consola: '=' sin cambios, '+' creado o modificado, '!' aviso, 'x' error."""
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

_COLOR = sys.stdout.isatty() or bool(os.environ.get("WT_SESSION"))


def _c(codigo: str, texto: str) -> str:
    return f"\033[{codigo}m{texto}\033[0m" if _COLOR else texto


def paso(texto: str) -> None:
    print("\n" + _c("1;36", f"▶ {texto}"))


def ok(texto: str) -> None:
    print(_c("32", "  = ") + texto)


def cambio(texto: str) -> None:
    print(_c("33", "  + ") + texto)


def aviso(texto: str) -> None:
    print(_c("35", "  ! ") + texto)


def error(texto: str) -> None:
    print(_c("31", "  x ") + texto)


def info(texto: str) -> None:
    print("    " + texto)
