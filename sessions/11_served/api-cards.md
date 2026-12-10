# pandas API cards for TODO 1 and TODO 2

pandas 3.0.6, project environment. The examples use other data than the lab: parcels and
shop visits. They show what one call does. Which calls you need, and in which order, is your
work. You can paste the examples into `uv run --locked python`.

```python
import pandas as pd

parcels = pd.DataFrame({"code": ["p1", "p2", "p2", None, None], "weight": [3, 5, 5, 1, 2]})
prices = pd.DataFrame({"parcel": ["p1", "p9"], "price": [10, 20]})
visits = pd.DataFrame({"shop": ["north", "north", "south"], "spent": [12.0, 30.0, 8.0]})
```

## Missing values and duplicates (TODO 1)

| Call | Result for the example | Note |
|---|---|---|
| `parcels["code"].isna()` | `False, False, False, True, True` | `notna()` is the opposite |
| `parcels[parcels["weight"] > 2]` | the rows with weight 3, 5, 5 | a True/False column selects rows; `parcels` does not change |
| `parcels["code"].duplicated()` | `False, False, True, False, True` | marks each row that repeats an **earlier** value. The second missing value is marked too |
| `int((parcels["weight"] > 2).sum())` | `3` | counts the `True` values; `int(...)` makes a plain Python int |
| `len(parcels)` | `5` | number of rows, already a plain int |

## Join two tables (TODO 1)

`left.merge(right, left_on=..., right_on=..., how=...)` puts rows with the same key side by
side. Use `left_on` and `right_on` when the key has a different name in each table.

```python
parcels.merge(prices, left_on="code", right_on="parcel", how="left")
```

| `how` | Rows you get | For the example |
|---|---|---|
| `"inner"` | only keys that are in both tables | 1 row: p1 |
| `"left"` | all rows of the left table; missing values where the right table has no partner | 5 rows; `price` is missing in 4 |
| `"outer"` | all rows of both tables | 6 rows |

Three things to know:

- `merge` treats two missing keys as **equal**. A row without a key can get a partner.
- If a key appears twice on one side, its partner appears twice in the result.
- If a whole-number column gets missing values, it becomes a decimal column: `10` becomes `10.0`.

## Groups (TODO 2)

| Call | Result for the example |
|---|---|
| `visits["shop"].unique()` | the different values: `north`, `south` |
| `visits["shop"].nunique()` | `2` |
| `visits.empty` | `False`; `True` for a table without rows |
| `visits.groupby("shop")["spent"].agg(["mean", "sum"])` | one row per shop, one column per statistic |

`agg` also knows `"size"` (number of rows), `"min"` and `"max"`. They work on text too: the
smallest text is the first in alphabetical order.

The group name is the index of the result. You can read the result row by row:

```python
table = visits.groupby("shop")["spent"].agg(["mean", "sum"])
for shop, line in table.iterrows():
    print(shop, line["mean"], line["sum"])
```

```text
north 21.0 42.0
south 8.0 8.0
```

## Raise an error with facts

```python
late = 4
raise ValueError(f"{late} parcels are late")
```

The supplied commands catch your `ValueError`, add the serving date and print one line that
starts with `error:`. You do not print anything yourself.

## Not needed

`fillna`, `drop_duplicates`, `apply`, reading or writing files. The supplied functions
read the log and the labels and give you two tables.
