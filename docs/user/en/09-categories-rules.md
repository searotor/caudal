# Categories and rules

Categories classify your income and expenses. Rules assign them automatically from the text of each
movement. Both are managed in **Categories and rules**, and only an `admin` changes them.

## Categories

- **Two levels**: a main category (for example, "Housing") and its subcategories (for example,
  "Rent or mortgage").
- **Kind**: `income`, `expense` or `internal` (movements between your own assets, which are neither income
  nor expense). A subcategory has the same kind as its parent.
- Caudal ships with an initial set of system categories, with their names translated into your language.
  System categories cannot be moved or deleted, but they can be archived, except those marked **Used by Caudal**. Those of income and expenses can be renamed
  (for example, «Health» to «Health and personal care»): they keep their rules and movements, and typing their
  original name again takes them back to the translated name. Internal ones are not renamed.
- You can **add**, **rename** and **move** your own categories (a subcategory to another main category of
  the same kind), and **archive** any category. An archived category receives no new movements and is hidden unless you tick
  **Show archived**.
- A category that has rules cannot be archived: move or delete the rules first.
- **Used by Caudal**: Caudal uses some categories itself (taxes, bank fees, loan interest, account interest and
  movements between your own assets). They cannot be archived, but you can add subcategories to them and rename those of
  income and expenses. If you archived one with an earlier version, the screen says so, with a button to restore it.
- **Delete** an own category created by mistake: only if it has no movements, rules, planned items or subcategories. If
  it has any, the screen says which, and you can archive it.
- If you are about to create a category with the original name of one you renamed, Caudal asks first, so that you do not
  end up with two by accident.
- If you already have a category with almost the same name ("Restaurant" and "Restaurants", or "Taxes" and "Taxes and fees"),
  Caudal tells you which one before creating another. If you do want both, press the button again.
- In the lists to choose from, a subcategory always has its main category in front: "Housing › Other".

### A category with subcategories is only a total

When a main category has any active subcategory, movements go to its subcategories. The main one adds everything up in
the reports, but it cannot be chosen for a movement, a rule or a planned item.

- **The first subcategory**: if the main category already has movements, rules or planned items, Caudal asks what to do
  with them: move them to the new one, move them to "Other", or decide later.
- **To be reassigned**: what is still directly in a main category with subcategories does not change by itself.
  **Categories and rules** says how much is left and, with **Reassign them**, shows the movements so that you can choose their
  subcategory, one by one or by pages.
- **Subcategory missing**: a rule that points to a main category with subcategories assigns nothing, and what it fits
  stays without category. Edit it and choose one.
- **Create «Other»** adds that subcategory to a main category without one.

### Choosing a category

The list of categories has a search box: type part of the name, without minding capitals or accents. Before you type, the
ones you use most are at the top and the main ones below; choosing one shows its subcategories. For money out you see the
expense categories and for money in the income ones; the last row shows the others.

## Rules

A rule says: "if the movement matches this, assign this category to it".

| Field | Options |
| --- | --- |
| Field it looks at | **Description** or **Counterparty** (who pays or receives, if the file carries it). |
| Condition | **Is exactly**, **starts with** or **contains**. |
| Text | The value to look for. Up to 100 characters. Caudal normalises it when saving (lower case and single spaces); accents are kept. |
| Sign | Any, **positive** (credits) or **negative** (debits). |
| Account | Optional: limits the rule to one account. |
| Category | The category to assign. |

How rules work:

- The comparison is **literal**: no regular expressions or wildcards. Characters such as `.` or `*` have no
  special meaning.
- They are tried by **priority** (the list is ordered with the arrows): the **first** one that matches wins.
  There are at most 500 rules.
- A rule **never overwrites** a category assigned by hand.
- **Test the rule** tells you how many of the most recent movements it matches, before you save it.
- **Create rule**, on a row of **Movements**, opens a new rule with the movement's counterparty (or
  concept) already filled in, as "is exactly". You can shorten it to "starts with" or "contains".

## Applying rules in bulk

Rules are applied when you **import** (the import preview shows the proposed category of each row and the
totals by category). To apply them to the history, or after creating new rules:

1. Choose the date range and whether to apply them to **uncategorised** movements only, or also to those
   already assigned by a rule.
2. Review the **preview**: how many movements would change, by category.
3. Confirm. The application runs in the background, one at a time, with a maximum time of 60 seconds. If it
   does not finish in time, nothing changes. The screen shows the progress and, at the end, how many changed.

