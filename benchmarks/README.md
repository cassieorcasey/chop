# Slice 0.2.1 · Baseline dan benchmark WebP

**Keputusan rilis.** Pertahankan konfigurasi lama untuk pemanggilan biasa. Lossless metode 4 mempertahankan seluruh piksel pada 65 sampel, tetapi hanya 6 dari 13 foto yang mengecil. Kandidat visual Q95 tetap melampaui salah satu batas sementara pada 5 dari 20 gambar validasi. Mode visual masih memerlukan penilaian manusia.

## Baseline v0.1.1

Checkout dasar `7d5ec2c` lulus 30 tes. Suite Slice menambahkan dua tes untuk identitas versi dan dimensi CLI, serta memeriksa checksum dalam batch campuran. Pada Windows, 32 tes lulus termasuk EXIF, alpha, sumber korup, konflik, output bersarang, flag ilegal dan target yang muncul saat enkode. Kode keluar yang diuji adalah 0 untuk sukses atau skip, 1 untuk konflik dan kegagalan file, serta 2 untuk opsi ilegal.

Kedua baseline menggunakan CLI asli, dua worker, kualitas 82, metode 6, tanpa watermark. Satu putaran pemanasan mendahului tiga putaran terukur. Waktu mencakup startup proses. Seluruh batch terukur keluar dengan kode 0 dan checksum SHA-256 sumber tetap sama.

| Set | Batas lebar | Byte input | Byte WebP | Median detik |
| --- | ---: | ---: | ---: | ---: |
| 65 gambar | 1920 | 1.170.315 | 376.194 | 10,585 |
| 65 gambar | 16383 | 1.170.315 | 376.194 | 10,179 |
| Kontrol 2400 × 240 | 1920 | 2.364 | 1.118 | 2,057 |
| Kontrol 2400 × 240 | 16383 | 2.364 | 1.872 | 1,840 |

Semua sampel utama berukuran kecil sehingga kedua konfigurasi menghasilkan dimensi yang sama setelah koreksi orientasi. Kontrol lebar menghasilkan 1920 × 192 dan 2400 × 240. CLI lama kehilangan 10 dari 10 profil ICC. Angka byte baseline mencakup kehilangan metadata ini. Waktu tumpang tindih dengan eksperimen lain pada perangkat yang sama dan hanya menggambarkan satu lingkungan.

## Benchmark v0.2

[Manifest](manifest.csv) mencatat SHA-256, ukuran, dimensi awal, mode RGB/RGBA, ICC, orientasi dan split tiap sampel. Dataset terdiri dari 13 foto atau tekstur dari contoh scikit-image 0.26.0 dan 52 pola sintetis. Tampilan berteks merupakan simulasi UI. Tujuh foto dikompresi ulang ke JPEG kualitas 75. Setiap kategori memakai indeks 00–08 untuk kalibrasi dan 09–12 untuk validasi. Terdapat 45 sampel kalibrasi, 20 validasi, 10 berprofil sRGB dan 10 berorientasi EXIF 6.

Lingkungan uji menggunakan Windows 11 build 26200, AMD64 Family 25 Model 68, 16 CPU logis, Python 3.14.6, Pillow 12.3.0 dan libwebp 1.6.0. Benchmark berjalan serial. Setiap kandidat melalui satu pemanasan dan tiga enkode terukur. Hasil ketiga enkode dibandingkan byte demi byte dengan pemanasan. Kandidat yang identik cukup didekode sekali. Ada 780 pasangan gambar-konfigurasi dan 2.340 pengukuran.

