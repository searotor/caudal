# Vendored test-only JavaScript

Used only by the browser accessibility tests (`tests/e2e/test_accessibility.py`); it never ships in
the application or the image. The file is the `axe.min.js` of the exact npm tarball published on
registry.npmjs.org; the tarball was checked against the registry `dist.integrity` (sha512) before
extraction. `tests/e2e/test_accessibility.py` recomputes the sha384 and compares it with this table.

| Package | Version | File | License | sha384 (base64) | Registry `dist.integrity` of the tarball (sha512) |
| --- | --- | --- | --- | --- | --- |
| axe-core | 4.14.1 | `axe.min.js` | MPL-2.0 (`LICENSE-axe`) | `xt1SFg49QaDwsyt0Xfs2XAyBtYPClXl3X2q5OOLeGAUmq9jZTYIMdztpF99WdhiH` | `FHfa+lmNjQZfJz1q8wKqIDwC6DExcHt/pkjNQb09a3NPjCKg2rhu5qb2S4r76ASyFNNtuFooJpZe37OgudVGtQ==` |

To update: download the new tarball, compare its sha512 with the registry `dist.integrity`, copy
`axe.min.js` and `LICENSE`, recompute the sha384
(`openssl dgst -sha384 -binary FILE | openssl base64 -A`) and update this table.
