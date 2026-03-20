# 🎓 AkademikRaporOtonomu

> **Çok Ajanlı Otonom Akademik Rapor Yazma Sistemi**
>
> RAG (Retrieval-Augmented Generation) tabanlı, multi-agent pipeline ile
> TEKNOFEST formatında akademik raporları otomatik üreten yapay zeka uygulaması.

---

## 🎯 Proje Özeti

AkademikRaporOtonomu, yüklenen PDF dokümanlarını ChromaDB vektör veritabanına
alarak üç ajanlı bir boru hattıyla (**Researcher → Writer → Reviewer**) akademik
kalitede rapor bölümleri üretir. Sonuçlar düzenlenebilir, grafik ve görsellerle
zenginleştirilebilir ve tek tıkla `.docx` formatında dışa aktarılabilir.

### ✨ Temel Özellikler

| Özellik | Açıklama |
|---------|----------|
| **Multi-Agent Pipeline** | Araştırmacı, Yazar ve Editör ajanlar sıralı çalışır |
| **RAG Desteği** | PDF'lerden vektör veritabanı (ChromaDB) oluşturma ve referanslı yazım |
| **3 LLM Sağlayıcı** | **Ollama** (yerel & bulut), **Groq** ve **Anthropic** desteği |
| **Arka Plan Üretim** | Background thread ile kesintisiz rapor üretimi — sayfa değişse bile devam eder |
| **SSE Streaming** | Gerçek zamanlı ajan durumu ve üretim akışı |
| **Grafik Üretimi** | Pasta, Çubuk, Radar, Zaman Çizelgesi, Mimari ve Akış diyagramları |
| **Grafik–Bölüm Eşleştirme** | Grafikler hedef rapor bölümüne atanır, export'ta otomatik yerleşir |
| **DOCX Export** | TEKNOFEST formatında Word belgesi oluşturma |
| **Glassmorphism UI** | Premium AI Startup hissiyatında modern karanlık tema |
| **Masaüstü Uygulaması** | PyInstaller + pywebview ile tek `.exe` dağıtım |

---

## 🏗️ Sistem Mimarisi

```
┌─────────────────────────────────────────────────────────────┐
│                    pywebview (Masaüstü)                     │
│                           │                                 │
│   ┌───────────────────────┼───────────────────────┐         │
│   │  Streamlit (8501)     │     FastAPI (8000)     │        │
│   │                       │                        │        │
│   │  ┌────────────────────▼─────────────────────┐  │        │
│   │  │         Agent Pipeline (SSE)             │  │        │
│   │  │   Researcher → Writer → Reviewer         │  │        │
│   │  │              ↕                           │  │        │
│   │  │        RAG Service (ChromaDB)            │  │        │
│   │  │              ↕                           │  │        │
│   │  │   Ollama  /  Groq  /  Anthropic          │  │        │
│   │  └──────────────────────────────────────────┘  │        │
│   └────────────────────────────────────────────────┘        │
└─────────────────────────────────────────────────────────────┘
```

---

## 📁 Proje Yapısı

```
AkademikRaporOtonomu/
├── .streamlit/
│   └── config.toml             # Tema yapılandırması (Dark Mode)
├── backend/
│   ├── __init__.py
│   ├── main.py                 # FastAPI endpoint'leri (SSE, chart, DOCX)
│   ├── agent_service.py        # LLM çağrıları + 3 ajan (Researcher/Writer/Editor)
│   ├── agent_workflow.py       # SSE akışlı agent pipeline orkestratörü
│   ├── rag_service.py          # ChromaDB: PDF ingest, chunking, retrieval
│   ├── docx_builder.py         # Word belgesi (.docx) oluşturucu
│   └── templates.py            # Rapor şablonları (TEKNOFEST vb.)
├── frontend/
│   ├── __init__.py
│   └── app.py                  # Streamlit arayüzü (5 sayfa, Glassmorphism UI)
├── data/
│   ├── uploads/                # Yüklenen PDF dosyaları
│   └── chroma_db/              # Vektör veritabanı (otomatik oluşur)
├── launcher.py                 # Masaüstü lansman (FastAPI + Streamlit + pywebview)
├── rth_ctypes_fix.py           # PyInstaller runtime hook
├── rapor_ajani.spec            # PyInstaller build konfigürasyonu
├── requirements.txt            # Python bağımlılıkları
└── README.md
```

