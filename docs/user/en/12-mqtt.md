# MQTT sensors

Caudal can publish a few **totals** as Home Assistant sensors, to view them on dashboards and in automations.
It is an **add-on-only** feature, **off by default**, and it exposes data that every Home Assistant user can
see. Read this before turning it on.

## Before you turn it on

- You need Home Assistant's MQTT service (for example the Mosquitto broker add-on). Caudal asks the Supervisor
  for the credentials when you turn it on; it keeps them in memory only and does not store them on disk or in
  the logs.
- **Visibility**: the values are visible to **all Home Assistant users**, including those who in Caudal only
  see the cover page (`guest`), and to any client connected to the broker. Turn publication on only if all of
  those users may see those figures.

## Turning it on

In **Settings > Home Assistant sensors (MQTT)**:

1. Tick **Publish sensors**. Before saving, Caudal shows the visibility warning.
2. Choose which sensors to publish. Each one is switched on or off separately.
3. Choose the **rounding**: none, or to 1, 10, 100 or 1,000 units of your base currency.
4. Save. The sensors appear in Home Assistant through discovery, on the "Caudal" device.

The per-holder sensors (`Net worth of <holder>`) are off by default: you switch them on one by one.

## Available sensors

| Sensor | What it shows | Unit | Default |
| --- | --- | --- | --- |
| Total net worth | Financial wealth of the household: what is in the accounts, with the money of pending advances too. | Base currency | On |
| Net worth of *holder* | Each holder's share of the financial wealth, by their percentage, without the money of others in pending advances. | Base currency | Off |
| Return of the year (TWR) | Time-weighted return from 1 January to today; "unknown" if it cannot be calculated. | % | On |
| Gain of the year | Change in wealth minus net contributions. | Base currency | On |
| Liquidity | Current liquidity (see [Forecast of income and expenses](11-planned-expenses-liquidity.md)). | Base currency | On |
| Planned expenses (horizon) | Planned expenses within the horizon. | Base currency | On |
| Savings of the last full month | Income minus expenses of the last complete month. | Base currency | Off |
| Savings rate of 12 months | Savings rate of the last 12 months; "unknown" if there is not enough data. | % | Off |
| Date of the last price | Date of the most recent price. | Date | On |
| Last import | Date and time of the last confirmed import. | Date and time | On |
| Price alert | Binary sensor (`binary_sensor`): "on" if the latest valid price of any held or watched instrument moved from its previous valid price by at least the rise or fall threshold. | On/off | Off |
| Net worth with assets and debts | Financial net worth plus assets minus debts (see [Assets](19-assets-net-worth.md)). | Base currency | Disabled |
| Total outstanding debt | Outstanding principal of all loans. | Base currency | Disabled |
| Days to the next rate review | The smallest among the loans; a single figure, never per loan. | Days | Disabled |

While an [advance to justify](25-budget.md) is pending, the holders do not add up to "Total net worth": the difference
is what is pending.

### Price alert

In **Settings > Home Assistant sensors (MQTT)** you choose two thresholds in percent: **rise** and **fall**
(0 to 100, up to 2 decimals; default 5 and 5). A threshold of **0** turns that direction off. The sensor turns
on when the change between the latest valid price and the previous one is equal to or greater than the
threshold. Prices awaiting review do not count, and an instrument with a single valid price raises no alert.

It is **off by default** and, like the savings sensors, every Home Assistant user will see it. Attributes:
`count` (how many instruments exceed their threshold) and, when there is an alert, `change_pct` (change in %
of the biggest move, **rounded to a whole number**) and `direction` (`up` or `down`). No decimals, date, name or
identifier of the instrument are published: exact figures could be matched with public prices to work out which
instrument you hold. It updates when
prices are downloaded or imported.

Movements, positions, instruments, accounts and institutions are never published. Only the totals in the list
are. Holder names do appear, because they are part of the sensor's name.

## Frequency and turning off

- Caudal publishes on start, at the end of the daily price task, and after each confirmed import or manual
  change. It groups changes for one minute and publishes at most once a minute. It does not poll the broker.
- If Home Assistant restarts, Caudal publishes the configuration and the states again.
- When you **turn off** a sensor, or publication as a whole, Caudal removes the sensor from the broker. Deleting
  a holder also removes their sensor.
