# Chop · Slice 2.0-beta.1

Prarilis untuk pengujian teknis. [Slice 1.0](https://github.com/cassieorcasey/chop/releases/tag/v1.0.0) tetap menjadi rilis stabil. Validasi visual independen dan pengujian JPEG XL dengan binary asli masih tertunda.

## Pengembangan multi-format

[Instalasi, format output, strategi auto dan migrasi JSON](MULTIFORMAT.md) · [Hasil pengujian teknis](benchmarks/MULTIFORMAT.md)

Jalankan `python main.py --list-formats` untuk memeriksa dukungan JPEG, PNG, WebP, AVIF dan JPEG XL pada mesin ini. Gunakan `--mode lossless --format auto` untuk memilih keluaran yang lolos verifikasi piksel. Mode visual dan strategi adaptive masih eksperimental.

## Rilis sebelumnya

[Slice 1.0 - instalasi, mode kualitas, benchmark dan batas validasi](SLICE-1.0.md)

Gunakan `--mode lossless` untuk verifikasi piksel atau `--mode visual` untuk eksperimen kualitas. Tanpa `--mode`, contoh berikut tetap memakai jalur lama.

Use `--mode lossless` for verified pixels or `--mode visual` for experimental quality gates. The following legacy examples apply when no mode is selected.

[Bahasa Indonesia](#bahasa-indonesia) · [English](#english)

## Bahasa Indonesia

Slice 0.2.5 memperkenalkan watermark teks **Editorial Seal** dengan bingkai putih tipis dan latar gelap semitransparan. Slice 0.2.1 menambahkan benchmark WebP offline dan tes kompatibilitas CLI. [Laporan benchmark](benchmarks/README.md) mencakup pengukuran ukuran, waktu, dan akurasi piksel. CLI masih menghasilkan WebP lossy dan dapat membuang profil ICC.

Chop adalah CLI Python 3.10+ untuk mengubah folder gambar menjadi WebP melalui `python main.py`.

### Struktur dan kontrak

| Bagian | Kontrak | Tanggung jawab |
| --- | --- | --- |
| `main.py` | Argumen terminal → exit code | Entry point dengan guard multiprocessing untuk Windows. |
| `src/cli.py` | `main(argv) -> int` | Validasi argumen dan logo, lalu cetak kegagalan dan ringkasan. |
| `src/batch.py` | `run_batch(input_dir, output_dir, options, workers, existing="replace") -> BatchReport` | Pindai file, deteksi konflik target, jalankan worker paralel, dan kumpulkan hasil. |
| `src/processor.py` | `process_image(source, destination, options) -> ProcessingResult` | Proses satu file dengan Pillow. Kembalikan path, dimensi, dan ukuran byte. Teruskan exception ke pemanggil. |
| `assets/` | Logo PNG transparan | Tempat menyimpan aset pengguna. Logo juga bisa disimpan di lokasi lain. |
| `tests/test_processor.py` | Fixture yang dibuat saat tes | Verifikasi EXIF, transparansi, batas ukuran dan kegagalan dekode. |

`ProcessingOptions` dan hasilnya adalah dataclass immutable. Worker menerima path dan opsi yang dapat diserialisasi. `BatchReport` memuat hasil sukses, kegagalan per file, serta durasi.

### Pipeline satu gambar

1. Buka gambar dan jalankan `ImageOps.exif_transpose()` sebelum mengukur dimensi.
2. Jika lebar melampaui batas, hitung tinggi sebagai `max(1, tinggi * max_width // lebar)` dan resize dengan LANCZOS. Normalisasi representasi piksel sebelum resize jika mode indeks atau kedalaman warna menghalangi resampling, atau jika transparansi perlu dikonversi menjadi alpha.
3. Buat kanvas RGBA jika watermark aktif. Tempatkan logo PNG atau Editorial Seal di kanan bawah. Batasi lebar logo hingga 15 persen dan lebar segel teks hingga 24 persen dari lebar hasil dan tinggi hingga ruang yang tersedia. Pertahankan ukuran asli logo kecil. Gunakan margin 2 persen lebar, dibatasi agar tetap muat pada gambar kecil. Kalikan alpha watermark dengan opasitas. Opasitas nol melewati overlay.
4. Pilih RGBA untuk gambar transparan dan RGB untuk gambar lain. Enkode WebP lossy dengan `quality` dan `method=6`. Tulis ke file sementara di folder tujuan, lalu ganti target setelah enkode selesai.

Watermark teks mengutamakan font bundel **Plus Jakarta Sans SemiBold** dari [Tokotype 2.7.1](https://github.com/tokotype/PlusJakartaSans/releases/tag/2.7.1), dengan [lisensi SIL OFL 1.1](assets/fonts/OFL.txt). Jika font bundel tidak dapat dimuat, Chop memeriksa direktori kerja, lalu font sistem dan font bawaan Pillow.

### Kontrak terminal

| Argumen | Default | Validasi dan perilaku |
| --- | --- | --- |
| `-i`, `--input` | Wajib | Direktori sumber yang ada. Pindai JPG, JPEG, PNG dan BMP secara rekursif, tanpa membedakan kapitalisasi ekstensi. |
| `-o`, `--output` | `./output` | Direktori tujuan berbeda dari sumber. Jika berada di dalam sumber, pemindai melewati folder tujuan. |
| `--max-width` | `1920` | Bilangan bulat ≥ 1. |
| `--quality` | `82` | Bilangan bulat 1–100. |
| `--watermark` | Kosong | Nilai berakhiran `.png` atau menunjuk file yang ada dianggap path dan harus berisi PNG dengan piksel transparan. Nilai lain yang berisi teks dianggap watermark teks. |
| `--opacity` | `0.35` | Angka 0–1. |
| `--workers` | Jumlah CPU atau 1 | Bilangan bulat ≥ 1. Jumlah proses aktif dibatasi oleh jumlah pekerjaan dan batas platform di Windows. |
| `--dry-run` | Nonaktif | Tampilkan rencana tanpa membuat output atau menjalankan worker. |
| `--existing` | `replace` | Pilih `replace`, `skip`, atau `error` untuk file tujuan yang sudah ada. |

### Pratinjau dan kebijakan output

Jalankan kedua perintah dari direktori proyek. Perintah pertama menampilkan rencana. Perintah kedua memproses gambar yang belum punya hasil.

~~~powershell
python main.py -i ./sample -o ./output --existing skip --dry-run
python main.py -i ./sample -o ./output --existing skip
~~~

Kedua mode memakai `plan_batch()`. Pratinjau menampilkan 50 pemetaan pertama dalam urutan path relatif sumber, jumlah baris tersembunyi, dan total semua status. Pemeriksaan hanya membaca path gambar sumber. Gambar korup dapat muncul sebagai `[PLANNED]` dan gagal saat diproses.

- `replace` menandai file sebagai `[PLANNED]`. Worker mengganti hasil lama secara atomik setelah enkode berhasil.
- `skip` menandai target yang sudah ada sebagai `[SKIPPED]`. Isi dan waktu modifikasi tetap utuh. Item ini dikecualikan dari perhitungan penghematan.
- `error` menandai target yang sudah ada sebagai `[CONFLICT]` dengan alasan `target already exists (--existing error)`. File lama tetap utuh dan pekerjaan lain yang valid tetap berjalan.

Benturan antarsumber selalu mendapat prioritas. Jika `foto.jpg` dan `foto.png` mengarah ke `foto.webp`, keduanya berstatus `[CONFLICT]` pada semua kebijakan. Target berupa direktori juga menimbulkan konflik. Dalam mode `skip` dan `error`, Chop melindungi target yang muncul saat enkode. Pada sistem POSIX, kedua mode ini membutuhkan dukungan hard link di direktori tujuan.

### Perilaku batch

- `raw/acara/foto.JPG` menghasilkan `output/acara/foto.webp`. Chop hanya membaca file sumber dan melewati symlink saat pemindaian.
- Target dengan nama sama setelah normalisasi kapitalisasi menimbulkan konflik. Konflik juga terjadi jika satu target file dibutuhkan sebagai direktori oleh target lain. Semua pekerjaan yang berkonflik ditandai gagal sebelum worker berjalan.
- Dengan `replace`, eksekusi ulang mengganti WebP lama secara atomik per file. Jika enkode gagal, hasil lama tetap tersedia. Batch yang terhenti dapat menyisakan hasil yang sudah selesai.
- File korup atau gagal ditulis dicatat per file. Kegagalan pemindaian atau kerusakan pool adalah error batch. Folder tanpa gambar yang cocok menghasilkan ringkasan nol serta exit code `0`.
- Penghematan dihitung dari pasangan input dan output yang sukses. Satuan 1 MB = 1.000.000 byte. Persentase = (byte sumber − byte WebP) / byte sumber × 100 persen, atau 0 bila hasil sukses kosong. Nilai negatif berarti WebP lebih besar.
- Kedua mode mengembalikan `0` jika sukses, termasuk folder kosong atau semua item dilewati. `1` menandai konflik, kegagalan file, atau error I/O batch. `2` berarti argumen tidak valid.

### Instalasi dan penggunaan

Jalankan dari direktori proyek dengan interpreter Python 3.10+.

~~~powershell
python -m pip install -r requirements.txt
python -m pip install pytest
python -m pytest -q
python main.py -i ./sample -o ./output --watermark "Cassandra" --workers 4
python main.py -i ./sample -o ./output --watermark ./assets/logo.png --opacity 0.35
~~~

Buat `sample/` dan isi dengan gambar sumber. Untuk contoh logo, letakkan PNG transparan di `assets/logo.png`.

### Kriteria penerimaan

| Skenario | Hasil yang diharapkan |
| --- | --- |
| JPEG 160×80 dengan EXIF orientasi 6 dan batas lebar 100 | WebP 80×160. |
| PNG berpalet transparan dengan resize dan watermark | WebP RGBA yang mempertahankan area transparan dan opak. |
| PNG 17×11 dengan batas lebar 1920 | WebP 17×11. |
| JPG kosong | Error dekode dan target yang sudah ada tetap utuh. |
| Satu gambar valid di subfolder dan satu JPG kosong | WebP valid di subfolder, satu kegagalan tercatat, exit code 1. |
| `foto.jpg` dan `foto.png` dalam folder yang sama | Dua kegagalan konflik tanpa penulisan target baru. |

Rencana awal mengusulkan perintah global, posisi dan skala watermark yang dapat diatur, dan TIFF. Fitur tersebut berada di luar kontrak v0.2. Ukur kinerja pada kombinasi ukuran gambar, jumlah worker, dan media penyimpanan yang representatif sebelum menetapkan target throughput.

Lihat [ROADMAP.md](ROADMAP.md) untuk tahapan pengembangan dan kriteria penerimaan.

## English

Slice 0.2.5 introduces the **Editorial Seal** text watermark with a thin white border and translucent dark fill. Slice 0.2.1 adds offline WebP benchmarks and CLI compatibility tests. The [benchmark report](benchmarks/README.md) covers size, timing, and pixel fidelity. The production CLI still uses lossy WebP and can discard ICC profiles.

Chop is a Python 3.10+ CLI that converts folders of images to WebP through `python main.py`.

### Project layout

| Component | Interface | Responsibility |
| --- | --- | --- |
| `main.py` | Command-line arguments → exit code | Entry point with a multiprocessing guard for Windows. |
| `src/cli.py` | `main(argv) -> int` | Validate options and the watermark logo, then print failures and the batch summary. |
| `src/batch.py` | `run_batch(input_dir, output_dir, options, workers, existing="replace") -> BatchReport` | Scan directories, detect output conflicts, run workers in parallel, and collect results. |
| `src/processor.py` | `process_image(source, destination, options) -> ProcessingResult` | Process one image with Pillow and return its paths, dimensions, and sizes in bytes. Propagate exceptions to the caller. |
| `assets/` | Transparent PNG logo | Optional location for a user-provided logo. |
| `tests/test_processor.py` | Fixtures generated by the tests | Check EXIF orientation, transparency, resize limits, and decode failures. |

`ProcessingOptions` and processing results are immutable dataclasses. Workers receive serializable paths and options. `BatchReport` contains successful results, per-file failures, and elapsed time.

### Image pipeline

1. Open the image and apply `ImageOps.exif_transpose()` before measuring its dimensions.
2. If the width exceeds the limit, compute the height as `max(1, height * max_width // width)` and resize with LANCZOS. Normalize the pixel mode if indexed color or bit depth prevents resampling, or if transparency needs to be converted to an alpha channel.
3. When watermarking is enabled, composite a PNG logo or Editorial Seal in the lower-right corner on an RGBA canvas. Cap the logo at 15% and the text seal at 24% of the resized image width and fit its height to the available space. Preserve the size of smaller logos, limit the margin to fit small images, and multiply watermark alpha by the chosen opacity. An opacity of zero skips compositing.
4. Use RGBA when the source has transparency and RGB otherwise. Encode lossy WebP with the chosen `quality` and `method=6`. Write to a temporary sibling file and replace the destination after encoding succeeds.

Text watermarks prioritize the bundled **Plus Jakarta Sans SemiBold** from [Tokotype 2.7.1](https://github.com/tokotype/PlusJakartaSans/releases/tag/2.7.1) under the [SIL OFL 1.1](assets/fonts/OFL.txt). If the bundled font cannot load, Chop checks the working directory, then system fonts and Pillow's default font.

### CLI options

| Option | Default | Behavior |
| --- | --- | --- |
| `-i`, `--input` | Required | Existing source directory. Recursively scan JPG, JPEG, PNG, and BMP files with case-insensitive extension matching. |
| `-o`, `--output` | `./output` | Destination directory, distinct from the input. A destination nested under the input is skipped during scanning. |
| `--max-width` | `1920` | Positive integer in pixels. Smaller images retain their dimensions. |
| `--quality` | `82` | Integer from 1 to 100. |
| `--watermark` | None | A value ending in `.png` or pointing to an existing file is treated as a path and must contain a PNG with transparent pixels. Other nonblank values are treated as text. |
| `--opacity` | `0.35` | Number from 0 to 1. |
| `--workers` | CPU count or 1 | Positive integer. Active processes are capped by the number of jobs and the Windows platform limit. |
| `--dry-run` | Off | Preview the batch without creating output or starting workers. |
| `--existing` | `replace` | Choose `replace`, `skip`, or `error` for existing output files. |

### Preview and output policies

Run the first command from the project directory to preview the batch. The second processes images whose outputs are missing.

~~~powershell
python main.py -i ./sample -o ./output --existing skip --dry-run
python main.py -i ./sample -o ./output --existing skip
~~~

Both modes use `plan_batch()`. A preview shows the first 50 mappings in relative source path order, a count of hidden rows, and totals for all statuses. Planning inspects source paths only. Corrupt images can appear as `[PLANNED]` and fail during processing.

- `replace` marks the file as `[PLANNED]`. The worker replaces the previous output atomically after successful encoding.
- `skip` marks existing files as `[SKIPPED]`, preserves their contents and modification times, and excludes them from savings.
- `error` marks existing files as `[CONFLICT]` with the reason `target already exists (--existing error)`. Existing files stay intact and other eligible jobs continue.

Source collisions always take priority. If `photo.jpg` and `photo.png` map to `photo.webp`, both receive `[CONFLICT]` under every policy. A directory occupying a target path also counts as a conflict. The `skip` and `error` policies protect files that appear during encoding. On POSIX systems, these policies require hard link support in the output directory.

### Batch behavior

- `raw/event/photo.JPG` produces `output/event/photo.webp`. Source files are read-only to Chop, and the scanner skips symlinks.
- Target names that differ only by case conflict. A target file also conflicts with a job that needs the same path as a directory. Chop reports all conflicting jobs before starting the workers.
- With `replace`, reruns replace each existing WebP atomically. If encoding fails, the existing result stays available. An interrupted batch can leave completed outputs.
- Corrupt inputs and write failures are reported per file. Scan and process-pool failures are batch errors. An empty batch prints zero counts and exits with `0`.
- Savings compare input and output bytes for successful pairs only. One MB equals 1,000,000 bytes. The percentage is the saved bytes divided by the source bytes, multiplied by 100. A negative value means the WebP is larger.
- Both modes return `0` on success, including empty and fully skipped batches. `1` indicates a conflict, file failure, or batch I/O error. `2` means the arguments were invalid.

### Installation and usage

Run these commands from the project directory using Python 3.10 or later.

~~~powershell
python -m pip install -r requirements.txt
python -m pip install pytest
python -m pytest -q
python main.py -i ./sample -o ./output --watermark "Cassandra" --workers 4
python main.py -i ./sample -o ./output --watermark ./assets/logo.png --opacity 0.35
~~~

Create `sample/` and add source images. For the logo example, place a transparent PNG at `assets/logo.png`.

### Acceptance criteria

| Scenario | Expected result |
| --- | --- |
| 160×80 JPEG with EXIF orientation 6 and a width limit of 100 | 80×160 WebP. |
| Transparent palette PNG with resizing and a watermark | RGBA WebP retains transparent and opaque regions. |
| 17×11 PNG with a width limit of 1920 | 17×11 WebP. |
| Empty JPG | Decode error, and any existing output remains intact. |
| One valid image in a subdirectory and one empty JPG | Valid WebP in the matching subdirectory, one reported failure, and exit status 1. |
| `photo.jpg` and `photo.png` in the same directory | Two reported conflicts and zero new outputs for that pair. |

A global CLI command, configurable watermark placement and scale, and TIFF are future work. Measure performance with representative images, worker counts, and storage before setting a throughput target. See [ROADMAP.md](ROADMAP.md) for the development plan.
