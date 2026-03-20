"""
AkademikRaporOtonomu – 5 Sayfalık Modern Streamlit Arayüzü
===========================================================
Sidebar radio ile kontrol edilen 5 ana sayfa:
  1. 📚 Veri Odası          – PDF yükleme & ChromaDB yönetimi
  2. ⚙️ Proje & Şablon      – Şablon seçimi & proje bilgileri
  3. 🧠 Otonom Üretim        – SSE ile canlı ajan takibi
  4. 📊 Akıllı Grafikler     – AI graf. veri üretimi & önizleme
  5. 📥 Düzenleme & Dışa Aktar – Human-in-the-loop edit & DOCX
"""

from __future__ import annotations

import base64
import json
import os
import sys
import threading
import time
from pathlib import Path

# ── Proje kök dizinini Python yoluna ekle ─────────────────────────────
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import requests
import streamlit as st

# Backend servisleri
from backend.rag_service import (
    ingest_pdf,
    list_sources,
    collection_stats,
    delete_source,
)
from backend.templates import TEMPLATES, list_templates

# ══════════════════════════════════════════════════════════════════════
#  SAYFA YAPILANDIRMASI & GENEL CSS
# ══════════════════════════════════════════════════════════════════════

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")

st.set_page_config(
    page_title="AkademikRaporOtonomu",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Session State varsayılanları ──────────────────────────────────────
_DEFAULTS: dict = {
    "project_name": "",
    "team_name": "",
    "project_summary": "",
    "selected_template_key": "teknofest",
    "report_data": [],
    "generation_done": False,
    "charts": [],
    "llm_provider": "ollama",
    "ollama_model": "gpt-oss:120b-cloud",
    "groq_api_key": "",
    "groq_model": "llama3-70b-8192",
    "anthropic_api_key": "",
    "anthropic_model": "claude-3-5-sonnet-20241022",
    "ai_chart_json": "",
    # Background generation state
    "bg_generation_running": False,
    "bg_generation_status": "",
    "bg_generation_progress": 0,
    "bg_generation_current_section": 0,
    "bg_generation_total_sections": 0,
    "bg_generation_errors": [],
}
for _k, _v in _DEFAULTS.items():
    if _k not in st.session_state:
        st.session_state[_k] = _v


def _go_to_page(page_name: str) -> None:
    """on_click callback — widget key'e bağlı state'i callback içinde günceller."""
    st.session_state.nav_page = page_name

# ── Grafik türleri & örnek JSON ───────────────────────────────────────
CHART_TYPES: dict[str, dict] = {
    "pie": {
        "label": "🥧 Pasta Grafik",
        "sample": json.dumps({
            "title": "Teknoloji Dağılımı",
            "labels": ["Yapay Zeka", "Robotik", "IoT", "Bulut"],
            "values": [35, 25, 20, 20],
        }, ensure_ascii=False, indent=2),
    },
    "bar": {
        "label": "📊 Çubuk Grafik",
        "sample": json.dumps({
            "title": "Aylık İlerleme",
            "labels": ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs"],
            "values": [12, 19, 8, 25, 15],
        }, ensure_ascii=False, indent=2),
    },
    "radar": {
        "label": "🕸️ Radar Grafik",
        "sample": json.dumps({
            "title": "Performans Metrikleri",
            "labels": ["Hız", "Doğruluk", "Verimlilik", "Güvenilirlik", "Maliyet"],
            "values": [85, 70, 90, 80, 60],
        }, ensure_ascii=False, indent=2),
    },
    "timeline": {
        "label": "📅 Zaman Çizelgesi",
        "sample": json.dumps({
            "title": "Proje Takvimi",
            "events": [
                {"label": "Araştırma", "start": 0, "end": 3},
                {"label": "Tasarım", "start": 2, "end": 5},
                {"label": "Geliştirme", "start": 4, "end": 9},
                {"label": "Test", "start": 8, "end": 11},
                {"label": "Sunum", "start": 11, "end": 12},
            ],
        }, ensure_ascii=False, indent=2),
    },
    "architecture": {
        "label": "🏗️ Mimari Diyagram",
        "sample": json.dumps({
            "title": "Sistem Mimarisi",
            "boxes": [
                {"label": "Frontend", "x": 0.15, "y": 0.5},
                {"label": "API", "x": 0.4, "y": 0.5},
                {"label": "LLM", "x": 0.65, "y": 0.7},
                {"label": "ChromaDB", "x": 0.65, "y": 0.3},
                {"label": "DOCX", "x": 0.9, "y": 0.5},
            ],
        }, ensure_ascii=False, indent=2),
    },
    "flowchart": {
        "label": "🔀 Akış Diyagramı",
        "sample": json.dumps({
            "title": "Veri İşleme Akışı",
            "boxes": [
                {"label": "PDF Yükle", "x": 0.1, "y": 0.5},
                {"label": "Parçala", "x": 0.3, "y": 0.5},
                {"label": "Vektörle", "x": 0.5, "y": 0.5},
                {"label": "Sorgula", "x": 0.7, "y": 0.5},
                {"label": "Rapor", "x": 0.9, "y": 0.5},
            ],
        }, ensure_ascii=False, indent=2),
    },
}

# ── Custom CSS ────────────────────────────────────────────────────────
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap');

/* ═══════════════════════════════════════════════════════════════
   0. STREAMLIT CHROME — TAMAMEN GİZLE
   ═══════════════════════════════════════════════════════════════ */
#MainMenu {visibility: hidden !important;}
header[data-testid="stHeader"] {display: none !important;}
footer {display: none !important;}
div[data-testid="stDecoration"] {display: none !important;}
.viewerBadge_container__r5tak {display: none !important;}

/* ═══════════════════════════════════════════════════════════════
   1. CSS DEĞİŞKENLERİ (Design Tokens)
   ═══════════════════════════════════════════════════════════════ */
:root {
    --bg-primary: #0E1117;
    --bg-secondary: #1E2130;
    --bg-card: rgba(30, 33, 48, 0.65);
    --bg-card-solid: #1E2130;
    --accent-1: #6C63FF;
    --accent-2: #8B83FF;
    --accent-3: #00cec9;
    --accent-gradient: linear-gradient(135deg, #6C63FF 0%, #8B83FF 50%, #00cec9 100%);
    --text-primary: #FAFAFA;
    --text-secondary: #9d9db5;
    --border-color: rgba(255, 255, 255, 0.1);
    --border-glow: rgba(108, 99, 255, 0.4);
    --shadow-sm: 0 2px 8px rgba(0,0,0,0.25);
    --shadow-md: 0 4px 20px rgba(0,0,0,0.35);
    --shadow-lg: 0 8px 32px rgba(108,99,255,0.2);
    --shadow-glow: 0 4px 20px rgba(108,99,255,0.4);
    --radius-sm: 10px;
    --radius-md: 14px;
    --radius-lg: 18px;
    --radius-pill: 30px;
    --success: #00b894;
    --warning: #fdcb6e;
    --danger: #e17055;
    --transition-fast: 0.2s cubic-bezier(0.4,0,0.2,1);
    --transition-med: 0.3s cubic-bezier(0.4,0,0.2,1);
}

/* ═══════════════════════════════════════════════════════════════
   2. ANA ARKA PLAN — Koyu Lacivert → Siyah Gradient
   ═══════════════════════════════════════════════════════════════ */
.stApp {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
    background: linear-gradient(135deg, #0f172a 0%, #000000 100%) !important;
    background-attachment: fixed !important;
}

/* ═══════════════════════════════════════════════════════════════
   3. HEADER BAR
   ═══════════════════════════════════════════════════════════════ */
.header-bar {
    background: rgba(30, 33, 48, 0.45);
    border: 1px solid var(--border-color);
    border-radius: var(--radius-lg); padding: 28px 36px; margin-bottom: 28px;
    backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
    box-shadow: var(--shadow-md);
}
.header-bar h1 {
    background: var(--accent-gradient);
    -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    font-weight: 800; font-size: 2rem; margin: 0 0 6px 0; letter-spacing: -0.5px;
}
.header-bar p { color: var(--text-secondary); font-size: 1rem; margin: 0; }

/* ═══════════════════════════════════════════════════════════════
   4. GLASS CARD — Buzlu Cam Kartlar
   ═══════════════════════════════════════════════════════════════ */
.glass-card {
    background: rgba(30, 33, 48, 0.5);
    border: 1px solid var(--border-color);
    border-radius: var(--radius-lg); padding: 22px 26px; margin-bottom: 18px;
    backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px);
    box-shadow: var(--shadow-sm);
    transition: transform var(--transition-med), box-shadow var(--transition-med), border-color var(--transition-med);
}
.glass-card:hover {
    transform: translateY(-3px);
    box-shadow: var(--shadow-lg);
    border-color: var(--border-glow);
}
.glass-card h3 {
    color: var(--accent-2); font-weight: 700; font-size: 1.1rem; margin: 0 0 10px 0;
}

/* ═══════════════════════════════════════════════════════════════
   5. STAT BADGES
   ═══════════════════════════════════════════════════════════════ */
.stat-badge {
    display: inline-flex; align-items: center; gap: 8px;
    background: rgba(108,99,255,0.12);
    border: 1px solid var(--border-color);
    border-radius: var(--radius-sm); padding: 10px 18px; margin: 4px;
    font-size: 0.92rem; color: var(--text-primary);
    box-shadow: var(--shadow-sm);
    backdrop-filter: blur(8px);
}
.stat-badge .stat-value { font-weight: 700; color: var(--accent-3); font-size: 1.15rem; }

/* ═══════════════════════════════════════════════════════════════
   6. SECTION TITLE & REPORT SECTION
   ═══════════════════════════════════════════════════════════════ */
.section-title {
    display: flex; align-items: center; gap: 10px;
    font-size: 1.25rem; font-weight: 700; color: var(--text-primary);
    margin: 24px 0 14px 0; padding-bottom: 10px;
    border-bottom: 2px solid var(--border-color);
}

.report-section {
    background: rgba(30, 33, 48, 0.55);
    border: 1px solid var(--border-color);
    border-radius: var(--radius-lg); padding: 22px 26px; margin-bottom: 16px;
    backdrop-filter: blur(10px);
    box-shadow: var(--shadow-sm);
}
.report-section h4 {
    color: var(--accent-2); font-weight: 700; font-size: 1.05rem;
    margin: 0 0 12px 0; padding-bottom: 8px;
    border-bottom: 1px solid rgba(139,131,255,0.2);
}

/* ═══════════════════════════════════════════════════════════════
   7. SOURCE CHIP
   ═══════════════════════════════════════════════════════════════ */
.source-chip {
    display: inline-flex; align-items: center; gap: 6px;
    background: rgba(108,99,255,0.1); border: 1px solid var(--border-color);
    border-radius: var(--radius-sm); padding: 6px 12px; margin: 3px 0;
    font-size: 0.85rem; color: var(--text-primary); width: 100%; box-sizing: border-box;
}

/* ═══════════════════════════════════════════════════════════════
   8. SIDEBAR — Glassmorphism (Buzlu Cam)
   ═══════════════════════════════════════════════════════════════ */
[data-testid="stSidebar"] {
    background-color: rgba(30, 33, 48, 0.5) !important;
    backdrop-filter: blur(10px) !important;
    -webkit-backdrop-filter: blur(10px) !important;
    border-right: 1px solid rgba(255,255,255,0.1) !important;
}
[data-testid="stSidebar"] > div:first-child {
    padding-top: 0.5rem !important;
}
.sidebar-brand {
    text-align: center; padding: 16px 0 22px 0;
    border-bottom: 1px solid var(--border-color); margin-bottom: 20px;
}
.sidebar-brand h2 {
    background: var(--accent-gradient);
    -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    font-weight: 800; font-size: 1.3rem; margin: 0;
}
.sidebar-brand p { color: var(--text-secondary); font-size: 0.8rem; margin: 4px 0 0 0; }

/* ═══════════════════════════════════════════════════════════════
   9. BUTTONS — Hap Şekilli, Hover Lift + Glow
   ═══════════════════════════════════════════════════════════════ */
div.stButton > button {
    background: #6C63FF !important;
    color: #fff !important;
    border: none !important;
    border-radius: var(--radius-pill) !important;
    padding: 0.6rem 2rem !important;
    font-weight: 700 !important;
    font-size: 0.92rem !important;
    letter-spacing: 0.3px;
    box-shadow: 0 4px 14px rgba(108,99,255,0.3) !important;
    transition: all var(--transition-med) !important;
}
div.stButton > button:hover {
    background: #7B73FF !important;
    transform: translateY(-2px) !important;
    box-shadow: var(--shadow-glow) !important;
}
div.stButton > button:active {
    transform: translateY(0) scale(0.97) !important;
}

/* Download butonları — Yeşil tonlu */
div.stDownloadButton > button {
    background: linear-gradient(135deg, #00b894 0%, #00cec9 100%) !important;
    color: #fff !important;
    border: none !important;
    border-radius: var(--radius-pill) !important;
    padding: 0.6rem 2rem !important;
    font-weight: 700 !important;
    box-shadow: 0 4px 14px rgba(0,206,201,0.3) !important;
    transition: all var(--transition-med) !important;
}
div.stDownloadButton > button:hover {
    transform: translateY(-2px) !important;
    box-shadow: 0 6px 24px rgba(0,206,201,0.45) !important;
}

/* ═══════════════════════════════════════════════════════════════
   10. INPUT / TEXTAREA / SELECTBOX — Transparan Koyu + Yuvarlak
   ═══════════════════════════════════════════════════════════════ */
div[data-testid="stTextInput"] input,
div[data-testid="stTextArea"] textarea,
div[data-testid="stSelectbox"] > div > div,
div[data-testid="stMultiSelect"] > div > div,
div[data-testid="stNumberInput"] input {
    background: rgba(255,255,255,0.05) !important;
    border: 1px solid rgba(255,255,255,0.1) !important;
    border-radius: var(--radius-sm) !important;
    color: var(--text-primary) !important;
    transition: border-color var(--transition-fast), box-shadow var(--transition-fast) !important;
}
div[data-testid="stTextInput"] input:focus,
div[data-testid="stTextArea"] textarea:focus {
    border-color: var(--accent-1) !important;
    box-shadow: 0 0 0 3px rgba(108,99,255,0.2) !important;
    outline: none !important;
}

/* Selectbox container */
div[data-testid="stSelectbox"] > div {
    border-radius: var(--radius-sm) !important;
}

textarea {
    border-radius: var(--radius-sm) !important;
    min-height: 120px;
    background: rgba(255,255,255,0.05) !important;
}

/* ═══════════════════════════════════════════════════════════════
   11. FILE UPLOADER — Glassmorphism Card
   ═══════════════════════════════════════════════════════════════ */
div[data-testid="stFileUploader"] {
    border: 2px dashed rgba(255,255,255,0.15) !important;
    border-radius: var(--radius-lg) !important;
    padding: 1rem !important;
    background: rgba(255,255,255,0.03) !important;
    box-shadow: var(--shadow-sm) !important;
    transition: border-color var(--transition-fast), background var(--transition-fast) !important;
}
div[data-testid="stFileUploader"]:hover {
    border-color: var(--accent-1) !important;
    background: rgba(108,99,255,0.06) !important;
}

/* ═══════════════════════════════════════════════════════════════
   12. EXPANDER — Buzlu Cam
   ═══════════════════════════════════════════════════════════════ */
div[data-testid="stExpander"] {
    border: 1px solid var(--border-color) !important;
    border-radius: var(--radius-md) !important;
    box-shadow: var(--shadow-sm) !important;
    overflow: hidden;
    background: rgba(255,255,255,0.03) !important;
}
div[data-testid="stExpander"] summary {
    font-weight: 600 !important;
}

/* ═══════════════════════════════════════════════════════════════
   13. TABS — Modern Alt Çizgi
   ═══════════════════════════════════════════════════════════════ */
div[data-testid="stTabs"] button {
    font-weight: 600 !important;
    padding: 0.6rem 1.2rem !important;
    border-radius: var(--radius-sm) var(--radius-sm) 0 0 !important;
    transition: color var(--transition-fast) !important;
}
div[data-testid="stTabs"] button[aria-selected="true"] {
    color: var(--accent-2) !important;
    border-bottom: 3px solid var(--accent-1) !important;
}

/* ═══════════════════════════════════════════════════════════════
   14. ALERT KUTULARI
   ═══════════════════════════════════════════════════════════════ */
div[data-testid="stAlert"] {
    border-radius: var(--radius-md) !important;
    box-shadow: var(--shadow-sm) !important;
    border-left-width: 4px !important;
    background: rgba(255,255,255,0.04) !important;
}

/* ═══════════════════════════════════════════════════════════════
   15. METRIC CARDS
   ═══════════════════════════════════════════════════════════════ */
div[data-testid="stMetric"] {
    background: rgba(30, 33, 48, 0.5) !important;
    border: 1px solid var(--border-color) !important;
    border-radius: var(--radius-md) !important;
    padding: 1rem 1.2rem !important;
    box-shadow: var(--shadow-sm) !important;
    backdrop-filter: blur(8px);
}
div[data-testid="stMetric"] label {
    color: var(--text-secondary) !important;
    font-weight: 500 !important;
}
div[data-testid="stMetric"] [data-testid="stMetricValue"] {
    color: var(--accent-3) !important;
    font-weight: 800 !important;
}

/* ═══════════════════════════════════════════════════════════════
   16. DATAFRAME / TABLE
   ═══════════════════════════════════════════════════════════════ */
div[data-testid="stDataFrame"] {
    border-radius: var(--radius-md) !important;
    box-shadow: var(--shadow-sm) !important;
    overflow: hidden;
}

/* ═══════════════════════════════════════════════════════════════
   17. PROGRESS BAR
   ═══════════════════════════════════════════════════════════════ */
div[data-testid="stProgress"] > div > div {
    background: var(--accent-gradient) !important;
    border-radius: 99px !important;
}

/* ═══════════════════════════════════════════════════════════════
   18. RADIO BUTTONS (Sidebar Nav) — Hover Slide
   ═══════════════════════════════════════════════════════════════ */
[data-testid="stSidebar"] div[role="radiogroup"] label {
    padding: 0.45rem 0.75rem !important;
    border-radius: var(--radius-sm) !important;
    transition: background var(--transition-fast), transform var(--transition-fast) !important;
    margin-bottom: 2px !important;
}
[data-testid="stSidebar"] div[role="radiogroup"] label:hover {
    background: rgba(108,99,255,0.15) !important;
    transform: translateX(4px);
}

/* ═══════════════════════════════════════════════════════════════
   19. DIVIDER
   ═══════════════════════════════════════════════════════════════ */
hr {
    border: none !important;
    height: 1px !important;
    background: var(--border-color) !important;
    margin: 1rem 0 !important;
}

/* ═══════════════════════════════════════════════════════════════
   20. SCROLLBAR — İnce & Koyu
   ═══════════════════════════════════════════════════════════════ */
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb {
    background: rgba(108,99,255,0.35); border-radius: 99px;
}
::-webkit-scrollbar-thumb:hover { background: rgba(108,99,255,0.55); }

/* ═══════════════════════════════════════════════════════════════
   21. ANIMATIONS
   ═══════════════════════════════════════════════════════════════ */
@keyframes fadeInUp {
    from { opacity: 0; transform: translateY(20px); }
    to   { opacity: 1; transform: translateY(0); }
}
.animate-in { animation: fadeInUp 0.5s ease forwards; }

@keyframes shimmer {
    0%   { background-position: -200% 0; }
    100% { background-position: 200% 0; }
}
.shimmer-text {
    background: linear-gradient(90deg, var(--accent-1) 25%, var(--accent-3) 50%, var(--accent-1) 75%);
    background-size: 200% auto;
    -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    animation: shimmer 3s linear infinite;
}

/* ═══════════════════════════════════════════════════════════════
   22. TOAST / STATUS
   ═══════════════════════════════════════════════════════════════ */
div[data-testid="stToast"] {
    border-radius: var(--radius-md) !important;
    box-shadow: var(--shadow-lg) !important;
    border: 1px solid var(--border-color) !important;
    backdrop-filter: blur(12px) !important;
}
div[data-testid="stStatusWidget"] {
    border-radius: var(--radius-md) !important;
    box-shadow: var(--shadow-sm) !important;
}

/* ═══════════════════════════════════════════════════════════════
   23. COLUMN GAP
   ═══════════════════════════════════════════════════════════════ */
div[data-testid="column"] {
    padding: 0 0.5rem !important;
}

/* ═══════════════════════════════════════════════════════════════
   24. KOD BLOKLARI
   ═══════════════════════════════════════════════════════════════ */
pre, code {
    border-radius: var(--radius-sm) !important;
    background: rgba(255,255,255,0.05) !important;
}
</style>
""", unsafe_allow_html=True)


# ══════════════════════════════════════════════════════════════════════
#  SIDEBAR  –  Logo, Navigasyon & LLM Ayarları
# ══════════════════════════════════════════════════════════════════════

with st.sidebar:
    st.markdown("""
    <div class="sidebar-brand">
        <h2>🎓 AkademikRapor</h2>
        <p>Otonom Rapor Üretim Sistemi</p>
    </div>
    """, unsafe_allow_html=True)

    _PAGES = [
        "📚 Veri Odası",
        "⚙️ Proje & Şablon",
        "📊 Grafik Oluşturucu",
        "🧠 Otonom Üretim",
        "📥 Düzenleme & Dışa Aktar",
    ]

    page = st.radio(
        "Navigasyon",
        _PAGES,
        key="nav_page",
        label_visibility="collapsed",
    )

    st.divider()

    # ── ⚙️ Ayarlar: LLM & API ────────────────────────────────────────
    st.markdown("### ⚙️ Ayarlar")

    llm_provider = st.selectbox(
        "LLM Sağlayıcı",
        ["ollama", "groq", "anthropic"],
        index=["ollama", "groq", "anthropic"].index(
            st.session_state.llm_provider
            if st.session_state.llm_provider in ("ollama", "groq", "anthropic")
            else "ollama"
        ),
        key="llm_provider_select",
    )
    st.session_state.llm_provider = llm_provider

    if llm_provider == "ollama":
        _ollama_models = [
            "gpt-oss:120b-cloud",
            "llama3",
            "llama3.2",
            "phi3",
            "mistral",
            "qwen2.5:3b",
        ]
        current = st.session_state.ollama_model
        model_idx = (
            _ollama_models.index(current)
            if current in _ollama_models
            else 0
        )
        ollama_model = st.selectbox(
            "Ollama Model",
            _ollama_models,
            index=model_idx,
            key="ollama_model_select",
        )
        st.session_state.ollama_model = ollama_model
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["OLLAMA_MODEL"] = ollama_model
        # Bulut modeli uyarısı
        if "-cloud" in ollama_model:
            st.info(
                "☁️ **Bulut Modeli Seçildi:** Lütfen terminalden "
                "`ollama signin` ile giriş yaptığınızdan ve modeli "
                "`ollama pull` ile indirdiğinizden emin olun."
            )

    elif llm_provider == "groq":
        groq_key = st.text_input(
            "Groq API Key",
            value=st.session_state.groq_api_key,
            type="password",
            key="groq_key_input",
        )
        groq_model = st.text_input(
            "Groq Model",
            value=st.session_state.groq_model,
            placeholder="llama3-70b-8192",
            key="groq_model_input",
        )
        st.session_state.groq_api_key = groq_key
        st.session_state.groq_model = groq_model
        os.environ["LLM_PROVIDER"] = "groq"
        os.environ["GROQ_MODEL"] = groq_model
        if groq_key:
            os.environ["GROQ_API_KEY"] = groq_key

    elif llm_provider == "anthropic":
        anthropic_key = st.text_input(
            "Anthropic API Key",
            value=st.session_state.anthropic_api_key,
            type="password",
            key="anthropic_key_input",
        )
        anthropic_model = st.text_input(
            "Anthropic Model",
            value=st.session_state.anthropic_model,
            placeholder="claude-3-5-sonnet-20241022",
            key="anthropic_model_input",
        )
        st.session_state.anthropic_api_key = anthropic_key
        st.session_state.anthropic_model = anthropic_model
        os.environ["LLM_PROVIDER"] = "anthropic"
        os.environ["ANTHROPIC_MODEL"] = anthropic_model
        if anthropic_key:
            os.environ["ANTHROPIC_API_KEY"] = anthropic_key

    st.divider()
    st.caption("🎓 AkademikRaporOtonomu v0.4.0")


# ══════════════════════════════════════════════════════════════════════
#  YARDIMCI FONKSİYONLAR
# ══════════════════════════════════════════════════════════════════════

def _save_uploaded_pdf(uploaded_file) -> str:
    tmp_dir = os.path.join(PROJECT_ROOT, "data", "uploads")
    os.makedirs(tmp_dir, exist_ok=True)
    tmp_path = os.path.join(tmp_dir, uploaded_file.name)
    with open(tmp_path, "wb") as f:
        f.write(uploaded_file.getbuffer())
    return tmp_path


def _get_llm_payload() -> dict:
    """API isteklerine eklenecek LLM ayarlarını döndürür."""
    provider = st.session_state.llm_provider
    fields: dict = {"llm_provider": provider}
    if provider == "ollama":
        fields["llm_model"] = st.session_state.ollama_model
    elif provider == "groq":
        fields["llm_model"] = st.session_state.groq_model
        if st.session_state.groq_api_key:
            fields["groq_api_key"] = st.session_state.groq_api_key
    elif provider == "anthropic":
        fields["llm_model"] = st.session_state.anthropic_model
        if st.session_state.anthropic_api_key:
            fields["anthropic_api_key"] = st.session_state.anthropic_api_key
    return fields


def _get_report_context() -> str:
    """Session state'deki tüm rapor metnini birleştirip döndürür."""
    parts = []
    for sec in st.session_state.get("report_data", []):
        title = sec.get("title", "")
        content = sec.get("content", "")
        if content:
            parts.append(f"## {title}\n{content}")
    return "\n\n".join(parts)


# ══════════════════════════════════════════════════════════════════════
#  SAYFA 1:  📚 Veri Odası (RAG Sistemi)
# ══════════════════════════════════════════════════════════════════════

def page_data_room():
    st.markdown("""
    <div class="header-bar animate-in">
        <h1>📚 Veri Odası</h1>
        <p>PDF dokümanlarınızı yükleyin, ChromaDB vektör veritabanını yönetin.</p>
    </div>
    """, unsafe_allow_html=True)

    col_upload, col_status = st.columns([3, 2], gap="large")

    with col_upload:
        st.markdown('<div class="section-title">📤 PDF Yükleme</div>', unsafe_allow_html=True)
        st.caption("Referans olarak kullanılacak PDF dokümanlarını sürükleyip bırakın.")

        uploaded_files = st.file_uploader(
            "PDF dosyalarını seçin", type=["pdf"],
            accept_multiple_files=True, key="pdf_uploader",
            label_visibility="collapsed",
        )

        if uploaded_files:
            for uf in uploaded_files:
                c1, c2 = st.columns([4, 1])
                with c1:
                    st.markdown(f"📄 **{uf.name}**")
                with c2:
                    if st.button("Yükle", key=f"ingest_{uf.name}", type="primary"):
                        with st.spinner(f"'{uf.name}' işleniyor…"):
                            try:
                                tmp_path = _save_uploaded_pdf(uf)
                                result = ingest_pdf(tmp_path)
                                st.success(
                                    f"✅ {result['total_pages']} sayfa, "
                                    f"{result['total_chunks']} parça yüklendi!"
                                )
                            except Exception as e:
                                st.error(f"❌ Yükleme hatası: {e}")

    with col_status:
        st.markdown('<div class="section-title">💾 Veritabanı Durumu</div>', unsafe_allow_html=True)
        try:
            stats = collection_stats()
            st.markdown(f"""
            <div class="stat-badge">
                📊 Toplam Parça <span class="stat-value">{stats['total_chunks']}</span>
            </div>
            <div class="stat-badge">
                📁 Kaynak Sayısı <span class="stat-value">{stats['total_sources']}</span>
            </div>
            """, unsafe_allow_html=True)

            st.markdown("")

            if stats["sources"]:
                st.markdown("**Yüklü Kaynaklar:**")
                for src in stats["sources"]:
                    c1, c2 = st.columns([4, 1])
                    with c1:
                        st.markdown(
                            f'<div class="source-chip">📄 {src}</div>',
                            unsafe_allow_html=True,
                        )
                    with c2:
                        if st.button("🗑️", key=f"del_{src}", help=f"'{src}' kaynağını sil"):
                            deleted = delete_source(src)
                            st.toast(f"🗑️ '{src}' silindi ({deleted} parça)")
                            st.rerun()
            else:
                st.info("Henüz kaynak yüklenmemiş. Sol alandaki yükleyiciyi kullanın.")
        except Exception as e:
            st.warning(f"Veritabanı bağlantı hatası: {e}")


# ══════════════════════════════════════════════════════════════════════
#  SAYFA 2:  ⚙️ Proje & Şablon Kurulumu
# ══════════════════════════════════════════════════════════════════════

def page_project_setup():
    st.markdown("""
    <div class="header-bar animate-in">
        <h1>⚙️ Proje & Şablon Kurulumu</h1>
        <p>Rapor şablonunu seçin ve proje bilgilerinizi girin.</p>
    </div>
    """, unsafe_allow_html=True)

    col_tmpl, col_form = st.columns([2, 3], gap="large")

    with col_tmpl:
        st.markdown('<div class="section-title">📋 Şablon Seçimi</div>', unsafe_allow_html=True)
        templates_info = list_templates()
        template_names = {t["key"]: t["name"] for t in templates_info}

        selected_key = st.selectbox(
            "Rapor Şablonu",
            options=list(template_names.keys()),
            format_func=lambda k: template_names[k],
            index=list(template_names.keys()).index(st.session_state.selected_template_key),
            key="template_selector",
        )
        st.session_state.selected_template_key = selected_key

        tmpl = TEMPLATES[selected_key]
        st.caption(tmpl["description"])
        st.markdown("**Bölümler:**")
        for i, sec in enumerate(tmpl["sections"], 1):
            st.markdown(f"`{i}.` {sec}")

    with col_form:
        st.markdown('<div class="section-title">🏷️ Proje Bilgileri</div>', unsafe_allow_html=True)

        st.session_state.project_name = st.text_input(
            "Proje Adı", value=st.session_state.project_name,
            placeholder="Örn: Otonom Tarımsal İlaçlama Dronu",
        )
        st.session_state.team_name = st.text_input(
            "Takım Adı", value=st.session_state.team_name,
            placeholder="Örn: AgroTech Takımı",
        )
        st.session_state.project_summary = st.text_area(
            "Proje Özeti / Açıklaması", value=st.session_state.project_summary,
            height=200,
            placeholder=(
                "Projenizin amacını, kullanılan teknolojileri, yöntemleri "
                "ve beklenen çıktıları kısaca açıklayın."
            ),
        )

        filled = all([
            st.session_state.project_name,
            st.session_state.team_name,
            st.session_state.project_summary,
        ])
        if filled:
            st.success("✅ Tüm bilgiler girildi.")
            if st.button("Sonraki Sayfa  ▶", type="primary", use_container_width=True,
                         key="next_to_gen", on_click=_go_to_page, args=("🧠 Otonom Üretim",)):
                pass
        else:
            missing = []
            if not st.session_state.project_name:
                missing.append("Proje Adı")
            if not st.session_state.team_name:
                missing.append("Takım Adı")
            if not st.session_state.project_summary:
                missing.append("Proje Özeti")
            st.warning(f"⚠️ Eksik alanlar: **{', '.join(missing)}**")


# ══════════════════════════════════════════════════════════════════════
#  SAYFA 3:  🧠 Otonom Üretim  (Background Thread + Polling)
# ══════════════════════════════════════════════════════════════════════

def _run_background_generation(
    sections: list[str],
    full_summary: str,
    llm_fields: dict,
    backend_url: str,
    shared: dict,
) -> None:
    """
    Arka plan thread'inde çalışan rapor üretim fonksiyonu.

    KRİTİK: Bu fonksiyon Streamlit API'si KULLANMAZ (st.write, st.progress vb. YOK).
    Sonuçları SADECE düz bir Python dict'ine (`shared`) yazar.
    Streamlit'in ScriptRunContext kısıtlamasını bu şekilde aşar.
    """
    report_data: list[dict] = []
    errors: list[str] = []
    logs: list[str] = []
    total = len(sections)

    for sec_idx, section_title in enumerate(sections):
        shared["current_section"] = sec_idx
        pct = int(((sec_idx) / total) * 100)
        shared["progress"] = min(pct + 5, 99)
        shared["status"] = f"📝 Bölüm {sec_idx + 1}/{total}: {section_title}"
        logs.append(f"📝 Bölüm {sec_idx + 1}/{total}: {section_title} başlatıldı")
        shared["logs"] = list(logs)

        try:
            payload = {
                "section_title": section_title,
                "project_summary": full_summary,
                "n_results": 5,
                **llm_fields,
            }

            resp = requests.post(
                f"{backend_url}/api/generate/report/stream",
                json=payload, stream=True, timeout=300,
            )
            resp.raise_for_status()

            section_content = ""

            for raw_line in resp.iter_lines(decode_unicode=True):
                if not raw_line:
                    continue

                line = raw_line
                if line.startswith("data: "):
                    line = line[6:]
                if line == "[DONE]":
                    break

                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue

                event_type = event.get("event", "")

                if event_type == "agent_status":
                    agent_status = event.get("status", "")
                    message = event.get("message", "")
                    if agent_status == "researching":
                        log_msg = f"🔍 [{section_title}] {message or 'ChromaDB referansları çekiliyor…'}"
                    elif agent_status == "writing":
                        log_msg = f"✍️ [{section_title}] {message or 'Akademik metin yazılıyor…'}"
                    elif agent_status == "reviewing":
                        log_msg = f"🧐 [{section_title}] {message or 'Dil ve halüsinasyon kontrolü…'}"
                    else:
                        log_msg = f"ℹ️ [{section_title}] {message}"
                    shared["status"] = log_msg
                    logs.append(log_msg)
                    shared["logs"] = list(logs)

                elif event_type == "result":
                    data = event.get("data", {})
                    section_content = data.get("edited_content", data.get("content", ""))
                    if isinstance(section_content, dict):
                        section_content = section_content.get("edited_content",
                            section_content.get("content", str(section_content)))
                    if not isinstance(section_content, str):
                        section_content = str(section_content) if section_content else ""

                elif event_type == "error":
                    error_msg = event.get("message", "Bilinmeyen hata")
                    errors.append(f"{section_title}: {error_msg}")
                    logs.append(f"❌ [{section_title}] Hata: {error_msg}")
                    shared["logs"] = list(logs)

            report_data.append({"title": section_title, "content": section_content})
            logs.append(f"✅ [{section_title}] Tamamlandı")
            shared["logs"] = list(logs)

        except requests.exceptions.ConnectionError:
            errors.append(f"{section_title}: Backend'e bağlanılamadı ({backend_url})")
            report_data.append({"title": section_title, "content": ""})
            logs.append(f"❌ [{section_title}] Backend bağlantı hatası")
            shared["logs"] = list(logs)
        except Exception as e:
            errors.append(f"{section_title}: {e}")
            report_data.append({"title": section_title, "content": ""})
            logs.append(f"❌ [{section_title}] Hata: {e}")
            shared["logs"] = list(logs)

        # Her bölüm bittiğinde paylaşılan dict'i güncelle
        shared["report_data"] = list(report_data)
        shared["progress"] = int(((sec_idx + 1) / total) * 100)

    # Üretim tamamlandı
    shared["progress"] = 100
    shared["status"] = "✅ Tüm bölümler üretildi!"
    shared["errors"] = list(errors)
    shared["is_running"] = False
    shared["is_done"] = True
    logs.append("🎉 Rapor üretimi tamamlandı!")
    shared["logs"] = list(logs)


def page_generation():
    st.markdown("""
    <div class="header-bar animate-in">
        <h1>🧠 Otonom Üretim</h1>
        <p>Çok ajanlı pipeline ile raporunuzu otomatik üretin. Ajanların çalışmasını canlı izleyin.</p>
    </div>
    """, unsafe_allow_html=True)

    project_name = st.session_state.get("project_name", "")
    team_name = st.session_state.get("team_name", "")
    project_summary = st.session_state.get("project_summary", "")
    template_key = st.session_state.get("selected_template_key", "teknofest")

    if not project_summary or not project_summary.strip():
        st.warning(
            "⚠️ **Proje Özeti** henüz girilmedi. "
            "Lütfen önce **⚙️ Proje & Şablon** sayfasında bilgilerinizi doldurun."
        )
        st.stop()

    if not project_name or not project_name.strip():
        st.warning("⚠️ **Proje Adı** girilmedi — varsayılan isimle devam edilecek.")

    tmpl = TEMPLATES.get(template_key, TEMPLATES["teknofest"])
    sections = tmpl["sections"]

    provider = st.session_state.llm_provider
    if provider == "ollama":
        llm_label = st.session_state.ollama_model
    elif provider == "groq":
        llm_label = st.session_state.groq_model
    elif provider == "anthropic":
        llm_label = st.session_state.anthropic_model
    else:
        llm_label = provider

    st.markdown(f"""
    <div class="glass-card">
        <h3>📋 Üretim Planı</h3>
        <p style="color:var(--text-secondary); margin:0;">
            Şablon: <strong>{tmpl['name']}</strong>
            &nbsp;|&nbsp; LLM: <strong>{st.session_state.llm_provider}</strong> ({llm_label})
        </p>
    </div>
    """, unsafe_allow_html=True)

    # ── Paylaşılan dict'ten durum bilgisi oku ─────────────────────────
    shared: dict | None = st.session_state.get("_bg_shared", None)
    is_running = shared is not None and shared.get("is_running", False)
    is_done = shared is not None and shared.get("is_done", False)

    # Eğer thread tamamlandıysa, sonuçları session_state'e aktar
    if is_done and shared is not None:
        st.session_state.report_data = shared.get("report_data", [])
        st.session_state.generation_done = True
        st.session_state.bg_generation_running = False

    # ── Başlat Butonu ──────────────────────────────────────────────────
    if not is_running:
        btn_col = st.columns([1, 2, 1])[1]
        with btn_col:
            start_btn = st.button(
                "🚀  Üretimi Başlat", type="primary",
                use_container_width=True, key="start_generation",
            )

        if start_btn:
            # Düz Python dict — thread bu dict'e yazar, Streamlit API kullanmaz
            shared_state: dict = {
                "is_running": True,
                "is_done": False,
                "status": "Hazırlanıyor…",
                "progress": 0,
                "current_section": 0,
                "total_sections": len(sections),
                "report_data": [],
                "errors": [],
                "logs": [],
            }
            # Bu referansı session_state içinde sakla (sadece set anında 1 kez)
            st.session_state["_bg_shared"] = shared_state
            st.session_state.report_data = []
            st.session_state.generation_done = False
            st.session_state.bg_generation_running = True

            full_summary = (
                f"Proje Adı: {project_name}\n"
                f"Takım: {team_name}\n\n"
                f"Proje Özeti:\n{project_summary}"
            )
            llm_fields = _get_llm_payload()

            thread = threading.Thread(
                target=_run_background_generation,
                args=(sections, full_summary, llm_fields, BACKEND_URL, shared_state),
                daemon=True,
            )
            thread.start()
            time.sleep(0.3)
            st.rerun()

    # ── Üretim Devam Ediyor — Polling ile Canlı İlerleme ─────────────
    if is_running and shared is not None:
        progress = shared.get("progress", 0)
        status_msg = shared.get("status", "Çalışıyor…")
        current_sec = shared.get("current_section", 0)
        total_sec = shared.get("total_sections", 0)
        logs = shared.get("logs", [])

        st.progress(min(progress, 99) / 100, text=status_msg)

        st.markdown(f"""
        <div class="glass-card">
            <h3>⏳ Üretim Devam Ediyor…</h3>
            <p style="color:var(--text-secondary); margin:0;">
                Bölüm {current_sec + 1}/{total_sec} üretiliyor. Sayfa değiştirseniz bile işlem arka planda devam eder.
            </p>
        </div>
        """, unsafe_allow_html=True)

        # Tamamlanan bölümleri göster
        report_data = shared.get("report_data", [])
        for idx, section in enumerate(report_data):
            title = section.get("title", f"Bölüm {idx + 1}")
            content = section.get("content", "")
            if content:
                st.markdown(f"""
                <div class="report-section">
                    <h4>✅ {idx + 1}. {title}</h4>
                </div>
                """, unsafe_allow_html=True)
                with st.expander(f"İçeriği göster", expanded=False):
                    st.markdown(content)

        # Son logları göster
        if logs:
            with st.expander(f"📋 Ajan Logları ({len(logs)} kayıt)", expanded=True):
                for log_entry in logs[-10:]:  # Son 10 log
                    st.text(log_entry)

        # Otomatik yenileme — 1 saniye bekle, sonra sayfayı yenile
        time.sleep(1)
        st.rerun()

    # ── Üretim Tamamlandı ─────────────────────────────────────────────
    elif is_done:
        report_data = st.session_state.get("report_data", [])
        errors = shared.get("errors", []) if shared else []

        st.progress(1.0, text="✅ Tüm bölümler üretildi!")

        generated_count = sum(1 for r in report_data if r.get("content"))
        st.success(
            f"🎉 Rapor üretimi tamamlandı! "
            f"{generated_count}/{len(sections)} bölüm başarıyla oluşturuldu."
        )

        if errors:
            with st.expander("⚠️ Üretim sırasında hatalar oluştu", expanded=False):
                for err in errors:
                    st.error(err)

        # Tamamlanan bölümleri göster
        for idx, section in enumerate(report_data):
            title = section.get("title", f"Bölüm {idx + 1}")
            content = section.get("content", "")
            with st.expander(f"📑 {idx + 1}. {title}", expanded=False):
                if content:
                    st.markdown(content)
                else:
                    st.warning("Bu bölüm üretilemedi.")

        # Logları göster
        if shared and shared.get("logs"):
            with st.expander("📋 Üretim Logları", expanded=False):
                for log_entry in shared["logs"]:
                    st.text(log_entry)

        st.button("💾  Kaydet & Devam Et  ▶", type="primary", use_container_width=True,
                  key="save_and_continue", on_click=_go_to_page, args=("📥 Düzenleme & Dışa Aktar",))

    else:
        # Henüz üretim başlatılmadı, önceki veriler varsa göster
        if st.session_state.get("report_data"):
            st.info("ℹ️ Önceki üretim verileri mevcut. Yeniden başlatmak için butona basın.")


# ══════════════════════════════════════════════════════════════════════
#  SAYFA 5:  📊 Grafik Oluşturucu
# ══════════════════════════════════════════════════════════════════════

def page_smart_charts():
    st.markdown("""
    <div class="header-bar animate-in">
        <h1>📊 Grafik Oluşturucu</h1>
        <p>Sidebar'dan grafik ayarlarını yapın, önizleyin, ardından rapora ekleyin veya indirin.</p>
    </div>
    """, unsafe_allow_html=True)

    # ══════════════════════════════════════════════════════════════════
    #  SIDEBAR: Grafik Ayarları Formu
    # ══════════════════════════════════════════════════════════════════
    with st.sidebar:
        st.markdown("---")
        st.markdown('<div class="section-title">🎨 Grafik Ayarları</div>', unsafe_allow_html=True)

        chart_type = st.selectbox(
            "Grafik Türü",
            options=list(CHART_TYPES.keys()),
            format_func=lambda k: CHART_TYPES[k]["label"],
            key="chart_type_select",
        )

        # ── Hedef Bölüm Seçimi ────────────────────────────────────────
        template_key = st.session_state.get("selected_template_key", "teknofest")
        tmpl = TEMPLATES.get(template_key, TEMPLATES["teknofest"])
        section_list = tmpl["sections"]
        section_options = {i: f"{i + 1}. {s}" for i, s in enumerate(section_list)}

        selected_section_id = st.selectbox(
            "📑 Hedef Bölüm",
            options=list(section_options.keys()),
            format_func=lambda k: section_options[k],
            key="chart_target_section",
        )

        st.markdown("---")

        # ── Kullanıcı dostu form alanları ─────────────────────────────
        chart_title = st.text_input("Grafik Başlığı", value="Grafik", key="chart_title_input")

        if chart_type in ("pie", "bar", "radar"):
            st.caption("📝 Etiketler ve değerler (her satıra bir tane):")
            default_labels = "Yapay Zeka\nRobotik\nIoT\nBulut"
            default_values = "35\n25\n20\n20"
            labels_str = st.text_area("Etiketler", value=default_labels, height=100, key="chart_labels")
            values_str = st.text_area("Değerler", value=default_values, height=100, key="chart_values")

            labels = [l.strip() for l in labels_str.strip().split("\n") if l.strip()]
            try:
                values = [float(v.strip()) for v in values_str.strip().split("\n") if v.strip()]
            except ValueError:
                values = []
                st.error("Değerler sayısal olmalıdır.")

            chart_data = {"title": chart_title, "labels": labels, "values": values}

        elif chart_type == "timeline":
            st.caption("📅 Olaylar (isim, başlangıç ayı, bitiş ayı):")
            n_events = st.number_input("Olay sayısı", min_value=1, max_value=3, value=min(3, 4), key="n_events")
            events = []
            for i in range(int(n_events)):
                ec1, ec2, ec3 = st.columns([3, 1, 1])
                with ec1:
                    elabel = st.text_input(f"Olay {i+1}", value=f"Aşama {i+1}", key=f"ev_label_{i}")
                with ec2:
                    estart = st.number_input("Baş.", min_value=0, max_value=24, value=i*3, key=f"ev_start_{i}")
                with ec3:
                    eend = st.number_input("Bit.", min_value=0, max_value=24, value=(i+1)*3, key=f"ev_end_{i}")
                events.append({"label": elabel, "start": int(estart), "end": int(eend)})
            chart_data = {"title": chart_title, "events": events}

        else:  # architecture / flowchart
            st.caption("🏗️ Kutular (isim, X pozisyonu, Y pozisyonu):")
            n_boxes = st.number_input("Kutu sayısı", min_value=1, max_value=4, value=4, key="n_boxes")
            boxes = []
            for i in range(int(n_boxes)):
                bc1, bc2, bc3 = st.columns([3, 1, 1])
                with bc1:
                    blabel = st.text_input(f"Kutu {i+1}", value=f"Bileşen {i+1}", key=f"box_label_{i}")
                with bc2:
                    bx = st.number_input("X", min_value=0.0, max_value=1.0, value=float(round(0.1 + i * 0.25, 2)), step=0.05, key=f"box_x_{i}")
                with bc3:
                    by = st.number_input("Y", min_value=0.0, max_value=1.0, value=0.5, step=0.05, key=f"box_y_{i}")
                boxes.append({"label": blabel, "x": float(bx), "y": float(by)})
            chart_data = {"title": chart_title, "boxes": boxes}

        st.markdown("---")

        # Gelişmiş: ham JSON düzenleme
        with st.expander("🔧 JSON Düzenle"):
            use_custom_json = st.toggle("JSON'dan al", key="use_custom_json")
            if not use_custom_json:
                st.session_state["chart_json_advanced"] = json.dumps(chart_data, ensure_ascii=False, indent=2)

            chart_data_str = st.text_area(
                "JSON",
                value=json.dumps(chart_data, ensure_ascii=False, indent=2),
                height=150,
                key="chart_json_advanced",
            )
            if use_custom_json:
                try:
                    chart_data = json.loads(chart_data_str)
                except json.JSONDecodeError:
                    st.error("JSON formatı hatalı.")

        # ── Sidebar: Oluştur/Önizle Butonu ────────────────────────────
        preview_btn = st.button(
            "🎨  Grafiği Oluştur / Önizle",
            use_container_width=True,
            key="chart_preview_btn",
            type="primary",
        )

    # ══════════════════════════════════════════════════════════════════
    #  ANA EKRAN: Önizleme & Eylem Butonları
    # ══════════════════════════════════════════════════════════════════

    # Sidebar butonuna basıldıysa → backend'den grafik üret ve session_state'e geçici kaydet
    if preview_btn:
        try:
            resp = requests.post(
                f"{BACKEND_URL}/api/chart/preview",
                json={
                    "chart_type": chart_type,
                    "chart_data": chart_data,
                    "title": chart_data.get("title", "Grafik"),
                },
                timeout=30,
            )
            resp.raise_for_status()
            # Geçici önizleme olarak session_state'e kaydet (rapora EKLEMEDİ)
            st.session_state["_chart_preview"] = {
                "image_bytes": resp.content,
                "title": chart_data.get("title", "Grafik"),
                "chart_type": chart_type,
                "section_id": selected_section_id,
                "section_name": section_options.get(selected_section_id, ""),
            }
        except requests.exceptions.ConnectionError:
            st.error("Backend'e bağlanılamadı. FastAPI sunucusunu kontrol edin.")
            st.session_state.pop("_chart_preview", None)
        except Exception as e:
            st.error(f"Grafik oluşturma hatası: {e}")
            st.session_state.pop("_chart_preview", None)

    # ── Önizleme Görüntüsü & Eylem Butonları ─────────────────────────
    preview = st.session_state.get("_chart_preview", None)

    if preview is not None:
        st.markdown('<div class="section-title">🖼️ Önizleme</div>', unsafe_allow_html=True)
        st.image(
            preview["image_bytes"],
            caption=preview["title"],
            use_container_width=True,
        )

        st.markdown("")  # spacing

        # ── 3 Eylem Butonu ────────────────────────────────────────────
        btn1, btn2, btn3 = st.columns(3, gap="medium")

        with btn1:
            safe_title = str(preview["title"]).replace(" ", "_")[:30]
            st.download_button(
                label="📥  PNG Olarak İndir",
                data=preview["image_bytes"],
                file_name=f"{safe_title}.png",
                mime="image/png",
                use_container_width=True,
                key="chart_download_btn",
            )

        with btn2:
            if st.button("📎  Rapora Ekle", use_container_width=True, key="chart_add_to_report_btn", type="primary"):
                chart_entry = {
                    "section_id": preview["section_id"],
                    "title": preview["title"],
                    "chart_type": preview["chart_type"],
                    "image_bytes": preview["image_bytes"],
                }
                if "charts" not in st.session_state:
                    st.session_state["charts"] = []
                st.session_state["charts"].append(chart_entry)
                st.session_state["_chart_just_added"] = preview["section_name"]
                st.rerun()

        with btn3:
            if st.button("🔄  Temizle", use_container_width=True, key="chart_clear_btn"):
                st.session_state.pop("_chart_preview", None)
                st.session_state.pop("_chart_just_added", None)
                st.rerun()

        # ── Başarı bildirim mesajı (sadece Rapora Ekle sonrası) ───────
        just_added_section = st.session_state.pop("_chart_just_added", None)
        if just_added_section:
            st.success(f"✅ Grafik **{just_added_section}** bölümüne eklendi!")

    else:
        # Henüz önizleme yok
        st.markdown('<div class="section-title">🖼️ Önizleme</div>', unsafe_allow_html=True)
        st.markdown("""
        <div class="glass-card" style="text-align:center; padding: 60px 20px;">
            <p style="color:var(--text-secondary); font-size: 1.1rem;">
                📊 Sidebar'dan grafik ayarlarını yapın ve <strong>Grafiği Oluştur / Önizle</strong> butonuna basın.
            </p>
        </div>
        """, unsafe_allow_html=True)

    # ── Mevcut Grafikler Özeti ────────────────────────────────────────
    charts = st.session_state.get("charts", [])
    if charts:
        st.markdown("---")
        st.markdown(f'<div class="section-title">📋 Rapora Eklenmiş Grafikler ({len(charts)})</div>', unsafe_allow_html=True)
        cols = st.columns(min(len(charts), 4))
        for ci, cd in enumerate(charts):
            with cols[ci % min(len(charts), 4)]:
                st.image(cd["image_bytes"], caption=cd.get("title", "Grafik"), use_container_width=True)
                sec_name = section_options.get(cd.get("section_id", 0), "?")
                st.caption(f"📑 {sec_name}")



# ══════════════════════════════════════════════════════════════════════
#  SAYFA 5:  📥 Düzenleme & Dışa Aktar (Human-in-the-Loop)
# ══════════════════════════════════════════════════════════════════════

def page_edit_and_export():
    st.markdown("""
    <div class="header-bar animate-in">
        <h1>📥 Düzenleme & Dışa Aktar</h1>
        <p>Üretilen bölümleri düzenleyin, ardından DOCX olarak indirin.</p>
    </div>
    """, unsafe_allow_html=True)

    report_data = st.session_state.get("report_data", [])

    if not report_data:
        st.info(
            "📭 Henüz üretilmiş rapor verisi yok. "
            "Önce **🧠 Otonom Üretim** sayfasında rapor üretin."
        )
        st.stop()

    # ── Durum Bilgisi ─────────────────────────────────────────────────
    filled_count = sum(1 for r in report_data if r.get("content"))
    chart_count = len(st.session_state.get("charts", []))

    st.markdown(f"""
    <div class="glass-card">
        <h3>📋 Rapor Özeti</h3>
        <div style="display:flex; gap:12px; flex-wrap:wrap;">
            <div class="stat-badge">📑 Toplam Bölüm <span class="stat-value">{len(report_data)}</span></div>
            <div class="stat-badge">✅ Dolu Bölüm <span class="stat-value">{filled_count}</span></div>
            <div class="stat-badge">📊 Grafik <span class="stat-value">{chart_count}</span></div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    # ── Bölüm Düzenleme (Human-in-the-Loop) ──────────────────────────
    st.markdown('<div class="section-title">✏️ Bölüm İçeriklerini Düzenleyin</div>', unsafe_allow_html=True)
    st.caption("Aşağıdaki metin alanlarında doğrudan düzenleme yapabilirsiniz. Değişiklikler otomatik kaydedilir.")

    # Grafikleri section_id'ye göre grupla
    charts_by_section: dict[int, list[dict]] = {}
    for cd in st.session_state.get("charts", []):
        sid = cd.get("section_id", -1)
        charts_by_section.setdefault(sid, []).append(cd)

    for idx, section in enumerate(report_data):
        title = section.get("title", f"Bölüm {idx + 1}")
        content = section.get("content", "")
        # Güvenlik: dict gelirse string'e çevir
        if isinstance(content, dict):
            content = content.get("edited_content",
                content.get("content", str(content)))
        if not isinstance(content, str):
            content = str(content) if content else ""

        st.markdown(f"""
        <div class="report-section">
            <h4>📑 {idx + 1}. {title}</h4>
        </div>
        """, unsafe_allow_html=True)

        # Metin alanı yüksekliğini içeriğe göre ayarla
        line_count = content.count("\n") + 3
        height = max(120, min(line_count * 22, 600))

        new_content = st.text_area(
            f"Bölüm {idx + 1}: {title}",
            value=content,
            height=height,
            key=f"edit_section_{idx}",
            label_visibility="collapsed",
        )

        # Session state'i güncelle
        if new_content != content:
            st.session_state.report_data[idx]["content"] = new_content

        # Bu bölüme ait grafikler
        section_charts = charts_by_section.get(idx, [])
        if section_charts:
            st.caption(f"📊 Bu bölüme eklenmiş {len(section_charts)} grafik:")
            cols = st.columns(min(len(section_charts), 3))
            for ci, cd in enumerate(section_charts):
                with cols[ci % 3]:
                    st.image(cd["image_bytes"], caption=cd.get("title", "Grafik"), use_container_width=True)
                    # Grafiği kaldır butonu
                    # Global charts listesindeki indeksi bul
                    all_charts = st.session_state.get("charts", [])
                    try:
                        global_idx = all_charts.index(cd)
                    except ValueError:
                        global_idx = -1
                    if global_idx >= 0:
                        if st.button(
                            "🗑️ Kaldır",
                            key=f"del_chart_{idx}_{ci}",
                            use_container_width=True,
                        ):
                            st.session_state["charts"].pop(global_idx)
                            st.rerun()

        st.markdown("---")

    # ── DOCX İndirme ──────────────────────────────────────────────────
    st.markdown('<div class="section-title">📥 DOCX İndir</div>', unsafe_allow_html=True)

    project_name = st.session_state.get("project_name", "Rapor") or "Rapor"

    dl_col = st.columns([1, 2, 1])[1]
    with dl_col:
        if st.button("📥  DOCX Olarak İndir", type="primary", use_container_width=True, key="build_docx_btn"):
            with st.spinner("📄 DOCX belgesi oluşturuluyor…"):
                try:
                    # Güncellenmiş rapor verilerini al
                    updated_report = []
                    for idx, sec in enumerate(st.session_state.report_data):
                        updated_report.append({
                            "title": sec.get("title", f"Bölüm {idx + 1}"),
                            "content": sec.get("content", ""),
                        })

                    # Grafikleri base64 formatına çevir
                    chart_images = None
                    charts = st.session_state.get("charts", [])
                    if charts:
                        chart_images = []
                        for cd in charts:
                            chart_images.append({
                                "section_id": cd.get("section_id", 0),
                                "title": cd.get("title", "Grafik"),
                                "image_base64": base64.b64encode(cd["image_bytes"]).decode("utf-8"),
                            })

                    # Backend'e gönder
                    build_payload = {
                        "report_data": updated_report,
                        "project_name": project_name,
                    }
                    if chart_images:
                        build_payload["chart_images"] = chart_images

                    resp = requests.post(
                        f"{BACKEND_URL}/api/build/docx",
                        json=build_payload,
                        timeout=60,
                    )
                    resp.raise_for_status()

                    safe_name = project_name.replace(" ", "_")[:50]
                    st.download_button(
                        label="💾  Dosyayı Kaydet",
                        data=resp.content,
                        file_name=f"{safe_name}_rapor.docx",
                        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        type="primary",
                        use_container_width=True,
                    )
                    st.success("✅ DOCX belgesi oluşturuldu! Yukarıdaki butona tıklayarak kaydedin.")

                except requests.exceptions.ConnectionError:
                    st.error("Backend'e bağlanılamadı. FastAPI sunucusunu kontrol edin.")
                except Exception as e:
                    st.error(f"DOCX oluşturma hatası: {e}")


# ══════════════════════════════════════════════════════════════════════
#  SAYFA YÖNLENDİRME
# ══════════════════════════════════════════════════════════════════════

PAGE_MAP = {
    "📚 Veri Odası": page_data_room,
    "⚙️ Proje & Şablon": page_project_setup,
    "🧠 Otonom Üretim": page_generation,
    "📥 Düzenleme & Dışa Aktar": page_edit_and_export,
    "📊 Grafik Oluşturucu": page_smart_charts,
}

PAGE_MAP[page]()

# ── Alt Bilgi ─────────────────────────────────────────────────────────
st.markdown(
    '<p style="text-align:center; color: #9d9db5; font-size: 0.82rem; margin-top: 48px;">'
    '🎓 AkademikRaporOtonomu v0.4.0 — Çok Ajanlı RAG Tabanlı Rapor Üretim Sistemi'
    '</p>',
    unsafe_allow_html=True,
)
