# Simulated source artifacts

**Status:** Simulated. These files are hand-written stand-ins for the kinds of artifacts a semantic-modelling
project starts from. They are not exports from real Tableau, Power BI or BigQuery workspaces, and no client
logic is reproduced here.

| File | Imitates | Defines |
| --- | --- | --- |
| `dashboard_a.tableau.xml` | A Tableau workbook calculated field | Distinct accounts with an active service point |
| `dashboard_b.measures.dax` | A Power BI measure | Active service points |
| `warehouse_view_c.sql` | A warehouse view | Distinct non-test accounts with an active service point |

`edai extract` parses these into proposed metric definitions in `semantic/metrics.yaml`. Each proposal keeps a
pointer back to the file and expression it came from, so lineage starts at the source.
