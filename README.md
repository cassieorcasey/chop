# Chop v0.1

Chop adalah CLI Python 3.10+ untuk mengubah folder gambar menjadi WebP melalui `python main.py`.

## Struktur dan kontrak

| Bagian | Kontrak | Tanggung jawab |
| --- | --- | --- |
| `main.py` | Argumen terminal → exit code | Entry point dengan guard multiprocessing untuk Windows. |
| `src/cli.py` | `main(argv) -> int` | Validasi argumen dan logo, lalu cetak kegagalan dan ringkasan. |
| `src/batch.py` | `run_batch(input_dir, output_dir, options, workers) -> BatchReport` | Pindai file, deteksi konflik target, jalankan worker paralel, dan kumpulkan hasil. |
| `src/processor.py` | `process_image(source, destination, options) -> ProcessingResult` | Proses satu file dengan Pillow. Kembalikan path, dimensi, dan ukuran byte. Teruskan exception ke pemanggil. |
| `assets/` | Logo PNG transparan | Tempat menyimpan aset pengguna. Logo juga bisa disimpan di lokasi lain. |
| `tests/test_processor.py` | Fixture yang dibuat saat tes | Verifikasi EXIF, transparansi, batas ukuran dan kegagalan dekode. |

`ProcessingOptions` dan hasilnya adalah dataclass immutable. Worker menerima path dan opsi yang dapat diserialisasi. `BatchReport` memuat hasil sukses, kegagalan per file, serta durasi.

## Pipeline satu gambar

1. Buka gambar dan jalankan `ImageOps.exif_transpose()` sebelum mengukur dimensi.
2. Jika lebar melampaui batas, hitung tinggi sebagai `max(1, tinggi * max_width // lebar)` dan resize dengan LANCZOS. Normalisasi representasi piksel sebelum resize jika mode indeks atau kedalaman warna menghalangi resampling, atau jika transparansi perlu dikonversi menjadi alpha.
3. Buat kanvas RGBA jika watermark aktif. Tempatkan logo PNG atau teks putih di kanan bawah. Batasi lebar watermark hingga 15 persen lebar hasil dan tinggi hingga ruang yang tersedia. Pertahankan ukuran asli logo kecil. Gunakan margin 2 persen lebar, dibatasi agar tetap muat pada gambar kecil. Kalikan alpha watermark dengan opasitas. Opasitas nol melewati overlay.
4. Pilih RGBA untuk gambar transparan dan RGB untuk gambar lain. Enkode WebP lossy dengan `quality` dan `method=6`. Tulis ke file sementara di folder tujuan, lalu ganti target setelah enkode selesai.

Untuk watermark teks, coba DejaVu Sans, lalu Arial pada Windows atau macOS atau DejaVu Sans pada lokasi standar Linux. Gunakan font bawaan Pillow jika pencarian gagal. Cakupan karakter bergantung pada font yang tersedia. PNG memberi tampilan konsisten lintas sistem.

## Kontrak terminal

| Argumen | Default | Validasi dan perilaku |
| --- | --- | --- |
| `-i`, `--input` | Wajib | Direktori sumber yang ada. Pindai JPG, JPEG, PNG dan BMP secara rekursif, tanpa membedakan kapitalisasi ekstensi. |
| `-o`, `--output` | `./output` | Direktori tujuan berbeda dari sumber. Jika berada di dalam sumber, pemindai melewati folder tujuan. |
| `--max-width` | `1920` | Bilangan bulat ≥ 1. |
| `--quality` | `82` | Bilangan bulat 1–100. |
| `--watermark` | Kosong | Nilai berakhiran `.png` atau menunjuk file yang ada dianggap path dan harus berisi PNG dengan piksel transparan. Nilai lain yang berisi teks dianggap watermark teks. |
| `--opacity` | `0.35` | Angka 0–1. |
| `--workers` | Jumlah CPU atau 1 | Bilangan bulat ≥ 1. Jumlah proses aktif dibatasi oleh jumlah pekerjaan dan batas platform di Windows. |

## Perilaku batch

- `raw/acara/foto.JPG` menghasilkan `output/acara/foto.webp`. Chop hanya membaca file sumber dan melewati symlink saat pemindaian.
- Target dengan nama sama setelah normalisasi kapitalisasi menimbulkan konflik. Konflik juga terjadi jika satu target file dibutuhkan sebagai direktori oleh target lain. Semua pekerjaan yang berkonflik ditandai gagal sebelum worker berjalan.
- Eksekusi ulang mengganti WebP lama secara atomik per file. Jika enkode gagal, hasil lama tetap tersedia. Batch yang terhenti dapat menyisakan hasil yang sudah selesai.
- File korup atau gagal ditulis dicatat per file. Kegagalan pemindaian atau kerusakan pool adalah error batch. Folder tanpa gambar yang cocok menghasilkan ringkasan nol serta exit code `0`.
- Penghematan dihitung dari pasangan input dan output yang sukses. Satuan 1 MB = 1.000.000 byte. Persentase = (byte sumber − byte WebP) / byte sumber × 100 persen, atau 0 bila hasil sukses kosong. Nilai negatif berarti WebP lebih besar.
- Exit code `0` berarti selesai tanpa kegagalan. `1` berarti ada kegagalan file atau error batch. `2` berarti argumen tidak valid.

## Instalasi dan penggunaan

Jalankan dari direktori proyek dengan interpreter Python 3.10+.

~~~powershell
python -m pip install -r requirements.txt
python -m pip install pytest
python -m pytest -q
python main.py -i ./sample -o ./output --watermark "Cassandra" --workers 4
python main.py -i ./sample -o ./output --watermark ./assets/logo.png --opacity 0.35
~~~

Buat `sample/` dan isi dengan gambar sumber. Untuk contoh logo, letakkan PNG transparan di `assets/logo.png`.

## Kriteria penerimaan

| Skenario | Hasil yang diharapkan |
| --- | --- |
| JPEG 160×80 dengan EXIF orientasi 6 dan batas lebar 100 | WebP 80×160. |
| PNG berpalet transparan dengan resize dan watermark | WebP RGBA yang mempertahankan area transparan dan opak. |
| PNG 17×11 dengan batas lebar 1920 | WebP 17×11. |
| JPG kosong | Error dekode dan target yang sudah ada tetap utuh. |
| Satu gambar valid di subfolder dan satu JPG kosong | WebP valid di subfolder, satu kegagalan tercatat, exit code 1. |
| `foto.jpg` dan `foto.png` dalam folder yang sama | Dua kegagalan konflik tanpa penulisan target baru. |

Rencana awal mengusulkan perintah global, posisi dan skala watermark yang dapat diatur, TIFF, dan dry-run. Fitur tersebut berada di luar kontrak v0.1. Ukur kinerja pada kombinasi ukuran gambar, jumlah worker, dan media penyimpanan yang representatif sebelum menetapkan target throughput.

Lihat [ROADMAP.md](ROADMAP.md) untuk tahapan pengembangan dan kriteria penerimaan.
