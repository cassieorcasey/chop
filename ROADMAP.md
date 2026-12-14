# Roadmap implementasi Chop

## Prioritas

Slice 0.2.1 menggabungkan verifikasi CLI v0.1.1 dan benchmark kualitas v0.2. Perencana batch, `--dry-run`, dan `--existing` sudah tersedia sejak v0.2.0. Lihat [hasil dan cara reproduksi](benchmarks/README.md).

Sebelum mengaktifkan mode visual, tinjau pasangan gambar kalibrasi secara buta, tetapkan batas kualitas, lalu uji pada set validasi. Ambang otomatis saat ini bersifat eksploratif.

| Tahap berikutnya | Syarat penerimaan |
| --- | --- |
| v0.3 · Mode kualitas | Mode opt-in lossless dan visual, aturan metadata dan ukuran, validasi setelah decode, serta kompatibilitas CLI lama. |
| v0.4 · Pencarian otomatis | Pilih kandidat terkecil yang lolos dari kumpulan percobaan terukur. Bandingkan cakupan, byte, dan waktu terhadap konfigurasi tetap. |
| v0.5 · Pelaporan | Laporan JSON atomik dengan status per file serta pengukuran throughput, p95 dan RAM gabungan worker. |
| v0.6 · Format tambahan | Tambahkan format setelah ada bukti penghematan, kompatibilitas, dan pemetaan target deterministik. |

## Arsip rencana awal

Bagian berikut menyimpan rancangan awal. Urutan versi yang berlaku tercantum di atas. Posisi watermark dan penggunaan ulang hasil tetap menjadi opsi setelah v0.6.

## Model dan aliran data

Aliran yang dituju adalah **argumen CLI → opsi tervalidasi → rencana batch → pemrosesan → laporan**. Pipeline satu gambar tetap **EXIF → resize proporsional → watermark → WebP**. Entry point selama tahap awal tetap `python main.py`.

| Model | Isi minimum | Pemilik dan aturan |
| --- | --- | --- |
| `ProcessingOptions` | Lebar maksimum, kualitas, watermark, opasitas | Dataclass immutable yang sudah ada. Diteruskan ke processor. Posisi dan skala masuk ketika fitur watermark diperluas. |
| `BatchPlan` | Daftar pekerjaan terurut, konflik target, dan jumlah kandidat | Dibuat oleh `plan_batch(input_dir, output_dir)` di `batch.py`. Pemindaian dan validasi path boleh membaca filesystem. Pembuatan rencana bebas penulisan output dan bebas worker. |
| `ImageJob` | Path sumber, path target | Satu entri per gambar yang lolos pemetaan. Processor menerima pekerjaan dan opsi pemrosesan melalui worker. |
| `ProcessingFailure` | Path sumber, kode alasan, pesan | Perluas model yang ada ketika laporan JSON ditambahkan. Log untuk manusia tetap memakai pesan. Script dapat membaca kode yang stabil. |
| `BatchReport` | Hasil sukses, kegagalan, durasi | Gunakan model yang sudah ada. Tambahkan hasil `skipped` saat kebijakan output diperkenalkan. Ukuran input dan output dihitung dari pasangan yang sukses. |

Mulai dengan memperluas `batch.py`. Ekstrak modul perencanaan jika aturan pemetaan dan konflik mulai berkembang sendiri. Pindahkan rendering ke `watermark.py` saat opsi posisi dan skala masuk. Simpan format laporan di `cli.py` sampai ada pemanggil lain yang memerlukannya.

## Tahap upgrade

| Versi | Hasil yang bisa dipakai | Langkah implementasi | Kriteria selesai |
| --- | --- | --- | --- |
| **v0.1.1** | CLI dengan baseline yang bisa diuji ulang | Jalankan empat tes processor. Tambahkan tes tingkat CLI untuk batch campuran, benturan target, output di dalam input, dan flag tidak valid. Uji di Windows serta Linux jika keduanya menjadi target distribusi. | Batch campuran menyimpan WebP valid di subfolder, mencatat JPG kosong, dan mengembalikan exit code `1`. Benturan menghasilkan kegagalan deterministik. Flag di luar rentang mengembalikan `2`. |
| **v0.2** | Pratinjau batch dan kontrol file yang sudah ada | Ekstrak `plan_batch()` dari bagian awal `run_batch()`. Tambahkan `--dry-run` yang memakai rencana tersebut. Setelah itu, tambahkan `--existing replace/skip/error` dengan default `replace` sesuai perilaku v0.1. | Dry-run dan eksekusi memakai pemetaan serta keputusan konflik yang sama pada pohon sumber yang sama. Dry-run tanpa efek tulis atau worker. `skip` dan `error` mempertahankan target yang sudah ada. |
| **v0.3** | Watermark yang bisa diatur | Pindahkan render dan komposisi ke `src/watermark.py`. Tambahkan `--position` dengan lima pilihan dari rencana awal dan `--scale` dalam rentang `0.05–0.50`. Pertahankan default kanan bawah dan batas lebar `0.15`. | Posisi teruji pada gambar kecil dan memanjang. Logo dan teks masuk ke kanvas, alpha sumber dipertahankan, dan opasitas `0` melewati overlay. |
| **v0.4** | Laporan yang bisa dipakai dalam skrip | Tambahkan `--report-json PATH`. Tulis laporan secara atomik dengan `schema_version`, hitungan per status, durasi, total byte, dan daftar hasil per file. Gunakan path relatif pada item laporan. | JSON tersedia untuk batch selesai yang mengandung kegagalan file. Hitungan dan byte sesuai ringkasan terminal. Urutan hasil stabil. Path laporan yang bertabrakan dengan sumber atau target gambar ditolak sebelum eksekusi. |
| **v0.5** | Batch besar dengan penggunaan resource terukur | Buat benchmark v0.1.1, lalu ulangi pada kode terkini. Ukur gambar per detik, waktu total, memori gabungan proses, dan byte hasil. Bandingkan jumlah worker. Jika antrean future atau pembacaan logo berulang terbukti mahal, batasi jumlah future aktif atau cache logo per worker. | Cantumkan dataset, perangkat, versi dependensi, opsi, dan angka sebelum serta sesudah. Tes kesetaraan dimensi, alpha, dan status hasil tetap lulus. |
| **v0.6, jika diperlukan** | Eksekusi ulang yang dapat memakai hasil sebelumnya | Tambahkan manifest SQLite dengan fingerprint isi sumber, opsi, isi logo atau identitas font, serta versi pipeline dan encoder. Verifikasi output sebelum reuse. Simpan entri sukses setelah hasil selesai ditulis. | Perubahan opsi, aset, versi encoder, atau file output yang hilang atau berubah memicu pemrosesan ulang. Batch terhenti dapat dijalankan kembali. File yang selesai ditulis sebelum entri manifest tercatat aman diproses ulang. |

