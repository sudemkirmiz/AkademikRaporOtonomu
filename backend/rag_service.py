"""
RAG Service  –  ChromaDB vektör veritabanı ile PDF yükleme & sorgulama
=====================================================================
•  ingest_pdf   : Bir PDF dosyasını okur, parçalar (chunk) ve ChromaDB'ye kaydeder.
•  retrieve     : Sorguya en yakın metin parçalarını getirir.
"""

from __future__ import annotations

import os
import uuid
import hashlib
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings
from pypdf import PdfReader

# ── Yapılandırma sabitleri ────────────────────────────────────────────
CHROMA_PERSIST_DIR: str = os.getenv(
    "CHROMA_PERSIST_DIR",
    str(Path(__file__).resolve().parent.parent / "data" / "chroma_db"),
)
COLLECTION_NAME: str = os.getenv("CHROMA_COLLECTION", "akademik_docs")

CHUNK_SIZE: int = int(os.getenv("CHUNK_SIZE", "500"))       # karakter sayısı
CHUNK_OVERLAP: int = int(os.getenv("CHUNK_OVERLAP", "100"))  # örtüşme


# ── ChromaDB istemcisi (singleton) ────────────────────────────────────
_client: chromadb.ClientAPI | None = None


def _get_client() -> chromadb.ClientAPI:
    """Kalıcı (persistent) ChromaDB istemcisini döndürür — tek sefer oluşturulur."""
    global _client
    if _client is None:
        os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
        _client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
    return _client


def get_collection(name: str = COLLECTION_NAME) -> chromadb.Collection:
    """Koleksiyonu al; yoksa oluştur."""
    client = _get_client()
    return client.get_or_create_collection(
        name=name,
        metadata={"hnsw:space": "cosine"},  # benzerlik metriği
    )


# ── Yardımcı fonksiyonlar ────────────────────────────────────────────

def _extract_text_from_pdf(pdf_path: str) -> list[dict[str, Any]]:
    """
    PDF'den sayfa sayfa metin çıkarır.
    Her eleman: {"page": int, "text": str}
    """
    reader = PdfReader(pdf_path)
    pages: list[dict[str, Any]] = []
    for idx, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        text = text.strip()
        if text:
            pages.append({"page": idx, "text": text})
    return pages


def _recursive_split(
    text: str,
    separators: list[str],
    chunk_size: int,
) -> list[str]:
    """
    Metni hiyerarşik ayırıcı zinciriyle özyinelemeli olarak böler.
    İlk uygun ayırıcıyla parçalar; parça hâlâ büyükse bir alt seviye
    ayırıcıyla yeniden böler (RecursiveCharacterTextSplitter mantığı).
    """
    if not text or len(text) <= chunk_size:
        return [text] if text else []

    # Uygun bir ayırıcı bul
    separator = separators[-1]  # fallback: tek karakter
    for sep in separators:
        if sep in text:
            separator = sep
            break

    parts = text.split(separator)

    # Parçaları birleştirerek chunk_size'a sığdır
    merged: list[str] = []
    current = ""
    remaining_seps = separators[separators.index(separator) + 1:] if separator in separators else separators[1:]

    for part in parts:
        part = part.strip()
        if not part:
            continue

        candidate = f"{current}{separator}{part}".strip() if current else part

        if len(candidate) <= chunk_size:
            current = candidate
        else:
            if current:
                merged.append(current)
            # Bu parça tek başına chunk_size'dan büyükse alt seviyeye in
            if len(part) > chunk_size:
                if remaining_seps:
                    sub_chunks = _recursive_split(part, remaining_seps, chunk_size)
                    merged.extend(sub_chunks)
                else:
                    # Son çare: kayan pencereyle karakter bazlı böl
                    start = 0
                    while start < len(part):
                        merged.append(part[start:start + chunk_size])
                        start += chunk_size
                current = ""
            else:
                current = part

    if current:
        merged.append(current)

    return merged


