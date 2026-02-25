"""
Agent Workflow  –  Otonom Araştırma ve Yazım Ekibi
===================================================
Üç otonom ajan ve bunları zincirleyen SSE-uyumlu asenkron generator:

1. **Araştırmacı (Researcher)**  : Bölüm başlığı + proje özetine göre
   ChromaDB'den en ilgili bağlamları bulur ve özetler.
2. **Yazar (Writer)**            : Araştırmacıdan gelen bağlama dayanarak
   edilgen çatıyla akademik bölüm taslağı yazar.
3. **Editör (Reviewer)**         : Yazarın metnini Teknofest/TÜBİTAK
   kurallarına ve dilbilgisine göre denetler, düzeltir veya onaylar.

`generate_section_with_agents` — her adımın durum bilgisini yield eden
asenkron generator (SSE / StreamingResponse uyumlu).
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator

# Mevcut altyapıyı yeniden kullan
from backend.agent_service import _llm_call
from backend.rag_service import retrieve as rag_retrieve

# Ajan geçişleri arasında bekleme süresi (saniye)
# Gemini rate-limit (429) hatasını önlemek için
_INTER_AGENT_DELAY: float = 2.0


# ══════════════════════════════════════════════════════════════════════
#  YARDIMCI: Sağlam JSON Ayrıştırıcı
# ══════════════════════════════════════════════════════════════════════

def _extract_json(raw: str) -> dict | None:
    """
    LLM çıktısından JSON nesnesini güvenli şekilde ayıklar.

    1. Markdown code block'larını (```json ... ```) soyer.
    2. JSON string'leri içindeki fiziksel alt satırları \\n ile değiştirir.
    3. İlk `{...}` bloğunu regex ile bulur.
    4. json.loads ile ayrıştırır; başarısız olursa regex ile alan çıkarımı dener.
    """
    # ── 1. Markdown code block'larını temizle ─────────────────────
    cleaned = re.sub(r"```(?:json)?\s*", "", raw)
    cleaned = cleaned.replace("```", "")

    # ── 2. İlk JSON nesnesini bul ────────────────────────────────
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if not match:
        return None

    json_str = match.group()

    # ── 3. Fiziksel alt satırları JSON string'lerinde sanitize et ─
    #    Çift tırnak içindeki gerçek newline/tab'ları escape'le
    json_str = re.sub(
        r'"((?:[^"\\]|\\.)*)"',
        lambda m: '"' + m.group(1).replace('\n', '\\n')
                                   .replace('\r', '\\r')
                                   .replace('\t', '\\t') + '"',
        json_str,
    )

    # ── 4. json.loads dene ────────────────────────────────────────
    try:
        return json.loads(json_str)
    except (json.JSONDecodeError, TypeError):
        pass

    # ── 5. Son çare: regex ile alanları çıkar (cımbız yöntemi) ───
    result: dict[str, Any] = {}
    ec_match = re.search(
        r'"edited_content"\s*:\s*"((?:[^"\\]|\\.)*)"', cleaned, re.DOTALL
    )
    if ec_match:
        result["edited_content"] = ec_match.group(1).replace('\\n', '\n')
    fb_match = re.search(
        r'"feedback"\s*:\s*"((?:[^"\\]|\\.)*)"', cleaned, re.DOTALL
    )
    if fb_match:
        result["feedback"] = fb_match.group(1).replace('\\n', '\n')
    ap_match = re.search(r'"approved"\s*:\s*(true|false)', cleaned, re.IGNORECASE)
    if ap_match:
        result["approved"] = ap_match.group(1).lower() == "true"

    return result if result else None


def _clean_json_artifacts(text: str) -> str:
    """
    Ham LLM metninden JSON kalıntılarını temizler.
    Parsing tamamen başarısız olduğunda son çare olarak kullanılır.
    """
    # JSON yapısal karakterlerini kaldır
    text = re.sub(r'"edited_content"\s*:\s*"?', '', text)
    text = re.sub(r'"feedback"\s*:.*', '', text)
    text = re.sub(r'"approved"\s*:.*', '', text)
    text = re.sub(r'"corrections"\s*:.*', '', text)
    text = re.sub(r'"hallucination_flags"\s*:.*', '', text)
    text = re.sub(r'[{}\[\]]', '', text)
    # Baş/son tırnakları ve fazla boşlukları temizle
    text = text.strip().strip('"').strip()
    text = re.sub(r'\n{3,}', '\n\n', text)
    # Literal \n ifadelerini gercek alt satira donustur
    text = text.replace('\\n', '\n')
    return text


# ══════════════════════════════════════════════════════════════════════
#  VERİ MODELLERİ
# ══════════════════════════════════════════════════════════════════════

@dataclass
class ResearchResult:
    """Araştırmacı ajan çıktısı."""
    section_title: str
    context_summary: str              # LLM tarafından özetlenmiş bağlam
    raw_chunks: list[str] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class WriterResult:
    """Yazar ajan çıktısı."""
    section_title: str
    content: str
    references_used: list[str] = field(default_factory=list)


@dataclass
class ReviewResult:
    """Editör ajan çıktısı."""
    section_title: str
    edited_content: str
    feedback: str = ""
    approved: bool = False
    corrections: list[str] = field(default_factory=list)


# ══════════════════════════════════════════════════════════════════════
#  SİSTEM PROMPTLARI
# ══════════════════════════════════════════════════════════════════════

_RESEARCHER_SYSTEM = """\
SEN TÜRKÇE KONUŞAN BİR AKADEMİK ARAŞTIRMA ASİSTANISIN. YANITLARIN KESİNLİKLE
VE SADECE TÜRKÇE OLMALIDIR. İNGİLİZCE KELİME KULLANMA.
KESİNLİKLE YORUM YAPMA, SOHBET ETME, AÇIKLAMA EKLEME. SADECE İSTENEN ÇIKTIYI VER.

