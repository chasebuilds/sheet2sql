# sheet2sql

Turn messy spreadsheets into a normalized SQL database. sheet2sql reads `.xlsx` and `.csv` files, finds the tables inside each sheet, infers column types and keys with confidence scores, suggests a normalized schema with a reason for every change, writes DDL for SQLite and PostgreSQL, and loads the data into SQLite with row-count, checksum and full round-trip reconciliation.

It needs Python 3.11+ and one dependency, `openpyxl`.

## Pipeline

```mermaid
flowchart LR
    A[".xlsx / .csv"] --> B["read<br/>cells, merged ranges"]
    B --> C["find tables<br/>blank-row/column split,<br/>header + group rows,<br/>drop total and note rows"]
    C --> D["infer types<br/>11 logical types,<br/>Wilson confidence"]
    D --> E["infer keys<br/>PK, composite PK,<br/>FK by value inclusion"]
    E --> F["quality checks<br/>nulls, violations, dupes,<br/>orphans, outliers, typos"]
    E --> G["normalize<br/>repeating groups, redundant copies,<br/>entities, lookup tables"]
    G --> H["DDL<br/>SQLite + PostgreSQL"]
    H --> I["load SQLite<br/>+ rejects table"]
    I --> J["reconcile<br/>counts, checksums,<br/>column sums, round trip"]
    F --> K["report.html<br/>migration.md"]
    J --> K
```

## Install

```bash
pip install -e .            # or: pip install -e ".[dev]" for pytest and ruff
```

## Usage

```bash
sheet2sql analyze book.xlsx more.csv --out out/   # tables, types, keys, quality -> report.html, analysis.json
sheet2sql plan    book.xlsx more.csv --out out/   # + normalization plan, schema.sqlite.sql, schema.postgres.sql, migration.md
sheet2sql migrate book.xlsx more.csv --out out/   # + load into out/migrated.db and reconcile (exit 1 on any mismatch)
sheet2sql eval --seeds 10 --verbose               # score inference on the synthetic corpus
```

Try it on the synthetic order book:

```bash
python -m sheet2sql.synth demo/ --seed 1          # writes demo/orderbook.xlsx and demo/payments.csv
sheet2sql migrate demo/orderbook.xlsx demo/payments.csv --out demo/out
```

Output folder:

| File | What it holds |
|---|---|
| `report.html` | schema with confidence pills, keys, every normalization change, every quality issue with its cell address, load results |
| `analysis.json` / `plan.json` | the same data for scripts |
| `schema.sqlite.sql`, `schema.postgres.sql` | DDL in dependency order |
| `migrated.db` | the loaded SQLite database, with a `sheet2sql_rejects` table |
| `reconciliation.json`, `migration.md` | load checks and a readable summary |

## What it detects

**Tables.** A sheet is split recursively on fully blank rows and columns, so stacked and side-by-side tables become separate regions. In each region, rows with less than half the width filled are title or note rows (a lone title names the table). A row of merged cells above the header is kept as a column group ("Shipping & pricing"); merged cells are filled across their range. Rows whose first cell is `Total`, `Subtotal`, `Grand total` or `Sum`, and trailing single-cell note rows, are left out and listed.

**Types.** Every column is tried against bool, int, decimal (precision and scale), currency (`$1,200.00`, `(12.00)`), percent (`12.5%` stored as 0.125), date, datetime, email and phone. Dates accept real date cells, Excel serial numbers (only when the column name or other values say it is a date), ISO text, `15-Mar-2024`, `March 15, 2024`, and slash dates with day-first or month-first chosen per column. A type wins when at least 80% of non-empty values parse; the rest become type violations with cell addresses. Confidence is the lower bound of the 95% Wilson interval on the parse rate, so 6 clean values score lower than 600. Text with a few values repeated many times becomes `enum`, unless it maps one-to-one onto an id column (then it is an attribute such as a product name). Strings with leading zeros (`02134`) are never numbers.

**Keys.** Primary key candidates are unique, complete columns, scored up for id-like names (`*_id`, `sku`, `*_no`, `code`) and first position, and scaled down for small tables. With no strong single key, unique pairs are tried (`order_id, line_no`). Foreign keys are found by value-set inclusion against every other table's key: at least 80% of values must be present, and the column needs a matching name or 10+ distinct text values. Values that are missing are reported as orphans.

**Normalization.** Each change states what was found and why it helps:

1. Repeating groups (`phone_1`, `phone_2`) move to a child table, one row per value (first normal form).
2. A column that copies a value from a referenced table (`orders.customer_name` = `customers.name` through `customer_id`) is dropped, only when no data is lost.
3. Columns that depend on a non-key id (`sku` -> `product_name`, `category`, `unit_price`) move to a new entity table (third normal form), with a caveat for numeric columns such as prices that may change over time.
4. Category columns become lookup tables (`statuses(id, name)`), merging case and spacing variants (`shipped` -> `Shipped`). Probable typos (`Retial`) are reported, not silently merged.

**Data quality.** Nulls and null tokens (`N/A`, `-`), type violations, exact duplicate rows, rows that repeat another row under a different key, orphan foreign key values, outliers (modified z-score above 3.5, on columns with at least 10 distinct values, ignoring repeated levels), and category spelling variants and typos.

**Loading.** Values that fail their type and orphan foreign key values load as NULL and are kept, with cell address and reason, in `sheet2sql_rejects`. After loading, sheet2sql checks per-table row counts and checksums (memory against database), source row counts and numeric column sums against the sheet, `PRAGMA foreign_key_check`, and a full round trip: it reverses every normalization step on data read back from SQLite and compares every source cell.

