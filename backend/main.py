"""
AkademikRaporOtonomu - FastAPI Backend
=======================================
SSE (Server-Sent Events) desteğiyle çok ajanlı rapor üretim API'si.

Endpoint'ler:
  GET   /health                       → Sunucu sağlık kontrolü
  POST  /api/generate/report/stream   → Ajan bazlı SSE akışıyla rapor üretimi
  POST  /api/generate/chart_data      → LLM ile grafik JSON verisi üretimi
  POST  /api/chart/preview            → Grafik önizleme (PNG)
  POST  /api/build/docx               → DOCX belgesi oluştur & indir
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
from typing import Any, Optional

import httpx

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, Response, JSONResponse
from pydantic import BaseModel, Field

from backend.agent_workflow import generate_section_with_agents
from backend.agent_service import _llm_call
from backend.docx_builder import build_docx

app = FastAPI(
    title="AkademikRaporOtonomu API",
    description="Çok ajanlı RAG tabanlı akademik rapor üretim sistemi.",
    version="0.4.0",
)

# CORS — Streamlit / herhangi bir frontend erişimi için
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Veri Modelleri (Request / Response) ──────────────────────────────

class GenerateRequest(BaseModel):
    """Rapor bölümü üretim isteği."""
    section_title: str = Field(
        ...,
        description="Yazılacak bölümün başlığı",
        examples=["Giriş", "Literatür Taraması"],
    )
    project_summary: str = Field(
        ...,
        description="Projenin genel özeti",
    )
    n_results: int = Field(default=5, ge=1, le=20)
    llm_provider: Optional[str] = Field(default=None)
    llm_model: Optional[str] = Field(default=None)
    gemini_api_key: Optional[str] = Field(default=None)


class ChartDataRequest(BaseModel):
    """LLM ile grafik verisi üretim isteği."""
    chart_type: str = Field(
        ...,
        description="Grafik türü: pie, bar, radar, timeline, architecture, flowchart",
    )
    report_context: str = Field(
        ...,
        description="Üretilmiş rapor metni (bağlam)",
    )
    llm_provider: Optional[str] = Field(default=None)
    llm_model: Optional[str] = Field(default=None)
    gemini_api_key: Optional[str] = Field(default=None)


class ChartRequest(BaseModel):
    """Grafik önizleme isteği."""
    chart_type: str = Field(...)
    chart_data: dict = Field(...)
    title: str = Field(default="Grafik")


class DocxBuildRequest(BaseModel):
    """DOCX belgesi oluşturma isteği."""
    report_data: list[dict] = Field(
        ...,
        description='[{"title": str, "content": str}, ...]',
    )
    project_name: str = Field(default="Akademik Rapor")
    chart_images: Optional[list[dict]] = Field(
        default=None,
        description='[{"section_id": int, "title": str, "image_base64": str}, ...]',
    )


# ── Yardımcı: LLM ortam değişkenlerini ayarla ───────────────────────

def _apply_llm_env(
    provider: str | None,
    model: str | None,
    gemini_key: str | None,
) -> None:
    """İstemciden gelen LLM ayarlarını ortam değişkenlerine yazar."""
    if provider:
        os.environ["LLM_PROVIDER"] = provider
    if model:
        if provider == "gemini":
            os.environ["GEMINI_MODEL"] = model
        else:
            os.environ["OLLAMA_MODEL"] = model
    if gemini_key:
        os.environ["GEMINI_API_KEY"] = gemini_key


# ── Endpoint'ler ─────────────────────────────────────────────────────

@app.get("/health", tags=["Sistem"])
async def health_check():
    """Sunucu sağlık kontrolü."""
    return {"status": "ok"}


# ── Rapor Üretimi (SSE) ─────────────────────────────────────────────

@app.post(
    "/api/generate/report/stream",
    tags=["Rapor Üretimi"],
    summary="Ajan zinciriyle SSE akışında bölüm üret",
)
async def generate_report_stream(body: GenerateRequest):
    _apply_llm_env(body.llm_provider, body.llm_model, body.gemini_api_key)

    # agent_service modülündeki global'ları da güncelle (belt-and-suspenders)
    import backend.agent_service as asvc
    asvc.LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "ollama")
    asvc.OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2")
    asvc.GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
    asvc.GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")

    async def _event_stream():
        agent_status_map = {
            "researcher": "researching",
            "writer": "writing",
            "reviewer": "reviewing",
        }

        try:
            async for event in generate_section_with_agents(
                section_title=body.section_title,
                project_summary=body.project_summary,
                n_results=body.n_results,
            ):
                if event.get("event") == "status":
                    agent = event.get("agent", "")
                    enriched: dict[str, Any] = {
                        "event": "agent_status",
                        "agent": agent,
                        "status": agent_status_map.get(agent, agent),
                        "phase": event.get("phase", ""),
                        "message": event.get("message", ""),
                    }
                    for key in ("sources_found", "char_count", "approved", "correction_count"):
                        if key in event:
                            enriched[key] = event[key]
                    yield f"data: {json.dumps(enriched, ensure_ascii=False)}\n\n"

                elif event.get("event") == "result":
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

                else:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        except httpx.HTTPStatusError as exc:
            # ── 404 Model Not Found özel yönetimi ────────────────
            if exc.response.status_code == 404:
                err_text = str(exc)
                if "11434" in err_text or "localhost" in err_text:
                    friendly = (
                        "❌ Ollama Modeli Bulunamadı! "
                        "Lütfen terminali açıp `ollama pull "
                        f"{os.environ.get('OLLAMA_MODEL', 'llama3.2')}` "
                        "komutunu çalıştırarak modeli bilgisayarınıza indirin."
                    )
                else:
                    friendly = (
                        "❌ Gemini Modeli Bulunamadı! "
                        "Model ismi geçersiz veya Google tarafından kapatılmış. "
                        "Lütfen arayüzden model adını `gemini-2.0-flash` olarak değiştirin."
                    )
                error_payload = {
                    "event": "error",
                    "agent_status": "error",
                    "message": friendly,
                }
            # ── 429 Rate Limit (tüm yeniden denemeler tükendi) ───
            elif exc.response.status_code == 429:
                error_payload = {
                    "event": "error",
                    "agent_status": "error",
                    "message": (
                        "⏳ API Hız Sınırı Aşıldı (429)! "
                        "3 deneme yapıldı ancak hız sınırı hâlâ aşılıyor. "
                        "Lütfen birkaç dakika bekleyip tekrar deneyin veya "
                        "Gemini API kotanızı kontrol edin."
                    ),
                }
            else:
                error_payload = {
                    "event": "error",
                    "agent_status": "error",
                    "message": f"HTTP {exc.response.status_code}: {exc}",
                }
            yield f"data: {json.dumps(error_payload, ensure_ascii=False)}\n\n"

        except Exception as exc:
            import traceback
            tb = traceback.format_exc()
            error_payload = {
                "event": "error",
                "agent_status": "error",
                "message": f"{type(exc).__name__}: {exc}",
                "detail": tb,
            }
            yield f"data: {json.dumps(error_payload, ensure_ascii=False)}\n\n"

        yield "data: [DONE]\n\n"

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── LLM ile Grafik Verisi Üretimi ────────────────────────────────────

_CHART_JSON_FORMATS: dict[str, str] = {
    "pie": '{"title": "Başlık", "labels": ["Etiket1", "Etiket2", ...], "values": [sayı1, sayı2, ...]}',
    "bar": '{"title": "Başlık", "labels": ["Etiket1", "Etiket2", ...], "values": [sayı1, sayı2, ...]}',
    "radar": '{"title": "Başlık", "labels": ["Kriter1", "Kriter2", ...], "values": [sayı1, sayı2, ...]}',
    "timeline": '{"title": "Başlık", "events": [{"label": "Aşama", "start": başlangıç_ay, "end": bitiş_ay}, ...]} (En fazla 3 adet etkinlik oluştur)',
    "architecture": '{"title": "Başlık", "boxes": [{"label": "Bileşen", "x": 0.0-1.0, "y": 0.0-1.0}, ...]} (En fazla 4 adet bileşen oluştur)',
    "flowchart": '{"title": "Başlık", "boxes": [{"label": "Adım", "x": 0.0-1.0, "y": 0.0-1.0}, ...]} (En fazla 4 adet adım oluştur, soldan sağa akış sırasına göre x değerlerini artırarak düzenle)',
}

_CHART_DATA_SYSTEM = """\
Sen bir veri analisti ve görselleştirme uzmanısın.
Görevin: Verilen rapor metni bağlamından anlamlı grafik verileri üretmek.