# Anlamsal bütünlük sırasına göre ayırıcı hiyerarşisi
_SEPARATORS: list[str] = ["\n\n", "\n", ". ", "! ", "? ", "; ", ", ", " "]


def _chunk_text(
    text: str,
    chunk_size: int = CHUNK_SIZE,
    chunk_overlap: int = CHUNK_OVERLAP,
) -> list[str]:
    """
    Metni anlamsal bütünlüğe göre hiyerarşik ayırıcılarla parçalara böler.
    (RecursiveCharacterTextSplitter mantığı)

    Ayırıcı hiyerarşisi (büyükten küçüğe):
        \\n\\n  →  \\n  →  .  →  !  →  ?  →  ;  →  ,  →  (boşluk)

    Overlap: ardışık chunk'lar arasında son `chunk_overlap` karakter
    bir sonraki chunk'ın başına eklenir.
    """
    if not text:
        return []

    # 1) Hiyerarşik özyinelemeli bölme
    raw_chunks = _recursive_split(text.strip(), _SEPARATORS, chunk_size)

    if not raw_chunks:
        return []

    if chunk_overlap <= 0 or len(raw_chunks) <= 1:
        return raw_chunks

    # 2) Overlap uygula — her chunk'un sonundaki overlap kadar metni
    #    bir sonraki chunk'un başına ekle
    overlapped: list[str] = [raw_chunks[0]]
    for i in range(1, len(raw_chunks)):
        prev = raw_chunks[i - 1]
        overlap_text = prev[-chunk_overlap:] if len(prev) >= chunk_overlap else prev
        merged = f"{overlap_text} {raw_chunks[i]}".strip()
        # Overlap eklenince chunk_size aşılırsa ham chunk'u kullan
        if len(merged) > chunk_size * 1.2:
            overlapped.append(raw_chunks[i])
        else:
            overlapped.append(merged)

    return overlapped


def _make_chunk_id(source: str, page: int, chunk_idx: int) -> str:
    """Tekrarlanabilir, deterministik bir chunk ID'si üretir."""
    raw = f"{source}::p{page}::c{chunk_idx}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


# ── Ana fonksiyonlar ─────────────────────────────────────────────────

def ingest_pdf(
    pdf_path: str,
    *,
    collection_name: str = COLLECTION_NAME,
    extra_metadata: dict[str, Any] | None = None,
    chunk_size: int = CHUNK_SIZE,
    chunk_overlap: int = CHUNK_OVERLAP,
) -> dict[str, Any]:
    """
    Bir PDF dosyasını okuyup ChromaDB'ye yükler.

    Parametreler
    ------------
    pdf_path : str
        PDF dosyasının yolu.
    collection_name : str
        Hedef ChromaDB koleksiyon adı.
    extra_metadata : dict, opsiyonel
        Her chunk'a eklenecek ekstra metadata alanları.
    chunk_size : int
        Chunk boyutu (karakter).
    chunk_overlap : int
        Ardışık chunk'lar arası örtüşme (karakter).

    Döndürür
    --------
    dict : {"source": str, "total_pages": int, "total_chunks": int}
    """
    pdf_path_resolved = str(Path(pdf_path).resolve())
    if not Path(pdf_path_resolved).is_file():
        raise FileNotFoundError(f"PDF bulunamadı: {pdf_path_resolved}")

    source_name = Path(pdf_path_resolved).name

    # 1) Metin çıkar
    pages = _extract_text_from_pdf(pdf_path_resolved)
    if not pages:
        raise ValueError(f"PDF'den metin çıkarılamadı: {source_name}")

    # 2) Chunk'la
    all_ids: list[str] = []
    all_documents: list[str] = []
    all_metadatas: list[dict[str, Any]] = []

    for page_info in pages:
        page_num = page_info["page"]
        chunks = _chunk_text(page_info["text"], chunk_size, chunk_overlap)

        for chunk_idx, chunk_text in enumerate(chunks):
            chunk_id = _make_chunk_id(source_name, page_num, chunk_idx)

            metadata: dict[str, Any] = {
                "source": source_name,
                "source_path": pdf_path_resolved,
                "page": page_num,
                "chunk_index": chunk_idx,
                "char_count": len(chunk_text),
            }
            if extra_metadata:
                metadata.update(extra_metadata)

            all_ids.append(chunk_id)
            all_documents.append(chunk_text)
            all_metadatas.append(metadata)

    # 3) ChromaDB'ye ekle (upsert — tekrar yüklemeye dayanıklı)
    collection = get_collection(collection_name)
    batch_size = 500
    for i in range(0, len(all_ids), batch_size):
        collection.upsert(
            ids=all_ids[i : i + batch_size],
            documents=all_documents[i : i + batch_size],
            metadatas=all_metadatas[i : i + batch_size],
        )

    return {
        "source": source_name,
        "total_pages": len(pages),
        "total_chunks": len(all_ids),
    }


