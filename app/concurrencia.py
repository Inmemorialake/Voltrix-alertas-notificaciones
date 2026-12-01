"""Registro de violaciones compartido por los workers de un lote."""

from threading import Lock
from typing import Generic, TypeVar

T = TypeVar("T")
ClaveAlerta = tuple[str, str, str]
NUM_FRANJAS = 64


class RegistroPorFranjas(Generic[T]):
    def __init__(self) -> None:
        self._locks = [Lock() for _ in range(NUM_FRANJAS)]
        self._franjas: list[dict[ClaveAlerta, list[tuple[int, list[T]]]]] = [
            {} for _ in range(NUM_FRANJAS)
        ]

    def agregar(self, clave: ClaveAlerta, inicio: int, detecciones: list[T]) -> None:
        franja = hash(clave[0]) % NUM_FRANJAS
        with self._locks[franja]:
            self._franjas[franja].setdefault(clave, []).append((inicio, detecciones))

    def grupos(self) -> dict[ClaveAlerta, list[T]]:
        # Se llama después de reunir los workers. El orden original desempata fechas iguales.
        return {
            clave: [deteccion for _, bloque in sorted(bloques) for deteccion in bloque]
            for franja in self._franjas
            for clave, bloques in franja.items()
        }