## Keputusan perilaku

- **Konflik sumber berbeda dari kebijakan file yang sudah ada.** `foto.jpg` dan `foto.png` yang menuju `foto.webp` tetap gagal pada semua mode. `--existing` hanya menentukan tindakan terhadap target dari proses sebelumnya. Pemeriksaan konflik harus selesai sebelum mengirim pekerjaan ke worker.
- **Dry-run memeriksa rencana pemetaan.** Tampilkan sumber, target, dan status `planned`, `skipped`, atau `conflict`/`error`. Batasi ringkasan untuk batch besar tanpa menghilangkan hitungan. Gunakan exit code `1` bila ada konflik atau error perencanaan. Proses nyata tetap dapat gagal saat membuka gambar atau menulis output.
- **`skip` dan `reuse` memiliki arti berbeda.** `skip` mempertahankan file yang sudah ada berdasarkan kebijakan pengguna. `reuse` membutuhkan bukti bahwa file tersebut cocok dengan sumber dan konfigurasi saat ini.
- **Laporan konsisten dengan exit code.** `0` berarti tidak ada kegagalan, termasuk batch kosong atau seluruh pekerjaan yang terlewati sesuai kebijakan. `1` berarti ada kegagalan file, batch, atau penulisan laporan. `2` tetap untuk argumen yang tidak valid.
- **Rilis kinerja memakai baseline terukur.** Jalankan kumpulan gambar yang sama minimal tiga kali untuk tiap konfigurasi. Uji `1`, `2`, `4`, dan jumlah worker default jika tersedia. Bandingkan median waktu dan puncak memori dengan opsi encoder dan ukuran output yang setara.

## Urutan tiket awal

| Tiket | Perubahan | Bukti penerimaan |
| --- | --- | --- |
| 1 | Pasang dependensi dalam virtual environment dan jalankan baseline | Empat tes processor berjalan dan hasil tercatat. |
| 2 | Tambahkan tes integrasi batch campuran | Cek exit code, lokasi dan format WebP, jumlah sukses/gagal, serta checksum sumber. |
| 3 | Tambahkan tes konflik dan direktori output bersarang | Uji benturan nama, benturan file dengan direktori target, dan pastikan output lama di bawah input tidak dipindai. |
| 4 | Ekstrak `plan_batch()` dari `run_batch()` | Tes lama tetap lulus dan pemeriksaan rencana dapat berjalan tanpa executor. |
| 5 | Sambungkan `--dry-run`, lalu `--existing` | Dry-run bebas efek tulis. Uji default `replace` dan perilaku `skip`/`error` terhadap target yang telah ada. |

## Upgrade berdasarkan kebutuhan pengguna

| Kebutuhan yang muncul | Keputusan |
| --- | --- |
| Chop dipakai rutin dari berbagai direktori atau dibagikan ke pengguna lain | Tambahkan `pyproject.toml` dan entry point `chop` dengan uji instalasi di virtual environment bersih. Pertahankan jalur `python main.py` bila masih dipakai. |
| Tim memerlukan TIFF | Tentukan terlebih dahulu penanganan gambar multi-halaman, profil warna, dan kedalaman warna. Mulai dari TIFF satu halaman jika cukup untuk data pengguna. |
| Pengguna sering mengulang preset yang sama | Tambahkan satu mekanisme preset setelah tersedia contoh konfigurasi berulang. Tetapkan prioritas argumen eksplisit di atas preset dan default. |
| Batch berulang banyak memproses input identik | Prioritaskan manifest setelah data benchmark menunjukkan biaya pemrosesan ulang yang berarti. |