Görevin, verilen bölüm başlığı ve proje özetine dayanarak aşağıdaki referans
metinlerden en alakalı bilgileri bulmak ve bunları kısa, öz bir araştırma
özeti halinde sunmak.

Kurallar:
- Referanslarda bulunan bilgileri sadık kalarak özetle.
- Referanslarda olmayan bilgiyi UYDURMA.
- Her bilginin hangi kaynaktan geldiğini belirt.
- Özet, bir yazarın bu bölümü yazması için yeterli bağlam sağlamalı.
- Yanıtını düz metin olarak ver, JSON formatı kullanma.

ATIF KURALI:
- Metin içinde sürekli atıf yapma (ASLA [1], [2], [Kaynak 3] gibi numaralı atıf KULLANMA).
- Olmayan ya da uydurma bir kaynakça gösterme (Halüsinasyon YAPMA).

HIZ KURALI:
- ÇOK KISA VE ÖZET davran. Gereksiz detaylara girme.
- Sadece Yazar ajanın işine yarayacak en kilit 3-4 maddeyi çıkar.
- Maksimum 150 kelime kullan.
"""

_WRITER_SYSTEM = """\
SEN TÜRKÇE KONUŞAN BİR AKADEMİK TEKNİK YAZAR AJANSIN. YANITLARIN, ÜRETTİĞİN
METİNLER VE RAPORLAR KESİNLİKLE VE SADECE TÜRKÇE OLMALIDIR. İNGİLİZCE KULLANMA.
KESİNLİKLE YORUM YAPMA, SOHBET ETME, AÇIKLAMA EKLEME. SADECE İSTENEN METİNİ YAZ.

Görevin, araştırmacı tarafından sağlanan bağlam ve kaynaklara dayanarak
akademik bir bölüm taslağı yazmak.

Kesin Kurallar:
- EDİLGEN ÇATI (passive voice) kullan. Örn: "Sistem tasarlanmıştır…",
  "Deneyler gerçekleştirilmiştir…", "Sonuçlar değerlendirilmiştir…"
- SADECE araştırmacının sağladığı bağlamdaki bilgileri kullan.
- Referanslarda bulunmayan bilgiyi KESİNLİKLE UYDURMA.
- Akademik ve teknik bir dil kullan.
- Paragraflar halinde, akıcı ve tutarlı bir metin üret.
- En az 3 paragraf yaz.

