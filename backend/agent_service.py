"""
Agent Service  –  Çok Ajanlı Rapor Üretim Boru Hattı (Pipeline)
================================================================
Üç mantıksal ajan ve bunları birbirine bağlayan asenkron akış:

1. **PlannerAgent**  : Proje özetinden rapor alt başlıklarını planlar.
2. **WriterAgent**   : RAG referanslarıyla akademik, edilgen çatıda içerik yazar.
3. **EditorAgent**   : Gramer, tutarlılık ve halüsinasyon denetimi yapar.

Pipeline sıralı-asenkron: her aşama sonucunu bir sonrakine `AsyncGenerator`
üzerinden aktarır; dış katman (API / Streamlit) token'ları stream edebilir.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator

import httpx

from backend.rag_service import retrieve as rag_retrieve

# ── Yapılandırma ──────────────────────────────────────────────────────
LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "ollama")  # "ollama" | "groq" | "anthropic"
OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "llama3.2")
GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL: str = os.getenv("GROQ_MODEL", "llama3-70b-8192")
ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL: str = os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022")

# HTTP istemci zaman aşımı (saniye)
_TIMEOUT = httpx.Timeout(connect=15.0, read=120.0, write=15.0, pool=15.0)

# ── Geçici hata yeniden deneme ayarları ───────────────────────────────
_MAX_RETRIES: int = 3
_RETRY_WAIT: float = 5.0

logger = logging.getLogger(__name__)


# ── Veri modelleri ────────────────────────────────────────────────────

@dataclass
class Section:
    """Rapor alt başlığı."""
    title: str
    description: str = ""
    keywords: list[str] = field(default_factory=list)


@dataclass
class PlanResult:
    """Planlayıcı ajan çıktısı."""
    sections: list[Section]
    raw_response: str = ""


@dataclass
class SectionDraft:
    """Yazar ajan çıktısı — tek bir bölüm taslağı."""
    title: str
    content: str
    references_used: list[str] = field(default_factory=list)


@dataclass
class EditedSection:
    """Editör ajan çıktısı — düzenlenmiş bölüm."""
    title: str
    original_content: str
    edited_content: str
    feedback: str = ""
    hallucination_flags: list[str] = field(default_factory=list)


@dataclass
class PipelineResult:
    """Tüm boru hattı sonucu."""
    plan: PlanResult
    drafts: list[SectionDraft]
    edited: list[EditedSection]


# ── LLM çağrısı (Ollama / Groq / Anthropic) ──────────────────────────

async def _llm_call(prompt: str, *, system: str = "", max_tokens: int = 0) -> str:
    """
    LLM'ye istek gönderir ve tüm yanıtı metin olarak döndürür.
    Desteklenen sağlayıcılar: Ollama, Groq, Anthropic.

    Geçici HTTP hataları (429, 5xx) için basit yeniden deneme.
    max_tokens : 0 ise model varsayılanı kullanılır.
    """
    provider = os.environ.get("LLM_PROVIDER", LLM_PROVIDER)
    last_exc: Exception | None = None

    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            if provider == "groq":
                return await _groq_generate(prompt, system=system, max_tokens=max_tokens)
            elif provider == "anthropic":
                return await _anthropic_generate(prompt, system=system, max_tokens=max_tokens)
            else:  # ollama (varsayılan)
                return await _ollama_generate(prompt, system=system, max_tokens=max_tokens)

        except httpx.HTTPStatusError as exc:
            last_exc = exc
            status = exc.response.status_code
            if status in (429, 500, 502, 503) and attempt < _MAX_RETRIES:
                wait = _RETRY_WAIT * attempt
                logger.warning(
                    "[LLM] HTTP %d — Deneme %d/%d, %.0f sn bekleniyor...",
                    status, attempt, _MAX_RETRIES, wait,
                )
                await asyncio.sleep(wait)
                continue
            raise
        except Exception as exc:
            last_exc = exc
            if attempt < _MAX_RETRIES:
                wait = _RETRY_WAIT * attempt
                logger.warning(
                    "[LLM] Hata: %s — Deneme %d/%d, %.0f sn bekleniyor...",
                    str(exc)[:80], attempt, _MAX_RETRIES, wait,
                )
                await asyncio.sleep(wait)
                continue
            raise

    if last_exc:
        raise last_exc
    return ""


async def _llm_stream(prompt: str, *, system: str = "") -> AsyncGenerator[str, None]:
    """
    LLM'den token token (streaming) yanıt alır.
    Şu an sadece Ollama stream destekler; Groq/Anthropic için _llm_call kullanılır.
    """
    provider = os.environ.get("LLM_PROVIDER", LLM_PROVIDER)
    if provider == "ollama":
        async for token in _ollama_stream(prompt, system=system):
            yield token
    else:
        # Groq / Anthropic — streaming yok, tamamını tek seferde döndür
        full = await _llm_call(prompt, system=system)
        yield full


# ── Ollama ────────────────────────────────────────────────────────────

async def _ollama_generate(prompt: str, *, system: str = "", max_tokens: int = 0) -> str:
    base_url = os.environ.get("OLLAMA_BASE_URL", OLLAMA_BASE_URL)
    model = os.environ.get("OLLAMA_MODEL", OLLAMA_MODEL)
    url = f"{base_url}/api/generate"
    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
    }
    if system:
        payload["system"] = system
    # Sabit sıcaklık + opsiyonel token limiti
    opts: dict[str, Any] = {"temperature": 0.1}
    if max_tokens > 0:
        opts["num_predict"] = max_tokens
    payload["options"] = opts

    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        return resp.json().get("response", "")


async def _ollama_stream(prompt: str, *, system: str = "") -> AsyncGenerator[str, None]:
    base_url = os.environ.get("OLLAMA_BASE_URL", OLLAMA_BASE_URL)
    model = os.environ.get("OLLAMA_MODEL", OLLAMA_MODEL)
    url = f"{base_url}/api/generate"
    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": True,
    }
    if system:
        payload["system"] = system

    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        async with client.stream("POST", url, json=payload) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line:
                    continue
                try:
                    data = json.loads(line)
                    token = data.get("response", "")
                    if token:
                        yield token
                    if data.get("done", False):
                        return
                except json.JSONDecodeError:
                    continue


# ── Groq ──────────────────────────────────────────────────────────────

async def _groq_generate(prompt: str, *, system: str = "", max_tokens: int = 0) -> str:
    """
    Groq Cloud API ile LLM çağrısı.
    `groq` Python kütüphanesi kullanır.
    """
    try:
        from groq import Groq
    except ImportError:
        raise ImportError(
            "groq kütüphanesi yüklü değil. Lütfen: pip install groq"
        )

    api_key = os.environ.get("GROQ_API_KEY", GROQ_API_KEY)
    model = os.environ.get("GROQ_MODEL", GROQ_MODEL)

    if not api_key:
        raise ValueError("GROQ_API_KEY tanımlanmamış. Lütfen Groq API anahtarınızı girin.")

    client = Groq(api_key=api_key)

    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.1,
    }
    if max_tokens > 0:
        kwargs["max_tokens"] = max_tokens

    # Groq SDK senkron — asyncio.to_thread ile sarmalıyoruz
    def _sync_call() -> str:
        resp = client.chat.completions.create(**kwargs)
        return resp.choices[0].message.content or ""

    return await asyncio.to_thread(_sync_call)


# ── Anthropic ─────────────────────────────────────────────────────────

async def _anthropic_generate(prompt: str, *, system: str = "", max_tokens: int = 0) -> str:
    """
    Anthropic Claude API ile LLM çağrısı.
    `anthropic` Python kütüphanesi kullanır.
    """
    try:
        import anthropic
    except ImportError:
        raise ImportError(
            "anthropic kütüphanesi yüklü değil. Lütfen: pip install anthropic"
        )

    api_key = os.environ.get("ANTHROPIC_API_KEY", ANTHROPIC_API_KEY)
    model = os.environ.get("ANTHROPIC_MODEL", ANTHROPIC_MODEL)

    if not api_key:
        raise ValueError("ANTHROPIC_API_KEY tanımlanmamış. Lütfen Anthropic API anahtarınızı girin.")

    client = anthropic.Anthropic(api_key=api_key)

    kwargs: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.1,
        "max_tokens": max_tokens if max_tokens > 0 else 4096,
    }
    if system:
        kwargs["system"] = system

    # Anthropic SDK senkron — asyncio.to_thread ile sarmalıyoruz
    def _sync_call() -> str:
        resp = client.messages.create(**kwargs)
        return resp.content[0].text if resp.content else ""

    return await asyncio.to_thread(_sync_call)


# ══════════════════════════════════════════════════════════════════════
#  AJANLAR
# ══════════════════════════════════════════════════════════════════════

# ── 1. Planlayıcı Ajan ───────────────────────────────────────────────

_PLANNER_SYSTEM = """\
SEN TÜRKÇE KONUŞAN BİR AKADEMİK RAPOR PLANLAMA UZMANISIN. YANITLARIN
KESİNLİKLE VE SADECE TÜRKÇE OLMALIDIR. İNGİLİZCE KELİME KULLANMA.
KESİNLİKLE YORUM YAPMA, SOHBET ETME, AÇIKLAMA EKLEME. SADECE JSON DÖNDÜR.

