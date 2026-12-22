# Pengujian teknis multi-format · 22 Desember 2026

**Status pengembangan.** Empat backend lulus uji encode dan decode di Windows. JPEG XL belum diuji memakai binary asli. Korpus ini hanya untuk regresi. Pengujian manusia dan holdout ditunda. Hasil di bawah tidak menjamin kualitas visual pada gambar di luar korpus.

## Matriks encoder

Run `multi-cal-01` menguji 42 sumber kalibrasi dari manifest teknis Slice 1.0. Sebanyak 28 merupakan pola sintetis, sisanya 14 sampel kategori foto. Seluruh 18 gambar holdout tidak digunakan untuk tuning. Satu worker menjalankan tiga repetisi terukur dengan seed 42. Setiap konfigurasi aktif mendapat satu pemanasan. Tidak ada resize atau watermark.

| Kandidat | Lulus | Ditolak | Tidak berlaku |
| --- | ---: | ---: | ---: |
| WebP lossless | 1.134 | 0 | 0 |
| WebP lossy | 918 | 2.862 | 0 |
| JPEG | 423 | 417 | 168 |
| PNG | 504 | 0 | 0 |
| AVIF | 1.569 | 951 | 0 |
| JPEG XL | 0 | 0 | 2.268 |
| **Total** | **4.548** | **4.230** | **2.436** |

Terdapat 11.214 kombinasi unik gambar, konfigurasi, dan repetisi. 8.778 menjalani encode. Tidak ada error operasional. Dari 4.230 penolakan, 4.092 gagal ambang visual dan 138 gagal integritas alpha. JPEG tidak mencoba raster dengan alpha nonopak. JXL tidak tersedia. Seluruh 1.638 percobaan lossless yang dijalankan mempertahankan piksel dan metadata wajib.

| Pemenang grid per sumber | Cakupan | Hemat terhadap sumber valid | Pasangan WebP valid | Hemat terhadap WebP |
| --- | ---: | ---: | ---: | ---: |
| WebP lossless | 42/42 | 0,66% | 42 | 0,00% |
| PNG lossless | 42/42 | -62,84% | 42 | -63,93% |
| WebP lossy | 26/42 | 61,19% | 26 | 0,00% |
| JPEG lossy | 34/42 | 41,21% | 24 | -18,11% |
| AVIF lossy | 42/42 | 69,82% | 26 | 24,90% |
| Semua lossy | 42/42 | 70,92% | 26 | 28,37% |

Angka dihitung dari jumlah byte final, termasuk metadata. Nilai negatif berarti lebih besar. Setiap baris memakai hasil terkecil yang lolos pada grid penuh. Persentase terhadap sumber memakai subset masing-masing. Kolom terakhir memasangkan gambar yang sama dan jenis kompresi yang sama. Pada konfigurasi lossless, mempertahankan sumber saat hasil membesar menghasilkan penghematan praktis 37,79% untuk WebP. Jalur CLI memakai anggaran kandidat berbeda dan dapat memakai fallback lossless saat mode visual dipilih.

## Lingkungan dan reproduksi

- Windows 11 x64, AMD64 Family 25 Model 68, RAM 11,69 GiB. Python 3.14.6, Pillow 13.0.0, libwebp 1.6.0, JPEG 8.0, zlib-ng 1.3.1, libavif 1.4.2 dengan aom 3.14.1 dan dav1d 1.5.3.
- Wall-clock grid 948,91 detik, peak RSS teramati 163.823.616 byte dengan interval 50 ms. Sebagian kalibrasi berlangsung bersamaan dengan tes lokal. Waktu ini hanya diagnostik.
- Manifest SHA-256 `3c08e3922267b362beb487ae342e44b059e627bcfa0344831f1ec805660aaa27`. Manifest tambahan menyimpan source_id, EXIF dan XMP tanpa mengubah manifest historis.
- Konfigurasi SHA-256 `6a4b694987813c04ce9bfd834cfe864bf01408152ed14269f23716c51c22de29`. Profil `experimental-b6e08118c8` berasal dari jurnal kalibrasi. Versi dan hash tercatat di [search-profile.json](../src/search-profile.json).
- [Petunjuk menjalankan ulang](../MULTIFORMAT.md). Folder hasil lokal tidak disertakan di Git. `review.csv` mencantumkan 378 pasangan tanpa label manusia. Seluruh 378 PNG pembanding lolos pemeriksaan integritas dengan Pillow.

## Benchmark CLI dengan profil hasil kalibrasi

Run `multi-strategies` memakai 42 gambar kalibrasi yang sama, total 944.039 byte. Setiap strategi menjalani satu pemanasan dan tiga putaran terukur dengan empat worker, effort balanced, tanpa resize atau watermark. Profil web mengizinkan JPEG, PNG, WebP dan AVIF sebelum penyaringan. Kebijakan keep mengukur semua hasil, termasuk file yang membesar. Baseline menggunakan preset WebP manual Slice 1.0 pada lingkungan yang sama. Semua strategi berhasil pada 42/42 gambar. SHA-256 hasil per strategi dan gambar stabil pada tiga putaran.

| Mode | Strategi | Byte keluaran | Median batch (detik) | p95 per gambar (detik) | Peak RSS (MB) | Gambar/detik | Encode per gambar |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Lossless | WebP manual | 982.542 | 4,93 | 0,40 | 525,60 | 8,53 | 2,00 |
| Lossless | Exhaustive | 937.770 | 28,54 | 6,96 | 600,49 | 1,47 | 12,00 |
| Lossless | Adaptive | 984.890 | 15,71 | 3,96 | 591,15 | 2,67 | 7,00 |
| Visual | WebP manual | 608.972 | 8,43 | 0,83 | 517,57 | 4,98 | 5,50 |
| Visual | Exhaustive | 332.930 | 19,11 | 2,47 | 541,47 | 2,20 | 12,00 |
| Visual | Adaptive | 333.161 | 12,76 | 1,65 | 544,03 | 3,29 | 7,52 |

Waktu dalam detik. RSS adalah nilai gabungan proses yang teramati, dengan interval 50 ms. Median batch termasuk startup worker. p95 memakai durasi pemrosesan file di worker. Penghematan dihitung dari byte keluaran strategi pembanding. Mode visual dapat memilih fallback lossless.

- **Visual.** Exhaustive menghemat 45,33% terhadap WebP manual dengan durasi 2,27×. Hasilnya 23 WebP, 15 AVIF dan 4 JPEG. Adaptive menghasilkan 24 WebP, 14 AVIF dan 4 JPEG. Dibanding exhaustive, percobaan berkurang 37,30%, waktu turun 33,26% dan byte bertambah 0,07%.
- **Lossless.** Seluruh pemenang WebP. Exhaustive menghemat 4,56% terhadap WebP manual dengan durasi 5,79×. Keduanya meleset dari sasaran awal 5% dan 3×. Adaptive mengurangi percobaan 41,67% dan durasi 44,95% dibanding exhaustive, tetapi ukuran naik 5,02%. Batas usulan 3% terlampaui.
- **Keputusan.** Exhaustive tetap default untuk auto. Adaptive tetap eksperimen. Angka ini berasal dari korpus yang juga dipakai menyusun profil. Diperlukan validasi independen sebelum mengubah default atau membuat klaim produk. Rilis stabil Slice 2.0 ditunda. Hasil ini menjadi dasar prarilis Slice 2.0-beta.1.