---

## 🚀 Kurulum

### Ön Koşullar

- **Python 3.12+**
- **Ollama** (yerel LLM için) veya **Groq / Anthropic API Key**

### 1. Depoyu Klonla

```bash
git clone https://github.com/sudemkirmiz/AkademikRaporOtonomu.git
cd AkademikRaporOtonomu
```

### 2. Sanal Ortam Oluştur

```bash
python -m venv venv

# Windows
.\venv\Scripts\activate

# macOS / Linux
source venv/bin/activate
```

### 3. Bağımlılıkları Kur

```bash
pip install -r requirements.txt
```

### 4. VS Code Ayarı (Opsiyonel)

> [!TIP]
> VS Code'da import hatalarını önlemek için doğru Python interpreter'ı seçin:
>
> `Ctrl + Shift + P` → **"Python: Select Interpreter"** → `.\venv\Scripts\python.exe`

---

## ▶️ Çalıştırma

### Geliştirme Modu

İki ayrı terminal açın:

**Terminal 1 — Backend:**
```bash
uvicorn backend.main:app --reload --port 8000
```

**Terminal 2 — Frontend:**
```bash
streamlit run frontend/app.py --server.port 8501
```

Tarayıcı otomatik açılacaktır: [http://localhost:8501](http://localhost:8501)

### Masaüstü Modu (Tek Pencere)

```bash
python launcher.py
```

FastAPI + Streamlit arka planda başlar, pywebview masaüstü penceresi açılır.

---

## ⚙️ LLM Yapılandırması

Uygulama 3 farklı LLM sağlayıcısını destekler. Sol paneldeki **⚙️ Ayarlar** bölümünden seçim yapabilirsiniz:

### Ollama (Yerel & Bulut)

```bash
# Ollama'yı kurun: https://ollama.ai
ollama pull llama3.2

# Bulut modeli için:
ollama signin
ollama pull gpt-oss:120b-cloud
```

**Mevcut modeller:** `gpt-oss:120b-cloud` (varsayılan), `llama3`, `llama3.2`, `phi3`, `mistral`, `qwen2.5:3b`

> [!NOTE]
> Bulut modelleri (`-cloud` etiketi) için `ollama signin` ile giriş yapmanız gerekir.

### Groq

1. [console.groq.com](https://console.groq.com) adresinden API key alın
2. Arayüzde **LLM Sağlayıcı → Groq** seçin
3. API key ve model adını girin (varsayılan: `llama3-70b-8192`)

### Anthropic (Claude)

1. [console.anthropic.com](https://console.anthropic.com) adresinden API key alın
2. Arayüzde **LLM Sağlayıcı → Anthropic** seçin
3. API key ve model adını girin (varsayılan: `claude-3-5-sonnet-20241022`)

**Ortam Değişkenleri (opsiyonel):**

```bash
# Ollama
set LLM_PROVIDER=ollama
set OLLAMA_MODEL=gpt-oss:120b-cloud

# Groq
set LLM_PROVIDER=groq
set GROQ_API_KEY=gsk_...
set GROQ_MODEL=llama3-70b-8192

# Anthropic
set LLM_PROVIDER=anthropic
set ANTHROPIC_API_KEY=sk-ant-...
set ANTHROPIC_MODEL=claude-3-5-sonnet-20241022
```

---

## 🔌 API Endpoint'leri

| Method | Endpoint | Açıklama |
|--------|----------|----------|
| `GET` | `/health` | Sunucu sağlık kontrolü |
| `POST` | `/api/generate/report/stream` | SSE akışıyla rapor bölümü üretimi |
| `POST` | `/api/generate/chart_data` | LLM ile grafik JSON verisi üretimi |
| `POST` | `/api/chart/preview` | Matplotlib grafik önizleme (PNG base64) |
| `POST` | `/api/build/docx` | DOCX belgesi oluştur ve indir |

📖 Swagger belgeleri: [http://localhost:8000/docs](http://localhost:8000/docs)

---

## 🔄 Kullanım Akışı

```
  📄 PDF Yükle ──▶ 🗃️ RAG İndeksleme ──▶ 📝 Bölüm & Proje Bilgisi Gir
                                                      │
                                                      ▼
                                          🤖 Agent Pipeline (SSE)
                                          ├── 🔍 Researcher Agent
                                          ├── ✍️ Writer Agent
                                          └── 📋 Reviewer Agent
                                                      │
                                                      ▼
                              ✏️ İçerik Düzenle ──▶ 📊 Grafik Ekle ──▶ 📥 DOCX İndir
```

### Adım Adım:

1. **📚 Veri Odası** — PDF'lerinizi yükleyin, ChromaDB'ye otomatik işlenir
2. **⚙️ Proje & Şablon** — Şablon seçin, proje adı/özet bilgilerini girin
3. **📊 Grafik Oluşturucu** — Sidebar'dan grafik ayarlarını yapın, önizleyin, hedef bölüme ekleyin veya PNG olarak indirin
4. **🧠 Otonom Üretim** — Arka planda kesintisiz rapor üretimi başlatın. Sayfa değiştirseniz bile işlem devam eder, canlı ilerleme ve ajan logları görüntülenir
5. **📥 Düzenleme & Dışa Aktar** — Üretilen metni düzenleyin, eklenen grafikleri yönetin (kaldırma desteği), DOCX olarak indirin

---

## 📊 Grafik Yönetimi

Grafik Oluşturucu sayfası iki bölüme ayrılmıştır:

### Sidebar (Sol Panel)
- **Grafik Türü** seçimi (Pasta, Çubuk, Radar, Zaman Çizelgesi, Mimari, Akış)
- **Hedef Bölüm** dropdown'ı — grafiğin rapora ekleneceği bölümü seçin
- **Grafik Başlığı**, etiketler, değerler ve gelişmiş JSON düzenleme
- **🎨 Grafiği Oluştur / Önizle** butonu

### Ana Ekran (Sağ Taraf)
- Önizleme görüntüsü
- **📥 PNG Olarak İndir** — grafiği bilgisayara kaydet
- **📎 Rapora Ekle** — seçilen hedef bölüme grafiği ekle
- **🔄 Temizle** — önizlemeyi sıfırla

### Düzenleme Sayfasında Grafik Yönetimi
- Eklenen grafikler ilgili bölümlerin altında görüntülenir
- **🗑️ Kaldır** butonu ile istenmeyen grafikler silinebilir
- Silinen grafikler DOCX çıktısında da yer almaz

---

## 📦 Masaüstü Uygulaması (EXE) Derleme

Proje, bağımsız bir Windows yürütülebilir (`.exe`) dosyasına dönüştürülebilir. Özellikle Streamlit ve FastAPI'nin arka planda sorunsuz çalışması, paketleme esnasında karşılaşılan DLL hatalarının (SQLite ve pyexpat) `rth_ctypes_fix.py` ile önceden yüklenmesi sistem tarafından otomatik olarak ele alınmıştır.

Uygulamayı derlemek için sanal ortamınız (venv) aktifken şu komutu çalıştırın:

```bash
pyinstaller rapor_ajani.spec --clean --noconfirm
```

**İşlem tamamlandığında `dist/RaporAjani/RaporAjani.exe` dosyası oluşacaktır.**

Bu dosyaya çift tıkladığınızda arka planda sunucular başlar ve modern bir masaüstü penceresi (pywebview) içerisinde Streamlit arayüzü açılır. Herhangi bir çökme veya açılmama sorunu yaşarsanız, uygulamanın `.exe`'siyle aynı dizindeki `crash_log.txt` dosyasını inceleyebilirsiniz.

---

## 🛠️ Teknoloji Yığını

| Katman | Teknoloji |
|--------|-----------|
| **Backend API** | FastAPI, Uvicorn, Pydantic |
| **Frontend** | Streamlit (Glassmorphism Dark Theme) |
| **Masaüstü Shell** | pywebview |
| **Vektör DB** | ChromaDB |
| **PDF İşleme** | pypdf |
| **LLM Sağlayıcılar** | Ollama (yerel/bulut), Groq, Anthropic |
| **HTTP İstemci** | httpx, requests |
| **Grafik** | Matplotlib, NumPy |
| **Doküman Export** | python-docx |
| **Paketleme** | PyInstaller |

---

## 📧 İletişim

**Geliştirici:** Sudem Kırmız

**Takım:** YZT | MEVZUU

**GitHub:** [https://github.com/sudemkirmiz](https://github.com/sudemkirmiz)
