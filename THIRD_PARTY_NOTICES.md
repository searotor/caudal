# Third-party notices

Caudal is licensed under AGPL-3.0-only (see `LICENSE`), with an additional permission to combine it with xlrd (see
`LICENSE-EXCEPTION.md`). It is distributed with the components below, each under its own
licence. The full texts are in `THIRD_PARTY_LICENSES.txt`.

This product includes software developed by David Giffin <david@giffin.org>.

## JavaScript served by the application (`app/web/static/vendor`)

| Component | Version | Licence |
| --- | --- | --- |
| htmx.org | 2.0.11 | 0BSD |
| @alpinejs/csp | 3.17.6 | MIT |
| @vue/reactivity and @vue/shared (inside Alpine) | 3.5.x | MIT |
| chart.js | 4.6.3 | MIT |
| @kurkle/color (inside Chart.js) | 0.6.6 | MIT |

## Python packages installed in the image

| Component | Version | Licence |
| --- | --- | --- |
| [alembic](https://pypi.org/project/alembic/) | 1.20.1 | MIT |
| [annotated-doc](https://pypi.org/project/annotated-doc/) | 0.0.7 | MIT |
| [annotated-types](https://pypi.org/project/annotated-types/) | 0.8.0 | MIT |
| [anyio](https://pypi.org/project/anyio/) | 4.16.0 | MIT |
| [apscheduler](https://pypi.org/project/apscheduler/) | 3.11.3 | MIT |
| [argon2-cffi](https://pypi.org/project/argon2-cffi/) | 25.1.0 | MIT |
| [argon2-cffi-bindings](https://pypi.org/project/argon2-cffi-bindings/) | 26.2.0 | MIT |
| [babel](https://pypi.org/project/babel/) | 2.19.0 | BSD-3-Clause |
| [certifi](https://pypi.org/project/certifi/) | 2026.11.20 | MPL-2.0 |
| [cffi](https://pypi.org/project/cffi/) | 2.1.1 | MIT-0 |
| [click](https://pypi.org/project/click/) | 8.5.1 | BSD-3-Clause |
| [cryptography](https://pypi.org/project/cryptography/) | 51.0.1 | Apache-2.0 OR BSD-3-Clause (used under BSD-3-Clause) |
| [defusedxml](https://pypi.org/project/defusedxml/) | 0.7.1 | PSF-2.0 |
| [fastapi](https://pypi.org/project/fastapi/) | 0.168.3 | MIT |
| [greenlet](https://pypi.org/project/greenlet/) | 3.5.6 | MIT AND PSF-2.0 |
| [h11](https://pypi.org/project/h11/) | 0.16.0 | MIT |
| [httpcore](https://pypi.org/project/httpcore/) | 1.0.9 | BSD-3-Clause |
| [httpx](https://pypi.org/project/httpx/) | 0.28.1 | BSD-3-Clause |
| [idna](https://pypi.org/project/idna/) | 3.22 | BSD-3-Clause |
| [jinja2](https://pypi.org/project/jinja2/) | 3.1.6 | BSD-3-Clause |
| [mako](https://pypi.org/project/mako/) | 1.4.3 | MIT |
| [markupsafe](https://pypi.org/project/markupsafe/) | 3.0.4 | BSD-3-Clause |
| [opentelemetry-api](https://pypi.org/project/opentelemetry-api/) | 1.46.2 | Apache-2.0 |
| [paho-mqtt](https://pypi.org/project/paho-mqtt/) | 2.2.0 | EPL-2.0 OR BSD-3-Clause (used under BSD-3-Clause) |
| [pycparser](https://pypi.org/project/pycparser/) | 3.12 | BSD-3-Clause |
| [pydantic](https://pypi.org/project/pydantic/) | 2.14.4 | MIT |
| [pydantic-core](https://pypi.org/project/pydantic-core/) | 2.50.5 | MIT |
| [python-multipart](https://pypi.org/project/python-multipart/) | 0.0.37 | Apache-2.0 |
| [pyyaml](https://pypi.org/project/pyyaml/) | 6.0.5 | MIT |
| [sqlalchemy](https://pypi.org/project/sqlalchemy/) | 2.0.59 | MIT |
| [starlette](https://pypi.org/project/starlette/) | 1.11.2 | BSD-3-Clause |
| [typing-extensions](https://pypi.org/project/typing-extensions/) | 4.16.0 | PSF-2.0 |
| [typing-inspection](https://pypi.org/project/typing-inspection/) | 0.4.5 | MIT |
| [tzdata](https://pypi.org/project/tzdata/) | 2026.6 | Apache-2.0 |
| [tzlocal](https://pypi.org/project/tzlocal/) | 5.4.5 | MIT |
| [uvicorn](https://pypi.org/project/uvicorn/) | 0.58.0 | BSD-3-Clause |
| [xlrd](https://pypi.org/project/xlrd/) | 2.0.2 | BSD-3-Clause AND BSD-4-Clause (David Giffin portions) |

certifi is under MPL-2.0 and is included without changes; its source is the package itself, at the link above.

## Native code compiled into those packages

| Component | Version | Licence |
| --- | --- | --- |
| OpenSSL (inside cryptography) | 4.1.1 | Apache-2.0 |
| Argon2 reference implementation (inside argon2-cffi-bindings) | as shipped in 26.2.0 | CC0-1.0 OR Apache-2.0 |
| libffi (inside cffi) | as shipped in 2.1.1 | MIT |
| LibYAML (inside PyYAML) | as shipped in 6.0.5 | MIT |

Rust crates listed in the SBOMs that `cryptography` and `pydantic-core` publish inside their packages:

| Crate | Version | Licence | Listed by |
| --- | --- | --- | --- |
| ahash | 0.8.12 | MIT OR Apache-2.0 | pydantic-core |
| aho-corasick | 1.1.3 | Unlicense OR MIT | pydantic-core |
| arrayvec | 0.7.8 | MIT OR Apache-2.0 | pydantic-core |
| asn1 | 0.25.1 | BSD-3-Clause | cryptography |
| asn1_derive | 0.25.1 | BSD-3-Clause | cryptography |
| autocfg | 1.3.0 | Apache-2.0 OR MIT | pydantic-core |
| base64 | 0.23.1 | MIT OR Apache-2.0 | cryptography, pydantic-core |
| bitflags | 2.13.2 | MIT OR Apache-2.0 | cryptography |
| bitflags | 2.9.1 | MIT OR Apache-2.0 | pydantic-core |
| bitvec | 1.0.1 | MIT | pydantic-core |
| bumpalo | 3.19.0 | MIT OR Apache-2.0 | pydantic-core |
| cc | 1.12.0 | MIT OR Apache-2.0 | cryptography |
| cfg-if | 1.0.0 | MIT OR Apache-2.0 | pydantic-core |
| cfg-if | 1.0.5 | MIT OR Apache-2.0 | cryptography |
| displaydoc | 0.2.5 | MIT OR Apache-2.0 | pydantic-core |
| enum_dispatch | 0.3.13 | MIT OR Apache-2.0 | pydantic-core |
| equivalent | 1.0.3 | Apache-2.0 OR MIT | pydantic-core |
| find-msvc-tools | 0.1.16 | MIT OR Apache-2.0 | cryptography |
| foldhash | 0.2.0 | Zlib | pydantic-core |
| foreign-types | 0.3.2 | MIT OR Apache-2.0 | cryptography |
| foreign-types-shared | 0.1.1 | MIT OR Apache-2.0 | cryptography |
| form_urlencoded | 1.2.2 | MIT OR Apache-2.0 | pydantic-core |
| funty | 2.0.0 | MIT | pydantic-core |
| getrandom | 0.3.3 | MIT OR Apache-2.0 | pydantic-core |
| hashbrown | 0.17.1 | MIT OR Apache-2.0 | pydantic-core |
| heck | 0.5.0 | MIT OR Apache-2.0 | cryptography, pydantic-core |
| hex | 0.4.3 | MIT OR Apache-2.0 | pydantic-core |
| icu_collections | 1.5.0 | Unicode-3.0 | pydantic-core |
| icu_locid | 1.5.0 | Unicode-3.0 | pydantic-core |
| icu_locid_transform | 1.5.0 | Unicode-3.0 | pydantic-core |
| icu_locid_transform_data | 1.5.0 | Unicode-3.0 | pydantic-core |
| icu_normalizer | 1.5.0 | Unicode-3.0 | pydantic-core |
| icu_normalizer_data | 1.5.0 | Unicode-3.0 | pydantic-core |
| icu_properties | 1.5.1 | Unicode-3.0 | pydantic-core |
| icu_properties_data | 1.5.0 | Unicode-3.0 | pydantic-core |
| icu_provider | 1.5.0 | Unicode-3.0 | pydantic-core |
| icu_provider_macros | 1.5.0 | Unicode-3.0 | pydantic-core |
| idna | 1.1.0 | MIT OR Apache-2.0 | pydantic-core |
| idna_adapter | 1.2.0 | Apache-2.0 OR MIT | pydantic-core |
| indexmap | 2.14.0 | Apache-2.0 OR MIT | pydantic-core |
| itoa | 1.0.11 | MIT OR Apache-2.0 | pydantic-core |
| itoa | 1.0.19 | MIT OR Apache-2.0 | cryptography |
| jiter | 0.19.0 | MIT | pydantic-core |
| js-sys | 0.3.77 | MIT OR Apache-2.0 | pydantic-core |
| lexical-parse-float | 1.0.6 | MIT OR Apache-2.0 | pydantic-core |
| lexical-parse-integer | 1.0.6 | MIT OR Apache-2.0 | pydantic-core |
| lexical-util | 1.0.7 | MIT OR Apache-2.0 | pydantic-core |
| libc | 0.2.185 | MIT OR Apache-2.0 | pydantic-core |
| libc | 0.2.191 | MIT OR Apache-2.0 | cryptography |
| litemap | 0.7.3 | Unicode-3.0 | pydantic-core |
| log | 0.4.27 | MIT OR Apache-2.0 | pydantic-core |
| lru | 0.18.5 | MIT | pydantic-core |
| memchr | 2.7.4 | Unlicense OR MIT | pydantic-core |
| num-bigint | 0.4.6 | MIT OR Apache-2.0 | pydantic-core |
| num-integer | 0.1.46 | MIT OR Apache-2.0 | pydantic-core |
| num-traits | 0.2.19 | MIT OR Apache-2.0 | pydantic-core |
| once_cell | 1.21.3 | MIT OR Apache-2.0 | pydantic-core |
| once_cell | 1.21.4 | MIT OR Apache-2.0 | cryptography |
| openssl | 0.10.82 | Apache-2.0 | cryptography |
| openssl-macros | 0.1.1 | MIT OR Apache-2.0 | cryptography |
| openssl-sys | 0.9.118 | MIT | cryptography |
| pem | 4.0.0 | MIT | cryptography |
| percent-encoding | 2.3.2 | MIT OR Apache-2.0 | pydantic-core |
| pkg-config | 0.3.34 | MIT OR Apache-2.0 | cryptography |
| portable-atomic | 1.15.0 | Apache-2.0 OR MIT | cryptography |
| portable-atomic | 1.6.0 | Apache-2.0 OR MIT | pydantic-core |
| proc-macro2 | 1.0.107 | MIT OR Apache-2.0 | cryptography, pydantic-core |
| pyo3 | 0.30.1 | MIT OR Apache-2.0 | cryptography, pydantic-core |
| pyo3-build-config | 0.30.1 | MIT OR Apache-2.0 | cryptography, pydantic-core |
| pyo3-ffi | 0.30.1 | MIT OR Apache-2.0 | cryptography, pydantic-core |
| pyo3-macros | 0.30.1 | MIT OR Apache-2.0 | cryptography, pydantic-core |
| pyo3-macros-backend | 0.30.1 | MIT OR Apache-2.0 | cryptography, pydantic-core |
| quote | 1.0.44 | MIT OR Apache-2.0 | pydantic-core |
| quote | 1.0.47 | MIT OR Apache-2.0 | cryptography |
| r-efi | 5.2.0 | MIT OR Apache-2.0 OR LGPL-2.1-or-later | pydantic-core |
| radium | 0.7.0 | MIT | pydantic-core |
| regex | 1.13.1 | MIT OR Apache-2.0 | pydantic-core |
| regex-automata | 0.4.18 | MIT OR Apache-2.0 | pydantic-core |
| regex-syntax | 0.8.11 | MIT OR Apache-2.0 | pydantic-core |
| self_cell | 1.3.0 | Apache-2.0 OR GPL-2.0-only | cryptography |
| serde | 1.0.229 | MIT OR Apache-2.0 | pydantic-core |
| serde_core | 1.0.229 | MIT OR Apache-2.0 | pydantic-core |
| serde_derive | 1.0.229 | MIT OR Apache-2.0 | pydantic-core |
| serde_json | 1.0.151 | MIT OR Apache-2.0 | pydantic-core |
| shlex | 2.0.1 | MIT OR Apache-2.0 | cryptography |
| smallvec | 1.16.2 | MIT OR Apache-2.0 | pydantic-core |
| speedate | 0.18.0 | MIT | pydantic-core |
| stable_deref_trait | 1.2.0 | MIT OR Apache-2.0 | pydantic-core |
| strum | 0.28.0 | MIT | pydantic-core |
| strum_macros | 0.28.0 | MIT | pydantic-core |
| syn | 2.0.119 | MIT OR Apache-2.0 | cryptography |
| syn | 2.0.82 | MIT OR Apache-2.0 | pydantic-core |
| syn | 3.0.10 | MIT OR Apache-2.0 | cryptography |
| syn | 3.0.6 | MIT OR Apache-2.0 | pydantic-core |
| synstructure | 0.13.1 | MIT | pydantic-core |
| tap | 1.0.1 | MIT | pydantic-core |
| target-lexicon | 0.13.4 | Apache-2.0 WITH LLVM-exception | pydantic-core |
| target-lexicon | 0.13.6 | Apache-2.0 WITH LLVM-exception | cryptography |
| tinystr | 0.7.6 | Unicode-3.0 | pydantic-core |
| unicode-ident | 1.0.12 | (MIT OR Apache-2.0) AND Unicode-DFS-2016 | pydantic-core |
| unicode-ident | 1.0.27 | (MIT OR Apache-2.0) AND Unicode-3.0 | cryptography |
| url | 2.5.8 | MIT OR Apache-2.0 | pydantic-core |
| utf16_iter | 1.0.5 | Apache-2.0 OR MIT | pydantic-core |
| utf8_iter | 1.0.4 | Apache-2.0 OR MIT | pydantic-core |
| uuid | 1.23.4 | Apache-2.0 OR MIT | pydantic-core |
| vcpkg | 0.2.15 | MIT OR Apache-2.0 | cryptography |
| version_check | 0.9.5 | MIT OR Apache-2.0 | pydantic-core |
| wasi | 0.14.2+wasi-0.2.4 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | pydantic-core |
| wasm-bindgen | 0.2.100 | MIT OR Apache-2.0 | pydantic-core |
| wasm-bindgen-backend | 0.2.100 | MIT OR Apache-2.0 | pydantic-core |
| wasm-bindgen-macro | 0.2.100 | MIT OR Apache-2.0 | pydantic-core |
| wasm-bindgen-macro-support | 0.2.100 | MIT OR Apache-2.0 | pydantic-core |
| wasm-bindgen-shared | 0.2.100 | MIT OR Apache-2.0 | pydantic-core |
| wit-bindgen-rt | 0.39.0 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | pydantic-core |
| write16 | 1.0.0 | Apache-2.0 OR MIT | pydantic-core |
| writeable | 0.5.5 | Unicode-3.0 | pydantic-core |
| wyz | 0.5.1 | MIT | pydantic-core |
| yoke | 0.7.4 | Unicode-3.0 | pydantic-core |
| yoke-derive | 0.7.4 | Unicode-3.0 | pydantic-core |
| zerocopy | 0.8.25 | BSD-2-Clause OR Apache-2.0 OR MIT | pydantic-core |
| zerocopy-derive | 0.8.25 | BSD-2-Clause OR Apache-2.0 OR MIT | pydantic-core |
| zerofrom | 0.1.4 | Unicode-3.0 | pydantic-core |
| zerofrom-derive | 0.1.4 | Unicode-3.0 | pydantic-core |
| zerovec | 0.10.4 | Unicode-3.0 | pydantic-core |
| zerovec-derive | 0.10.3 | Unicode-3.0 | pydantic-core |
| zmij | 1.0.6 | MIT | pydantic-core |

Where a crate offers a choice, it is used under MIT if offered, and otherwise under Apache-2.0. `r-efi` and
`wit-bindgen-rt` ship no licence file; they are for UEFI and WebAssembly and are not needed on Linux.

## Base image

The image is built on `python:3.12-slim-bookworm` (the exact digest is in the `Dockerfile`), which contains CPython (PSF-2.0; its
licence is in `/usr/local/lib/python3.12/LICENSE.txt`) and Debian 12 packages under GPL, LGPL, BSD, MIT and other
licences. They are separate programs and libraries, included without changes. Their licences are in the image, in
`/usr/share/doc/*/copyright` and `/usr/share/common-licenses`, and their exact versions in `/var/lib/dpkg/status`.
Debian publishes the matching source code at <https://snapshot.debian.org/>.