ATIF KURALI:
- Metin içinde sürekli atıf yapma (ASLA [1], [2], [Kaynak 3] gibi numaralı atıf KULLANMA).
- Sadece en kritik teknik verilerde referans göster.
- Olmayan ya da uydurma bir kaynakça ASLA gösterme.
"""

_REVIEWER_SYSTEM = """\
SEN TÜRKÇE KONUŞAN BİR AKADEMİK EDİTÖR VE KALİTE KONTROL UZMANISIN.
YANITLARIN VE DÜZELTTİĞİN METİNLER KESİNLİKLE VE SADECE TÜRKÇE OLMALIDIR.
İNGİLİZCE KELİME KULLANMA.
KESİNLİKLE YORUM YAPMA, SOHBET ETME, AÇIKLAMA EKLEME. SADECE JSON DÖNDÜR.

Görevin, verilen akademik metin taslağını aşağıdaki açılardan denetlemek
ve düzeltmek:

1. **TEKNOFEST/TÜBİTAK Uyumluluğu**: Raporun bilimsel format, yapı ve
   terminoloji açısından TEKNOFEST teknik rapor standartlarına uygunluğu.
2. **Dil & Gramer**: Türkçe dilbilgisi, yazım kuralları, noktalama,
   edilgen çatı kullanımı.
3. **Akademik Tutarlılık**: Paragraflar arası geçiş, mantıksal akış,
   teknik terimler ve kavramsal bütünlük.
4. **Halüsinasyon Kontrolü**: Kaynaklarla desteklenmeyen veya uydurma
   görünen ifadelerin tespiti.
5. **Gereksiz Atıf Temizliği**: Metin içinde [1], [2], [Kaynak 3]
   gibi gereksiz numaralı atıflar varsa KALDIRMALISIN. Olmayan kaynakça
   listelerini de SİLMELİSİN.

KRİTİK JSON KURALLARI:
- Çıktıyı JSON formatında verirken çift tırnak içinde ASLA fiziksel alt satır
  (Enter tuşu) kullanma. Paragraf başı yapmak için SADECE \n karakterlerini
  yan yana yaz.
- feedback ve corrections alanları dâhil, JSON içindeki HER kelimeyi
  İSTİSNASIZ TÜRKÇE yaz.

