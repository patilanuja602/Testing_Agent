# Third-party notices

This application contains third-party source code. The notices below must be kept with every
copy of the application that is distributed (source or binary). Facts about Lizard were checked against the
files in this repository (`third_party/lizard/`); facts about libclang were read from the `libclang==18.1.1` wheel
(`METADATA`, `LICENSE.TXT`) in the review environment; nothing was added from memory.

## libclang 18.1.1 (dependency installed by pip, NOT bundled in the ZIP)

Facts below were verified in the review environment on the dates of the work (PyPI JSON API, the wheel itself, the sdist, the packager's
public GitHub repository). Items marked **NOT VERIFIED** could not be checked and need your security/legal review.

| | |
|---|---|
| Used for | parsing, preprocessing and AST of C/C++ source (`core/complexity/clang_backend.py`) |
| Package | `libclang` **18.1.1** on PyPI: Clang Python bindings (`clang/cindex.py`) + the native `libclang.so` / `.dll` / `.dylib` |
| PyPI metadata | `license: Apache License 2.0`; project URL `github.com/sighingnow/libclang` (maintainer: Tao He, `sighingnow`) |
| What the PyPI source distribution contains | **only the Python bindings** (sdist `libclang-18.1.1.tar.gz`, 39,612 bytes, SHA-256 `a1214966d08d73d971287fc3ead8dfaf82eb07fb197680d8b3859dbbbbf78250`); no native library source or build recipe |
| Origin of the native library | Built by the packager's own GitHub Actions workflow from the **official `llvm-project` source release** (`llvm-project-<ver>.src.tar.xz` downloaded from `github.com/llvm/llvm-project/releases`) - read from the public workflow `libclang-linux-amd64.yml`. The workflow visible today pins LLVM 19.1.3; the 18.1.1 build's workflow/logs were **NOT VERIFIED**, and the binary is **not an LLVM binary release** and **cannot be reproduced from the PyPI artefacts** |
| Verified Linux x86-64 artefact | `libclang-18.1.1-py2.py3-none-manylinux2010_x86_64.whl`, 24,515,943 bytes, SHA-256 `c533091d8a3bbf7460a00cb6c1a71da93bffe148f172c7d03b1c31fbf8aa2a0b` (identical to the hash PyPI publishes; uploaded 2024-03-17). Inside: `clang/native/libclang.so`, 63,703,544 bytes, SHA-256 `a8612b1c9a7125701277f63e5616f1d1eb9c91410c4bf195878067868c927f94`; the loaded library reports `clang version 18.1.1` |
| Other 18.1.1 wheels on PyPI (SHA-256, **not tested here**) | macosx_10_9_x86_64 `6f14c3f1…2c400cb7c5` (full: `6f14c3f194704e5d09769108f03185fce7acaf1d1ae4bbb2f30a72c2400cb7c5`); macosx_11_0_arm64 `83ce5045d101b669ac38e6da8e58765f12da2d3aafb3b9b98d88b286a60964d8` (and a 2024-06-30 re-upload `-1`: `0b2e143f0fac830156feb56f9231ff8338c20aecfe72b4ffe96f19e5a1dbb69a`); manylinux2014_aarch64 `54dda940a4a0491a9d1532bf071ea3ef26e6dbaf03b5000ed94dd7174e8f9592`; manylinux2014_armv7l `cf4a99b05376513717ab5d82a0db832c56ccea4fd61a69dbb7bccf2dfb207dbe`; musllinux_1_2_x86_64 `69f8eb8f65c279e765ffd28aaa7e9e364c776c17618af8bff22a8df58677ff4f`; **win_amd64 `4dd2d3b82fab35e2bf9ca717d7b63ac990a3519c7e312f19fa8e86dcc712f7fb`**; win_arm64 `3f0e1f49f04d3cd198985fea0511576b0aee16f9ff0e0f0cad7f9c57ec3c20e8` |
| Licence | The wheel's `LICENSE.TXT` is the LLVM licence: **Apache License v2.0 with LLVM Exceptions** followed by the legacy University of Illinois/NCSA text. Verbatim copy: `third_party/libclang/LICENSE.TXT` |
| Redistribution | The ZIP does not contain the wheel or the library. If you redistribute the wheel/library (offline installer, container image), ship `third_party/libclang/LICENSE.TXT` with it (Apache-2.0 section 4) |
| Alternative (security) | `UTP_LIBCLANG_FILE=/path/to/libclang.so` makes the application use another libclang (a distro package or a company build). **Tested:** Ubuntu 24.04 `libclang-18.so.1` (clang 18.1.3, SHA-256 `d7c54213dbeb95deb5bfee76cf3e32e425cbaf8ccbd2900345414fb57476458b`): the 175 accuracy tests in `test_corpus`, `test_embedded_demo`, `test_counting_convention`, `test_strictness`, `test_project_accuracy`, `test_preprocessor_configurations` pass identically |
| Needs company approval | (1) accepting a third-party-built native library from PyPI vs. the alternative above; (2) hash pinning of the wheel you install (use `pip install --require-hashes`); (3) the platform you deploy on (only Linux x86-64 was tested) |

