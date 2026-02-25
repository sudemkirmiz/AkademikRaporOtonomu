"""
Rapor Şablonları
================
Teknofest, TÜBİTAK ve genel akademik rapor formatları için
önceden tanımlı bölüm yapıları.

Kullanım:
    from backend.templates import TEMPLATES, get_template

    t = get_template("teknofest")
    for section in t["sections"]:
        print(section)
"""

from __future__ import annotations

from typing import Any

# ── Şablon Tanımları ─────────────────────────────────────────────────

TEMPLATES: dict[str, dict[str, Any]] = {
    "teknofest": {
        "name": "Teknofest Proje Raporu",
        "description": (
            "TEKNOFEST yarışmaları için standart proje detay raporu formatı. "
            "Proje tanımından sonuç ve değerlendirmeye kadar tüm bölümleri kapsar."
        ),
        "sections": [
            "Proje Özeti",
            "Giriş ve Motivasyon",
            "Literatür Taraması",
            "Önerilen Yöntem / Sistem Tasarımı",
            "Kullanılan Teknolojiler ve Araçlar",
            "Uygulama ve Deneysel Çalışmalar",
            "Bulgular ve Değerlendirme",
            "Sonuç ve Gelecek Çalışmalar",
            "Kaynakça",
        ],
    },
    "tubitak_2209a": {
        "name": "TÜBİTAK 2209-A Araştırma Raporu",
        "description": (
            "TÜBİTAK 2209-A Üniversite Öğrencileri Araştırma Projeleri "
            "Destekleme Programı sonuç raporu formatı."
        ),
        "sections": [
            "Proje Özeti",
            "Giriş",
            "Kuramsal Çerçeve ve Literatür",
            "Materyal ve Yöntem",
            "Bulgular",
            "Tartışma",
            "Sonuç ve Öneriler",
            "Kaynakça",
        ],
    },
    "genel_akademik": {
        "name": "Genel Akademik Rapor",
        "description": (
            "Herhangi bir akademik veya teknik rapor için kullanılabilecek "
            "genel amaçlı standart format."
        ),
        "sections": [
            "Özet",
            "Giriş",
            "Literatür Taraması",
            "Yöntem",
            "Bulgular",
            "Tartışma",
            "Sonuç",
            "Kaynakça",
        ],
    },
}


def get_template(key: str) -> dict[str, Any]:
    """
    Şablon anahtarına göre şablon döndürür.

    Raises
    ------
    KeyError
        Anahtar bulunamazsa.
    """
    if key not in TEMPLATES:
        raise KeyError(
            f"'{key}' şablonu bulunamadı. "
            f"Geçerli anahtarlar: {list(TEMPLATES.keys())}"
        )
    return TEMPLATES[key]


def list_templates() -> list[dict[str, str]]:
    """Tüm şablonların anahtar, ad ve açıklamalarını döndürür."""
    return [
        {"key": k, "name": v["name"], "description": v["description"]}
        for k, v in TEMPLATES.items()
    ]