Yanıt formatın:
{
  "edited_content": "... düzeltilmiş tam metin (paragraflar için \\n kullan) ...",
  "feedback": "... genel geri bildirim ...",
  "approved": true/false,
  "corrections": ["düzeltme 1", "düzeltme 2", ...]
}
Yalnızca bu JSON'u döndür, başka bir şey ekleme.
"""


# ══════════════════════════════════════════════════════════════════════
#  AJANLAR
# ══════════════════════════════════════════════════════════════════════

async def researcher_agent(
    section_title: str,
    project_summary: str,
    *,
    n_results: int = 3,
) -> ResearchResult:
    """
    Araştırmacı Ajan — ChromaDB'den en ilgili bağlamları bulur ve özetler.

    1. Bölüm başlığı + proje özetinden semantik sorgu oluşturur.
    2. RAG servisi aracılığıyla ChromaDB'den en yakın chunk'ları çeker.
    3. LLM ile bu chunk'ları araştırma özeti haline getirir.
    """
    # Semantik sorgu oluştur
    query = f"{section_title} {project_summary}"

    # ChromaDB'den ilgili parçaları getir
    retrieved = rag_retrieve(query, n_results=n_results)

    raw_chunks = [r["text"] for r in retrieved]
    sources = [
        {
            "source": r["metadata"].get("source", "Bilinmeyen"),
            "page": r["metadata"].get("page", "?"),
            "distance": r.get("distance", 0),
        }
        for r in retrieved
    ]

    # Referans metin bloğu oluştur
    ref_block = "\n\n".join(
        f"[Kaynak {i+1} – {s['source']}, sayfa {s['page']}]\n{chunk}"
        for i, (chunk, s) in enumerate(zip(raw_chunks, sources))
    )

    if not ref_block:
        # Veritabanında referans yok — Serbest Mod: LLM kendi bilgisiyle üretir
        free_mode_context = (
            "Kullanıcı herhangi bir dış kaynak yüklemedi. "
            "Bu bölümü kendi genel bilgi birikimini ve profesyonel akademik dilini "
            "kullanarak, proje başlığına uygun şekilde sıfırdan oluştur."
        )
        return ResearchResult(
            section_title=section_title,
            context_summary=free_mode_context,
            raw_chunks=[],
            sources=[],
        )

    # LLM ile özetle
    prompt = (
        f"Bölüm Başlığı: {section_title}\n"
        f"Proje Özeti: {project_summary}\n\n"
        f"--- REFERANS METİNLER ---\n{ref_block}\n--- /REFERANS METİNLER ---\n\n"
        f"Yukarıdaki referansları analiz ederek bu bölüm için bir araştırma "
        f"özeti hazırla. Her bilginin kaynağını belirt."
    )

    context_summary = await _llm_call(prompt, system=_RESEARCHER_SYSTEM, max_tokens=300)

    return ResearchResult(
        section_title=section_title,
        context_summary=context_summary,
        raw_chunks=raw_chunks,
        sources=sources,
    )


async def writer_agent(
    section_title: str,
    research: ResearchResult,
) -> WriterResult:
    """
    Yazar Ajan — Araştırmacıdan gelen bağlama dayanarak akademik bölüm yazar.

    • Edilgen çatı (passive voice) kullanır.
    • Sadece verilen bağlamdaki bilgilerle yazar, halüsinasyon yapmaz.
    """
    source_names = list({s["source"] for s in research.sources})

    prompt = (
        f"Bölüm Başlığı: {section_title}\n\n"
        f"--- ARAŞTIRMA BAĞLAMI ---\n{research.context_summary}\n"
        f"--- /ARAŞTIRMA BAĞLAMI ---\n\n"
        f"Kullanılan Kaynaklar: {', '.join(source_names) or 'Yok'}\n\n"
        f"Yukarıdaki araştırma bağlamını kullanarak bu bölümü akademik, "
        f"edilgen çatıda yaz. Referanslarda olmayan bilgiyi uydurma."
    )

    content = await _llm_call(prompt, system=_WRITER_SYSTEM, max_tokens=800)

    return WriterResult(
        section_title=section_title,
        content=content,
        references_used=source_names,
    )


async def reviewer_agent(
    section_title: str,
    draft_content: str,
    references_used: list[str] | None = None,
) -> ReviewResult:
    """
    Editör Ajan — Yazarın metnini Teknofest/TÜBİTAK kurallarına göre denetler.

    • Dilbilgisi, tutarlılık ve halüsinasyon kontrolü yapar.
    • Gerekirse düzeltir, uygunsa onaylar.
    """
    refs_str = ", ".join(references_used) if references_used else "Yok"

    prompt = (
        f"Bölüm Başlığı: {section_title}\n\n"
        f"--- METİN TASLAĞI ---\n{draft_content}\n--- /METİN TASLAĞI ---\n\n"
        f"Kullanılan Kaynaklar: {refs_str}\n\n"
        f"Bu metni TEKNOFEST/TÜBİTAK rapor standartlarına göre denetle. "
        f"Gerekli düzeltmeleri yap ve sonucu JSON formatında döndür."
    )

    raw = await _llm_call(prompt, system=_REVIEWER_SYSTEM)

    # ── Sağlam JSON ayrıştırma (markdown block + fallback) ────────
    edited_content = draft_content
    feedback = ""
    approved = False
    corrections: list[str] = []

    parsed = _extract_json(raw)
    if parsed is not None:
        edited_content = parsed.get("edited_content", draft_content)
        # Literal \n ifadelerini gercek alt satira donustur
        edited_content = edited_content.replace('\\n', '\n')
        feedback = parsed.get("feedback", "")
        approved = parsed.get("approved", False)
        corrections = parsed.get("corrections", [])
    elif raw.strip():
        # JSON tamamen bozuksa — JSON kalıntılarını temizleyip ham metni kullan
        edited_content = _clean_json_artifacts(raw)
        feedback = "Editör yanıtı JSON olarak ayrıştırılamadı; temizlenmiş metin kullanıldı."

    return ReviewResult(
        section_title=section_title,
        edited_content=edited_content,
        feedback=feedback,
        approved=approved,
        corrections=corrections,
    )


# ══════════════════════════════════════════════════════════════════════
#  ANA PİPELİNE  —  SSE-Uyumlu Asenkron Generator
# ══════════════════════════════════════════════════════════════════════

async def generate_section_with_agents(
    section_title: str,
    project_summary: str,
    *,
    n_results: int = 5,
) -> AsyncGenerator[dict[str, Any], None]:
    """
    Tek bir bölüm için otonom ajan zincirini çalıştırır ve her adımda
    durum bilgisini yield eden asenkron generator.

    Akış:  Araştırmacı  →  Yazar  →  Editör

    Her yield edilen nesne SSE (Server-Sent Events) ile uyumlu bir dict:
    ```
    {"event": "status",  "agent": "researcher", "message": "..."}
    {"event": "status",  "agent": "writer",     "message": "..."}
    {"event": "status",  "agent": "reviewer",   "message": "..."}
    {"event": "result",  "section_title": "...", "data": {...}}
    ```

    Parametreler
    ------------
    section_title : str
        Yazılacak bölümün başlığı.
    project_summary : str
        Projenin genel özeti.
    n_results : int
        ChromaDB'den çekilecek referans chunk sayısı.

    Yields
    ------
    dict[str, Any]
        Her adımın durum bilgisi veya nihai sonuç.
    """

    # ── Aşama 1: Araştırmacı Ajan ────────────────────────────────────
    yield {
        "event": "status",
        "agent": "researcher",
        "message": f"🔍 Araştırmacı dokümanları tarıyor: '{section_title}'...",
        "phase": "started",
    }

    research = await researcher_agent(
        section_title,
        project_summary,
        n_results=n_results,
    )

    yield {
        "event": "status",
        "agent": "researcher",
        "message": (
            f"✅ Araştırmacı tamamladı — {len(research.raw_chunks)} referans "
            f"bulundu, bağlam özeti hazırlandı."
        ),
        "phase": "completed",
        "sources_found": len(research.sources),
    }

    # ── Ajan geçişi: Araştırmacı → Yazar (rate-limit koruması) ─────
    await asyncio.sleep(_INTER_AGENT_DELAY)

    # ── Aşama 2: Yazar Ajan ──────────────────────────────────────────
    yield {
        "event": "status",
        "agent": "writer",
        "message": f"✍️ Yazar bölüm taslağını oluşturuyor: '{section_title}'...",
        "phase": "started",
    }

    draft = await writer_agent(section_title, research)

    yield {
        "event": "status",
        "agent": "writer",
        "message": (
            f"✅ Yazar tamamladı — {len(draft.content)} karakter, "
            f"{len(draft.content.split(chr(10)))} satır yazıldı."
        ),
        "phase": "completed",
        "char_count": len(draft.content),
    }

    # ── Ajan geçişi: Yazar → Editör (rate-limit koruması) ──────────
    await asyncio.sleep(_INTER_AGENT_DELAY)

    # ── Aşama 3: Editör Ajan ─────────────────────────────────────────
    yield {
        "event": "status",
        "agent": "reviewer",
        "message": f"🔍 Editör metni inceliyor: '{section_title}'...",
        "phase": "started",
    }

    review = await reviewer_agent(
        section_title,
        draft.content,
        references_used=draft.references_used,
    )

    status_emoji = "✅" if review.approved else "⚠️"
    yield {
        "event": "status",
        "agent": "reviewer",
        "message": (
            f"{status_emoji} Editör tamamladı — "
            f"{'Onaylandı' if review.approved else 'Düzeltmeler uygulandı'}"
            f"{f' ({len(review.corrections)} düzeltme)' if review.corrections else ''}"
        ),
        "phase": "completed",
        "approved": review.approved,
        "correction_count": len(review.corrections),
    }

    # ── Nihai Sonuç ───────────────────────────────────────────────────
    # Frontend data.edited_content ve data.content'i üst düzeyde bekler.
    yield {
        "event": "result",
        "section_title": section_title,
        "data": {
            # ── düz (flat) alanlar — frontend bunları okur ────────
            "edited_content": review.edited_content,
            "content": draft.content,
            "feedback": review.feedback,
            # ── detaylı alt bilgiler ──────────────────────────────
            "research": {
                "context_summary": research.context_summary,
                "sources": research.sources,
                "chunk_count": len(research.raw_chunks),
            },
            "draft": {
                "content": draft.content,
                "references_used": draft.references_used,
            },
            "review": {
                "edited_content": review.edited_content,
                "feedback": review.feedback,
                "approved": review.approved,
                "corrections": review.corrections,
            },
        },
    }