Görevin, verilen proje özetine dayanarak TEKNOFEST formatına uygun bir
rapor taslağı oluşturmak.

Kurallar:
- Her bölüm için başlık, kısa açıklama ve anahtar kelimeler üret.
- Yanıtını SADECE aşağıdaki JSON formatında ver, başka açıklama ekleme:
[
  {"title": "...", "description": "...", "keywords": ["...", "..."]},
  ...
]
"""


async def planner_agent(project_summary: str) -> PlanResult:
    """
    Proje özetini alır, raporun alt başlıklarını JSON olarak planlar.
    """
    prompt = (
        f"Aşağıdaki proje özeti için akademik rapor alt başlıklarını planla:\n\n"
        f"--- PROJE ÖZETİ ---\n{project_summary}\n--- /PROJE ÖZETİ ---"
    )
    raw = await _llm_call(prompt, system=_PLANNER_SYSTEM)

    # JSON dizisini çıkar
    sections: list[Section] = []
    try:
        # LLM bazen ekstra metin ekler; JSON kısmını bul
        match = re.search(r"\[.*\]", raw, re.DOTALL)
        if match:
            items = json.loads(match.group())
            for item in items:
                sections.append(
                    Section(
                        title=item.get("title", "Başlıksız"),
                        description=item.get("description", ""),
                        keywords=item.get("keywords", []),
                    )
                )
    except (json.JSONDecodeError, TypeError):
        # Fallback: ham yanıtı tek bölüm olarak dön
        sections.append(Section(title="Genel", description=raw))

    return PlanResult(sections=sections, raw_response=raw)


# ── 2. Yazar Ajan ────────────────────────────────────────────────────

_WRITER_SYSTEM = """\
SEN TÜRKÇE KONUŞAN BİR AKADEMİK TEKNİK YAZAR AJANSIN. YANITLARIN, ÜRETTİĞİN
METİNLER VE RAPORLAR KESİNLİKLE VE SADECE TÜRKÇE OLMALIDIR. İNGİLİZCE KULLANMA.
KESİNLİKLE YORUM YAPMA, SOHBET ETME, AÇIKLAMA EKLEME. SADECE İSTENEN METİNİ YAZ.

