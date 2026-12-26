# Contributing

Thanks for your interest in Caudal.

## Ground rules

1. **No real data, ever.** Do not commit, paste or attach real statements, amounts, account
   numbers or names, not even "anonymised". Use invented data generated in `demo/`.
2. **No bank-specific code.** Support for a new file format is an import profile (YAML),
   not a parser. If a format does not fit the profile schema, propose a schema change.
3. **Security first.** Read `docs/THREAT_MODEL.md` before touching file import, authentication
   or networking.

## Development

- Python 3.12 and [uv](https://github.com/astral-sh/uv).
- `uv sync` to install, `uv run pytest` to test.
- Install the pre-commit hooks (`pre-commit install`); they run ruff, mypy and gitleaks.
- Conventional commits (`feat:`, `fix:`, `sec:`, `docs:`, `test:`, `chore:`).
- User documentation (Spanish and English, mirrored) lives in `docs/user/`; index: [docs/user/en/README.md](docs/user/en/README.md) and [docs/user/es/README.md](docs/user/es/README.md). Keep both languages in step, same headings.

## Sharing an import profile

Profiles for real banks, fund managers and brokers are welcome as **community profiles**. They
live in their own folder (see `docs/IMPORT_PROFILES.md`), separate from `demo/profiles/`, which
holds only invented formats.

Whatever you submit is public from that moment, before anyone reviews it.

**The easy way.** On the page of your profile, **Prepare for the community** makes a zip with the
catalog folder from the profile alone, with an invented sample. Check its four files and attach it
to the "Community profile" issue form. When it is accepted, the maintainer adds the folder and
regenerates `profiles/community/index.json`.

**By hand** (when the app says the sample has to be prepared by hand):

1. Export the profile from the app. The export runs a personal-data check; fix anything it flags.
   A profile describes columns and formats only: no account numbers, names, amounts or other
   personal data in `types`, `ignore_rows` or anywhere else.
2. Add a **sample file you invent yourself** in the same layout, with fake values. Never attach a
   real statement, not even an "anonymised" one.
3. Put it in `profiles/community/<country>/<institution>/<profile>/` following
   `profiles/community/README.md`, regenerate the index with
   `uv run python scripts/build_community_index.py` and run
   `uv run python scripts/check_community_profiles.py`.
   Sign off every commit (`git commit -s`, DCO).
4. Open a pull request with the `community_profile.md` template.

**Acceptance.** First the automatic check in GitHub (schema, personal data, gitleaks, the sample and
its totals); then the maintainer accepts or rejects the proposal. Users who load a community profile
see it as *unverified* until they accept it.

If a format does not fit the profile schema, open an issue describing the missing capability in
abstract terms, without real headers or data.

## License

By contributing you agree that your contributions are licensed under AGPL-3.0-only with the additional
permission in LICENSE-EXCEPTION.md.
