"""
DOCX Builder  –  Üretilen raporu Word belgesine dönüştürür
==========================================================

    from backend.docx_builder import build_docx

    docx_bytes = build_docx(report_data, project_name="Otonom Drone")
    # → bytes nesnesi; doğrudan st.download_button'a verilebilir.
"""

from __future__ import annotations

import io
import logging
from typing import Any

from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

logger = logging.getLogger(__name__)


# ── Yardımcı: Type-Safe String Dönüşümü ──────────────────────────────

def _safe_str(value: Any, fallback: str = "İçerik oluşturulamadı.") -> str:
    """
    Gelen değeri MUTLAKA str olarak döndürür.
    - None / boş  → fallback metni
    - dict / list  → str() ile dönüştürülür
    - str          → olduğu gibi
    """
    if value is None:
        return fallback
    if isinstance(value, dict):
        # JSON ajan çıktısı yanlışlıkla dict olarak kalmışsa
        # edited_content veya content anahtarını ara
        text = value.get("edited_content", value.get("content", ""))
        if text:
            return str(text)
        return fallback
    if isinstance(value, list):
        return "\n".join(str(item) for item in value) or fallback
    text = str(value).strip()
    return text if text else fallback


def build_docx(
    report_data: list[dict[str, Any]],
    project_name: str = "Akademik Rapor",
    chart_definitions: list[dict[str, Any]] | None = None,
) -> bytes:
    """
    Rapor verilerini DOCX formatına dönüştürür.

    Parameters
    ----------
    report_data : list[dict]
        Her bölüm için ``{"title": str, "content": str}`` formatında liste.
    project_name : str
        Belge başlığı / kapak bilgisi.
    chart_definitions : list[dict] | None
        Grafik tanımları. Her eleman:
        ``{"section_id": int, "title": str, "image_bytes": bytes}``
        section_id rapor bölümünün sıra numarasıdır (0-indexed).

    Returns
    -------
    bytes
        Bellekte oluşturulan .docx dosyasının byte içeriği.
    """
    doc = Document()

    # ── Sayfa kenar boşlukları ────────────────────────────────────────
    for section in doc.sections:
        section.top_margin = Inches(1)
        section.bottom_margin = Inches(1)
        section.left_margin = Inches(1.25)
        section.right_margin = Inches(1.25)

    # ── Başlık Sayfası ────────────────────────────────────────────────
    safe_project = _safe_str(project_name, "Akademik Rapor")
    title_para = doc.add_paragraph()
    title_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_para.space_after = Pt(6)
    run = title_para.add_run(safe_project)
    run.bold = True
    run.font.size = Pt(22)
    run.font.color.rgb = RGBColor(44, 62, 80)

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.space_after = Pt(24)
    sub_run = subtitle.add_run("Otonom Üretim Sistemi ile Oluşturulmuştur")
    sub_run.font.size = Pt(11)
    sub_run.font.color.rgb = RGBColor(127, 140, 141)
    sub_run.italic = True

    doc.add_page_break()

    # Grafikleri section_id'ye göre grupla
    charts_by_section: dict[int, list[dict]] = {}
    if chart_definitions:
        for chart in chart_definitions:
            sid = chart.get("section_id", -1)
            charts_by_section.setdefault(sid, []).append(chart)

    # ── Bölümler ──────────────────────────────────────────────────────
    for idx, section_data in enumerate(report_data, 1):
        title = _safe_str(section_data.get("title"), f"Bölüm {idx}")
        content = _safe_str(section_data.get("content"), "İçerik oluşturulamadı.")

        # Bölüm başlığı
        heading = doc.add_heading(f"{idx}. {title}", level=1)
        for r in heading.runs:
            r.font.color.rgb = RGBColor(44, 62, 80)

        # İçerik paragrafları
        paragraphs = content.split("\n\n") if content else ["(Henüz içerik üretilmedi.)"]
        for para_text in paragraphs:
            para_text = para_text.strip()
            if not para_text:
                continue
            p = doc.add_paragraph(para_text)
            p.paragraph_format.space_after = Pt(8)
            p.paragraph_format.line_spacing = Pt(18)
            for r in p.runs:
                r.font.size = Pt(11)
                r.font.name = "Calibri"

        # ── Bu bölüme ait grafikleri ekle ─────────────────────────────
        section_charts = charts_by_section.get(idx - 1, [])
        for chart in section_charts:
            image_bytes = chart.get("image_bytes")
            chart_title = _safe_str(chart.get("title"), "Grafik")
            if image_bytes:
                try:
                    chart_heading = doc.add_paragraph()
                    chart_heading.space_before = Pt(12)
                    chart_run = chart_heading.add_run(f"Şekil: {chart_title}")
                    chart_run.bold = True
                    chart_run.font.size = Pt(10)
                    chart_run.font.color.rgb = RGBColor(44, 62, 80)

                    img_stream = io.BytesIO(image_bytes)
                    doc.add_picture(img_stream, width=Inches(5.5))
                except Exception as exc:
                    logger.warning("Grafik eklenemedi (%s): %s", chart_title, exc)
                    p = doc.add_paragraph(f"[Grafik yüklenemedi: {chart_title}]")

    # ── Belleğe yaz ──────────────────────────────────────────────────
    buffer = io.BytesIO()
    doc.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()