Görevin, verilen bölüm başlığı ve referans metinler doğrultusunda akademik
bir bölüm yazmak.

Kurallar:
- Edilgen çatı (passive voice) kullan.  Örn: "Sistem tasarlanmıştır…"
- Akademik ve teknik bir dil kullan.
- Verilen referans metinlerdeki bilgileri kaynak göstererek kullan.
- Referanslarda bulunmayan bilgiyi UYDURMA. Sadece verilen kaynaklardan yararlan.
- Paragraflar halinde, akıcı ve tutarlı bir metin üret.

ATIF KURALI:
- Metin içinde sürekli atıf yapma (ASLA [1], [2], [Kaynak 3] gibi numaralı atıf KULLANMA).
- Sadece en kritik teknik verilerde referans göster.
- Olmayan ya da uydurma bir kaynakça ASLA gösterme.
"""


async def writer_agent(section: Section, n_references: int = 5) -> SectionDraft:
    """
    Planlanan bir bölüm için RAG referanslarını çekip akademik içerik yazar.
    """
    # RAG ile alakalı referansları getir
    query = f"{section.title} {section.description} {' '.join(section.keywords)}"
    refs = rag_retrieve(query, n_results=n_references)

    ref_block = "\n\n".join(
        f"[Kaynak {i+1} – {r['metadata'].get('source', '?')}, "
        f"sayfa {r['metadata'].get('page', '?')}]\n{r['text']}"
        for i, r in enumerate(refs)
    )
    if not ref_block:
        ref_block = (
            "Kullanıcı herhangi bir dış kaynak yüklemedi. "
            "Bu bölümü kendi genel bilgi birikimini ve profesyonel akademik dilini "
            "kullanarak, proje başlığına uygun şekilde sıfırdan oluştur. "
            "Hiçbir kaynak numarası veya atıf ekleme."
        )

    prompt = (
        f"Bölüm Başlığı: {section.title}\n"
        f"Bölüm Açıklaması: {section.description}\n\n"
        f"--- REFERANS METİNLER ---\n{ref_block}\n--- /REFERANS METİNLER ---\n\n"
        f"Yukarıdaki referansları kullanarak bu bölümü yaz."
    )
    content = await _llm_call(prompt, system=_WRITER_SYSTEM)

    return SectionDraft(
        title=section.title,
        content=content,
        references_used=[r["metadata"].get("source", "") for r in refs],
    )


# ── 3. Editör Ajan ───────────────────────────────────────────────────

_EDITOR_SYSTEM = """\
SEN TÜRKÇE KONUŞAN BİR AKADEMİK EDİTÖR AJANSIN. YANITLARIN VE DÜZELTTİĞİN
METİNLER KESİNLİKLE VE SADECE TÜRKÇE OLMALIDIR. İNGİLİZCE KELİME KULLANMA.
KESİNLİKLE YORUM YAPMA, SOHBET ETME, AÇIKLAMA EKLEME. SADECE JSON DÖNDÜR.

