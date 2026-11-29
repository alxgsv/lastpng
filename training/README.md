# Reproduce the level 6 model

From the repository root, initialize the PNG corpus and run the training recipe. It requires a Rust toolchain, a C compiler, Make and Python with NumPy. These commands use uv to select Python 3.12 and the pinned NumPy version.

```sh
git submodule update --init corpus
uv run --python 3.12 --with-requirements training/requirements.txt make -C training reproduce
```

The recipe trains both networks from corpus pixels, writes the generated files under `training/work/`, compares the final 6,336 bytes with `models/higher.f32le`, then validates compression. Set `WORKERS=8` on the Make command to use eight workers for teacher labels. The byte comparison is the reproducibility check on arm64 macOS. Floating-point training can differ across platforms.

| Stage | Source | What it learns |
|---|---|---|
| Teacher | [teacher/build.py](teacher/build.py) and [origins.csv](teacher/origins.csv) | At the recorded row positions, force each PNG filter and finish encoding the image. Train on the resulting byte costs, add entropy features, then distill the row policy and 32-row band preferences into a 62-input network. The C label generator implements the row-bounded parser used to obtain the original costs. |
| Row examples | [prepare.py](prepare.py) and [split.csv](split.csv) | Run the teacher through the Rust scorer with the live dictionary. On 104 screenshots, label sampled rows by the smallest compressed 32-row band at effort 10. Another 106 images supply replay examples to retain the teacher’s preferences. |
| Shipped model | [train.py](train.py) | Add two byte-pair features to the teacher, retain its 24 hidden units and fit for the selected 12 epochs. Write the weights in input-major order as little-endian float32. |

To evaluate an existing checkpoint, run `make -C training validate WEIGHTS=/absolute/path/to/weights.f32le`. The default is the shipped checkpoint. The runner encodes 34 validation images and 62 test images at level 6, verifies decoded dimensions, alpha and visible samples, and compares each IDAT size with the recorded arm64 baseline. Neither set contributes training rows. The baseline totals are 2,473,698 and 6,275,241 bytes respectively.
