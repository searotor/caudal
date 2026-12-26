# Import profiles

An import profile tells Caudal how to read a type of file: which column holds each piece of data, how
numbers and dates are written, which texts are purchases, sales or fees. A profile is **data**, not
code: Caudal contains no reader specific to any institution. Every institution or fund manager needs
its profile, which you create with the wizard, write in YAML, or take from the community catalog.

There are four kinds (`kind`):

| Kind | What it produces |
| --- | --- |
| `transactions` | Movements: purchases, sales, contributions, dividends, fees, transfers. |
| `positions` | A snapshot of an account's positions at a date (for reconciliation). |
| `cash` | Lines of an account statement with a balance (cash and cash reconciliation). |
| `prices` | A price series from a file (it does not create instruments). |

## Creating a profile with the wizard

Go to **Data tools > Profiles** and press **Create a profile from a file** (wizard). The steps are:

1. Upload a sample file from the institution.
2. Choose the sheet or table.
3. Mark the header rows: the row where they start and how many there are. With two or more, each
   column name joins the titles from top to bottom with " / " (for example, "Movement / Charge"); a
   title in an upper row extends to the empty cells on its right.
4. Assign each column to a field (date, amount, description, instrument…).
5. Set the number and date formats.
6. Define the type rules: which text in the file is a purchase, a fee, and so on. Upper and lower
   case do not matter, but accents do: "Suscripción" does not match "SUSCRIPCION".
7. Review the profile, test it on the sample file and save.