- Lossy menggunakan metode 4 dan kualitas 45, 55, 65, 70, 75, 80, 85, 90, 95. Lossless memakai metode 0, 2, 4 dengan kualitas 75 sebagai parameter usaha kompresi. `exact=True` menjaga RGB tersembunyi pada mode lossless. Pengaturan ini khusus benchmark.
- Referensi memakai orientasi EXIF yang sudah diterapkan satu kali tanpa resize atau watermark. Profil ICC sRGB disalin dan dibandingkan byte demi byte. Gambar tanpa profil diasumsikan sRGB. Seluruh kandidat mempertahankan dimensi, orientasi normal, ICC dan alpha. Ketiga metode lossless menghasilkan 195/195 kecocokan piksel termasuk RGB pada alpha nol.
- RMSE memakai kanal RGB 8-bit. Skor lebih kecil menunjukkan galat lebih rendah. Skor lokal adalah RMSE terbesar dari tile 96 × 96 dengan langkah 48 piksel. Pada RGBA, ambil nilai terburuk masing-masing metrik setelah komposit hitam dan putih.
- Batas eksploratif adalah persentil ke-75 masing-masing galat Q85 di set kalibrasi, dihitung dengan interpolasi inklusif. Kandidat harus memenuhi kedua batas, global ≤ 4,2523 dan lokal ≤ 6,9282, menggunakan presisi penuh saat evaluasi. Kuartil ini hanya berfungsi untuk memilih contoh tinjauan. Penilaian manusia masih diperlukan untuk menetapkan ambang perseptual.
- [Ringkasan](summary.csv) memuat total byte per split, jumlah yang memenuhi batas, median galat, median waktu enkode dan puncak alokasi Python per kandidat. `tracemalloc` mengukur alokasi Python selama enkode. RAM native libwebp dan RAM gabungan worker belum terukur.

| Kelompok | Byte sumber | Byte lossless metode 4 | Lebih kecil |
| --- | ---: | ---: | ---: |
| Foto | 707.031 | 848.226 | 6/13 |
| Ilustrasi | 26.720 | 10.752 | 13/13 |
| Tampilan berteks | 134.240 | 50.150 | 13/13 |
| Gradasi | 274.229 | 161.002 | 13/13 |
| Transparansi | 28.095 | 10.568 | 13/13 |
| Total | 1.170.315 | 1.080.698 | 58/65 |

Metode 4 menghemat 7,66% secara agregat dan median 60,36% per gambar. Simulasi yang mempertahankan sumber untuk tujuh hasil yang membesar menghasilkan 726.234 byte, hemat 37,95%. Simulasi menghitung satu representasi per gambar. Menyimpan sumber dan WebP sekaligus membutuhkan ruang tambahan.

## Reproduksi

Jalankan dari root repo dengan Python dan Pillow yang sama. Gunakan folder hasil baru untuk setiap pengulangan. Argumen pertama generator menunjuk folder data sampel scikit-image yang sudah tersedia secara lokal. Generator hanya membaca gambar, tanpa mengimpor scikit-image. Lingkungan uji memakai virtual environment dengan akses ke paket Anaconda yang sudah tersedia.

~~~powershell
python -m venv --system-site-packages --without-pip ../slice-env
$env:PATH = (Resolve-Path ../slice-env/Scripts).Path + ";" + $env:PATH
python -m pytest -v
python benchmarks/fixtures.py "$env:USERPROFILE/anaconda3/Lib/site-packages/skimage/data" ../slice-corpus
python benchmarks/baseline.py ../slice-corpus ../slice-base
python benchmarks/quality.py ../slice-corpus ../slice-grid
python benchmarks/report.py ../slice-corpus ../slice-grid/samples.csv ../slice-review
~~~

Untuk kontrol lebar gunakan satu PNG dari `Image.linear_gradient("L").convert("RGB").resize((2400, 240))` di subfolder `gradient/00.png` dalam folder sumber terpisah. Jalankan `baseline.py` dengan folder tersebut. Generator, baseline dan benchmark mengharapkan struktur satu subfolder per kelompok.

## Tinjauan buta

Buka `calibration.html` pada zoom 100%. Catat preferensi A, B atau setara dan artefak per nomor sebelum membuka kunci `calibration.csv`. Setiap pasangan menampilkan gambar pada lebar 240 piksel dan potongan 96 piksel skala 1:1. Setiap sumber menyumbang kandidat lossy terkecil yang memenuhi batas sementara dan kandidat berkualitas tertinggi yang ditolak jika tersedia. Urutan dan sisi referensi diacak. Lembar kalibrasi berisi 59 pasangan.

Tetapkan ambang berdasarkan ulasan kalibrasi sebelum membuka `validation.html` dengan 26 pasangan. Laporkan hasil validasi secara terpisah. Jika ambang disesuaikan berdasarkan validasi, gunakan set validasi baru. Perluas set dengan tangkapan layar dan foto resolusi tinggi sebelum menggeneralisasi temuan ini.
