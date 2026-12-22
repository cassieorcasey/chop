# Chop · Panduan pengembangan multi-format

Build ini memakai Slice 1.0 sebagai baseline. Fitur baru masih dalam pengujian teknis. Prarilis Slice 2.0-beta.1 memakai tag `v2.0.0-beta.1`. Slice 1.0 tetap menjadi rilis stabil. Pengujian ini tidak mengaktifkan jaminan visual atau mengubah strategi default menjadi adaptive.

## Lingkungan Windows

Gunakan Python 3.14 x64 untuk mereproduksi pin benchmark. CLI lama tetap menggunakan dua dependensi runtime di requirements.txt. Mode terverifikasi membutuhkan NumPy dan scikit-image. Dukungan AVIF bergantung pada build Pillow dan codec AV1 di dalamnya.

~~~powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-quality.txt
python -m pip install -r benchmarks/requirements-multiformat.txt
python main.py --list-formats
python -m pytest tests -q
~~~

Gunakan hasil `--list-formats` di mesin tujuan. Perintah ini menguji encode dan decode kecil. Build Pillow yang mengenali ekstensi AVIF tetap dapat gagal ketika encoder AV1 tidak tersedia.

| Format | Ekstensi | Lossless | Visual | Catatan |
| --- | --- | --- | --- | --- |
| WebP | .webp | Ya | Ya | Default. Preset manual Slice 1.0 tetap berlaku. |
| JPEG | .jpg | Tidak | Ya | Alias jpg. Hanya gambar opak. |
| PNG | .png | Ya | Ya | Selalu diuji dengan kesamaan piksel penuh. |
| AVIF | .avif | Tidak | Ya | Opsional. Kandidat dengan alpha yang berubah gugur. |
| JPEG XL | .jxl | Eksperimental | Eksperimental | Hanya manual jika probe libjxl berhasil. Belum diuji dengan binary nyata di lingkungan ini. |

Format pada tabel berlaku untuk output. Input mode baru tetap raster statis 8-bit RGB atau RGBA dalam JPEG, BMP, PNG, dan WebP. Batas awal 12 juta piksel dan 16.383 piksel per sisi berlaku sebelum resize. Maksimum empat worker untuk mode terverifikasi. Gunakan satu worker bila RAM terbatas.

Untuk JPEG XL, sediakan pasangan cjxl dan djxl dengan versi yang sama di PATH atau gunakan path absolut melalui CHOP_CJXL dan CHOP_DJXL. Adapter memeriksa versi, memakai satu thread dan timeout 120 detik per proses. Konversi perantara melalui PNG dapat kehilangan metadata. Jika metadata wajib tidak dapat dibuktikan, kandidat ditolak. JXL dikeluarkan dari auto archive sambil menunggu pengujian integritas dan kompatibilitas.

## Contoh CLI

~~~powershell
python main.py -i .\input -o .\output
python main.py -i .\input -o .\output --mode lossless --format png --if-not-smaller keep
python main.py -i .\input -o .\output --mode visual --format jpg --effort fast
python main.py -i .\input -o .\output --mode visual --format avif --metadata strip
python main.py -i .\input -o .\output --mode visual --format auto --compatibility web --dry-run
python main.py -i .\input -o .\output --mode visual --format auto --compatibility web --effort balanced --report-json .\report.json
python main.py -i .\input -o .\output --mode lossless --format auto --compatibility archive --strategy adaptive
~~~

Tanpa mode, jalur lama memakai WebP Q82 M6 dan batas lebar 1920. Format eksplisit memerlukan mode. Mode terverifikasi memakai resolusi asli kecuali transformasi diminta. Gerbang lossless membandingkan hasil dengan raster setelah orientasi, resize dan watermark. Gerbang lossy memeriksa alpha, metadata, dimensi, SSIM global minimal 0,98, PSNR minimal 40 dB serta SSIM lokal minimal 0,95. Ambang ini eksperimental.

Mode manual hanya mencoba format yang diminta. JPEG dan AVIF tanpa kandidat visual yang lulus akan gagal. Gambar dengan sisi lebih pendek dari tiga piksel membutuhkan jalur lossless. Kebijakan strip mempertahankan ICC. Gunakan keep untuk tetap menyimpan hasil valid berukuran sama atau lebih besar. Kode keluar 0 berarti berhasil atau dilewati, 1 berarti ada kegagalan operasi atau kualitas, 2 berarti argumen tidak valid.

### Pemilihan otomatis

