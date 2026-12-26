<!-- Use this template for pull requests that touch profiles/community/. -->

## Community profile / Perfil comunitario

Profile folder(s): `profiles/community/<country>/<institution>/<profile>/`

### Declarations (all are required)

- [ ] The sample file is **invented by me**. It is not a real statement, not even an "anonymised"
      or edited one, and no value in it comes from a real file.
- [ ] The profile and `meta.yaml` contain no personal data (account numbers, names of people or
      counterparties, e-mail, phone numbers) and no YAML comments.
- [ ] I tested the profile with a real file of my own (month in `tested_with`) and I did not copy
      anything from that file into this PR.
- [ ] I did not use files, headers or profiles that belong to someone else.
- [ ] I regenerated the index (`uv run python scripts/build_community_index.py`).
- [ ] `uv run python scripts/check_community_profiles.py <folder>` passes locally.
- [ ] I understand that the profile enters every installation as **unverified**.

### What the profile covers

<!-- One or two sentences: which download of the institution, which kind (transactions, positions,
cash, prices). Do not paste headers or values from real files. -->

### Declared totals

<!-- Summarise expected.json in words (rows, currencies and types). Reviewers compare it with the
diff: a sign change must show up here. -->

### Developer Certificate of Origin

Every commit has a `Signed-off-by: Name <email>` line (use a `noreply` e-mail if you prefer), which
certifies the DCO 1.1 (https://developercertificate.org/) and that the contribution is licensed
under AGPL-3.0.