def retrieve(
    query: str,
    *,
    n_results: int = 3,
    collection_name: str = COLLECTION_NAME,
    where: dict[str, Any] | None = None,
    where_document: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """
    Sorguya en yakın metin parçalarını ChromaDB'den getirir.

    Parametreler
    ------------
    query : str
        Arama sorgusu (doğal dil).
    n_results : int
        Döndürülecek maksimum sonuç sayısı.
    collection_name : str
        Koleksiyon adı.
    where : dict, opsiyonel
        Metadata filtresi  (örn. {"source": "rapor.pdf"}).
    where_document : dict, opsiyonel
        Doküman içeriği filtresi (örn. {"$contains": "yapay zeka"}).

    Döndürür
    --------
    list[dict] : Her eleman şu anahtarları içerir:
        - id          : chunk ID
        - text        : chunk metni
        - metadata    : ilgili metadata
        - distance    : sorguya olan uzaklık (0'a yakın = daha alakalı)
    """
    collection = get_collection(collection_name)

    if collection.count() == 0:
        return []

    query_kwargs: dict[str, Any] = {
        "query_texts": [query],
        "n_results": min(n_results, collection.count()),
    }
    if where:
        query_kwargs["where"] = where
    if where_document:
        query_kwargs["where_document"] = where_document

    results = collection.query(**query_kwargs)

    # ChromaDB sonuçlarını düzleştir
    items: list[dict[str, Any]] = []
    ids = results.get("ids", [[]])[0]
    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]

    for _id, doc, meta, dist in zip(ids, documents, metadatas, distances):
        items.append({
            "id": _id,
            "text": doc,
            "metadata": meta,
            "distance": round(dist, 4),
        })

    return items


def delete_source(
    source_name: str,
    collection_name: str = COLLECTION_NAME,
) -> int:
    """
    Belirli bir kaynağa ait tüm chunk'ları siler.

    Döndürür
    --------
    int : silinen chunk sayısı (tahmini)
    """
    collection = get_collection(collection_name)
    before = collection.count()
    collection.delete(where={"source": source_name})
    after = collection.count()
    return before - after


def list_sources(collection_name: str = COLLECTION_NAME) -> list[str]:
    """Koleksiyondaki benzersiz kaynak (PDF) isimlerini döndürür."""
    collection = get_collection(collection_name)
    if collection.count() == 0:
        return []

    all_meta = collection.get(include=["metadatas"])["metadatas"]
    sources = sorted({m["source"] for m in all_meta if "source" in m})
    return sources


def collection_stats(collection_name: str = COLLECTION_NAME) -> dict[str, Any]:
    """Koleksiyon hakkında özet istatistik döndürür."""
    collection = get_collection(collection_name)
    count = collection.count()
    sources = list_sources(collection_name) if count > 0 else []
    return {
        "collection": collection_name,
        "total_chunks": count,
        "total_sources": len(sources),
        "sources": sources,
    }