Compiler headers (`stddef.h` etc.) and the C/C++ standard library headers are taken from the compilers installed on the machine
(GCC/Clang packages); they are not distributed with the application.

## Lizard 1.24.3 (bundled, modified, trimmed copy)

| | |
|---|---|
| Location | `third_party/lizard/` |
| Project | Lizard, an extensible Cyclomatic Complexity Analyzer |
| Copyright | Copyright Terry Yin and other contributors |
| Version copied | 1.24.3 (PyPI source distribution `lizard-1.24.3.tar.gz`, SHA-256 `7d2570ca711288388de1cf0f25512e97fbbc5e189f551c87b4e20d11d028b297`, as recorded in `third_party/lizard/UPSTREAM_MANIFEST.json`) |
| Upstream | https://github.com/terryyin/lizard |
| Licence | MIT. The licence file shipped by upstream (`third_party/lizard/LICENSE.txt`) is reproduced below. |
| Additional licence text | `third_party/lizard/LICENSE-Apache-2.0.txt` (Apache License 2.0). The repository records that upstream's facade file `lizard.py` carries an Apache-2.0 header; that file is NOT part of this copy, and this statement was taken from the repository's own records, not re-verified against upstream in this review (no network access). The text is shipped to stay on the safe side. |
| Runtime dependencies of this code | none (Python standard library only; checked by a test) |
| Modifications | See `third_party/lizard/MODIFICATIONS.md`. Four files have changed import lines/trimmed registries and carry a change notice at the top; the other files are byte-identical to upstream (verified by `UPSTREAM_MANIFEST.json` and a test). |

### Application code that builds on Lizard

`core/complexity/reader.py` and `core/complexity/backend.py` are written for this application. They
subclass and call Lizard's C/C++ reader and token pipeline (imported from `third_party/lizard`) and
change how `&&`, lambdas and preprocessor directives are counted. Lizard itself is not modified by
them. They are listed here because they depend on, and are structured around, the Lizard code above.

### Lizard licence text (`third_party/lizard/LICENSE.txt`, verbatim)

```text
Copyright Terry Yin and other contributors

This software consists of voluntary contributions made by many
individuals. For exact contribution history, see the revision history.

The following license applies to all parts of this software except as
documented below:

====

Permission is hereby granted, free of charge, to any person obtaining
a copy of this software and associated documentation files (the
"Software"), to deal in the Software without restriction, including
without limitation the rights to use, copy, modify, merge, publish,
distribute, sublicense, and/or sell copies of the Software, and to
permit persons to whom the Software is furnished to do so, subject to
the following conditions:

The above copyright notice and this permission notice shall be
included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE
LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION
OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION
WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

====
```

The Apache License 2.0 text is in `third_party/lizard/LICENSE-Apache-2.0.txt`.

## Other dependencies

Python packages installed with `pip` (Streamlit, pandas, openpyxl, pytest and their dependencies) are
not bundled in this repository or in the ZIP. `LICENSES.md` lists what each of them ships (licence files read from the
installed packages, not only their metadata) and which statements could not be verified.