KRİTİK KURALLAR:
- SADECE istenen JSON formatında yanıt ver, başka hiçbir şey ekleme.
- Kod bloğu, açıklama veya markdown KULLANMA.
- Veriler rapor içeriğiyle tutarlı ve gerçekçi olmalı.
- Etiketler Türkçe olmalı.
- Sayısal değerler mantıklı ve orantılı olmalı.
"""


@app.post(
    "/api/generate/chart_data",
    tags=["Grafikler"],
    summary="LLM ile grafik JSON verisi üret",
)
async def generate_chart_data(body: ChartDataRequest):
    """
    Seçilen grafik türü ve rapor bağlamına göre LLM'den
    uygun formatta JSON grafik verisi üretir.
    """
    _apply_llm_env(body.llm_provider, body.llm_model, body.gemini_api_key)

    # agent_service modülündeki global'ları güncelle
    import backend.agent_service as asvc
    asvc.LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "ollama")
    asvc.OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2")
    asvc.GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
    asvc.GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")

    chart_type = body.chart_type.lower()
    expected_format = _CHART_JSON_FORMATS.get(chart_type, _CHART_JSON_FORMATS["pie"])

    prompt = (
        f"Aşağıdaki rapor metnini analiz ederek '{chart_type}' türünde bir grafik için veri üret.\n\n"
        f"--- RAPOR METNİ ---\n{body.report_context[:3000]}\n--- /RAPOR METNİ ---\n\n"
        f"Beklenen JSON formatı:\n{expected_format}\n\n"
        f"SADECE bu formatta bir JSON nesnesi döndür. Başka hiçbir şey ekleme."
    )

    try:
        raw = await _llm_call(prompt, system=_CHART_DATA_SYSTEM)

        # JSON'u çıkar (LLM bazen etrafına metin ekleyebilir)
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            chart_json = json.loads(match.group())
            return {"status": "ok", "chart_data": chart_json}
        else:
            return {"status": "error", "message": "LLM'den geçerli JSON alınamadı", "raw": raw[:500]}

    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            err_text = str(exc)
            if "11434" in err_text or "localhost" in err_text:
                friendly = (
                    "❌ Ollama Modeli Bulunamadı! "
                    "Lütfen terminali açıp `ollama pull "
                    f"{os.environ.get('OLLAMA_MODEL', 'llama3.2')}` "
                    "komutunu çalıştırarak modeli bilgisayarınıza indirin."
                )
            else:
                friendly = (
                    "❌ Gemini Modeli Bulunamadı! "
                    "Model ismi geçersiz veya Google tarafından kapatılmış. "
                    "Lütfen arayüzden model adını `gemini-2.0-flash` olarak değiştirin."
                )
            return {"status": "error", "message": friendly}
        elif exc.response.status_code == 429:
            return {
                "status": "error",
                "message": (
                    "⏳ API Hız Sınırı Aşıldı (429)! "
                    "3 deneme yapıldı ancak hız sınırı hâlâ aşılıyor. "
                    "Lütfen birkaç dakika bekleyip tekrar deneyin."
                ),
            }
        return {"status": "error", "message": f"HTTP {exc.response.status_code}: {exc}"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


# ── Grafik Önizleme (Matplotlib) ─────────────────────────────────────

@app.post(
    "/api/chart/preview",
    tags=["Grafikler"],
    summary="Matplotlib ile grafik üret ve PNG olarak döndür",
)
async def chart_preview(body: ChartRequest):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    fig, ax = plt.subplots(figsize=(8, 5))
    fig.patch.set_facecolor("#1a1a2e")
    ax.set_facecolor("#1a1a2e")

    colors = ["#6c5ce7", "#a29bfe", "#00cec9", "#fdcb6e", "#e17055",
              "#00b894", "#0984e3", "#d63031", "#e84393", "#2d3436"]

    chart_type = body.chart_type.lower()
    data = body.chart_data
    title = body.title

    try:
        if chart_type == "pie":
            labels = data.get("labels", ["A", "B", "C"])
            values = data.get("values", [30, 50, 20])
            wedges, texts, autotexts = ax.pie(
                values, labels=labels, autopct="%1.1f%%",
                colors=colors[:len(labels)],
                textprops={"color": "#e8e8f0", "fontsize": 10},
            )
            for t in autotexts:
                t.set_color("#e8e8f0")

        elif chart_type == "bar":
            labels = data.get("labels", ["A", "B", "C"])
            values = data.get("values", [30, 50, 20])
            ax.bar(labels, values, color=colors[:len(labels)], edgecolor="none")
            ax.tick_params(colors="#e8e8f0")
            ax.spines["bottom"].set_color("#9d9db5")
            ax.spines["left"].set_color("#9d9db5")
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)

        elif chart_type == "radar":
            labels = data.get("labels", ["Hız", "Doğruluk", "Verimlilik"])
            values = data.get("values", [80, 60, 90])
            N = len(labels)
            angles = np.linspace(0, 2 * np.pi, N, endpoint=False).tolist()
            values_plot = values + [values[0]]
            angles += [angles[0]]
            ax.remove()
            ax = fig.add_subplot(111, polar=True)
            ax.set_facecolor("#1a1a2e")
            ax.plot(angles, values_plot, "o-", linewidth=2, color="#6c5ce7")
            ax.fill(angles, values_plot, alpha=0.25, color="#a29bfe")
            ax.set_thetagrids(
                [a * 180 / np.pi for a in angles[:-1]], labels,
                color="#e8e8f0", fontsize=9,
            )
            ax.tick_params(colors="#e8e8f0")
            ax.grid(color="#9d9db5", alpha=0.3)

        elif chart_type == "timeline":
            events = data.get("events", [
                {"label": "Başlangıç", "start": 0, "end": 2},
                {"label": "Geliştirme", "start": 2, "end": 6},
                {"label": "Test", "start": 5, "end": 8},
            ])
            for i, ev in enumerate(events):
                ax.barh(
                    i, ev["end"] - ev["start"], left=ev["start"],
                    height=0.5, color=colors[i % len(colors)], edgecolor="none",
                )
                ax.text(
                    ev["start"] + 0.1, i, ev["label"],
                    va="center", color="#e8e8f0", fontsize=9, fontweight="bold",
                )
            ax.set_yticks([])
            ax.set_xlabel("Ay", color="#e8e8f0")
            ax.tick_params(colors="#e8e8f0")
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.spines["left"].set_visible(False)
            ax.spines["bottom"].set_color("#9d9db5")
            ax.invert_yaxis()

        elif chart_type in ("architecture", "flowchart"):
            boxes = data.get("boxes", [
                {"label": "Girdi", "x": 0.1, "y": 0.5},
                {"label": "İşlem", "x": 0.45, "y": 0.5},
                {"label": "Çıktı", "x": 0.8, "y": 0.5},
            ])
            ax.set_xlim(0, 1)
            ax.set_ylim(0, 1)
            ax.axis("off")
            for i, box in enumerate(boxes):
                ax.add_patch(plt.Rectangle(
                    (box["x"] - 0.08, box["y"] - 0.08), 0.16, 0.16,
                    facecolor=colors[i % len(colors)], edgecolor="#e8e8f0",
                    linewidth=1.5, alpha=0.9, zorder=2,
                ))
                ax.text(
                    box["x"], box["y"], box["label"],
                    ha="center", va="center", color="#e8e8f0",
                    fontsize=9, fontweight="bold", zorder=3,
                )
            if chart_type == "flowchart":
                for i in range(len(boxes) - 1):
                    ax.annotate(
                        "", xy=(boxes[i+1]["x"] - 0.09, boxes[i+1]["y"]),
                        xytext=(boxes[i]["x"] + 0.09, boxes[i]["y"]),
                        arrowprops=dict(arrowstyle="->", color="#a29bfe", linewidth=2),
                        zorder=1,
                    )
            elif chart_type == "architecture" and len(boxes) > 1:
                cx, cy = boxes[0]["x"], boxes[0]["y"]
                for i in range(1, len(boxes)):
                    ax.plot(
                        [cx, boxes[i]["x"]], [cy, boxes[i]["y"]],
                        color="#a29bfe", linestyle="--", linewidth=1.5, zorder=1, alpha=0.6
                    )
        else:
            ax.text(
                0.5, 0.5, f"Desteklenmeyen grafik türü: {chart_type}",
                ha="center", va="center", color="#e17055", fontsize=14,
                transform=ax.transAxes,
            )

        ax.set_title(title, color="#e8e8f0", fontsize=13, fontweight="bold", pad=12)

    except Exception as e:
        ax.clear()
        ax.text(
            0.5, 0.5, f"Grafik oluşturma hatası:\n{e}",
            ha="center", va="center", color="#e17055", fontsize=11,
            transform=ax.transAxes,
        )

    plt.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)
    buf.seek(0)

    return Response(content=buf.getvalue(), media_type="image/png")


# ── DOCX Belgesi Oluşturma ───────────────────────────────────────────

@app.post(
    "/api/build/docx",
    tags=["Dışa Aktarım"],
    summary="Rapor verisi ve grafiklerden DOCX belgesi oluştur",
)
async def build_docx_endpoint(body: DocxBuildRequest):
    """
    Frontend'den gelen güncellenmiş rapor verileri ve grafik görsellerini
    alarak bir DOCX belgesi üretir ve byte olarak döndürür.
    """
    try:
        # Chart image'ları base64'ten bytes'a çevir
        chart_definitions = None
        if body.chart_images:
            chart_definitions = []
            for ci in body.chart_images:
                chart_definitions.append({
                    "section_id": ci.get("section_id", 0),
                    "title": ci.get("title", "Grafik"),
                    "image_bytes": base64.b64decode(ci.get("image_base64", "")),
                })

        docx_bytes = build_docx(
            report_data=body.report_data,
            project_name=body.project_name,
            chart_definitions=chart_definitions,
        )

        # ASCII-güvenli dosya adı (latin-1 encode hatasını önler)
        import urllib.parse
        safe_name = urllib.parse.quote(body.project_name[:50], safe="")

        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_name}_rapor.docx"',
            },
        )
    except Exception as exc:
        import traceback
        tb = traceback.format_exc()
        return JSONResponse(
            status_code=500,
            content={
                "detail": f"DOCX oluşturma hatası: {str(exc)}",
                "traceback": tb,
            },
        )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)
