"""Sambungan uji (pengalihan pengirim palsu) dan kait opsional. Perluasan perilaku ditulis sebagai
pemanggilan langsung di fungsi pemiliknya, bukan pelapisan."""

from __future__ import annotations

import contextlib
import functools
import inspect
from collections.abc import Callable, Iterator
from typing import Any


class Titik:
    """Fungsi yang dapat dialihkan sementara oleh pengujian. Tidak ada pelapisan."""

    def __init__(self, dasar: Callable[..., Any]) -> None:
        functools.update_wrapper(self, dasar)
        if inspect.iscoroutinefunction(dasar):
            inspect.markcoroutinefunction(self)
        self._rantai = dasar

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self._rantai(*args, **kwargs)

    def alihkan(self, pengganti: Callable[..., Any]) -> Callable[[], None]:
        """Alihkan fungsi (dipakai pengujian). Mengembalikan fungsi pemulih."""
        sebelumnya = self._rantai
        self._rantai = pengganti

        def pulihkan() -> None:
            self._rantai = sebelumnya

        return pulihkan

    @contextlib.contextmanager
    def ganti(self, pengganti: Callable[..., Any]) -> Iterator[None]:
        """Pengalihan sementara yang selalu dipulihkan."""
        pulihkan = self.alihkan(pengganti)
        try:
            yield
        finally:
            pulihkan()


class Kait:
    """Kait opsional: bernilai salah selama belum ada penangan yang dipasang."""

    def __init__(self, nama: str) -> None:
        self.nama = nama
        self._penangan: Callable[..., Any] | None = None

    def __bool__(self) -> bool:
        return self._penangan is not None

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        if self._penangan is None:
            raise RuntimeError(f"kait '{self.nama}' belum dipasang")
        return self._penangan(*args, **kwargs)

    def pasang(self, penangan: Callable[..., Any]) -> Callable[..., Any]:
        self._penangan = penangan
        return penangan

