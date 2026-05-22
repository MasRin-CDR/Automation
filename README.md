# Auto Scroll & Copy Extractor

Modern Windows desktop automation app untuk klik tombol `COPY`, ambil clipboard, simpan ke SQLite, lalu klik tombol `NEXT` pada aplikasi target seperti HaditsSoft. Target bisa dipilih dengan floating pointer overlay yang draggable, lalu disimpan relatif terhadap window target.

## Struktur Project

```text
project/
|-- app/
|   |-- ui/
|   |-- automation/
|   |-- database/
|   |-- services/
|   |-- utils/
|   |-- config/
|   `-- core/
|-- data/
|-- exports/
|-- logs/
|-- assets/
|-- main.py
|-- requirements.txt
|-- requirements-optional-ocr.txt
|-- build_windows.ps1
`-- .env
```

## Modul

- `main.py`: bootstrap aplikasi, load config, setup logging, initialize database, dan start UI.
- `app/config/settings.py`: konfigurasi berbasis `.env`, path relatif ke project atau folder `.exe`.
- `app/core/entities.py`: dataclass domain untuk target window, pointer target, settings, stats, callbacks, dan record database.
- `app/database/db_manager.py`: akses SQLite thread-safe dengan WAL mode, unique hash, dan index.
- `app/automation/worker.py`: worker thread untuk workflow `COPY -> clipboard -> save -> NEXT`.
- `app/services/clipboard_service.py`: clipboard validation pasif, timeout, dan retry tanpa menulis marker ke clipboard target.
- `app/services/window_service.py`: list/focus target window, capture pointer relatif, dan click target dinamis.
- `app/services/target_config_service.py`: load/save target window dan pointer target.
- `app/ui/floating_pointer.py`: dua marker overlay draggable untuk target `COPY` dan `NEXT`.
- `app/services/export_service.py`: export CSV, TXT, JSON, DOCX.
- `app/services/hotkey_service.py`: global hotkey start/pause dan stop memakai `pynput`.
- `app/ui/main_window.py`: dashboard CustomTkinter modern dengan table, preview, log panel, stats, dan action panel.
- `app/utils/*`: logging, hashing, dan timestamp helper.

## Database Setup

Database otomatis dibuat saat aplikasi pertama kali dijalankan:

```sql
CREATE TABLE IF NOT EXISTS scraped_data (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    text_content TEXT NOT NULL,
    text_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);
```

Lokasi default:

```text
data/auto_scroll_copy.db
```

Duplicate detection memakai SHA-256 dari teks yang sudah dinormalisasi. Hash unik diproteksi langsung oleh SQLite lewat `UNIQUE`.

## Cara Menjalankan

1. Buat virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

2. Install dependency:

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

3. Jalankan aplikasi:

```powershell
python main.py
```

4. Workflow penggunaan:

- Buka aplikasi target, misalnya HaditsSoft.
- Klik `Use Active`, lalu dalam 3 detik fokuskan HaditsSoft. Atau pilih HaditsSoft dari dropdown `Target Window`.
- Klik `Enable Pointer Overlay`.
- Drag marker cyan `C` ke tombol `Copy`.
- Drag marker orange `N` ke tombol panah `Next`.
- Klik `Save Position`.
- Gunakan `Test COPY` dan `Test NEXT` untuk memastikan target tepat.
- Klik `Save Target Config`.
- Atur `Source`, startup delay, delay after COPY, delay after NEXT, retry, dan limit data.
- Klik `Start`.
- Selama startup delay, biarkan aplikasi target terbuka dan siap di halaman pertama.
- Worker akan klik `COPY`, validasi clipboard berubah, simpan/skip duplicate, klik `NEXT`, lalu ulangi.
- Gunakan `Pause`, `Stop`, atau global hotkey.

Default global hotkey:

- `ctrl+alt+s`: toggle start/pause
- `ctrl+alt+x`: stop
- `ctrl+alt+o`: show/hide floating overlay

Alternatif tanpa overlay:

- Klik `Set Copy Target`, arahkan mouse ke tombol `Copy`, lalu tekan `Enter`.
- Klik `Set Next Target`, arahkan mouse ke tombol panah `Next`, lalu tekan `Enter`.