On saving, the profile is left **unverified** and its verification screen opens (see
[Verifying a profile](#verifying-a-profile)). It cannot be used to import until you verify it.
Caudal also proposes
profiles with `match` (headers and cells it recognises in a file), but you always confirm which one to
apply.

## Editing the YAML

In **Data tools > Profiles**, open a profile and its YAML editor to change it by hand. The editor validates the text
when you save: an error names the key or value that is not valid (`E_PROFILE_UNKNOWN_KEY`,
`E_PROFILE_VALUE`, `E_PROFILE_YAML`).

The YAML must follow the current schema. The full reference, with every key, the signs of amounts and
units, the deduplication rules and examples, is in [IMPORT_PROFILES.md](../../IMPORT_PROFILES.md). To
start, copy an existing profile and change only what you need.

A profile written or edited as YAML is left **unverified**.

## Verifying a profile

An unverified profile is **never applied on its own**: it is not proposed and cannot be chosen for an
import. To verify it:

1. Open **Verify a profile**. There you see the column mapping, the type rules with the resulting
   movement type, the sign modes, and the ignored and duplicate rows.
2. Make a **trial with a file of yours**: a trial preview (`E_PROFILE_TRIAL_REQUIRED` if it is missing).
   Nothing is saved. The **account** and the **valuation date** are optional: without an account the file
   is read just the same, but no duplicates are looked for (`W_TRIAL_NO_ACCOUNT`).
   - The result shows how many rows are read well, how many are duplicates, ignored or with errors, and
     which type texts were recognised.
   - Under **Type texts without a rule**, choose the type of each text and press **Add these rules to the
     profile**. Caudal saves them in the profile and you can run the trial again without the editor.
3. If everything matches, mark it as verified. Any later edit sends it back to "unverified".

## Exporting and importing profiles

**Export** downloads the profile as canonical YAML (sorted keys, no comments). Before that, Caudal looks
for personal data in the profile text: IBANs, long digit sequences, national ID numbers, e-mail
addresses or the names of your holders. If it finds any, it shows them and requires an explicit
confirmation to download. A profile must not contain account numbers, names or amounts.

**Import** of a YAML adds it as an **unverified** profile.

## The community catalog

In **Data tools > Profile catalog** you find profiles contributed by the community for real
institutions, grouped by country and institution. Each entry shows the document it covers, the date of
its last test, its kind, its origin ("community") and the SHA-256 fingerprint of the profile.

- **Add** copies the profile to your profiles as **unverified**. The button goes away once that version is
  added. Verify it with your own file before you
  use it.
- If a newer version of the profile appears later, Caudal offers it as another unverified profile, with
  the list of keys that changed. It does not replace the one you already have.
- These are contributions without warranty. Caudal does not download them from the Internet: they are
  only in the image of the installed version.

Caudal 1.0 ships profiles for a few Spanish institutions; the catalog grows with contributions.

### Look for new profiles

The catalog holds the profiles **included in Caudal**. To see whether others have been published since, an
administrator can press **Look for new profiles**. Only then does Caudal connect to GitHub and download the
public list and the profiles (never the samples). It sends nothing about you or your data; GitHub sees your
IP address.

- The page shows the time of the last check and how many profiles are **new**, **updated** and **rejected**.
  Rejected ones did not pass the checks of Caudal and are not offered.
- Each profile shows its origin: **Included in Caudal** or **Downloaded from GitHub**. Two versions of the
  same profile are listed in separate rows.
- Nothing is added or replaced by itself. Press **Add** on the one you want: it arrives **unverified** and is
  not proposed until you verify it with a file of your own. Check the preview (signs, types and totals): a
  downloaded profile is a third-party contribution without warranty.
- **Forget downloaded profiles** removes the downloaded list. The ones you already added stay.
- If something fails (no connection, GitHub does not answer), you see the reason and nothing changes. After
  a change is published, GitHub may take a few minutes to serve it.

## Contributing a profile

You can share a profile for your institution with the community, always with an **invented sample**.
Never send a real statement, not even an "anonymised" one.

**Prepare for the community.** On the page of your profile, press **Prepare for the community**
(administrators only). Give the institution, the country, the document the download covers and the month
in which you tested the profile with a real file. Caudal makes a zip with the catalog folder
(`profile.yaml`, `meta.yaml`, an invented sample and `expected.json`) from the profile alone: it takes
nothing from your files or your movements, and sends nothing. There is a zip only if the folder passes
the catalog checks; if not, the screen says what fails, one line per field with the code as a detail.

To propose it, open an issue on GitHub with the **Community profile / Perfil comunitario** form and attach
the zip. **Whatever you attach is public from that moment, before any review**: open the four files first.
An automatic check runs on the folder in GitHub and then the maintainer accepts or rejects it.

If the profile has a structure that Caudal cannot reproduce (tables in blocks, section rows, values from
cells outside the table, anchor cells, an end of table or footer rows, rows ignored by a condition, all
sheets or headers of several rows, among others), you will see "The sample of this profile has to be
prepared by hand". In that case:

1. Export the profile from Caudal and check that the personal-data detector flags nothing. Remove any
   YAML comments (the CI rejects them).
2. Create an **invented** sample in the same layout: `sample.csv` (CSV), `sample.html` (HTML table) or
   `sample.txt` (for XLS and XLSX, a text specification of the cells). At most 64 KiB and 50 rows. Use
   ISINs with the `QZ` prefix and a valid but fictitious check digit. Do not put valid IBANs in it.
3. Write `expected.json` with the counts and totals the sample produces, and `meta.yaml` with the
   institution, the country, the document the download covers, the contribution date and the month in
   which you tested it with a real file of yours.
4. Place it in `profiles/community/<country>/<institution>/<profile>/` with exactly those four files.
5. Check it locally with `uv run python scripts/check_community_profiles.py <folder>`.
6. Sign off every commit (`git commit -s`, DCO) and open a pull request with the community profile
   template.

The CI validates the schema, rejects YAML comments, searches for personal data in strict mode, requires
a distinctive enough `match` (for example three non-generic headers, four headers at a fixed row or one
anchor cell), checks that the sample produces what
`expected.json` says, and checks that the profile is not proposed for the samples of other profiles.
The maintainer then accepts or rejects it. Details in [CONTRIBUTING.md](../../../CONTRIBUTING.md) and in
[profiles/community/README.md](../../../profiles/community/README.md).