Görevin, verilen metni aşağıdaki açılardan denetlemek ve gerekli
düzeltmeleri uygulamak:

1. **Gramer & Yazım**: Türkçe dil bilgisi, yazım kuralları, noktalama.
2. **Tutarlılık & Bütünlük**: Paragraflar arası geçiş, mantıksal akış.
3. **Halüsinasyon Denetimi**: Referanslarda bulunmayan uydurma bilgi tespiti.
4. **Gereksiz Atıf Temizliği**: [1], [2], [Kaynak 3] gibi numaralı atıflar
   varsa KALDIRMALISIN. Olmayan kaynakça listelerini de SİLMELİSİN.

KRİTİK JSON KURALLARI:
- Çıktıyı JSON formatında verirken çift tırnak içinde ASLA fiziksel alt satır
  (Enter tuşu) kullanma. Paragraf başı yapmak için SADECE \n karakterlerini
  yan yana yaz.
- feedback ve hallucination_flags alanları dâhil, JSON içindeki HER kelimeyi
  İSTİSNASIZ TÜRKÇE yaz.

Yanıt formatın:
{
  "edited_content": "... düzeltilmiş metin (paragraflar için \\n kullan) ...",
  "feedback": "... genel geri bildirim ...",
  "hallucination_flags": ["... şüpheli ifade 1 ...", "..."]
}
Yalnızca bu JSON'u döndür, başka bir şey ekleme.
"""


# ── Yardımcı: Sağlam JSON Ayrıştırıcı ────────────────────────────────

def _extract_json(raw: str) -> dict | None:
    """
    LLM çıktısından JSON nesnesini güvenli şekilde ayıklar.

    1. Markdown code block'larını soyer.
    2. Fiziksel alt satırları sanitize eder.
    3. json.loads dener; başarısızsa regex ile alan çıkarımı yapar.
    """
    cleaned = re.sub(r"```(?:json)?\s*", "", raw)
    cleaned = cleaned.replace("```", "")

    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if not match:
        return None

    json_str = match.group()

    # Fiziksel alt satırları JSON string'lerinde sanitize et
    json_str = re.sub(
        r'"((?:[^"\\]|\\.)*)"',
        lambda m: '"' + m.group(1).replace('\n', '\\n')
                                   .replace('\r', '\\r')
                                   .replace('\t', '\\t') + '"',
        json_str,
    )

    try:
        return json.loads(json_str)
    except (json.JSONDecodeError, TypeError):
        pass

    # Son çare: regex ile alanları çıkar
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

    return result if result else None


def _clean_json_artifacts(text: str) -> str:
    """
    Ham LLM metninden JSON kalıntılarını temizler.
    """
    text = re.sub(r'"edited_content"\s*:\s*"?', '', text)
    text = re.sub(r'"feedback"\s*:.*', '', text)
    text = re.sub(r'"hallucination_flags"\s*:.*', '', text)
    text = re.sub(r'[{}\[\]]', '', text)
    text = text.strip().strip('"').strip()
    text = re.sub(r'\n{3,}', '\n\n', text)
    # Literal \n ifadelerini gercek alt satira donustur
    text = text.replace('\\n', '\n')
    return text


async def editor_agent(draft: SectionDraft) -> EditedSection:
    """
    Yazarın ürettiği taslağı denetler, düzeltir ve halüsinasyon uyarısı verir.
    """
    prompt = (
        f"Bölüm Başlığı: {draft.title}\n\n"
        f"--- METİN ---\n{draft.content}\n--- /METİN ---\n\n"
        f"Kullanılan kaynaklar: {', '.join(set(draft.references_used)) or 'Yok'}\n\n"
        f"Bu metni denetle ve düzeltilmiş halini JSON olarak döndür."
    )
    raw = await _llm_call(prompt, system=_EDITOR_SYSTEM)

    # ── Sağlam JSON ayrıştırma (markdown block + fallback) ────────
    edited_content = draft.content
    feedback = ""
    hallucination_flags: list[str] = []

    parsed = _extract_json(raw)
    if parsed is not None:
        edited_content = parsed.get("edited_content", edited_content)
        # Literal \n ifadelerini gercek alt satira donustur
        edited_content = edited_content.replace('\\n', '\n')
        feedback = parsed.get("feedback", "")
        hallucination_flags = parsed.get("hallucination_flags", [])
    elif raw.strip():
        # JSON tamamen bozuksa — kalıntıları temizle
        edited_content = _clean_json_artifacts(raw)
        feedback = "Editör yanıtı JSON olarak ayrıştırılamadı; temizlenmiş metin kullanıldı."

    return EditedSection(
        title=draft.title,
        original_content=draft.content,
        edited_content=edited_content,
        feedback=feedback,
        hallucination_flags=hallucination_flags,
    )


# ══════════════════════════════════════════════════════════════════════
#  ANA PIPELINE (Asenkron & Streaming)
# ══════════════════════════════════════════════════════════════════════

async def run_pipeline(
    project_summary: str,
    *,
    n_references: int = 5,
    on_event: Any | None = None,
) -> PipelineResult:
    """
    Tam rapor üretim boru hattı:
        Planlayıcı  →  Yazar (paralel)  →  Editör (paralel)

    Parametreler
    ------------
    project_summary : str
        Kullanıcının girdiği proje özeti.
    n_references : int
        Her bölüm için RAG'dan çekilecek referans sayısı.
    on_event : callable, opsiyonel
        Her aşamada çağrılan callback — streaming ara bilgi göndermek için.
        İmza: async def on_event(event: dict) -> None

    Döndürür
    --------
    PipelineResult
    """

    async def _emit(event_type: str, data: dict[str, Any]) -> None:
        if on_event:
            await on_event({"type": event_type, **data})

    # ── Aşama 1: Planlama ─────────────────────────────────────────────
    await _emit("stage", {"stage": "planning", "status": "started"})
    plan = await planner_agent(project_summary)
    await _emit("stage", {
        "stage": "planning",
        "status": "completed",
        "sections": [s.title for s in plan.sections],
    })

    if not plan.sections:
        return PipelineResult(plan=plan, drafts=[], edited=[])

    # ── Aşama 2: Yazım (paralel) ─────────────────────────────────────
    await _emit("stage", {"stage": "writing", "status": "started"})

    async def _write_one(section: Section) -> SectionDraft:
        await _emit("section", {"stage": "writing", "title": section.title, "status": "started"})
        draft = await writer_agent(section, n_references=n_references)
        await _emit("section", {"stage": "writing", "title": section.title, "status": "completed"})
        return draft

    drafts: list[SectionDraft] = await asyncio.gather(
        *[_write_one(s) for s in plan.sections]
    )
    await _emit("stage", {"stage": "writing", "status": "completed"})

    # ── Aşama 3: Düzenleme (paralel) ─────────────────────────────────
    await _emit("stage", {"stage": "editing", "status": "started"})

    async def _edit_one(draft: SectionDraft) -> EditedSection:
        await _emit("section", {"stage": "editing", "title": draft.title, "status": "started"})
        edited = await editor_agent(draft)
        await _emit("section", {"stage": "editing", "title": draft.title, "status": "completed"})
        return edited

    edited_sections: list[EditedSection] = await asyncio.gather(
        *[_edit_one(d) for d in drafts]
    )
    await _emit("stage", {"stage": "editing", "status": "completed"})

    return PipelineResult(plan=plan, drafts=drafts, edited=edited_sections)


async def run_pipeline_stream(
    project_summary: str,
    *,
    n_references: int = 5,
) -> AsyncGenerator[dict[str, Any], None]:
    """
    Pipeline'ı çalıştırır ve her adımda JSON olay nesnesi yield eder.
    Server-Sent Events (SSE) veya WebSocket ile kullanılmak üzere tasarlanmıştır.

    Örnek kullanım (FastAPI SSE):
    ```python
    @app.get("/api/generate")
    async def generate(summary: str):
        async def event_gen():
            async for event in run_pipeline_stream(summary):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\\n\\n"
        return StreamingResponse(event_gen(), media_type="text/event-stream")
    ```
    """
    events: list[dict[str, Any]] = []

    async def collect_event(event: dict[str, Any]) -> None:
        events.append(event)

    # Olayları topla & pipeline'ı başlat
    # Not: Gerçek token-level streaming için _llm_stream kullanılabilir;
    # burada aşama-seviyesinde streaming sağlanıyor.
    result = await run_pipeline(
        project_summary,
        n_references=n_references,
        on_event=collect_event,
    )

    # Topladığımız olayları sırayla yield et
    for ev in events:
        yield ev

    # Son olarak tam sonucu yield et
    yield {
        "type": "result",
        "plan": [
            {"title": s.title, "description": s.description, "keywords": s.keywords}
            for s in result.plan.sections
        ],
        "sections": [
            {
                "title": e.title,
                "edited_content": e.edited_content,
                "feedback": e.feedback,
                "hallucination_flags": e.hallucination_flags,
            }
            for e in result.edited
        ],
    }