## Dialect differences handled

| Logical type | SQLite | PostgreSQL |
|---|---|---|
| int | `INTEGER` | `INTEGER`, `BIGINT` past 2^31 |
| bool | `INTEGER` + `CHECK (x IN (0, 1))` | `BOOLEAN` |
| decimal, currency, percent | `NUMERIC` | `NUMERIC(p, s)` with 2 digits of headroom |
| date / datetime | ISO-8601 `TEXT` (date has a `CHECK`) | `DATE` / `TIMESTAMP` |
| email / phone | `TEXT` | `VARCHAR(320)` / `VARCHAR(32)` |
| surrogate key | `INTEGER PRIMARY KEY` | `GENERATED BY DEFAULT AS IDENTITY` |

SQLite output also turns on `PRAGMA foreign_keys`. Both dialects get identifiers quoted, tables in foreign-key order, and indexes on foreign key columns that are not a primary key prefix.

## Example output

From `sheet2sql migrate` on the seed-1 order book:

```text
analyzing 2 file(s)
  customers            23 rows  pk=(customer_id) 1.00  orderbook.xlsx:Customers!A3:J26
  orders               69 rows  pk=(order_id) 1.00  orderbook.xlsx:Orders!A2:J71
      fk customer_id -> customers.customer_id (0.94, 1 orphans)
      fk rep_id -> sales_reps.rep_id (0.95, 0 orphans)
  line_items          162 rows  pk=(order_id, line_no) 0.85  orderbook.xlsx:Items & Reps!A2:G164
      fk order_id -> orders.order_id (0.95, 0 orphans)
  sales_reps            6 rows  pk=(rep_id) 0.72  orderbook.xlsx:Items & Reps!J2:M8
  payments             61 rows  pk=(payment_id) 1.00  payments.csv:payments!A1:E62
      fk order_id -> orders.order_id (0.95, 0 orphans)
  issues: 3 errors, 8 warnings, 5 notes
  loaded out/migrated.db: PASS, 2383 cells round-tripped, 0 mismatches
```

An excerpt of `migration.md`:

> 3. **extract entity** (applied): `line_items` -> `products`. sku determines product_name, category, unit_price in all 162 rows (8 distinct sku values repeated across rows). These columns describe the product, not the line_item, so they move to a new products table keyed by sku (third normal form: no non-key column depends on another non-key column). Note: unit_price never changed for a given sku in this data; if it can change over time (a price on a past order), keep it on line_items instead.

And the PostgreSQL DDL for that table after normalization:

```sql
CREATE TABLE "line_items" (
  "order_id" INTEGER NOT NULL,
  "line_no" INTEGER NOT NULL,
  "sku" TEXT NOT NULL,
  "qty" INTEGER,
  PRIMARY KEY ("order_id", "line_no"),
  FOREIGN KEY ("order_id") REFERENCES "orders" ("order_id"),
  FOREIGN KEY ("sku") REFERENCES "products" ("sku")
);
```

## Accuracy

`sheet2sql eval --seeds 10` generates 10 versions of the synthetic order book (5 tables, 36 scored columns each, 360 columns in total) and compares the inference with the generator's known schema:

| Measure | Result |
|---|---|
| Tables found | 50 / 50 (1.00) |
| Column types exactly right | 350 / 360 (0.972) |
| Primary keys exactly right (incl. one composite per seed) | 50 / 50 (1.00) |
| Foreign keys, precision | 1.00 |
| Foreign keys, recall | 1.00 |

The 10 misses are the same column in every seed: `customers.zip` (7 repeating zip codes) is labelled `enum` instead of `text`, and the plan then builds a pointless `zips` lookup table. It is left unfixed on purpose so the number reflects the rule as it is.

Read these numbers with care. The corpus and the inference were written by the same author, and the generator covers the mess it was designed to cover (mixed date formats, Excel serials, merged headers, totals and note rows, a typo, a case variant, an orphan, a duplicate customer, a text value in a number column, an outlier). They show the pipeline works end to end on that kind of file; they are not a measure of accuracy on spreadsheets in the wild.

## Limits

- A fully blank row or column inside a table splits it in two. A table with no blank gap from its neighbour is read as one table.
- Header detection expects a text header row within the first 7 rows of a region. Headers spanning two rows are handled only when the upper row is merged cells.
- Files over 5 MB are read in openpyxl read-only mode, which has no merged-cell information.
- Formulas are read as their cached values (`data_only`); a workbook saved by a tool that does not cache values reads as empty cells.
- Low-cardinality codes (zip codes, small id sets without an id-like name) can be mistaken for categories.
- Ambiguous slash dates where no value has a day above 12 are read month-first.
- Foreign keys are single-column, and only to a table whose primary key is a single column.
- Functional dependencies are checked exactly on the data present. With few rows a dependency can hold by chance; every extraction is listed so it can be reviewed.
- SQLite stores `NUMERIC` as REAL when it fits, so values past about 15 significant digits lose precision there (PostgreSQL keeps them exact).
- Phone numbers are validated but kept as written, not normalized to E.164.

## Development

```bash
pip install -e ".[dev]"
python -m pytest -q
python -m ruff check . && python -m ruff format --check .
```

Tests generate their own small workbooks in a temp folder; the only committed fixture is a 7-line CSV.

## Related projects

- [sql-lint-lab](https://github.com/chasebuilds/sql-lint-lab): lints the SQL that queries the migrated tables.
- [pdf2sheet](https://github.com/chasebuilds/pdf2sheet): pulls tables and bank statements out of PDFs into typed Excel first.

## License

MIT
