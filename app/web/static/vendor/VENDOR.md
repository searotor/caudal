# Vendored third-party JavaScript

No CDN: these files are served by Caudal itself and loaded with a subresource-integrity
attribute (`integrity="sha384-..."`) and the nonce of the response. Each file is the `dist`
file of the exact npm tarball published on registry.npmjs.org; the tarball was checked against
the registry `dist.integrity` (sha512) before extraction. `tests/web/test_assets.py` and `tests/packaging/test_vendor.py` recompute
the sha384 of every file and compare it with this table and with `base.html`.

| Package | Version | File | License | sha384 (base64) | Registry `dist.integrity` of the tarball (sha512) |
| --- | --- | --- | --- | --- | --- |
| htmx.org | 2.0.11 | `htmx.min.js` | 0BSD | `2OatzQy1H+Zd/IIrjr1TcuDGqLXeHhbooAyJY1KdQMKnr4LZ22k31GBLdYKHmVjg` | `Thx/WtpeOQqSrqBCw/A1cwGJGg4UrVa3+sW0GmrM3p4gJgO89ecH4qtbnyzDDWFvBTqjnIMCgELTNt636dtamA==` |
| @alpinejs/csp | 3.17.6 | `alpine-csp.min.js` (`dist/cdn.min.js`) | MIT | `ZhqDvbMi8/X+HL8i7aCYebHXgRRPShaPu/q79YlMyhkNawHdYdgmdAiASCiEVaZ8` | `QK16UCE0RKyjeq2adGJkXsnDJ86hMensjw93+BybnEgcUz4dMy+e0lhucWjCZpNoKqfiyUBqYHckwVMOCanNuQ==` |
| chart.js | 4.6.3 | `chart.umd.js` (`dist/chart.umd.js`) | MIT | `TX/f1lZ1ZdNiOfK82U+1WdqZ2ROz/gZ1YoyFc8Dpf0ufPTgbFQHjAG1Ef1U5hGGo` | `KbF9XJ3USE/eqhh5yNJh5fNIu/yDtVabYaNk2SueG86wpmN4XPAp+EAiOsTMQWdvnhUEDfvqd3RJuM37cWEKXg==` |

Licences: `LICENSE-alpine` is the MIT licence published in the Alpine repository (the npm package
ships none; its `package.json` declares MIT). Alpine bundles `@vue/reactivity` and `@vue/shared`
(MIT, `LICENSE-vue`). `chart.umd.js` bundles `@kurkle/color` 0.6.6 (MIT). htmx and Chart.js carry
their licence headers in the files. All texts are also in `THIRD_PARTY_LICENSES.txt` at the root of
the repository.

To update: download the new tarball (`npm pack <pkg>@<version>` or the registry URL), compare its
sha512 with the registry `dist.integrity`, copy the `dist` file, recompute the sha384
(`openssl dgst -sha384 -binary FILE | openssl base64 -A`), and update this table, `base.html`
and the version here in one change.
