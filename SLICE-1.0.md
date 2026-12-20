# Chop · Slice 1.0

Implementasi lokal untuk WebP statis. Status visual masih eksperimental. Tidak ada klaim bahwa semua perubahan tak terlihat atau bahwa metode tertentu selalu lebih hemat.

## Menjalankan

Gunakan Python 3.10+ dan Pillow dengan libwebp serta LittleCMS. Untuk lingkungan benchmark yang sama gunakan Python 3.14.6 Windows x64. Pin benchmark mengikuti mesin pengujian dan mungkin tidak tersedia untuk versi Python lebih lama.

~~~powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -r requirements-quality.txt
python -m pip install -r benchmarks/requirements.txt
python -m pytest tests -q
python main.py --version
python main.py -i .\input -o .\output --mode lossless --dry-run
python main.py .\input .\output --mode lossless --effort balanced --report-json .\batch.json
python main.py -i .\input -o .\preview --mode visual --effort fast --existing skip --if-not-smaller keep
~~~

Tanpa mode, CLI lama memakai lebar maksimal 1920, Q82 M6, dan aset Editorial Seal. Instalasi minimal hanya membutuhkan requirements.txt. Mode baru menggunakan NumPy dan scikit-image. Format sumber baru mencakup WebP selain JPG, JPEG, PNG dan BMP. Batas awal 12 juta piksel, sisi maksimum 16383, RGB/RGBA 8-bit, satu frame. Mode baru membatasi proses aktif hingga empat. Gunakan satu worker bila RAM terbatas.

| Opsi | Perilaku mode baru |
| --- | --- |
| --mode lossless | Setiap kanal harus cocok dengan raster terorientasi setelah transformasi yang diminta, termasuk RGB tersembunyi. |
| --mode visual | Uji SSIM global, PSNR, SSIM lokal, dimensi, alpha dan metadata. Bila gagal, coba lossless. |
| --effort fast / balanced / max | Batas lossy 2 / 5 / 14. Lossless 1 / 2 / 3. Visual fast dan balanced hanya mencoba satu fallback lossless. Max selalu membandingkan ketiga kandidat lossless. |
| --metadata preserve / strip | Pertahankan ICC. Preserve menyertakan EXIF dan XMP yang didukung. Strip membuang keduanya. |
| --if-not-smaller skip / keep | Default skip. Gunakan keep untuk konversi wajib atau watermark yang harus ditulis. |
| --existing replace / skip / error | Default replace. Konflik antarsumber selalu gagal. |
| --dry-run | Rencana saja. Tidak menulis laporan maupun gambar. |
| --report-json | File .json atomik dengan status, byte, percobaan dan durasi. |
| --max-width / --watermark | Transformasi eksplisit. Tidak memperbesar sumber. |
| --quality | Hanya untuk jalur lama. |

Pemenang adalah file terkecil yang lulus di antara kandidat yang dicoba. Urutan preset memutus seri. Sumber tetap utuh. Exit 0 untuk sukses atau skip, 1 untuk kegagalan operasional, 2 untuk kesalahan argumen.

## Benchmark

[Hasil kalibrasi teknis](benchmarks/SLICE-1.0.md)

~~~powershell
# Bangun ulang hanya pada checkout baru tanpa dataset/images
python -m benchmarks.dataset
python -m benchmarks.run --smoke
python -m benchmarks.run --split calibration --output benchmarks/results/cal-01
python -m benchmarks.summarize --run benchmarks/results/cal-01
python -m benchmarks.review --run benchmarks/results/cal-01
python -m benchmarks.production --output benchmarks/results/production-01
~~~

Runner menolak direktori hasil yang sudah ada. Gunakan nama baru untuk tiap run. Manifest menyimpan checksum SHA-256. Setiap run menyimpan konfigurasi dan versi, status, jurnal CSV, agregasi JSON, ringkasan Markdown dan grafik. Peak RSS adalah puncak teramati pada interval 50 ms. Waktu pada tabel ringkasan hanya waktu encode pemenang. Ukur durasi batch dan biaya pencarian dengan benchmarks.production pada mesin yang tidak sedang menjalankan benchmark lain.

Grid penuh menguji 30 lossy dan 9 lossless, ditambah pembanding parameter lama Q82 M6 dengan kebijakan metadata yang sama. Ini mengisolasi pilihan encoder dari transformasi CLI lama. Satu warm-up per konfigurasi terpisah dari tiga repetisi terukur. Benchmark memakai satu worker. Konfigurasi visual awal 0,98 / 40 dB / 0,95. SSIM dihitung pada sRGB, dengan latar hitam dan putih untuk RGBA. Tile 64 piksel, langkah 32. Tidak ada SSIM bila sisi kurang dari tiga piksel.

## Batas data dan validasi

Korpus teknis lokal berisi 20 sampel kategori foto dari paket scikit-image dan Matplotlib, plus 40 pola buatan Chop. Sebagian sampel berupa citra ilmiah atau dokumen. File gambar tidak disertakan di Git. Gunakan hanya untuk uji regresi lokal. Periksa lisensi per aset sebelum distribusi. Manifest lokal ini tidak memenuhi kriteria 60 sumber nyata representatif.

Untuk kalibrasi manusia, siapkan manifest baru memakai kolom yang sama dengan dataset/manifest.csv, tambahkan source_id yang sama pada semua turunan satu sumber. Gunakan 20 foto dan 10 masing-masing untuk ilustrasi, screenshot, gradasi serta transparansi. Pisahkan 70/30 per kategori. Pasang --manifest pada tiap perintah. Jangan melihat holdout untuk mengatur ambang.

Berikan hanya folder blind kepada reviewer. Gambar memuat pasangan yang diacak dan crop 100%. Isi labels.csv dengan kode reviewer, lokasi, jenis artefak dan status acceptable, visible_artifact, atau uncertain. Selesaikan perbedaan antar-reviewer sebelum mengisi keputusan akhir. Kandidat yang lolos metrik tetapi dinilai uncertain atau visible_artifact menghalangi penguncian. Bila perlu ubah versi dan ambang di salinan thresholds.json lalu ulangi kalibrasi dengan --thresholds.

~~~powershell
python -m benchmarks.review --run benchmarks/results/cal-01 --manifest data/manifest.csv --lock benchmarks/results/locked.json
python -m benchmarks.run --manifest data/manifest.csv --thresholds benchmarks/results/locked.json --split validation --output benchmarks/results/holdout-01
python -m benchmarks.review --manifest data/manifest.csv --run benchmarks/results/holdout-01
~~~

Jangan aktifkan jaminan visual sebelum review holdout selesai. Perubahan ambang sesudah holdout membutuhkan set validasi baru. CLI masih memakai ambang eksperimen bawaan. AVIF dan JPEG XL berada di luar matriks ini.
