# MEB performance changes — 20.0.1.10.37

- Booking quantities, sheet estimates and confirmation inventory use the cutting layout without rendering SVG drawings. Screens and workshop reports retain the full drawings.
- The cutting planner skips full boards and identical candidate orders. Placement, rotation, saw clearance and tie-breaking stay the same.
- Project and contact totals read stored booking balances. Reading live balances or inventory descriptions no longer updates stored dashboard fields.
- Posted ledgers fetch opening balances and dated entries for all selected accounts together: one grouped opening query and one entry search, instead of two per account. Company and access checks remain in place.
- Booking company, customer and billed-contact fields have database indexes.
- Job switching reuses the loaded project and avoids an extra booking reload. Saving and validation still run before switching, adding or printing jobs.
- Operator booking creation generates its security token during ORM record preparation. Operators still cannot read or supply that token.

## Measurements

Synthetic planner timings on this machine, using 2440 × 1220 mm sheets and a 5 mm saw cut:

| Input | Before | After |
| --- | ---: | ---: |
| 2,000 full-sheet pieces | 3.5662 s | 0.0152 s |
| 1,000 pieces of 100 × 100 mm | 0.0813 s | 0.0209 s |

The optimized planner matched the original complete output for 100 randomized inputs, including rotation and oversized pieces. These are planner timings, not live page-load measurements.

## Validation

Tests run against a separate PostgreSQL cluster and the disposable `meb_perf_test` database. No business database was changed.

- 13 standalone calculation, geometry and SVG tests passed.
- 18 browser JavaScript unit tests passed, including job save/validation and request-reduction checks.
- Final complete Odoo suite: 97 tests passed, zero failures and zero errors, including model, accounting, portal and desktop/mobile browser workflows. Log: `/tmp/meb-perf/final-tests.log`.
- PostgreSQL confirmed all three new booking indexes after the module upgrade. All module Python and XML files parsed successfully.

## Applying the changes

Restart and upgrade `meb` on the intended database to apply the indexes and updated field metadata. From the workspace, with the application stopped:

```sh
venv/bin/python source/odoo-bin -c odoo.conf -d YOUR_DATABASE -u meb --stop-after-init --no-http
```

The live database and visible browser were unavailable in this environment. The existing development configuration (`dev_mode=reload,qweb,werkzeug,xml`, `workers=0`) and `meb.zip` archive were left unchanged. Production concurrency and page-load times still need measurement on the real workload. The existing 2,000-piece limit per sheet type remains.