Profil universal mengizinkan JPEG, PNG dan WebP. Web menambahkan AVIF. Archive juga mencantumkan JXL dengan pembatasan di atas. Ini kebijakan pemilihan format, bukan sertifikasi perangkat. Codec yang tidak tersedia, tidak mendukung mode, atau tidak sesuai dengan transparansi input dikecualikan.

Budget fast, balanced, max masing-masing 6, 12 dan 36 percobaan, termasuk yang gagal. Exhaustive menguji semua kandidat dalam budget. Adaptive mengurutkan kandidat dari thumbnail maksimal 256 piksel dan statistik kalibrasi. Heuristik memperhitungkan warna, tepi, area halus dan transparansi. Setelah setiap codec terwakili dan setidaknya separuh daftar dicoba, pencarian bisa berhenti bila kandidat berikutnya diperkirakan kurang menguntungkan. Tanpa hasil valid, pencarian berlanjut hingga batas. Penilaian selalu memakai resolusi penuh. Pemenang adalah file terkecil yang telah diuji dan lulus, dengan urutan percobaan sebagai pemutus seri.

### Perlindungan file

Dry-run membaca kemampuan statis tanpa encode, worker atau penulisan laporan. Rencana auto mencadangkan semua ekstensi yang mungkin sebelum decode. Konflik antarsumber menggagalkan seluruh sumber yang bertabrakan. Pada skip atau error, satu alternatif yang sudah ada berlaku bagi seluruh job. Replace hanya mengganti hasil terpilih. Alternatif lain tetap di disk.

Worker memeriksa ulang target di bawah kunci direktori `.nama.chop-lock` sebelum publikasi. Proses yang bertabrakan dengan kunci aktif melaporkan konflik. Jika proses mati paksa, periksa tidak ada worker yang masih aktif sebelum membersihkan kunci yang tersisa. Writer eksternal yang mengabaikan protokol dapat membuat alternatif berbeda secara bersamaan. Untuk skip dan error, Windows menggunakan rename tanpa timpa dan POSIX menggunakan hard link. Jika filesystem menolak operasi aman, pekerjaan gagal.

### Migrasi laporan JSON

Schema 2 mempertahankan counts, ukuran, durasi, items, selected dan attempts. Gunakan destination dari laporan, jangan lagi membangun nama dengan akhiran .webp. Pada auto yang tidak menulis hasil, destination dapat null. Baca possible_destinations dan existing_alternatives untuk rencana dan file lain. Format yang diminta ada di requested_format, sedangkan format dan mode pemenang ada di format_id dan selected_coding_mode. Status tiap percobaan, backend, params, waktu dan metrik tersimpan di attempts. Skor PSNR tak hingga memakai nilai null dengan psnr_is_infinite bernilai true. Laporan juga menyimpan profil, strategi, fitur, alasan berhenti dan kandidat yang dilewati.

## Reproduksi benchmark

Gunakan direktori hasil baru untuk tiap run. Untuk checkout baru saja jalankan `python -m benchmarks.dataset` jika dataset/images belum tersedia. Hash dapat berubah menurut versi Pillow dan paket sampel. Manifest Slice 1.0 tetap dibaca runner. Perintah inventory menambahkan source_id dan status EXIF/XMP ke salinan baru.

~~~powershell
python -m benchmarks.inventory --output benchmarks/dataset/inventory-local.csv
python -m benchmarks.run --smoke
python -m benchmarks.run --config benchmarks/config-multiformat.json --codec jpeg --smoke
python -m benchmarks.run --config benchmarks/config-multiformat.json --codec all --smoke
python -m benchmarks.run --config benchmarks/config-multiformat.json --codec all --split calibration --output benchmarks/results/example-cal
python -m benchmarks.summarize --run benchmarks/results/example-cal
python -m benchmarks.review --run benchmarks/results/example-cal
python -m benchmarks.train_profile --run benchmarks/results/example-cal --output benchmarks/results/example-cal/profile.json
python -m benchmarks.strategies --output benchmarks/results/example-strategies --workers 4 --repetitions 3
~~~

Model yang dipakai CLI berada di src/search-profile.json. Perintah train_profile menulis profil terpisah. Untuk membandingkan profil hasil kalibrasi baru, periksa data dan versi backend lalu gunakan profil tersebut di src/search-profile.json sebelum menjalankan strategies. Bandingkan hanya pasangan dengan hasil stabil dan lulus dalam mode yang sama. Laporan grid memisahkan lossy dan lossless, sementara simulasi CLI memperbolehkan fallback sesuai kebijakan pengguna.

Korpus teknis berisi 20 sampel kategori foto dan 40 pola sintetis. Hasilnya hanya untuk regresi. Review manusia, evaluasi holdout dan penerbitan Slice 2.0 ditunda.
