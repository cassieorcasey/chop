# Slice 1.0 - Hasil kalibrasi teknis

Run lokal `calibration-02` memakai checkout dasar `df6b506` dengan perubahan Slice 1.0 yang belum di-commit. Hanya run kedua digunakan setelah pembanding EXIF memperhitungkan perbedaan awalan JPEG APP1 dan WebP.

- 42 sampel kalibrasi, 40 konfigurasi termasuk pembanding, tiga repetisi. Ada 5.040 kombinasi unik, tanpa error dan tanpa perbedaan ukuran atau status antar-repetisi.
- Semua 1.134 percobaan lossless lulus. Ada 26 dari 42 gambar dengan setidaknya satu kandidat lossy yang memenuhi ambang sementara.
- Penghematan 6,36% untuk balanced terhadap Q90 M4 hanya berlaku pada 20 pasangan valid dalam simulasi offline. Angka ini tidak membuktikan peningkatan pada data lain.
- Waktu teramati dipengaruhi pekerjaan lain di mesin yang sama. Uji produksi terpisah berhasil pada lima gambar dengan dua mode dan 1, 2, 4 worker. Batas waktu relatif 2x belum diverifikasi.
- 136 pasangan menunggu penilaian. Korpus mencakup pola sintetis. Validasi 18 holdout belum dijalankan. Tidak ada jaminan kualitas visual.
- Manifest SHA-256 `3c08e3922267b362beb487ae342e44b059e627bcfa0344831f1ec805660aaa27`. Lihat [prosedur](../SLICE-1.0.md) untuk reproduksi.

|Group|Mode|Valid/N|Savings|Practical|Pairs|vs legacy|Median|p95|
|---|---|---|---|---|---|---|---|---|
|all|lossless|42/42|0.66|37.79|9|-211.30|1084.37|6699.29|
|all|lossy|26/42|61.19|66.60|9|6.31|20.22|429.07|
|all|legacy|9/42|83.25|84.09|9|0.00|23.67|628.09|
|all|fixed|20/42|55.00|61.13|9|-41.46|18.17|41.13|
|all|balanced|42/42|35.49|47.84|9|1.18|15.00|174.84|
|category alpha|lossless|7/7|65.87|65.87|2|75.50|580.59|669.34|
|category alpha|lossy|2/7|-51.25|0.00|2|-14.47|556.86|566.82|
|category alpha|legacy|2/7|-32.12|0.00|2|0.00|620.58|654.40|
|category alpha|fixed|2/7|-105.73|0.00|2|-55.71|11.33|12.32|
|category alpha|balanced|7/7|22.63|43.57|2|-28.50|4.46|11.49|
|category gradient|lossless|7/7|64.55|64.55|4|-246.71|1729.82|3007.46|
|category gradient|lossy|7/7|87.79|87.79|4|22.51|10.38|19.70|
|category gradient|legacy|4/7|89.66|89.66|4|0.00|9.88|21.64|
|category gradient|fixed|5/7|85.25|85.25|4|-44.43|9.42|21.71|
|category gradient|balanced|7/7|76.34|76.34|4|18.39|9.57|22.13|
|category illustration|lossless|7/7|63.73|63.73|0|-|1241.88|1328.17|
|category illustration|lossy|0/7|-|-|0|-|-|-|
|category illustration|legacy|0/7|-|-|0|-|-|-|
|category illustration|fixed|0/7|-|-|0|-|-|-|
|category illustration|balanced|7/7|60.31|60.31|0|-|7.44|9.24|
|category photo|lossless|14/14|-17.84|30.11|2|-521.40|2473.75|10591.21|
|category photo|lossy|13/14|58.64|64.79|2|7.25|39.06|72.65|
|category photo|legacy|2/14|88.74|88.74|2|0.00|28.70|33.23|
|category photo|fixed|10/14|50.97|58.00|2|-43.25|30.41|41.53|
|category photo|balanced|14/14|27.14|42.70|2|4.16|30.77|239.66|
|category screen|lossless|7/7|62.71|62.71|1|46.06|41.51|58.68|
|category screen|lossy|4/7|7.49|15.78|1|3.58|18.96|19.88|
|category screen|legacy|1/7|31.51|31.51|1|0.00|18.85|18.85|
|category screen|fixed|3/7|13.05|13.05|1|-19.70|15.53|15.86|
|category screen|balanced|7/7|46.48|46.48|1|2.88|15.89|30.99|
|format PNG|lossless|34/34|44.17|44.17|8|-130.14|651.59|2992.80|
|format PNG|lossy|18/34|76.46|77.16|8|5.75|18.96|549.12|
|format PNG|legacy|8/34|81.08|82.06|8|0.00|21.26|631.85|
|format PNG|fixed|13/34|72.15|73.28|8|-41.16|15.53|35.03|
|format PNG|balanced|34/34|52.60|52.95|8|0.39|11.31|90.87|
|format JPEG|lossless|7/7|-310.46|0.00|0|-|4504.54|9023.82|
|format JPEG|lossy|7/7|-31.66|1.31|0|-|47.24|75.16|
|format JPEG|legacy|0/7|-|-|0|-|-|-|
|format JPEG|fixed|6/7|-28.23|0.81|0|-|30.77|39.79|
|format JPEG|balanced|7/7|-99.69|1.08|0|-|31.18|170.72|
|format WEBP|lossless|1/1|0.63|0.63|1|-1997.88|257.14|257.14|
|format WEBP|lossy|1/1|96.15|96.15|1|18.76|20.55|20.55|
|format WEBP|legacy|1/1|95.26|95.26|1|0.00|23.67|23.67|
|format WEBP|fixed|1/1|92.99|92.99|1|-47.96|23.49|23.49|
|format WEBP|balanced|1/1|96.15|96.15|1|18.76|20.55|20.55|
