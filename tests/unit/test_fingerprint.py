"""Title fingerprints: strip decoration, keep meaning (ADR 018)."""

from __future__ import annotations

import pytest

from klara.modules.playback.domain.fingerprint import normalise_title, title_fingerprint


def same(first: tuple[str, str], second: tuple[str, str]) -> bool:
    return title_fingerprint(*first) == title_fingerprint(*second)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        (("YOASOBI", "Tabun"), ("yoasobi", "TABUN")),
        (("YOASOBI", "Tabun (Official Video)"), ("YOASOBI", "Tabun")),
        (("YOASOBI", "Tabun [MV]"), ("YOASOBI", "Tabun")),
        (("YOASOBI", "Tabun - Official Music Video"), ("YOASOBI", "Tabun")),
        (("YOASOBI", "Tabun (Lyrics)"), ("YOASOBI", "Tabun")),
        (("YOASOBI", "Tabun feat. Someone"), ("YOASOBI", "Tabun")),
        (("YOASOBI", "Tabun!!!"), ("YOASOBI", "Tabun")),
        (("YOASOBI", "  Tabun   "), ("YOASOBI", "Tabun")),
        (("YOASOBI", "Tabun (HD) [4K]"), ("YOASOBI", "Tabun")),
    ],
)
def test_decoration_does_not_change_the_fingerprint(
    left: tuple[str, str], right: tuple[str, str]
) -> None:
    assert same(left, right)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        (("YOASOBI", "Tabun"), ("YOASOBI", "Tabun (Live at Budokan)")),
        (("YOASOBI", "Tabun"), ("YOASOBI", "Tabun (Remix)")),
        (("YOASOBI", "Tabun"), ("YOASOBI", "Tabun (Acoustic)")),
        (("YOASOBI", "Tabun"), ("YOASOBI", "Tabun - sped up")),
        (("YOASOBI", "Tabun"), ("Another Artist", "Tabun")),
        (("YOASOBI", "Tabun"), ("YOASOBI", "Yoru ni Kakeru")),
        (("YOASOBI", "Tabun"), ("YOASOBI", "Tabun (Cover)")),
    ],
)
def test_a_different_recording_keeps_its_own_fingerprint(
    left: tuple[str, str], right: tuple[str, str]
) -> None:
    assert not same(left, right)


def test_normalisation_is_readable() -> None:
    assert normalise_title("YOASOBI", "Tabun (Official Video)") == "yoasobi|tabun"
    assert normalise_title("YOASOBI", "Tabun (Live at Budokan)") == "yoasobi|tabun live at budokan"


def test_a_fingerprint_is_short_and_stable() -> None:
    first = title_fingerprint("YOASOBI", "Tabun")
    assert first == title_fingerprint("YOASOBI", "Tabun")
    assert len(first) == 16
    assert first != title_fingerprint("", "")