## Target Config

Target disimpan otomatis di:

```text
data/target_config.json
```

Isi config:

```json
{
  "window": {
    "hwnd": 123456,
    "title": "HaditsSoft",
    "class_name": "..."
  },
  "copy_target": {
    "relative_x": 0.6402,
    "relative_y": 0.0283,
    "element_name": "Copy",
    "control_type": "Button"
  },
  "next_target": {
    "relative_x": 0.5241,
    "relative_y": 0.0310,
    "element_name": "",
    "control_type": ""
  }
}
```

Nilai pointer adalah rasio relatif terhadap ukuran dan posisi window target. Jika window digeser, aplikasi menghitung ulang posisi klik dari window terbaru.

## Floating Pointer

Fitur overlay:

- `Enable Pointer Overlay`: menampilkan marker `C` dan `N`.
- `Hide Overlay`: menyembunyikan marker agar tidak menghalangi target.
- `Save Position`: menyimpan posisi marker sebagai target window-relative.
- `Reset Target`: menghapus target COPY/NEXT.
- `Snap to target window`: validasi marker harus berada di dalam window target.
- `Opacity`: mengatur transparansi marker.
- `Export DOCX`: export isi hasil scraping saja ke file Word `.docx`, tanpa source, waktu, hash, atau nomor record.
- `Reset Live Data`: menghapus seluruh isi tabel `scraped_data` setelah konfirmasi.

Saat automation dimulai, overlay otomatis disimpan lalu disembunyikan agar tidak menghalangi klik aplikasi target.

## Build Menjadi EXE

Cara cepat:

```powershell
.\build_windows.ps1
```

Atau manual:

```powershell
python -m PyInstaller `
  --noconfirm `
  --onefile `
  --windowed `
  --name "Auto Scroll & Copy Extractor" `
  --collect-all customtkinter `
  --collect-all pywinauto `
  --collect-all comtypes `
  --add-data ".env;." `
  main.py
```

Hasil build ada di:

```text
dist/Auto Scroll & Copy Extractor.exe
```

Saat dijalankan sebagai `.exe`, folder `data`, `exports`, `logs`, dan `assets` dibuat di folder yang sama dengan executable.

## Checklist Stability & Security

- Path tidak di-hardcode, semua relatif ke project atau folder `.exe`.
- SQLite memakai lock thread-safe dan `check_same_thread=False`.
- Database memakai WAL mode dan `busy_timeout`.
- Duplicate detection memakai hash unik di level database.
- UI tidak freeze karena automation berjalan di worker thread.
- Update UI dari worker melewati queue thread-safe.
- Clipboard memiliki timeout, retry, validasi kosong, dan change detection pasif agar aplikasi target tidak bentrok saat menulis clipboard.
- Worker punya pause, resume, stop event, graceful shutdown, dan PyAutoGUI fail-safe.
- Auto resume untuk error sementara bisa diaktifkan/dimatikan dari UI.
- Stop otomatis jika clipboard tidak berubah berkali-kali, limit data tercapai, target window tidak ditemukan, target invalid, atau klik NEXT gagal.
- Floating overlay disembunyikan otomatis saat test click atau automation start agar tidak mengganggu klik.
- Logging memakai rotating file handler di folder `logs`.
- Export berjalan dari database dan menghasilkan file lokal offline.

## Best Practice Maintenance

- Simpan logic automation di `app/automation`, bukan di UI.
- Tambahkan fitur bisnis baru sebagai service di `app/services`.
- Jangan akses widget Tkinter langsung dari thread worker.
- Tambahkan migration database bila schema berubah.
- Jaga dependency optional tetap terpisah dari `requirements.txt` core.
- Test perubahan database dengan insert duplicate dan export.
- Test target dengan `Test COPY` dan `Test NEXT` sebelum menjalankan ribuan data.
- Simpan ulang `Save Position` setelah menggeser marker overlay.
- Jika layout aplikasi target berubah, ulangi `Set Copy Target` dan `Set Next Target`.
- Backup folder `data` sebelum upgrade versi production.