The audit log only stores the number of movements changed, never the texts.

## Uncategorised movements

**Movements**, **Uncategorised movements**, lists only the movements nobody has categorised yet (not those whose category
you removed by hand). You can filter them, and each filter says how many there are:

- **High confidence**: with a suggestion of 90 % or more.
- **Doubtful suggestions**: with a suggestion below 90 %. Check each one before you assign it.
- **A rule fits**: a rule already fits, but it has not been applied. It only appears if there are any. Apply the rules in
  bulk.
- **Without suggestion**: unlike anything you have already categorised. Choose the category yourself.

- **In the row**: the list of categories comes with the suggestion (or the category of a rule that fits) already
  chosen. Press **Assign** and the row is updated without reloading the page.
- **Several at once**: mark them (the box in the header marks the whole page you see), choose the category in the bar that stays at the top and press **Apply to the
  selected**.
- **Always do this**: after assigning a category in a row, this button proposes a rule for the equal movements: the
  counterparty (or the description) without numbers or references. It says how many movements still without category
  it would fill; change the text and press **Count again** if needed, then **Create the rule and apply it**. The rule
  goes after the existing ones, which keep priority, and only fills movements still without category.

Only an `admin` assigns and creates rules; a `viewer` sees the list.

## Category suggestions

In **Movements** and in **Uncategorised movements**, a movement without category may show **Suggested: …** with a
confidence percentage. Caudal learns it from what you have already categorised.

- **What the model is**: a *naive Bayes* classifier, a simple statistical method that counts what your categorised
  movements have in common. It is not a language model or any other large "AI": it is part of Caudal, runs on your
  machine, downloads nothing and sends nothing.
- **What it looks at**: the words of the description and the counterparty; the sign and size of the amount; the day
  of the month and of the week; whether the movement repeats (a monthly, quarterly or yearly series of a similar
  amount); the account and its institution. So a fixed monthly transfer to a person and a one-off one to the same
  person can get different categories.
- **What it learns from**: the movements whose category you set by hand, accepted, or a rule assigned (the 50,000
  most recent). Numbers and references do not count, so "SHOP 1234" and "SHOP 987" are the same text. It ships with
  no list of shops or banks: a new installation suggests nothing until you categorise some movements.
- **Why**: under each suggestion, how many movements of that category share the most telling part of the text, and
  whether the amount, the repetition, the account or the day of the month are alike.
- **Rules come first**: if a rule fits the movement there is no suggestion (apply the rules in bulk). Neither is
  there one on a movement whose category you removed by hand.
- **When it stays quiet**: below 60 % confidence, if the category has fewer than 3 examples with that sign or is
  archived, or if the text is like nothing known. Money in never gets an expense category and money out never an
  income one (categorise refunds and withholdings by hand or with a rule).
- **Accepting**: **Accept** on the row; or mark several and press **Accept the marked suggestions**; or **Accept all N
  confident suggestions** (90 % or more). The others carry the mark **To check**. Only an `admin` accepts;
  a `viewer` sees them. Nothing changes until you accept.
- An accepted category counts as your choice: rules do not overwrite it and it is used as an example. The list marks
  it as **accepted suggestion** until you confirm or change it by hand.
- They are computed for the 5,000 most recent movements without category.

### Memory and time

The model is not kept on disk or loaded from anywhere: it is built in memory when first needed after a change, and
kept until the next one. Approximate figures, measured on a desktop computer with invented data (a small computer
takes several times longer):

| Movements | Kept in memory | Extra while building | Time to build |
| --- | --- | --- | --- |
| 5,000 | 1 MB | 4 MB | 0.2 s |
| 20,000 | 3 MB | 10 MB | 0.8 s |
| 50,000 | 7 MB | 25 MB | 2 s |

If almost every movement had a different text, 50,000 could reach about 20 MB kept and 115 MB while building.

Turn suggestions off in **Settings**, **Category suggestions** (on by default).

## Who sees what

- `admin` and `viewer` see descriptions, counterparties, categories and rules.
- `guest` sees none of that data.
- Descriptions, counterparties, categories and rules never appear in logs, MQTT sensors or the audit log.

## Tip for getting started

Start with a few rules: payroll, rent, bills and your usual supermarkets. Use **Create rule** on the
month's uncategorised movements in **Movements**; every rule you add saves work each month.
